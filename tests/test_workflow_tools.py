#!/usr/bin/env python3
# PF-029 / PF-030 / PF-031 / PF-036 — dependency explorer, project
# comparison + migration, complete export/import bundles, plugin loading.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database, camel_to_row
from pokeforge.plugins import PluginManager
from pokeforge.services import deps, exporter, project_tools, transactions
from fixture_builder import make_mini_checkout


class ToolsCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-tools-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.a = self.db.create_project("Alpha", base_path=self.checkout)
        self.b = self.db.create_project("Beta", base_path=self.checkout)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self, pid, name="ALPHA"):
        from pokeforge.db import camel_to_row
        data = {"constantName": "SPECIES_%s" % name, "speciesId": 2700,
                "speciesName": name.title(),
                "types": ["TYPE_FIRE"], "abilities": ["ABILITY_BLAZE"],
                "eggGroups": ["EGG_GROUP_FIELD"],
                "growthRate": "GROWTH_MEDIUM_FAST",
                "bodyColor": "BODY_COLOR_RED", "cryId": "CRY_BULBASAUR",
                "description": "A workflow tools test species with a dex entry.",
                "learnsetMoves": [{"level": 1, "moveConstant": "MOVE_TACKLE"}],
                "evolutions": []}
        row = camel_to_row("species", {k: v for k, v in data.items()
                                       if k not in ("learnsetMoves",
                                                    "evolutions")})
        row["learnset_moves"] = [{"level": 1, "move_constant": "MOVE_TACKLE"}]
        row["evolutions"] = []
        return self.db.create_entity("species", pid, row)


class TestDependencyExplorer(ToolsCtx):
    def test_graph_and_dangling(self):
        pid = self.a["id"]
        self._seed(pid)
        # a dangling learnset move
        row = self.db.find_by_constant("species", "SPECIES_ALPHA", pid)
        self.db.update_entity("species", row["id"], {
            "learnset_moves": [{"level": 5, "move_constant": "MOVE_GHOSTLY"}]})
        dangling = deps.dangling(self.db, pid, self.checkout)
        self.assertTrue(any(d["target"] == "MOVE_GHOSTLY" for d in dangling))
        # known checkout constants are NOT dangling
        self.assertFalse(any(d["target"] == "MOVE_TACKLE"
                              for d in dangling))
        # the species itself is not an orphan (nothing references it, so it IS one)
        orphans = deps.orphans(self.db, pid)
        self.assertTrue(any(o["constant"] == "SPECIES_ALPHA"
                            for o in orphans))

    def test_references_prevent_orphan_status(self):
        pid = self.a["id"]
        self._seed(pid)
        self.db.create_entity("encounters", pid, {
            "map_label": "MAP_ROUTE101", "location": "Route 101",
            "method": "grass", "species_constant": "SPECIES_ALPHA",
            "min_level": 2, "max_level": 4, "encounter_rate": 20})
        orphans = deps.orphans(self.db, pid)
        self.assertFalse(any(o["constant"] == "SPECIES_ALPHA"
                             for o in orphans))


class TestCompareAndMigrate(ToolsCtx):
    def test_compare_reports_differences(self):
        self._seed(self.a["id"])
        report = project_tools.compare_projects(self.db, self.a["id"],
                                                self.b["id"])
        self.assertEqual(report["tables"]["species"]["only_a"],
                        ["SPECIES_ALPHA"])
        self.assertEqual(report["tables"]["species"]["only_b"], [])
        lines = project_tools.compare_summary_lines(report)
        self.assertTrue(any("species" in l for l in lines))

    def test_migrate_copies_with_id_remap(self):
        self._seed(self.a["id"])
        plan = project_tools.migration_report(self.db, self.a["id"],
                                              self.b["id"])
        self.assertEqual(plan["counts"]["copy"], 1)
        result = project_tools.migrate_entities(self.db, self.a["id"],
                                                self.b["id"])
        self.assertEqual(result["counts"]["copied"], 1)
        migrated = self.db.find_by_constant("species", "SPECIES_ALPHA",
                                            self.b["id"])
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated["species_id"], 2700)
        # the destination's next-id was bumped past the migrated id
        b = self.db.get_project(self.b["id"])
        self.assertGreater(b["next_species_id"], 2700)

    def test_conflict_skip_keeps_destination(self):
        self._seed(self.a["id"])
        self._seed(self.b["id"])
        result = project_tools.migrate_entities(self.db, self.a["id"],
                                                self.b["id"],
                                                on_conflict="skip")
        self.assertEqual(result["counts"]["skipped"], 1)
        result = project_tools.migrate_entities(self.db, self.a["id"],
                                                self.b["id"],
                                                on_conflict="rename")
        self.assertEqual(result["counts"]["copied"], 1)
        self.assertIsNotNone(self.db.find_by_constant(
            "species", "SPECIES_ALPHA_MIG", self.b["id"]))


