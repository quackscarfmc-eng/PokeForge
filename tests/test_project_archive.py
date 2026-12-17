#!/usr/bin/env python3
# PF-104 — the .pforge project archive: a versioned bundle that carries the
# database, generated files, assets, engine lock and toolchain manifest, so
# a project reopens on a clean machine without guessing paths. Import
# verifies asset hashes + engine lock; the round trip loses nothing.

import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import apply_engine, project_archive
from fixture_builder import make_mini_checkout


class ArchiveCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-archive-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("RoundTrip", base_path=self.checkout)
        self.pid = self.project["id"]
        self._seed()

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self):
        self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_AXOLOTL", "species_id": 2000,
            "species_name": "Axolotl", "national_dex_num": None,
            "category_name": "Water Puppy", "description": "Test species.",
            "base_hp": 60, "base_attack": 70, "base_defense": 60,
            "base_speed": 40, "base_sp_attack": 90, "base_sp_defense": 70,
            "types": json.dumps(["TYPE_WATER"]),
            "egg_groups": json.dumps(["EGG_GROUP_WATER_1"]),
            "abilities": json.dumps(["ABILITY_TORRENT", "ABILITY_NONE"]),
            "growth_rate": "GROWTH_MEDIUM_FAST",
            "cry_id": "CRY_BULBASAUR",
            "learnset_moves": [
                {"level": 1, "move_constant": "MOVE_BUBBLE_BEAM"}],
            "evolutions": [],
        })
        self.db.create_entity("moves", self.pid, {
            "constant_name": "MOVE_BUBBLE_BEAM", "move_id": 1451,
            "name": "Bubble", "effect": "EFFECT_HIT", "power": 40,
            "type": "TYPE_WATER", "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED", "pp": 20, "accuracy": 100,
            "priority": 0, "crit_stage": 0, "flags": json.dumps([]),
        })
        self.db.create_entity("trainers", self.pid, {
            "trainer_class": "TRAINER_CLASS_RIVAL", "trainer_name": "Rival Z",
            "intro_text": "Let's go!", "defeat_text": "No way...",
            "rematch_defeat_text": None, "rematch_num": 0, "party_size": 1,
            "ai_flags": json.dumps(["AI_FLAG_CHECK_BAD_MOVE"]),
            "double_battle": 0, "items": json.dumps([]),
            "party": [{"species_constant": "SPECIES_AXOLOTL", "level": 12,
                       "moves": ["MOVE_BUBBLE_BEAM"]}],
        })
        self.db.create_entity("encounters", self.pid, {
            "map_label": "MAP_ROUTE101", "location": "Route 101",
            "method": "land", "species_constant": "SPECIES_AXOLOTL",
            "min_level": 3, "max_level": 5, "encounter_rate": 21,
        })
        # a generated file exists in the checkout (apply it for real)
        plan, plan_id = apply_engine.build_plan(
            self.db, self.pid, "edit", "moves",
            data={"constantName": "MOVE_BUBBLE_BEAM", "name": "Bubble",
                  "type": "TYPE_WATER", "power": 40, "pp": 20, "accuracy": 100,
                  "category": "DAMAGE_CATEGORY_SPECIAL",
                  "target": "TARGET_SELECTED", "priority": 0,
                  "critStage": 0, "flags": []})
        self.assertFalse(plan.is_blocked, plan.errors)
        apply_engine.apply_plan(self.db, plan_id)
        # also apply the species so the custom_pokeforge files exist
        species_row = self.db.find_by_constant("species", "SPECIES_AXOLOTL", self.pid)
        species_plan, species_plan_id = apply_engine.build_plan(
            self.db, self.pid, "edit", "species", entity_id=species_row["id"])
        self.assertFalse(species_plan.is_blocked, species_plan.errors)
        apply_engine.apply_plan(self.db, species_plan_id)
        # a referenced asset with a real source file
        asset_src = os.path.join(self.tmp, "sprite.png")
        with open(asset_src, "wb") as f:
            f.write(b"\x89PNG fake sprite data")
        self.db.record_graphics_asset(self.pid, "species", "SPECIES_AXOLOTL",
                                      "front", source_path=asset_src)

    def _entity_dump(self, db, pid):
        dump = {}
        key_for = {"species": "constant_name", "moves": "constant_name",
                   "trainers": "trainer_name", "encounters": "species_constant"}
        for kind, key in key_for.items():
            rows = db.list_entities(kind, pid)
            dump[kind] = sorted(str(r[key]) for r in rows)
        dump["assets"] = sorted(a["entity_constant"]
                                for a in db.list_all_graphics_assets(pid))
        return dump

    def test_round_trip_preserves_everything(self):
        dest = os.path.join(self.tmp, "proj.pforge")
        result = project_archive.export_project(self.db, self.pid, dest)
        self.assertTrue(os.path.isfile(dest))
        self.assertGreaterEqual(result["assets"], 1)
        self.assertTrue(any("custom_pokeforge" in g or "learnsets" in g
                            for g in [e["rel"] for e in result["manifest"]["generated"]]))

        # import into a FRESH database on a "clean machine"
        fresh_db = Database(os.path.join(self.tmp, "fresh.db"))
        report = project_archive.import_project(fresh_db, dest)
        imported = report["project"]
        self.assertNotEqual(imported["id"], self.pid)
        self.assertEqual(imported["name"], "RoundTrip")
        # engine lock travelled with the bundle
        self.assertIsNotNone(report["engine_lock"])
        self.assertEqual(report["engine_lock"]["profile_id"],
                         "expansion-master-2026-12")
        # entity content identical
        self.assertEqual(self._entity_dump(self.db, self.pid),
                         self._entity_dump(fresh_db, imported["id"]))
        # per-entity field equality (not just names)
        src_species = self.db.list_entities("species", self.pid)[0]
        dst_species = fresh_db.list_entities("species", imported["id"])[0]
        for key in ("constant_name", "species_id", "species_name",
                    "base_hp", "base_attack", "types", "abilities"):
            self.assertEqual(src_species[key], dst_species[key], key)
        # asset verified
        self.assertEqual(len(report["assets_ok"]), 1)
        # trainer party + child rows travelled
        party = fresh_db.list_entities("trainers", imported["id"])[0]
        self.assertEqual(party["party"][0]["species_constant"],
                         "SPECIES_AXOLOTL")
        # next-id settings travelled
        self.assertEqual(imported["next_move_id"],
                         self.project["next_move_id"])
        fresh_db.close()

    def test_manifest_is_versioned_and_complete(self):
        dest = os.path.join(self.tmp, "proj.pforge")
        project_archive.export_project(self.db, self.pid, dest)
        manifest = project_archive.read_manifest(dest)
        self.assertEqual(manifest["schema"], project_archive.ARCHIVE_SCHEMA)
        self.assertEqual(manifest["project"]["name"], "RoundTrip")
        self.assertIn("engine_lock", manifest)
        self.assertIn("toolchain", manifest)
        with zipfile.ZipFile(dest) as zf:
            names = zf.namelist()
        self.assertIn("project.db", names)
        for entry in manifest["assets"]:
            self.assertIn("assets/" + entry["name"], names)

    def test_archive_only_contains_this_project(self):
        other = self.db.create_project("Other project")
        dest = os.path.join(self.tmp, "proj.pforge")
        project_archive.export_project(self.db, self.pid, dest)
        # import into a fresh DB: only RoundTrip content exists
        fresh_db = Database(os.path.join(self.tmp, "fresh2.db"))
        report = project_archive.import_project(fresh_db, dest)
        ids = [p["id"] for p in fresh_db.list_projects()]
        self.assertIn(report["project"]["id"], ids)
        # the OTHER project's name never appears in the archive
        with zipfile.ZipFile(dest) as zf:
            blob = b"".join(zf.read(n) for n in zf.namelist()
                            if n == "project.db")
        self.assertNotIn(b"Other project", blob)
        fresh_db.close()

    def test_corrupted_asset_hash_fails_safely(self):
        dest = os.path.join(self.tmp, "proj.pforge")
        project_archive.export_project(self.db, self.pid, dest)
        # tamper with the asset inside the archive
        with zipfile.ZipFile(dest) as zf:
            items = {n: zf.read(n) for n in zf.namelist()}
        asset_name = next(n for n in items if n.startswith("assets/"))
        items[asset_name] = items[asset_name] + b"tampered"
        with zipfile.ZipFile(dest, "w") as zf:
            for n, data in items.items():
                zf.writestr(n, data)
        fresh_db = Database(os.path.join(self.tmp, "fresh3.db"))
        with self.assertRaises(project_archive.ArchiveError) as cm:
            project_archive.import_project(fresh_db, dest)
        self.assertIn("hash mismatch", str(cm.exception))
        fresh_db.close()

    def test_not_an_archive_rejected(self):
        bogus = os.path.join(self.tmp, "bogus.pforge")
        with open(bogus, "wb") as f:
            f.write(b"not a zip")
        with self.assertRaises(project_archive.ArchiveError):
            project_archive.read_manifest(bogus)
        fresh_db = Database(os.path.join(self.tmp, "fresh4.db"))
        with self.assertRaises(project_archive.ArchiveError):
            project_archive.import_project(fresh_db, bogus)
        fresh_db.close()


if __name__ == "__main__":
    unittest.main()
