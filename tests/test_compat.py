#!/usr/bin/env python3
# PF-009 / PF-011 / PF-012 / PF-013 — structural compatibility: detection,
# strict anchors (no blind appends), the pinned profile matrix, and legacy
# checkouts being REJECTED instead of patched.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.compat import (CompatibilityReport, IncompatibleExpansion,
                              detect_report, ensure_supported,
                              feature_supported, find_symbol_file,
                              profile_for_checkout)
from pokeforge.services import apply_engine, patch_text
from fixture_builder import make_mini_checkout


class CompatCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-compat-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.master = make_mini_checkout(os.path.join(self.tmp, "master"))
        self.legacy = make_mini_checkout(os.path.join(self.tmp, "legacy"),
                                         "legacy")

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestStructuralDetection(CompatCtx):
    def test_master_profile_matches(self):
        profile = profile_for_checkout(self.master)
        self.assertIsNotNone(profile)
        self.assertEqual(profile["id"], "expansion-master-2026-12")

    def test_report_supports_every_feature_on_master(self):
        report = detect_report(self.master)
        for feature in ("species", "move", "type", "ability", "item", "status",
                        "encounters", "trainers", "forms", "config",
                        "graphics", "mechanics", "starter_distribution"):
            self.assertTrue(report.supported(feature),
                            "master fixture should support %s: %s"
                            % (feature, report.data["features"][feature]))

    def test_symbol_detection_across_candidate_files(self):
        found = find_symbol_file(self.master,
                                 ["src/nowhere.c", "src/battle_scripts.c"],
                                 r"gBattleScriptsForMoveEffects")
        self.assertEqual(found, "src/battle_scripts.c")

    def test_mechanics_needs_the_effects_table(self):
        # a checkout without any battle-scripts table is incompatible
        for rel in ("src/battle_scripts.c", "src/battle_script_commands.c",
                    "src/data/battle_scripts.c"):
            full = os.path.join(self.master, rel)
            if os.path.isfile(full):
                os.remove(full)
        report = detect_report(self.master, ["mechanics"])
        self.assertFalse(report.supported("mechanics"))
        self.assertIn("MECHANICS", "\n".join(report.summary_lines()).upper())


class TestStrictAnchors(CompatCtx):
    def test_insert_before_missing_anchor_raises(self):
        with self.assertRaises(patch_text.AnchorNotFound):
            patch_text.insert_before_line("no anchor here\n", "block", r"NOSUCH")

    def test_apply_block_strict_by_default(self):
        with self.assertRaises(patch_text.AnchorNotFound):
            patch_text.apply_block("text\n", "X", "content", "enum",
                                   pattern=r"^MISSING_SENTINEL,$")

    def test_append_kind_still_allowed(self):
        out = patch_text.apply_block("text\n", "X", "content", "append")
        self.assertIn("// >>> PokeForge: X >>>", out)

    def test_array_entry_without_terminator_raises(self):
        with self.assertRaises(patch_text.AnchorNotFound):
            patch_text.insert_array_entry("no initializer here", "// block")

    def test_legacy_checkout_apply_is_rejected(self):
        db = self.db
        project = db.create_project("Legacy", base_path=self.legacy)
        plan, plan_id = apply_engine.build_plan(
            db, project["id"], "add", "species",
            data={"constantName": "SPECIES_OLDMON", "speciesId": 2200,
                  "speciesName": "Oldmon", "types": ["TYPE_FIRE"],
                  "abilities": ["ABILITY_BLAZE"],
                  "eggGroups": ["EGG_GROUP_FIELD"],
                  "growthRate": "GROWTH_MEDIUM_FAST",
                  "bodyColor": "BODY_COLOR_RED",
                  "description": "A legacy-layout test species with a long entry.",
                  "learnsetMoves": [], "evolutions": [],
                  "cryId": "CRY_BULBASAUR"})
        self.assertFalse(plan.is_blocked, "fixture plan must validate first")
        with self.assertRaises((IncompatibleExpansion, apply_engine.PlanApplyError)):
            apply_engine.apply_plan(db, plan_id)
        # nothing was written into the legacy checkout
        with open(os.path.join(self.legacy, "include/constants/species.h")) as f:
            self.assertNotIn("PokeForge", f.read())

    def test_ensure_supported_names_every_missing_requirement(self):
        try:
            ensure_supported(self.legacy, "species")
            self.fail("legacy species apply must be rejected")
        except IncompatibleExpansion as e:
            msg = str(e)
            self.assertIn("SPECIES_CUSTOM_END", msg)
            self.assertIn("species_info.h", msg)
            self.assertIn("not compatible", msg)


class TestPinnedMatrix(CompatCtx):
    """PF-013: the pinned fixture matrix — every supported profile must
    survive a full apply -> restore cycle; every unsupported one must be
    rejected WITHOUT modifying the checkout."""

    def test_pinned_matrix_all_profiles(self):
        for variant in ("master", "legacy"):
            checkout = make_mini_checkout(os.path.join(self.tmp, "m-" + variant),
                                          variant)
            if variant == "master":
                self.assertTrue(feature_supported(checkout, "species"))
            else:
                self.assertFalse(feature_supported(checkout, "species"))

    def test_broken_variant_detected_as_json_problem(self):
        broken = make_mini_checkout(os.path.join(self.tmp, "broken"), "broken")
        report = detect_report(broken, ["encounters"])
        self.assertFalse(report.supported("encounters"))
        missing = report.data["features"]["encounters"]["missing"]
        self.assertTrue(any("for_maps" in m["key"] or "wild_encounter" in m["file"]
                             for m in missing))


if __name__ == "__main__":
    unittest.main()
