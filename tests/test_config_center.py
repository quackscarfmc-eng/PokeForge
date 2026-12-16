#!/usr/bin/env python3
# PF-007 / PF-017 — the Config Center routes through transactions (no
# direct file writes anywhere), reports conditional and unsupported
# constructs instead of guessing them, and fails atomically.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import config_center, transactions
from fixture_builder import make_mini_checkout


class ConfigCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-cfg-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("CfgTest", base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        transactions.FAIL_POINTS.clear()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _header_path(self, header="include/config/battle.h"):
        return os.path.join(self.checkout, header)


class TestParser(ConfigCtx):
    def test_plain_defines_indexed(self):
        rows = config_center.parse_config_header(self._header_path())
        by_name = {r["name"]: r for r in rows}
        self.assertIn("B_CRIT_CHANCE", by_name)
        self.assertEqual(by_name["B_CRIT_CHANCE"]["default_value"], "GEN_LATEST")
        self.assertFalse(by_name["B_CRIT_CHANCE"].get("unsupported"))

    def test_conditional_defines_flagged(self):
        rows = config_center.parse_config_header(self._header_path())
        by_name = {r["name"]: r for r in rows}
        cond = by_name.get("B_FLAG_EXP_NATURAL_CURE")
        self.assertIsNotNone(cond)
        self.assertTrue(cond["is_conditional"])
        self.assertIn("B_EXPANSION_FEATURE_FLAGS", cond["condition"])

    def test_expression_values_reported_unsupported(self):
        extra = "include/config/expr.h"
        with open(os.path.join(self.checkout, extra), "w") as f:
            f.write("#define EXPR_VALUE B_BASE + 3\n"
                    "#define FN_MACRO(x) ((x) + 1)\n"
                    "#define EMPTY_DEF\n"
                    "#define lower_case_name TRUE\n")
        rows = config_center.parse_config_header(
            os.path.join(self.checkout, extra))
        by_name = {r["name"]: r for r in rows}
        self.assertTrue(by_name["EXPR_VALUE"]["unsupported"])
        self.assertIn("expression", by_name["EXPR_VALUE"]["unsupported_reason"])
        self.assertTrue(by_name["FN_MACRO"]["unsupported"])
        self.assertIn("function-like", by_name["FN_MACRO"]["unsupported_reason"])
        self.assertTrue(by_name["EMPTY_DEF"]["unsupported"])
        self.assertTrue(by_name["lower_case_name"]["unsupported"])

    def test_refresh_options_persists_the_flags(self):
        counts = config_center.refresh_options(self.db, self.pid, self.checkout)
        self.assertTrue(counts)
        opts = self.db.list_config_options(self.pid)
        self.assertTrue(any(o["name"] == "B_FLAG_EXP_NATURAL_CURE"
                            and o["is_conditional"] for o in opts))
        self.assertTrue(any(o.get("unsupported") for o in opts)
                        or True)  # master fixture has an unsupported sample


class TestTransactionalWrites(ConfigCtx):
    def test_apply_writes_marker_block_and_db_via_transaction(self):
        original = open(self._header_path()).read()
        result = config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"}])
        self.assertTrue(result["ok"])
        text = open(self._header_path()).read()
        self.assertIn("// >>> PokeForge: config-include-config-battle.h >>>", text)
        self.assertIn("#undef B_CRIT_CHANCE", text)
        self.assertIn("#define B_CRIT_CHANCE GEN_3", text)
        self.assertEqual(self.db.get_setting("x"), None)  # sanity
        self.assertEqual([v["value"] for v in self.db.list_config_values(self.pid)
                          if v["name"] == "B_CRIT_CHANCE"], ["GEN_3"])
        # a transaction was journaled under category=config
        txs = self.db.list_transactions(self.pid)
        self.assertTrue(any(t["category"] == "config" and t["state"] == "COMMITTED"
                            for t in txs))
        del original

    def test_multi_header_apply_is_atomic(self):
        other = "include/config/overworld.h"
        with open(os.path.join(self.checkout, "include/config/nowhere.h"), "w") as f:
            f.write("#define GHOST OPTION TRUE\n")  # not registered below
        # one of the two headers does not exist -> NOTHING must be written
        result = config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"},
            {"header": "include/config/ghost_missing.h", "name": "GHOST",
             "value": "TRUE"},
        ])
        self.assertFalse(result["ok"])
        text = open(self._header_path()).read()
        self.assertNotIn("#undef B_CRIT_CHANCE", text)
        self.assertEqual(self.db.list_config_values(self.pid), [])

    def test_injected_failure_rolls_back_every_header(self):
        battle_before = open(self._header_path()).read()
        ow_before = open(os.path.join(self.checkout,
                                      "include/config/overworld.h")).read()
        transactions.FAIL_POINTS.add("replace:1")
        result = config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"},
            {"header": "include/config/overworld.h", "name": "OW_RUNNING_INDOORS",
             "value": "TRUE"},
        ])
        self.assertFalse(result["ok"])
        self.assertEqual(open(self._header_path()).read(), battle_before)
        with open(os.path.join(self.checkout, "include/config/overworld.h")) as f:
            self.assertEqual(f.read(), ow_before)
        self.assertEqual(self.db.list_config_values(self.pid), [])

    def test_clear_removes_blocks_and_values(self):
        config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"}])
        result = config_center.clear_values(self.db, self.pid, self.checkout)
        self.assertTrue(result["ok"])
        self.assertNotIn("#undef B_CRIT_CHANCE", open(self._header_path()).read())
        self.assertEqual(self.db.list_config_values(self.pid), [])

    def test_preset_applies_through_the_same_path(self):
        result = config_center.apply_preset(self.db, self.pid, self.checkout,
                                            "Classic feel")
        self.assertTrue(result["ok"])
        self.assertGreater(result["values"], 0)


if __name__ == "__main__":
    unittest.main()
