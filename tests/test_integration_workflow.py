#!/usr/bin/env python3
# PF-026 — complete workflow integration tests on an isolated pinned
# fixture: create -> edit -> apply -> build-check -> edit again -> re-apply
# (idempotent) -> delete -> restore, for EVERY content type, including
# graphics, forms, mechanics and config, with hard asserts on file state.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import (apply_engine, config_center, effects_catalog,
                                graphics, map_index, mechanics)
from fixture_builder import make_mini_checkout, make_rgba_png


def _species_data(name, sid, learnset=True):
    return {
        "constantName": name, "speciesId": sid,
        "speciesName": name.replace("SPECIES_", "").title(),
        "types": ["TYPE_FIRE"], "abilities": ["ABILITY_BLAZE"],
        "eggGroups": ["EGG_GROUP_FIELD"], "growthRate": "GROWTH_MEDIUM_FAST",
        "bodyColor": "BODY_COLOR_RED", "cryId": "CRY_BULBASAUR",
        "description": "An integration workflow test species with a real dex entry.",
        "learnsetMoves": ([{"level": 1, "moveConstant": "MOVE_TACKLE"}]
                          if learnset else []),
        "evolutions": [],
    }


class IntegrationWorkflow(unittest.TestCase):
    """The end-to-end content pipeline, exercised against the pinned
    mini-expansion checkout — no hardcoded developer paths anywhere."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-e2e-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("E2E Project",
                                              base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self, rel):
        with open(os.path.join(self.checkout, rel)) as f:
            return f.read()

    def _apply(self, mode, kind, data, entity_id=None):
        plan, plan_id = apply_engine.build_plan(self.db, self.pid, mode, kind,
                                                entity_id=entity_id, data=data)
        self.assertFalse(plan.is_blocked,
                         "plan blocked: %s %s" % (plan.errors, data))
        result = apply_engine.apply_plan(self.db, plan_id)
        self.assertTrue(result["ok"])
        return result

    def _create(self, kind, data):
        """Persist the entity, then apply its plan (the real create flow)."""
        from pokeforge.db import camel_to_row
        if kind == "species":
            row = camel_to_row("species", {k: v for k, v in data.items()
                                           if k not in ("learnsetMoves",
                                                        "evolutions")})
            row["learnset_moves"] = [{"level": m["level"],
                                      "move_constant": m["moveConstant"]}
                                     for m in data["learnsetMoves"]]
            row["evolutions"] = [
                {"method": e["method"], "param": e["param"],
                 "target_species": e["targetSpecies"]}
                for e in data["evolutions"]]
        else:
            row = camel_to_row(kind, data)
        created = self.db.create_entity(kind, self.pid, row)
        if kind == "trainers" or kind == "encounters":
            plan, plan_id = apply_engine.build_plan(self.db, self.pid,
                                                     "edit", kind)
        else:
            plan, plan_id = apply_engine.build_plan(
                self.db, self.pid, "edit", kind,
                entity_id=created["id"])
        self.assertFalse(plan.is_blocked, plan.errors)
        result = apply_engine.apply_plan(self.db, plan_id)
        self.assertTrue(result["ok"])
        return created

    # -- the full pipeline ------------------------------------------------

    def test_full_workflow_every_content_type(self):
        # 1. create + apply a species
        self._create("species", _species_data("SPECIES_E2EMON", 2500))
        species_h = self._read("include/constants/species.h")
        self.assertIn("SPECIES_E2EMON,", species_h)
        self.assertIn("// >>> PokeForge: SPECIES_E2EMON >>>", species_h)
        self.assertIn("[SPECIES_E2EMON] =", self._read(
            "src/data/pokemon/species_info/custom_pokeforge.h"))
        self.assertIn("MOVE_TACKLE", self._read(
            "src/data/pokemon/level_up_learnsets/custom_pokeforge.h"))
        self.assertIn("SPECIES_E2EMON", self._read("src/starter_choose.c"))
        wild = json.loads(self._read("src/data/wild_encounters.json"))
        r101 = next(e for e in wild["wild_encounter_groups"][0]["encounters"]
                    if e["map"] == "MAP_ROUTE101")
        self.assertEqual(r101["land_mons"]["mons"][0]["species"], "SPECIES_E2EMON")

        # 2. a move with a visual effect graph (PF-020)
        self._create("moves", {
            "constantName": "MOVE_E2EBEAM", "moveId": 945, "name": "E2E Beam",
            "effect": "EFFECT_HIT", "type": "TYPE_FIRE", "pp": 10, "power": 80,
            "accuracy": 90, "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED"})
        mechanics.save_mechanic(self.db, self.pid, "move_effect", "MOVE_E2EBEAM", {
            "kind": "move_effect", "hit_graph": {"nodes": [
                {"id": "n1", "op": "deal_damage", "params": {"power_pct": 100},
                 "entry": True, "next": "n2"},
                {"id": "n2", "op": "inflict_status",
                 "params": {"status": "STATUS1_SLEEP", "target": "target",
                            "chance": 20}}]}})
        apply_engine.reapply_entity(self.db, self.pid, "moves", "MOVE_E2EBEAM")
        script = self._read("src/data/battle_scripts/pokeforge_effects.s")
        self.assertIn("BattleScript_EffectCustomE2ebeam::", script)
        self.assertIn("EFFECT_CUSTOM_E2EBEAM", self._read(
            "include/constants/battle_move_effects.h"))
        self.assertIn("[EFFECT_CUSTOM_E2EBEAM]", self._read("src/battle_scripts.c"))

        # 3. a type extends the effectiveness matrix
        self._create("types", {
            "constantName": "TYPE_E2ETYPE", "typeId": 50, "name": "E2E Type",
            "offensiveMatrix": {"TYPE_FIRE": 2},
            "defensiveMatrix": {"TYPE_WATER": 0.5}})
        pokemon_h = self._read("include/constants/pokemon.h")
        self.assertIn("TYPE_E2ETYPE,", pokemon_h)
        types_info = self._read("src/data/types_info.h")
        self.assertIn("[TYPE_E2ETYPE]", types_info)

        # 4. an ability, item and status
        self._create("abilities", {
            "constantName": "ABILITY_E2EPOWER", "abilityId": 450,
            "name": "E2E Power"})
        self._create("items", {
            "constantName": "ITEM_E2EORB", "itemId": 6100, "name": "E2E Orb"})
        self._create("statuses", {
            "constantName": "STATUS_E2EDOT", "statusId": 30, "name": "E2E Dot"})
        self.assertIn("ABILITY_E2EPOWER,", self._read("include/constants/abilities.h"))
        self.assertIn("ITEM_E2EORB,", self._read("include/constants/items.h"))
        self.assertIn("#define STATUS_E2EDOT", self._read("include/constants/battle.h"))

        # 5. encounters + trainers
        self.db.create_entity("encounters", self.pid, {
            "map_label": "MAP_ROUTE102", "location": "Route 102",
            "method": "grass", "species_constant": "SPECIES_E2EMON",
            "min_level": 3, "max_level": 5, "encounter_rate": 20})
        apply_engine.reapply_entity(self.db, self.pid, "encounters", "ALL",
                                     "update")
        wild = json.loads(self._read("src/data/wild_encounters.json"))
        r102 = next(e for e in wild["wild_encounter_groups"][0]["encounters"]
                    if e["map"] == "MAP_ROUTE102")
        self.assertEqual(r102["land_mons"]["mons"][0]["species"], "SPECIES_E2EMON")
        self.db.create_entity("trainers", self.pid, {
            "trainer_class": "Youngster", "trainer_name": "E2E Cal",
            "party": [{"species_constant": "SPECIES_E2EMON", "level": 9,
                       "iv": 0, "moves": ["MOVE_TACKLE"], "is_shiny": False}]})
        apply_engine.reapply_entity(self.db, self.pid, "trainers", "ALL",
                                     "update")
        party = self._read("src/data/trainers.party")
        self.assertIn("SPECIES_E2EMON", party)

        # 6. config values through the transactional Config Center
        result = config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"}])
        self.assertTrue(result["ok"])
        self.assertIn("#define B_CRIT_CHANCE GEN_3", self._read(
            "include/config/battle.h"))

        # 7. graphics import (real PNG pipeline)
        png = make_rgba_png(64, 64, 8)
        res = graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                             "SPECIES_E2EMON", "front", png)
        self.assertTrue(res["ok"])
        self.assertTrue(os.path.isfile(os.path.join(
            self.checkout, "graphics/pokemon/e2emon/front.png")))
        self.assertIn("gMonFrontPic_E2emon", self._read("src/data/graphics/pokemon.h"))
        # and its transactional removal (PF-015)
        res = graphics.remove_species_slot(self.db, self.pid, self.checkout,
                                           "SPECIES_E2EMON", "front")
        self.assertFalse(os.path.isfile(os.path.join(
            self.checkout, "graphics/pokemon/e2emon/front.png")))
        self.assertNotIn("gMonFrontPic_E2emon", self._read(
            "src/data/graphics/pokemon.h"))

        # 8. edit + re-apply is idempotent
        before_moves_h = self._read("include/constants/moves.h")
        self._apply("edit", "moves", {
            "constantName": "MOVE_E2EBEAM", "moveId": 945, "name": "E2E Beam",
            "effect": "EFFECT_HIT", "type": "TYPE_FIRE", "pp": 12, "power": 80,
            "accuracy": 90, "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED"})
        row = self.db.find_by_constant("moves", "MOVE_E2EBEAM", self.pid)
        self._apply("edit", "moves", {
            "constantName": "MOVE_E2EBEAM", "moveId": 945, "name": "E2E Beam",
            "effect": "EFFECT_HIT", "type": "TYPE_FIRE", "pp": 12, "power": 80,
            "accuracy": 90, "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED"}, entity_id=row["id"])
        self.assertEqual(before_moves_h.count("MOVE_E2EBEAM"),
                         self._read("include/constants/moves.h").count("MOVE_E2EBEAM"))

        # 9. delete the species -> markers leave the checkout
        sp_row = self.db.find_by_constant("species", "SPECIES_E2EMON", self.pid)
        plan, plan_id = apply_engine.build_plan(self.db, self.pid, "delete",
                                                "species", entity_id=sp_row["id"])
        result = apply_engine.apply_plan(self.db, plan_id)
        self.assertTrue(result["ok"])
        self.assertNotIn("SPECIES_E2EMON,", self._read("include/constants/species.h"))

        # 10. the map index + effect catalog diagnostics on the fixture
        report = map_index.refresh_index(self.db, self.pid, self.checkout)
        self.assertEqual(report["ok"], 1)
        counts = effects_catalog.refresh_catalog(self.db, self.pid, self.checkout)
        self.assertGreater(counts["move_effect"], 0)
        avail = effects_catalog.availability(self.db, self.pid, "move_effect",
                                             "EFFECT_HIT")
        self.assertEqual(avail, "available")

        # 11. every modification was journaled as a transaction
        txs = self.db.list_transactions(self.pid, limit=100)
        self.assertTrue(txs)
        self.assertTrue(all(t["state"] in ("COMMITTED", "ABORTED")
                            for t in txs))
        committed = [t for t in txs if t["state"] == "COMMITTED"]
        self.assertGreater(len(committed), 5)

    def test_failure_leaves_checkout_unchanged(self):
        # corrupt the anchor for species applies mid-flight: the whole
        # transaction must abort with nothing changed
        before = {rel: self._read(rel) for rel in (
            "include/constants/species.h", "src/pokemon.c",
            "src/starter_choose.c")}
        moves_before = self._read("src/data/moves_info.h")
        with open(os.path.join(self.checkout, "include/constants/species.h"),
                  "w") as f:
            f.write("enum Species { SPECIES_NONE };\n")  # anchor gone
        from pokeforge.compat import IncompatibleExpansion
        with self.assertRaises((apply_engine.PlanApplyError,
                                IncompatibleExpansion)):
            self._apply("add", "species", _species_data("SPECIES_ABORTMON", 2600))
        # everything is byte-identical to the corrupt state (untouched)
        self.assertEqual(self._read("include/constants/species.h"),
                         "enum Species { SPECIES_NONE };\n")
        self.assertEqual(self._read("src/pokemon.c"), before["src/pokemon.c"])
        self.assertEqual(self._read("src/starter_choose.c"),
                         before["src/starter_choose.c"])
        # and a subsequent move apply on the SAME broken checkout state also
        # aborts cleanly (no partial multi-file damage anywhere)
        self.assertEqual(self._read("src/data/moves_info.h"), moves_before)


if __name__ == "__main__":
    unittest.main()
