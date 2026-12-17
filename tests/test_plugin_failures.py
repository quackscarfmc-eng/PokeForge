#!/usr/bin/env python3
# PF-106 — plugin validation failures are DEGRADED, never invisible:
# per-plugin quarantine, structured traceback + identity in the plan
# warnings, and a configurable fail-closed policy for validation-critical
# plugins.

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import apply_engine
from pokeforge import plugins
from fixture_builder import make_mini_checkout

FAILING_PLUGIN = '''
PLUGIN = {"name": "Failing Rules", "version": "1.2.0", "author": "tester",
          "description": "raises inside validate_entity"}

def register(reg):
    @reg.hook("validate_entity")
    def broken_rule(kind, data):
        raise RuntimeError("rule engine exploded")
'''

CRITICAL_PLUGIN = FAILING_PLUGIN.replace(
    '"description": "raises inside validate_entity"',
    '"description": "raises", "validation_critical": True')

GOOD_PLUGIN = '''
PLUGIN = {"name": "Good Rules", "version": "1.0", "author": "tester",
          "description": "works"}

def register(reg):
    @reg.hook("validate_entity")
    def power_cap(kind, data):
        if kind in ("move", "moves") and (data.get("power") or 0) > 200:
            return ["error: power above 200 is not allowed"]
        return []
'''


class PluginFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-plugin-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("PluginTest", base_path=self.checkout)
        self._old_env = os.environ.get("POKEFORGE_PLUGIN_PATH")
        os.environ["POKEFORGE_PLUGIN_PATH"] = self.tmp  # no plugins by default

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("POKEFORGE_PLUGIN_PATH", None)
        else:
            os.environ["POKEFORGE_PLUGIN_PATH"] = self._old_env
        self.db.close()
        _reset_manager()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _install(self, name, source):
        with open(os.path.join(self.tmp, name), "w") as f:
            f.write(source)
        _reset_manager()

    def _plan(self, data=None):
        return apply_engine.build_plan(
            self.db, self.project["id"], "edit", "moves",
            data=data or {"constantName": "MOVE_PF_TEST", "name": "Test",
                          "type": "TYPE_FIRE", "power": 80,
                          "pp": 10, "accuracy": 100,
                          "category": "DAMAGE_CATEGORY_SPECIAL",
                          "target": "TARGET_SELECTED",
                          "priority": 0, "critStage": 0, "flags": []})

    def test_failing_hook_is_quarantined_and_reported(self):
        self._install("failing.py", FAILING_PLUGIN)
        plan, _pid = self._plan()
        self.assertTrue(plan.validation_degraded,
                        "a failed validation hook must mark the plan degraded")
        self.assertTrue(any("Failing Rules" in w and "v1.2.0" in w
                            for w in plan.warnings),
                        "the warning must name the plugin + version: %s"
                        % plan.warnings)
        self.assertTrue(any("rule engine exploded" in w for w in plan.warnings))
        self.assertFalse(plan.is_blocked, "fail-open by default")
        # the hook is quarantined: it will not run again this session
        failures = plugins.manager().plugin_failures()
        self.assertTrue(any(f["plugin"] == "Failing Rules"
                            and f["hook"] == "validate_entity"
                            and f["traceback"] for f in failures))
        # second run: the hook is gone from dispatch (still reported as
        # degraded because the failure record persists for the session)
        plan2, _ = self._plan()
        self.assertTrue(any("Failing Rules" in w for w in plan2.warnings))

    def test_fail_closed_policy_blocks_critical_plugin(self):
        self._install("critical.py", CRITICAL_PLUGIN)
        self.db.set_setting("plugin_validation_policy", "fail-closed")
        plan, _pid = self._plan()
        self.assertTrue(plan.is_blocked,
                        "validation-critical plugin + fail-closed blocks")
        self.assertTrue(any("fail-closed" in e for e in plan.errors))

    def test_fail_closed_policy_lets_non_critical_through(self):
        self._install("failing.py", FAILING_PLUGIN)  # NOT critical
        self.db.set_setting("plugin_validation_policy", "fail-closed")
        plan, _pid = self._plan()
        self.assertFalse(plan.is_blocked,
                         "non-critical plugin failure degrades but does not block")
        self.assertTrue(plan.validation_degraded)

    def test_fail_open_policy_with_critical_plugin_degrades(self):
        self._install("critical.py", CRITICAL_PLUGIN)
        plan, _pid = self._plan()  # default fail-open
        self.assertTrue(plan.validation_degraded)
        self.assertFalse(plan.is_blocked)

    def test_healthy_plugin_rules_still_apply(self):
        self._install("good.py", GOOD_PLUGIN)
        plan, _pid = self._plan()  # power 80: fine
        self.assertFalse(plan.validation_degraded)
        self.assertFalse(plan.is_blocked)
        plan2, _ = self._plan({"constantName": "MOVE_PF_TEST2", "name": "T",
                               "type": "TYPE_FIRE", "power": 250, "pp": 10,
                               "accuracy": 100,
                               "category": "DAMAGE_CATEGORY_SPECIAL",
                               "target": "TARGET_SELECTED",
                               "priority": 0, "critStage": 0, "flags": []})
        self.assertTrue(plan2.is_blocked, "the good plugin's rule still blocks")

    def test_broken_plugin_file_is_quarantined_at_load(self):
        with open(os.path.join(self.tmp, "syntax_error.py"), "w") as f:
            f.write("this is not python(((\n")
        _reset_manager()
        manager = plugins.manager()
        self.assertEqual(len(manager.registries), 0)
        self.assertEqual(len(manager.quarantined), 1)
        self.assertEqual(len(manager.load_failures), 1)
        # and a plan built afterwards is visibly degraded
        plan, _pid = self._plan()
        self.assertTrue(plan.validation_degraded)


def _reset_manager():
    plugins._manager = None


if __name__ == "__main__":
    unittest.main()