class TestBundleRoundTrip(ToolsCtx):
    def test_complete_bundle_export_import(self):
        pid = self.a["id"]
        self._seed(pid)
        self.db.create_form(pid, {
            "species_constant": "SPECIES_ALPHA", "form_index": 1,
            "constant": "SPECIES_ALPHA_MEGA", "form_name": "Mega",
            "stats": {}, "types": ["TYPE_FIRE"],
            "abilities": ["ABILITY_BLAZE"], "template": "mega",
            "trigger_item": "ITEM_GLIMMORANITE"})
        self.db.set_config_value(pid, "include/config/battle.h",
                                 "B_SPLIT_EXP", "GEN_3")
        self.db.save_mechanic(pid, "move_effect", "MOVE_ALPHA",
                              {"kind": "move_effect",
                               "hit_graph": {"nodes": [
                                   {"id": "n1", "op": "deal_damage",
                                    "params": {"power_pct": 100}}]}})
        bundle = exporter.export_data_bundle(self.db, pid)
        for section in ("species", "forms", "config_values", "mechanics"):
            self.assertIn(section, bundle["data"])
            self.assertTrue(bundle["data"][section],
                            "%s missing from the bundle" % section)
        # import into project B (replace) and verify fidelity
        counters = exporter.import_data_bundle(self.db, self.b["id"],
                                                bundle, replace=True)
        self.assertEqual(counters["species"][0], 1)
        self.assertEqual(len(self.db.list_forms(self.b["id"])), 1)
        self.assertEqual(len(self.db.list_config_values(self.b["id"])), 1)
        self.assertEqual(len(self.db.list_mechanics(self.b["id"])), 1)
        restored = self.db.find_by_constant("species", "SPECIES_ALPHA",
                                           self.b["id"])
        self.assertEqual(restored["species_id"], 2700)


PLUGIN_OK = '''
PLUGIN = {"name": "TestPlugin", "version": "1.0", "author": "t",
          "description": "test"}
def register(reg):
    @reg.hook("validate_entity")
    def no_absurd_power(kind, data):
        if kind == "move" and int(data.get("power") or 0) > 500:
            return ["error: power above 500 is absurd"]
        return []
    reg.register_op("plugin_op", {"label": "Plugin op"})
'''

PLUGIN_CRASHING = '''
PLUGIN = {"name": "CrashPlugin", "version": "1.0"}
def register(reg):
    raise RuntimeError("boom at load")
'''


class TestPlugins(ToolsCtx):
    def _manager_with(self, *sources):
        mgr = PluginManager()
        for i, src in enumerate(sources):
            os.makedirs(os.path.join(self.tmp, "plugs"), exist_ok=True)
            path = os.path.join(self.tmp, "plugs", "plug%d.py" % i)
            with open(path, "w") as f:
                f.write(src)
        return mgr.load_one(path) if False else self._load_dir(mgr)

    def _load_dir(self, mgr):
        os.environ["POKEFORGE_PLUGIN_PATH"] = os.path.join(self.tmp, "plugs")
        mgr.load_all()
        return mgr

    def test_plugin_hooks_run(self):
        mgr = self._manager_with(PLUGIN_OK)
        self.assertEqual(len(mgr.registries), 1)
        results = mgr.run_hook("validate_entity", "move", {"power": 999})
        self.assertEqual(results, [["error: power above 500 is absurd"]])
        results = mgr.run_hook("validate_entity", "move", {"power": 10})
        self.assertEqual(results, [[]])
        ops = mgr.extra_ops()
        self.assertIn("plugin_op", ops)

    def test_crashing_plugin_is_quarantined(self):
        mgr = self._manager_with(PLUGIN_OK, PLUGIN_CRASHING)
        self.assertEqual(len(mgr.registries), 1)
        self.assertEqual(len(mgr.quarantined), 1)
        self.assertIn("boom at load", mgr.quarantined[0]["error"])

    def test_raising_hook_is_recorded_never_fatal(self):
        bad = '''
PLUGIN = {"name": "BadHook", "version": "1.0"}
def register(reg):
    @reg.hook("validate_entity")
    def explodes(kind, data):
        raise ValueError("hook exploded")
'''
        mgr = self._manager_with(bad)
        results = mgr.run_hook("validate_entity", "move", {})
        self.assertEqual(results, [])
        self.assertTrue(mgr.registries[0].errors)

    def test_plan_validation_runs_plugin_hooks(self):
        from pokeforge.services import apply_engine
        mgr = self._manager_with(PLUGIN_OK)
        plan, _plan_id = apply_engine.build_plan(
            self.db, self.a["id"], "add", "moves",
            data={"constantName": "MOVE_TOOBIG", "moveId": 999,
                  "name": "Too Big", "effect": "EFFECT_HIT",
                  "type": "TYPE_FIRE", "pp": 5, "power": 900,
                  "accuracy": 90, "category": "DAMAGE_CATEGORY_PHYSICAL",
                  "target": "TARGET_SELECTED"})
        self.assertTrue(any("absurd" in e for e in plan.errors))
        self.assertTrue(plan.is_blocked)


if __name__ == "__main__":
    unittest.main()
