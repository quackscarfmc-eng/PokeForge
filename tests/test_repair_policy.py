#!/usr/bin/env python3
# PF-005 / PF-006 — diagnostics-first repairs: lossy repairs are never
# automatic by default, the destructive `git checkout --` is GONE (broken
# JSON is quarantined + reported, never destroyed), classifications are
# visible in the audit trail, and policies escalate deliberately.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import smart_builder
from fixture_builder import make_mini_checkout


class RepairCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-rep-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("RepairTest",
                                              base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ctx(self, policy="report"):
        project = self.db.get_project(self.pid)
        return smart_builder._Ctx(self.db, self.pid, project, self.checkout,
                                  lambda *a, **k: None, repair_policy=policy)


class TestBrokenJsonQuarantine(RepairCtx):
    def test_broken_wild_encounters_is_quarantined_never_git_restored(self):
        wej = os.path.join(self.checkout, "src/data/wild_encounters.json")
        original = open(wej).read()
        with open(wej, "w") as f:
            f.write("{ this is NOT valid JSON ,,")

        builder = smart_builder.SmartBuilder(
            self.db, self.pid, require_toolchain=False)
        builder._build_log = _NullLog()
        result = builder.run()

        # 1. the preflight stops (diagnostics-first, never destroy)
        self.assertFalse(result["ok"])
        fixes = result["fixes"]
        json_fix = [f for f in fixes if f["fixer"] == "json-integrity"]
        self.assertTrue(json_fix)
        self.assertEqual(json_fix[0]["classification"], "lossy")
        self.assertFalse(json_fix[0]["changed"])
        # 2. the user's broken file is INTACT
        with open(wej) as f:
            self.assertEqual(f.read(), "{ this is NOT valid JSON ,,")
        # 3. a quarantine copy was preserved
        quarantined = [n for n in os.listdir(os.path.dirname(wej))
                       if "pokeforge-broken" in n]
        self.assertTrue(quarantined)
        # 4. the destructive git restore is GONE from the codebase
        import inspect
        src = inspect.getsource(smart_builder)
        self.assertNotIn('git", "checkout"', src)

    def test_repaired_json_flow_is_in_the_guidance(self):
        wej = os.path.join(self.checkout, "src/data/wild_encounters.json")
        with open(wej, "w") as f:
            f.write("NOT JSON")
        builder = smart_builder.SmartBuilder(
            self.db, self.pid, require_toolchain=False)
        builder._build_log = _NullLog()
        result = builder.run()
        fix = next(f for f in result["fixes"] if f["fixer"] == "json-integrity")
        self.assertIn("hand", fix["guidance"])


class TestRepairPolicies(RepairCtx):
    def test_lossy_party_truncation_never_automatic(self):
        trainer = self.db.create_entity("trainers", self.pid, {
            "trainer_class": "Youngster", "trainer_name": "BigParty",
            "party": [{"species_constant": "SPECIES_POOCHYENA", "level": 5,
                       "iv": 0, "moves": [], "is_shiny": False}
                      for _ in range(8)],
        })
        for policy, expected_len in (("report", 8), ("auto", 8), ("all", 6)):
            row = self.db.get_entity("trainers", trainer["id"])
            self.db.update_entity("trainers", trainer["id"], {
                "party": [{"species_constant": "SPECIES_POOCHYENA",
                           "level": 5, "iv": 0, "moves": [], "is_shiny": False}
                          for _ in range(8)]})
            ctx = self._ctx(policy)
            smart_builder._fix_party_size(ctx)
            row = self.db.get_entity("trainers", trainer["id"])
            self.assertEqual(len(row["party"]), expected_len,
                             "policy %s must %s party truncation"
                             % (policy, "block" if expected_len == 8 else "apply"))
            if expected_len == 8:
                self.assertTrue(ctx.recommendations,
                                "policy %s must REPORT the truncation" % policy)

    def test_dangling_refs_reported_not_replaced_by_default(self):
        self.db.create_entity("trainers", self.pid, {
            "trainer_class": "Boss", "trainer_name": "Ghostmon",
            "party": [{"species_constant": "SPECIES_GHOSTLY_MISSING",
                       "level": 30, "iv": 0, "moves": ["MOVE_TACKLE"],
                       "is_shiny": False}],
        })
        ctx = self._ctx("report")
        smart_builder._sanitize_all_entities(ctx)
        row = self.db.list_entities("trainers", self.pid)[0]
        self.assertEqual(row["party"][0]["species_constant"],
                         "SPECIES_GHOSTLY_MISSING",
                         "report policy must not replace user references")
        self.assertTrue(any("GHOSTLY" in r for r in ctx.recommendations))

    def test_dangling_refs_replaced_with_all_policy(self):
        self.db.create_entity("trainers", self.pid, {
            "trainer_class": "Boss", "trainer_name": "Ghostmon",
            "party": [{"species_constant": "SPECIES_GHOSTLY_MISSING",
                       "level": 30, "iv": 0, "moves": ["MOVE_TACKLE"],
                       "is_shiny": False}],
        })
        ctx = self._ctx("all")
        smart_builder._sanitize_all_entities(ctx)
        row = self.db.list_entities("trainers", self.pid)[0]
        self.assertNotEqual(row["party"][0]["species_constant"],
                            "SPECIES_GHOSTLY_MISSING")

    def test_recommendation_record_is_classified_and_actionable(self):
        self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_NOMOVES", "species_id": 2300,
            "species_name": "Nomoves", "types": '["TYPE_FIRE"]',
            "abilities": '["ABILITY_BLAZE"]', "egg_groups": '["EGG_GROUP_FIELD"]',
            "growth_rate": "GROWTH_MEDIUM_FAST", "body_color": "BODY_COLOR_RED",
            "description": "A species with an empty learnset.",
            "learnset_moves": [], "evolutions": [], "cry_id": "CRY_BULBASAUR",
        })
        ctx = self._ctx("report")
        smart_builder._preflight_data_repair(ctx)
        fix = ctx.fixes[-1]
        self.assertEqual(fix["fixer"], "data-repair-recommendations")
        self.assertFalse(fix["changed"])
        self.assertEqual(fix["classification"], "lossy")
        self.assertIn("Settings", fix["guidance"])

    def test_mkfix_carries_classification(self):
        from pokeforge.services.build_diagnostics import _mkfix
        fix = _mkfix("x", "t", "d", changed=False, classification="confirm")
        self.assertEqual(fix["classification"], "confirm")


class _NullLog:
    def write(self, *_a):
        pass

    def close(self):
        pass

    @property
    def path(self):
        return "/dev/null"


if __name__ == "__main__":
    unittest.main()
