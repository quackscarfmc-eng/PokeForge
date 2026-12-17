#!/usr/bin/env python3
# §11 features — project health audit, semantic patch preview and named ROM
# test scenarios: the diagnostics that make the end-to-end workflow
# trustworthy (find broken references BEFORE a build; see the exact diff
# BEFORE an apply; prove generated content REALLY reached the ROM).

import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import (apply_engine, health_audit, patch_preview,
                                 rom_tests)
from fixture_builder import make_mini_checkout

_LOGO = bytes((
    0x24, 0xFF, 0xAE, 0x51, 0x69, 0x9A, 0xA2, 0x21, 0x3D, 0x84, 0x82, 0x0A,
    0x84, 0xE4, 0x09, 0xAD, 0x11, 0x24, 0x8B, 0x98, 0xC0, 0x81, 0x7F, 0x21,
    0xA3, 0x52, 0xBE, 0x19, 0x93, 0x09, 0xCE, 0x2B))


def make_test_rom(path: str, title: str = "POKEEMER", code: str = "BPEE",
                  extra_strings=()) -> None:
    """A structurally valid miniature GBA ROM with embedded strings."""
    blob = bytearray(b"\x00" * (2 * 1024 * 1024))
    struct.pack_into("<I", blob, 0x00, 0x08000000)      # entry point
    blob[0x04:0x04 + len(_LOGO)] = _LOGO                 # Nintendo logo
    blob[0xA0:0xA0 + len(title)] = title.encode("ascii")
    blob[0xAC:0xAC + 4] = code.encode("ascii")
    chk = 0
    for i in range(0xA0, 0xBD):
        chk += -blob[i] - 1
    blob[0xBD] = chk & 0xFF                              # complement check
    def _put(offset: int, data: bytes) -> None:
        blob[offset:offset + len(data)] = data
    _put(0x200, b"AXOLOTL\x00")                          # embedded species name
    _put(0x210, b"Bubble\x00")
    for i, s in enumerate(extra_strings):
        _put(0x400 + i * 64, s.encode("utf-8") + b"\x00")
    with open(path, "wb") as f:
        f.write(bytes(blob))


class HealthAuditCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-audit-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("Audit", base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _species(self, constant="SPECIES_OK", **kw):
        row = {
            "constant_name": constant, "species_id": 2000,
            "species_name": constant.replace("SPECIES_", "").title(),
            "types": json.dumps(["TYPE_WATER"]),
            "egg_groups": json.dumps(["EGG_GROUP_WATER_1"]),
            "abilities": json.dumps(["ABILITY_TORRENT"]),
            "learnset_moves": [], "evolutions": [],
        }
        row.update(kw)
        return self.db.create_entity("species", self.pid, row)

    def test_healthy_project_is_ok(self):
        self._species()
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["errors"], 0)

    def test_duplicate_numeric_ids_flagged(self):
        self._species("SPECIES_ONE", species_id=2001)
        self._species("SPECIES_TWO", species_id=2001)
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertFalse(report["ok"])
        self.assertTrue(any(f["category"] == "duplicate-id"
                            for f in report["findings"]))

    def test_broken_references_flagged(self):
        self._species("SPECIES_BADREF",
                      learnset_moves=[{"level": 1, "move_constant": "MOVE_MISSING"}],
                      evolutions=[{"method": "LEVEL", "param": "16",
                                   "target_species": "SPECIES_GHOST"}],
                      abilities=json.dumps(["ABILITY_NOPE"]))
        report = health_audit.run_health_audit(self.db, self.pid)
        cats = {f["category"] for f in report["findings"]}
        self.assertIn("broken-reference", cats)
        msgs = " | ".join(f["message"] for f in report["findings"])
        self.assertIn("MOVE_MISSING", msgs)
        self.assertIn("SPECIES_GHOST", msgs)
        self.assertIn("ABILITY_NOPE", msgs)

    def test_inconsistent_encounter_flagged(self):
        self._species()
        self.db.create_entity("encounters", self.pid, {
            "map_label": "MAP_ROUTE101", "location": "Route 101",
            "method": "land", "species_constant": "SPECIES_OK",
            "min_level": 8, "max_level": 3, "encounter_rate": 21})
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertTrue(any(f["category"] == "inconsistent-encounter"
                            for f in report["findings"]))

    def test_orphaned_asset_flagged(self):
        self.db.record_graphics_asset(
            self.pid, "species", "SPECIES_GONE", "front",
            source_path=os.path.join(self.tmp, "missing.png"))
        report = health_audit.run_health_audit(self.db, self.pid)
        cats = {f["category"] for f in report["findings"]}
        self.assertIn("orphaned-asset", cats)

    def test_trainer_party_references_checked(self):
        self._species()
        self.db.create_entity("trainers", self.pid, {
            "trainer_class": "TRAINER_CLASS_YOUNGSTER", "trainer_name": "X",
            "party_size": 1, "ai_flags": json.dumps([]),
            "items": json.dumps([]),
            "party": [{"species_constant": "SPECIES_NOWHERE", "level": 10}],
        })
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertTrue(any("SPECIES_NOWHERE" in f["message"]
                            for f in report["findings"]))

    def test_unsupported_feature_content_flagged(self):
        # a legacy checkout cannot patch, but the project HAS content
        legacy = make_mini_checkout(os.path.join(self.tmp, "legacy"), "legacy")
        self.db.update_project(self.pid, {"base_path": legacy})
        self._species()
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertTrue(any(f["category"] == "unsupported-feature"
                            for f in report["findings"]))

    def test_engine_drift_warning(self):
        self._species()
        with open(os.path.join(self.checkout, "include", "constants", "items.h"),
                  "a") as f:
            f.write("// drift\n")
        report = health_audit.run_health_audit(self.db, self.pid)
        self.assertTrue(any(f["category"] == "engine-drift"
                            for f in report["findings"]))


class PatchPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-preview-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("Preview", base_path=self.checkout)
        self.pid = self.project["id"]
        self.db.create_entity("moves", self.pid, {
            "constant_name": "MOVE_WHIRL", "move_id": 1452, "name": "Whirl",
            "effect": "EFFECT_HIT", "power": 30, "type": "TYPE_WATER",
            "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
            "pp": 15, "accuracy": 100, "priority": 0, "crit_stage": 0,
            "flags": json.dumps([]),
        })

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _move_plan(self):
        return apply_engine.build_plan(
            self.db, self.pid, "edit", "moves", entity_id=None,
            data={"constantName": "MOVE_WHIRL", "name": "Whirl",
                  "type": "TYPE_WATER", "power": 30, "pp": 15,
                  "accuracy": 100, "category": "DAMAGE_CATEGORY_SPECIAL",
                  "target": "TARGET_SELECTED", "priority": 0,
                  "critStage": 0, "flags": []})

    def test_preview_shows_diffs_without_writing(self):
        plan, plan_id = self._move_plan()
        before = open(os.path.join(self.checkout, "include",
                                  "constants", "moves.h")).read()
        preview = patch_preview.preview_plan(self.db, plan_id)
        self.assertFalse(preview["blocked"], preview["errors"])
        self.assertTrue(preview["files"])
        modified = [f for f in preview["files"]
                    if f["path"] == "include/constants/moves.h"]
        self.assertEqual(len(modified), 1)
        self.assertIn("MOVE_WHIRL", modified[0]["diff"])
        self.assertIn("@@", modified[0]["diff"])  # unified diff hunks
        # the checkout is UNTOUCHED by the preview
        self.assertEqual(open(os.path.join(self.checkout, "include",
                                           "constants", "moves.h")).read(),
                         before)
        # no unresolved transaction was left behind
        self.assertEqual(self.db.list_unresolved_transactions(self.pid), [])

    def test_preview_lists_anchors_and_dependents(self):
        plan, plan_id = self._move_plan()
        preview = patch_preview.preview_plan(self.db, plan_id)
        self.assertTrue(preview["anchors"])
        self.assertIn("MOVE_WHIRL", preview["entities_affected"])
        self.assertEqual(preview["entity_type"], "move")

    def test_preview_flags_overwrite_of_existing_block(self):
        plan, plan_id = self._move_plan()
        apply_engine.apply_plan(self.db, plan_id)      # block now exists
        # a hand edit INSIDE the PokeForge marker block: regeneration will
        # overwrite it — the preview must say so
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        text = open(target).read()
        begin = text.index("// >>> PokeForge: MOVE_WHIRL >>>")
        open(target, "w").write(
            text[:begin] + "// >>> PokeForge: MOVE_WHIRL >>>\n// hand edit inside\n"
            + text[begin + len("// >>> PokeForge: MOVE_WHIRL >>>\n"):])
        plan3, plan_id3 = self._move_plan()
        preview = patch_preview.preview_plan(self.db, plan_id3)
        self.assertTrue(any("regenerated" in w for w in
                            preview["overwrite_warnings"]),
                        preview["overwrite_warnings"])

    def test_preview_reports_drift(self):
        plan, plan_id = self._move_plan()
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        with open(target, "a") as f:
            f.write("// external drift\n")
        # re-plan AFTER the drift so the hashes differ? no: drift is measured
        # against plan creation — so plan created BEFORE the edit shows it
        preview = patch_preview.preview_plan(self.db, plan_id)
        self.assertIn("include/constants/moves.h", preview["drifted_files"])

    def test_preview_text_rendering(self):
        _plan, plan_id = self._move_plan()
        preview = patch_preview.preview_plan(self.db, plan_id)
        text = patch_preview.preview_to_text(preview)
        self.assertIn("Patch preview", text)
        self.assertIn("include/constants/moves.h", text)
        self.assertIn("Entities affected", text)


class RomScenarioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-rom-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.project = self.db.create_project("RomTest")
        self.pid = self.project["id"]
        self.rom = os.path.join(self.tmp, "test.gba")
        make_test_rom(self.rom, extra_strings=["Rival Z"])
        self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_AXOLOTL", "species_id": 2000,
            "species_name": "AXOLOTL",
            "types": json.dumps(["TYPE_WATER"]), "egg_groups": json.dumps([]),
            "abilities": json.dumps(["ABILITY_TORRENT"]),
            "learnset_moves": [], "evolutions": [],
        })
        self.db.create_entity("moves", self.pid, {
            "constant_name": "MOVE_WHIRL", "move_id": 1452, "name": "Bubble",
            "effect": "EFFECT_HIT", "power": 30, "type": "TYPE_WATER",
            "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
            "pp": 15, "accuracy": 100, "priority": 0, "crit_stage": 0,
            "flags": json.dumps([]),
        })

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_scenarios_derived_from_content(self):
        scenarios = rom_tests.build_default_scenarios(self.db, self.pid)
        ids = {s["id"] for s in scenarios}
        self.assertIn("boot-to-title", ids)
        self.assertIn("species-in-rom", ids)
        self.assertIn("moves-in-rom", ids)

    def test_scenarios_pass_against_good_rom(self):
        report = rom_tests.run_all_scenarios(self.db, self.pid,
                                             rom_path=self.rom)
        self.assertTrue(report["ok"], report)
        self.assertTrue(all(r["ok"] for r in report["scenarios"]))

    def test_scenario_fails_when_content_missing(self):
        # a species that never made it into the ROM must FAIL the scenario
        self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_GHOST", "species_id": 2001,
            "species_name": "NOTINROM",
            "types": json.dumps(["TYPE_WATER"]), "egg_groups": json.dumps([]),
            "abilities": json.dumps(["ABILITY_TORRENT"]),
            "learnset_moves": [], "evolutions": [],
        })
        report = rom_tests.run_all_scenarios(self.db, self.pid,
                                             rom_path=self.rom)
        self.assertFalse(report["ok"])
        fail = next(r for r in report["scenarios"]
                    if not r["ok"])
        self.assertTrue(any("did not reach the link" in r["detail"]
                            for r in fail["results"] if not r["ok"]))

    def test_emulator_check_skips_without_emulator(self):
        scenario = {"id": "boot", "name": "boot",
                    "checks": [{"kind": "emulator"}]}
        run = rom_tests.run_scenario(scenario, self.rom, emulator_path=None)
        emulator = next(r for r in run["results"] if r["check"] == "emulator")
        self.assertTrue(emulator.get("skipped"))
        # an all-skipped scenario is INCONCLUSIVE, never a fabricated pass
        self.assertFalse(run["ok"])
        self.assertTrue(run.get("all_skipped"))

    def test_scenario_summary_renders(self):
        report = rom_tests.run_all_scenarios(self.db, self.pid,
                                             rom_path=self.rom)
        text = rom_tests.scenario_summary(report)
        self.assertIn("[PASS] Boot to title", text)
        self.assertIn("AXOLOTL", text)


if __name__ == "__main__":
    unittest.main()
