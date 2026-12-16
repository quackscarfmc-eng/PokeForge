#!/usr/bin/env python3
# PF-004 — complete versioned snapshots: coverage of EVERY project-owned
# table, hash verification (tamper detection), restore preview, and the
# full restoration round-trip after modifying every supported entity type.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database, camel_to_row
from pokeforge.services import apply_engine
from fixture_builder import make_mini_checkout


def _species(name="SPECIES_SNAPMON", sid=2100):
    return {
        "constantName": name, "speciesId": sid, "speciesName": "Snapmon",
        "types": ["TYPE_FIRE"], "abilities": ["ABILITY_BLAZE"],
        "eggGroups": ["EGG_GROUP_FIELD"],
        "description": "A snapshot test species with a long enough dex entry.",
        "baseHP": 70, "baseAttack": 80, "baseDefense": 70, "baseSpeed": 90,
        "baseSpAttack": 100, "baseSpDefense": 70,
        "learnsetMoves": [{"level": 1, "moveConstant": "MOVE_TACKLE"}],
        "evolutions": [], "cryId": "CRY_BULBASAUR",
    }


def _species_row(data):
    """camel dict -> DB row, keeping the nested children the row creator
    consumes (camel_to_row drops them by design)."""
    row = camel_to_row("species", data)
    row["learnset_moves"] = [{"level": m["level"], "move_constant": m["moveConstant"]}
                             for m in data.get("learnsetMoves", [])]
    row["evolutions"] = [
        {"method": e["method"], "param": e["param"], "target_species": e["targetSpecies"]}
        for e in data.get("evolutions", [])]
    return row


class SnapshotCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-snap-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("SnapTest", base_path=self.checkout)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _populate_every_entity_type(self):
        pid = self.project["id"]
        self.db.create_entity("species", pid, _species_row(_species()))
        self.db.create_entity("moves", pid, camel_to_row("moves", {
            "constantName": "MOVE_SNAPBEAM", "moveId": 950, "name": "Snap Beam",
            "type": "TYPE_FIRE", "pp": 10, "power": 90, "accuracy": 100,
            "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
        }))
        self.db.create_entity("types", pid, camel_to_row("types", {
            "constantName": "TYPE_SNAPPY", "typeId": 40, "name": "Snappy",
        }))
        self.db.create_entity("abilities", pid, camel_to_row("abilities", {
            "constantName": "ABILITY_SNAPSHOT", "abilityId": 400,
            "name": "Snapshot",
        }))
        self.db.create_entity("items", pid, camel_to_row("items", {
            "constantName": "ITEM_SNAPORB", "itemId": 6000, "name": "Snap Orb",
        }))
        self.db.create_entity("statuses", pid, camel_to_row("statuses", {
            "constantName": "STATUS_SNAPDRAG", "statusId": 20, "name": "Snapdrag",
        }))
        self.db.create_entity("encounters", pid, {
            "map_label": "MAP_ROUTE101", "location": "Route 101",
            "method": "grass", "species_constant": "SPECIES_SNAPMON",
            "min_level": 2, "max_level": 4, "encounter_rate": 20,
        })
        self.db.create_entity("trainers", pid, {
            "trainer_class": "Youngster", "trainer_name": "Snapper",
            "party": [{"species_constant": "SPECIES_SNAPMON", "level": 12,
                       "iv": 0, "moves": ["MOVE_TACKLE"], "is_shiny": False}],
        })
        self.db.create_form(pid, {
            "species_constant": "SPECIES_SNAPMON", "form_index": 1,
            "constant": "SPECIES_SNAPMON_MEGA", "form_name": "Mega",
            "stats": {"base_hp": 70}, "types": ["TYPE_FIRE"],
            "abilities": ["ABILITY_BLAZE"], "template": "mega",
            "trigger_item": "ITEM_SNAPORB",
        })
        self.db.record_graphics_asset(pid, "species", "SPECIES_SNAPMON",
                                      "front", "/tmp/x.png",
                                      [[1, 2, 3]], "abc123")
        self.db.set_config_value(pid, "include/config/battle.h",
                                  "B_SPLIT_EXP", "GEN_3")
        self.db.save_mechanic(pid, "move_effect", "MOVE_SNAPBEAM",
                              {"kind": "move_effect",
                               "hit_graph": {"nodes": [
                                   {"id": "n1", "op": "deal_damage",
                                    "params": {"power_pct": 100}}]}})

    # -- coverage ---------------------------------------------------------------

    def test_snapshot_covers_every_project_owned_table(self):
        pid = self.project["id"]
        self._populate_every_entity_type()
        snapshot = self.db.snapshot_project(pid)
        for table in ("species", "moves", "types", "abilities", "items",
                      "statuses", "encounters", "trainers", "forms",
                      "graphics_assets", "project_config_values", "mechanics"):
            self.assertIn(table, snapshot, "snapshot missing %s" % table)
            self.assertTrue(snapshot["tables"][table]["count"] > 0,
                            "%s is empty in the snapshot" % table)
        # nested children ride along with their parents
        sp = snapshot["species"][0]
        self.assertEqual(len(sp["learnset_moves"]), 1)
        tr = snapshot["trainers"][0]
        self.assertEqual(len(tr["party"]), 1)
        # version + manifest hashes
        self.assertEqual(snapshot["format_version"], 2)
        self.assertTrue(snapshot["total_sha1"])

    def test_backup_created_before_modification_records_file_list(self):
        pid = self.project["id"]
        self._populate_every_entity_type()
        plan, plan_id = apply_engine.build_plan(self.db, pid, "edit", "species",
                                                entity_id=self.db.find_by_constant(
                                                    "species", "SPECIES_SNAPMON", pid)["id"])
        result = apply_engine.apply_plan(self.db, plan_id)
        # PF-003: the backup row exists and carries the file records
        backup = self.db.get_backup(result["backup"]["id"])
        files = json.loads(backup["files_json"] or "[]")
        self.assertTrue(files, "backup file records missing")
        self.assertIn("include/constants/species.h",
                      [f["path"] for f in files])
        # and the apply recorded a transaction
        self.assertEqual(result["transaction"]["state"], "COMMITTED")

    # -- tamper detection ----------------------------------------------------------

    def test_verify_backup_detects_tampering(self):
        pid = self.project["id"]
        self._populate_every_entity_type()
        backup = self.db.create_backup(pid, "clean")
        self.assertTrue(self.db.verify_backup(backup["id"])["ok"])
        # tamper: change the snapshot content outside the app
        row = self.db.get_backup(backup["id"])
        snapshot = json.loads(row["snapshot_json"])
        snapshot["moves"][0]["name"] = "TAMPERED"
        self.db.conn.execute(
            "UPDATE backups SET snapshot_json = ? WHERE id = ?",
            (json.dumps(snapshot), backup["id"]))
        self.db._commit()
        verdict = self.db.verify_backup(backup["id"])
        self.assertFalse(verdict["ok"])
        self.assertTrue(any("moves" in p for p in verdict["problems"]))

    def test_restore_preview_shows_counts(self):
        pid = self.project["id"]
        self._populate_every_entity_type()
        backup = self.db.create_backup(pid, "preview me")
        self.db.delete_entity("moves", self.db.find_by_constant(
            "moves", "MOVE_SNAPBEAM", pid)["id"])
        preview = self.db.restore_preview(backup["id"])
        self.assertTrue(preview["ok"])
        self.assertEqual(preview["tables"]["moves"]["current"], 0)
        self.assertEqual(preview["tables"]["moves"]["backup"], 1)
        self.assertEqual(preview["format_version"], 2)

    # -- the full restoration round-trip (analysis demand) ----------------------

    def test_full_restoration_after_modifying_every_entity_type(self):
        pid = self.project["id"]
        self._populate_every_entity_type()
        backup = self.db.create_backup(pid, "the good state")

        # modify EVERY supported entity type after the backup
        sp = self.db.find_by_constant("species", "SPECIES_SNAPMON", pid)
        self.db.delete_entity("species", sp["id"])
        self.db.delete_entity("moves", self.db.find_by_constant(
            "moves", "MOVE_SNAPBEAM", pid)["id"])
        for kind, const in (("types", "TYPE_SNAPPY"),
                            ("abilities", "ABILITY_SNAPSHOT"),
                            ("items", "ITEM_SNAPORB"),
                            ("statuses", "STATUS_SNAPDRAG")):
            self.db.delete_entity(kind, self.db.find_by_constant(
                kind, const, pid)["id"])
        self.db.create_entity("trainers", pid, {
            "trainer_class": "Leader", "trainer_name": "Intruder",
            "party": []})
        self.db.clear_config_values(pid)
        form = self.db.list_forms(pid)[0]
        self.db.delete_form(form["id"])
        self.db.delete_mechanic(pid, "move_effect", "MOVE_SNAPBEAM")

        # restore + validate
        label = self.db.restore_backup(backup["id"])
        self.assertEqual(label, "the good state")
        self.assertEqual(len(self.db.list_entities("species", pid)), 1)
        self.assertEqual(len(self.db.list_entities("moves", pid)), 1)
        self.assertEqual(len(self.db.list_entities("types", pid)), 1)
        self.assertEqual(len(self.db.list_entities("abilities", pid)), 1)
        self.assertEqual(len(self.db.list_entities("items", pid)), 1)
        self.assertEqual(len(self.db.list_entities("statuses", pid)), 1)
        # encounters + trainers restored to the backup counts
        self.assertEqual(len(self.db.list_entities("trainers", pid)), 1)
        self.assertEqual(len(self.db.list_entities("encounters", pid)), 1)
        # nested children came back
        self.assertEqual(len(self.db.list_entities("species", pid)[0]
                             .get("learnset_moves") or []), 1)
        # forms / config / mechanics / assets restored
        self.assertEqual(len(self.db.list_forms(pid)), 1)
        self.assertEqual(len(self.db.list_config_values(pid)), 1)
        self.assertEqual(len(self.db.list_mechanics(pid)), 1)
        self.assertEqual(len(self.db._query(
            "SELECT id FROM graphics_assets WHERE project_id = ?", (pid,))), 1)
        # and the restored backup still verifies
        self.assertTrue(self.db.verify_backup(backup["id"])["ok"])


if __name__ == "__main__":
    unittest.main()
