#!/usr/bin/env python3
# Logic-layer tests for the PokeForge desktop port.
# Run: python3 tests/test_logic.py  (no GUI required)

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge import codegen
from pokeforge.constants import CANONICAL_TYPE_CHART, POKEMON_TYPES
from pokeforge.db import Database, camel_to_row, row_to_camel
from pokeforge.seed import seed_demo_project
from pokeforge.services import apply_engine, build_check, exporter, projects


def make_species_data(**overrides):
    data = {
        "constantName": "SPECIES_TESTMON", "speciesId": 2000, "speciesName": "Testmon",
        "nationalDexNum": 2000, "hoennDexNum": None, "categoryName": "Test",
        "description": "A test Pokémon with a long enough description.",
        "baseHP": 60, "baseAttack": 62, "baseDefense": 63, "baseSpeed": 60,
        "baseSpAttack": 80, "baseSpDefense": 80,
        "evYieldHP": 0, "evYieldAttack": 0, "evYieldDefense": 0,
        "evYieldSpeed": 0, "evYieldSpAttack": 1, "evYieldSpDefense": 0,
        "types": ["TYPE_FIRE", "TYPE_WATER"],
        "catchRate": 45, "expYield": 100, "genderRatio": 127,
        "eggCycles": 20, "friendship": 70, "growthRate": "GROWTH_MEDIUM_FAST",
        "eggGroups": ["EGG_GROUP_FIELD"],
        "abilities": ["ABILITY_BLAZE"],
        "bodyColor": "BODY_COLOR_RED", "noFlip": False, "height": 10, "weight": 250,
        "frontAnimId": "ANIM_V_JOLT", "backAnimId": "BACK_ANIM_CONCAVE_ARC_SMALL",
        "frontPicWidth": 64, "frontPicHeight": 64,
        "backPicWidth": 64, "backPicHeight": 64,
        "cryId": "CRY_MEW", "flags": ["isMythical"],
    }
    data.update(overrides)
    return data


class TestCodegen(unittest.TestCase):
    def test_species_code_contains_sections(self):
        code = codegen.generate_species_code(
            make_species_data(),
            [{"level": 1, "moveConstant": "MOVE_TACKLE"}],
            [{"method": "EVO_LEVEL", "param": "16", "targetSpecies": "SPECIES_X"}],
        )
        self.assertIn("#define SPECIES_TESTMON 2000", code)
        self.assertIn("[SPECIES_TESTMON] =", code)
        self.assertIn(".baseHP = 60", code)
        self.assertIn("MON_TYPES(TYPE_FIRE, TYPE_WATER)", code)
        self.assertIn("LEVEL_UP_MOVE(1, MOVE_TACKLE),", code)
        self.assertIn("EVOLUTION({EVO_LEVEL, 16, SPECIES_X})", code)
        self.assertIn(".isMythical = TRUE,", code)
        self.assertIn("graphics/pokemon/testmon/", code)
        self.assertIn("PERCENT_FEMALE(50)", code)

    def test_species_genderless(self):
        code = codegen.generate_species_code(make_species_data(genderRatio=255))
        self.assertIn("MON_GENDERLESS", code)

    def test_species_single_type_pads_none(self):
        code = codegen.generate_species_code(make_species_data(types=["TYPE_FIRE"]))
        self.assertIn("MON_TYPES(TYPE_FIRE, TYPE_NONE)", code)

    def test_move_code(self):
        code = codegen.generate_move_code({
            "constantName": "MOVE_TEST", "moveId": 900, "name": "Test",
            "description": 'Say "hi"', "effect": "EFFECT_HIT", "power": 40,
            "type": "TYPE_FIRE", "category": "CATEGORY_PHYSICAL",
            "target": "MOVE_TARGET_SELECTED", "pp": 35, "accuracy": 100,
            "priority": 0, "critStage": 0,
            "flags": ["MOVE_FLAG_MAKES_CONTACT"], "battleScript": None,
        })
        self.assertIn("#define MOVE_TEST 900", code)
        self.assertIn("[MOVE_TEST] =", code)
        self.assertIn('.description = COMPOUND_STRING(', code)
        self.assertIn('\\"hi\\"', code)  # quotes escaped
        self.assertIn("BattleScript_TEST::", code)
        self.assertIn("extern const u8 BattleScript_Test[];", code)

    def test_type_code_matrix(self):
        code = codegen.generate_type_code({
            "constantName": "TYPE_COSMIC", "typeId": 20, "name": "Cosmic",
            "colorHex": "#9333EA",
            "offensiveMatrix": {"TYPE_PSYCHIC": 2, "TYPE_STEEL": 0.5},
            "defensiveMatrix": {"TYPE_DARK": 2},
        }, ["TYPE_NORMAL", "TYPE_PSYCHIC", "TYPE_DARK"])
        self.assertIn("#define TYPE_COSMIC 20", code)
        self.assertIn("[TYPE_COSMIC][TYPE_PSYCHIC] = 2,", code)
        self.assertIn("[TYPE_NORMAL][TYPE_COSMIC] = 1,", code)
        self.assertIn("[TYPE_DARK][TYPE_COSMIC] = 2,", code)

    def test_encounters_json(self):
        code = codegen.generate_encounters_code([
            {"mapLabel": "MAP_R1", "location": "Route 1", "method": "grass",
             "speciesConstant": "SPECIES_A", "minLevel": 2, "maxLevel": 4,
             "encounterRate": 20, "heldItemConstant": "ITEM_ORB", "formId": None},
            {"mapLabel": "MAP_R1", "location": "Route 1", "method": "grass",
             "speciesConstant": "SPECIES_B", "minLevel": 3, "maxLevel": 5,
             "encounterRate": 20, "heldItemConstant": None, "formId": None},
        ])
        self.assertIn('"MAP_R1"', code)
        self.assertIn('"grass_mn"', code)
        self.assertIn('"held_item": "ITEM_ORB"', code)
        # strip comment header lines and validate JSON body
        body = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
        data = json.loads(body)
        self.assertEqual(len(data["MAP_R1"]["grass_mn"]["mons"]), 2)

    def test_trainer_code(self):
        code = codegen.generate_trainer_code({
            "trainerClass": "TRAINER_CLASS_YOUNGSTER", "trainerName": "Joey",
            "introText": "hi", "defeatText": "bye", "rematchDefeatText": None,
            "rematchNum": 0, "partySize": 1,
            "aiFlags": ["AI_FLAG_CHECK_BAD_MOVE"], "doubleBattle": False,
            "items": [], "party": [{
                "speciesConstant": "SPECIES_A", "level": 20, "iv": 5,
                "abilityConstant": None, "heldItemConstant": "ITEM_X",
                "gender": "M", "natureConstant": None, "isShiny": True,
                "moves": ["MOVE_A"], "ballConstant": None, "formId": None,
            }],
        })
        body = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
        data = json.loads(body)
        self.assertEqual(data["name"], "Joey")
        self.assertEqual(data["party"][0]["held_item"], "ITEM_X")
        self.assertEqual(data["party"][0]["is_shiny"], True)

    def test_validators(self):
        from pokeforge.constants import BUILTIN_ABILITIES
        builtins = [a["constant"] for a in BUILTIN_ABILITIES]
        issues = codegen.validate_species(make_species_data(), [], builtins, [])
        errors = [i for i in issues if i.severity == "error"]
        self.assertEqual(errors, [])
        bad = codegen.validate_species(
            make_species_data(constantName="species_lower", types=["TYPE_NOPE"],
                              baseHP=999, abilities=[]), [], [], [])
        errs = [i.message for i in bad if i.severity == "error"]
        self.assertTrue(any("UPPER_SNAKE_CASE" in e for e in errs))
        self.assertTrue(any("Unknown type" in e for e in errs))
        self.assertTrue(any("baseHP" in e for e in errs))
        self.assertTrue(any("1-3 abilities" in e for e in errs))

    def test_validate_move(self):
        good = {
            "constantName": "MOVE_OK", "moveId": 5, "name": "Ok", "effect": "EFFECT_HIT",
            "power": 40, "type": "TYPE_FIRE", "category": "CATEGORY_PHYSICAL",
            "target": "MOVE_TARGET_SELECTED", "pp": 35, "accuracy": 100,
            "priority": 0, "critStage": 0, "flags": [],
        }
        self.assertEqual([i for i in codegen.validate_move(good, []) if i.severity == "error"], [])
        bad = dict(good, accuracy=150, category="CATEGORY_WHAT")
        errs = [i.message for i in codegen.validate_move(bad, []) if i.severity == "error"]
        self.assertTrue(any("Accuracy" in e for e in errs))
        self.assertTrue(any("category" in e for e in errs))

    def test_plan_markdown(self):
        plan = codegen.ChangePlan(
            mode="add", entity_type="species", entity_constant="SPECIES_X",
            steps=[codegen.ChangeStep("a.h", "insert", "r", "low", ["w"])],
            warnings=["w1"], errors=[], generated_code="int x;", is_blocked=False)
        md = codegen.plan_to_markdown(plan)
        self.assertIn("# Change Plan", md)
        self.assertIn("**Mode:** `add`", md)
        self.assertIn("```c", md)


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-test-")
        self.db = Database(os.path.join(self.tmp, "test.db"))

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_project_crud(self):
        p = self.db.create_project("Test", "desc")
        self.assertEqual(p["name"], "Test")
        self.assertEqual(self.db.project_counts(p["id"])["species"], 0)
        p2 = self.db.update_project(p["id"], {"name": "Renamed"})
        self.assertEqual(p2["name"], "Renamed")

    def test_seed_and_counts(self):
        p = seed_demo_project(self.db, "Seed Test")
        counts = self.db.project_counts(p["id"])
        self.assertEqual(counts["species"], 2)
        self.assertEqual(counts["moves"], 1)
        self.assertEqual(counts["types"], 1)
        self.assertEqual(counts["abilities"], 1)
        self.assertEqual(counts["items"], 1)
        self.assertEqual(counts["statuses"], 1)
        self.assertEqual(counts["encounters"], 5)
        self.assertEqual(counts["trainers"], 2)

    def test_species_nested(self):
        p = seed_demo_project(self.db)
        pid = p["id"]
        species = self.db.list_entities("species", pid)
        stelluxe = next(s for s in species if s["constant_name"] == "SPECIES_STELLUXE")
        self.assertEqual(len(stelluxe["learnset_moves"]), 9)
        self.assertEqual(stelluxe["types"], ["TYPE_COSMIC", "TYPE_PSYCHIC"])
        self.assertEqual(stelluxe["flags"], ["isMythical"])
        embrix = next(s for s in species if s["constant_name"] == "SPECIES_EMBRIX")
        self.assertEqual(len(embrix["evolutions"]), 1)

        # update nested
        self.db.update_entity("species", stelluxe["id"], {
            "learnset_moves": [{"level": 1, "move_constant": "MOVE_TACKLE"}],
            "evolutions": [],
        })
        s2 = self.db.get_entity("species", stelluxe["id"])
        self.assertEqual(len(s2["learnset_moves"]), 1)
        self.assertEqual(s2["evolutions"], [])

    def test_evolution_referrers(self):
        p = seed_demo_project(self.db)
        pid = p["id"]
        refs = self.db.evolution_referrers("SPECIES_STELLUXE")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["source_constant"], "SPECIES_EMBRIX")

    def test_backup_restore(self):
        p = seed_demo_project(self.db)
        pid = p["id"]
        backup = self.db.create_backup(pid, "before wipe")
        # wipe content
        for entity in ("species", "moves", "types", "abilities", "items", "statuses",
                       "encounters", "trainers"):
            rows = self.db.list_entities(entity, pid)
            for r in rows:
                self.db.delete_entity(entity, r["id"])
        self.assertEqual(self.db.project_counts(pid)["species"], 0)
        # restore
        label = self.db.restore_backup(backup["id"])
        self.assertIn("before wipe", label)
        self.assertEqual(self.db.project_counts(pid)["species"], 2)
        self.assertEqual(self.db.project_counts(pid)["trainers"], 2)

    def test_camel_conversion(self):
        row = camel_to_row("species", {
            "constantName": "SPECIES_X", "baseHP": 1, "types": ["TYPE_FIRE"],
            "noFlip": True, "evYieldSpAttack": 2,
        })
        self.assertEqual(row["constant_name"], "SPECIES_X")
        self.assertEqual(row["base_hp"], 1)
        self.assertEqual(row["ev_yield_sp_attack"], 2)
        self.assertEqual(row["types"], '["TYPE_FIRE"]')
        self.assertEqual(row["no_flip"], 1)
        back = row_to_camel("species", {
            "constant_name": "SPECIES_X", "base_hp": 1, "types": '["TYPE_FIRE"]',
            "no_flip": 1,
        })
        self.assertEqual(back["constantName"], "SPECIES_X")
        self.assertEqual(back["baseHP"], 1)
        self.assertEqual(back["types"], ["TYPE_FIRE"])
        self.assertEqual(back["noFlip"], True)


class TestApplyEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-apply-")
        self.db = Database(os.path.join(self.tmp, "test.db"))
        # fake expansion checkout
        self.checkout = os.path.join(self.tmp, "expansion")
        os.makedirs(os.path.join(self.checkout, "include", "constants"))
        os.makedirs(os.path.join(self.checkout, "src", "data", "pokemon"))
        with open(os.path.join(self.checkout, "Makefile"), "w") as f:
            f.write("all:\n\techo hi\n")
        with open(os.path.join(self.checkout, "include", "constants", "species.h"), "w") as f:
            f.write("#ifndef GUARD\n#define GUARD\n#define SPECIES_BULBASAUR 0\n"
                    "#define SPECIES_IVYSAUR 1\n#endif\n")
        with open(os.path.join(self.checkout, "src", "data", "pokemon", "species_info.h"),
                  "w") as f:
            f.write("const struct SpeciesInfo gSpeciesInfo[] = {\n"
                    "    [SPECIES_BULBASAUR] = { .baseHP = 45 },\n};\n")
        self.project = self.db.create_project("ApplyTest", base_path=self.checkout,
                                              expansion_version="1.15.2")

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plan_add_species(self):
        data = make_species_data()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        self.assertFalse(plan.is_blocked)
        self.assertTrue(any(s.target_file == "include/constants/species.h" for s in plan.steps))

    def test_plan_blocked_on_errors(self):
        data = make_species_data(constantName="bad_name", types=["TYPE_WAT"])
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        self.assertTrue(plan.is_blocked)
        with self.assertRaises(apply_engine.PlanBlocked):
            apply_engine.apply_plan(self.db, plan_id)

    def test_apply_patches_files(self):
        data = make_species_data()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        patched = [f["path"] for f in result["files"]]
        self.assertIn("include/constants/species.h", patched)
        self.assertIn("src/data/pokemon/species_info.h", patched)

        # species.h got the define between markers
        with open(os.path.join(self.checkout, "include", "constants", "species.h")) as f:
            content = f.read()
        self.assertIn(apply_engine.MARKER_BEGIN.format(constant="SPECIES_TESTMON"),
                      content)
        self.assertIn("#define SPECIES_TESTMON 2000", content)
        # define inserted after the last SPECIES_ define, before #endif
        self.assertLess(content.index("#define SPECIES_IVYSAUR"),
                        content.index("#define SPECIES_TESTMON"))
        self.assertLess(content.index("#define SPECIES_TESTMON"),
                        content.index("#endif"))

        # species_info.h got the struct entry before the closing };
        with open(os.path.join(self.checkout, "src", "data", "pokemon",
                               "species_info.h")) as f:
            info = f.read()
        self.assertIn("[SPECIES_TESTMON] =", info)
        self.assertLess(info.index("[SPECIES_TESTMON]"), info.index("};"))

        # asset folder created
        self.assertTrue(os.path.isdir(os.path.join(self.checkout, "graphics", "pokemon",
                                                   "testmon")))

        # re-apply is idempotent (marker replaced, not duplicated)
        plan2, plan_id2 = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                  "species", data=data)
        apply_engine.apply_plan(self.db, plan_id2, patch_files=True)
        with open(os.path.join(self.checkout, "include", "constants", "species.h")) as f:
            content2 = f.read()
        self.assertEqual(content2.count("#define SPECIES_TESTMON"), 1)

        # plan recorded as applied
        self.assertEqual(self.db.get_plan(plan_id)["status"], "applied")

    def test_delete_plan_removes_blocks(self):
        data = make_species_data()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        # save entity so we can plan a delete
        row = camel_to_row("species", data)
        row["learnset_moves"] = []
        row["evolutions"] = []
        entity = self.db.create_entity("species", self.project["id"], row)

        dplan, dplan_id = apply_engine.build_plan(self.db, self.project["id"], "delete",
                                                  "species", entity_id=entity["id"])
        self.assertFalse(dplan.is_blocked)
        result = apply_engine.apply_plan(self.db, dplan_id, patch_files=True)
        with open(os.path.join(self.checkout, "include", "constants", "species.h")) as f:
            content = f.read()
        self.assertNotIn("SPECIES_TESTMON", content)

    def test_file_restore(self):
        data = make_species_data()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        backup_id = result["backup"]["id"]
        # revert files from the backup
        apply_engine.restore_backup_files(self.db, backup_id)
        with open(os.path.join(self.checkout, "include", "constants", "species.h")) as f:
            content = f.read()
        self.assertNotIn("SPECIES_TESTMON", content)
        with open(os.path.join(self.checkout, "src", "data", "pokemon",
                               "species_info.h")) as f:
            info = f.read()
        self.assertNotIn("[SPECIES_TESTMON]", info)

    def test_encounters_json_merge(self):
        existing = {"wild_mons": [
            {"map": "MAP_B101_ROUTE101", "label": "Route 101",
             "grass_mn": {"encounter_rate": 20, "mons": [
                 {"min_level": 2, "max_level": 4, "species": "SPECIES_POOCHYENA"}]}},
        ]}
        merged = apply_engine.merge_wild_encounters(existing, [
            {"map_label": "MAP_B101_ROUTE101", "location": "Route 101", "method": "grass",
             "species_constant": "SPECIES_EMBRIX", "min_level": 2, "max_level": 5,
             "encounter_rate": 20, "held_item_constant": None, "form_id": None},
            {"map_label": "MAP_B102_ROUTE102", "location": "Route 102", "method": "water",
             "species_constant": "SPECIES_TENTACOOL", "min_level": 5, "max_level": 10,
             "encounter_rate": 30, "held_item_constant": None, "form_id": None},
        ])
        self.assertEqual(len(merged["wild_mons"]), 2)
        route101 = next(m for m in merged["wild_mons"] if m["map"] == "MAP_B101_ROUTE101")
        self.assertEqual(len(route101["grass_mn"]["mons"]), 1)  # replaced group
        self.assertEqual(route101["grass_mn"]["mons"][0]["species"], "SPECIES_EMBRIX")
        route102 = next(m for m in merged["wild_mons"] if m["map"] == "MAP_B102_ROUTE102")
        self.assertIn("water_mn", route102)


class TestBuildCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-bc-")
        self.db = Database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_simulated_check_detects_duplicates(self):
        p = seed_demo_project(self.db)
        # inject a duplicate species id directly (the app layer prevents this,
        # but the checker must still defend against legacy/hand-edited data)
        species = self.db.list_entities("species", p["id"])
        self.db.conn.execute(
            "INSERT INTO species(id, project_id, constant_name, species_id, species_name,"
            " base_hp, base_attack, base_defense, base_speed, base_sp_attack,"
            " base_sp_defense, types, abilities, egg_groups, flags, created_at,"
            " updated_at) VALUES('duprow', ?, 'SPECIES_DUP', ?, 'Dup', 1, 1, 1, 1, 1, 1,"
            " '[]', '[]', '[]', '[]', ?, ?)",
            (p["id"], species[0]["species_id"], "2024-01-01", "2024-01-01"))
        self.db.conn.commit()
        result = build_check.run_build_check(self.db, p["id"], prefer_make=False)
        self.assertFalse(result["ok"])
        self.assertTrue(any("Duplicate species id" in e["message"] for e in result["errors"]))

    def test_simulated_check_clean(self):
        p = seed_demo_project(self.db)
        result = build_check.run_build_check(self.db, p["id"], prefer_make=False)
        self.assertTrue(result["ok"], msg=str(result["errors"]))
        self.assertEqual(result["mode"], "simulated")

    def test_real_make(self):
        # tiny fake checkout with a Makefile that always succeeds
        checkout = os.path.join(self.tmp, "exp")
        os.makedirs(os.path.join(checkout, "include", "constants"))
        os.makedirs(os.path.join(checkout, "src", "data", "pokemon"))
        with open(os.path.join(checkout, "Makefile"), "w") as f:
            f.write("all:\n\t@echo build-ok\n")
        for name in ("species.h", "items.h"):
            with open(os.path.join(checkout, "include", "constants", name), "w") as f:
                f.write("#define X 0\n")
        p = self.db.create_project("MakeTest", base_path=checkout)
        result = build_check.run_build_check(self.db, p["id"], prefer_make=True)
        self.assertEqual(result["mode"], "make")
        self.assertTrue(result["ok"])
        self.assertIn("build-ok", result["check"]["stdout"])

    def test_real_make_failure(self):
        checkout = os.path.join(self.tmp, "expfail")
        os.makedirs(os.path.join(checkout, "include", "constants"))
        os.makedirs(os.path.join(checkout, "src", "data", "pokemon"))
        with open(os.path.join(checkout, "Makefile"), "w") as f:
            f.write("all:\n\t@echo 'src/data/pokemon/foo.c:12:5: error: boom' >&2\n\t@exit 2\n")
        for name in ("species.h", "items.h"):
            with open(os.path.join(checkout, "include", "constants", name), "w") as f:
                f.write("#define X 0\n")
        p = self.db.create_project("MakeFail", base_path=checkout)
        result = build_check.run_build_check(self.db, p["id"], prefer_make=True)
        self.assertEqual(result["mode"], "make")
        self.assertFalse(result["ok"])
        self.assertTrue(any("boom" in e["message"] for e in result["errors"]))


class TestExporter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-exp-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.project = seed_demo_project(self.db)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_code_bundle(self):
        bundle = exporter.export_code_bundle(self.db, self.project["id"])
        self.assertEqual(bundle["stats"]["species"], 2)
        paths = [f["path"] for f in bundle["files"]]
        self.assertIn("patch/species/SPECIES_STELLUXE.c.patch", paths)
        self.assertIn("patch/moves/MOVE_NEBULA_STRIKE.c.patch", paths)
        self.assertIn("patch/wild_encounters.json", paths)
        self.assertIn("patch/trainers.json", paths)
        self.assertIn("PokeForge export", bundle["readme"])

    def test_write_code_bundle(self):
        bundle = exporter.export_code_bundle(self.db, self.project["id"])
        out = exporter.write_code_bundle(bundle, os.path.join(self.tmp, "out"))
        self.assertTrue(os.path.isfile(os.path.join(out, "README.md")))
        self.assertTrue(os.path.isfile(os.path.join(out, "patch", "species",
                                                    "SPECIES_STELLUXE.c.patch")))

    def test_data_bundle_roundtrip(self):
        bundle = exporter.export_data_bundle(self.db, self.project["id"])
        # fresh project, import bundle
        p2 = self.db.create_project("ImportTarget")
        counters = exporter.import_data_bundle(self.db, p2["id"], bundle, replace=False)
        self.assertEqual(counters["species"][0], 2)
        self.assertEqual(counters["moves"][0], 1)
        self.assertEqual(counters["trainers"][0], 2)
        self.assertEqual(self.db.project_counts(p2["id"])["species"], 2)

    def test_import_from_legacy_db(self):
        # build a legacy (web app Prisma-style) sqlite DB
        legacy_path = os.path.join(self.tmp, "custom.db")
        con = __import__("sqlite3").connect(legacy_path)
        con.executescript("""
            CREATE TABLE Project (id TEXT PRIMARY KEY, name TEXT, createdAt TEXT);
            CREATE TABLE Species (id TEXT PRIMARY KEY, projectId TEXT,
                constantName TEXT UNIQUE, speciesId INTEGER, speciesName TEXT,
                description TEXT, baseHP INTEGER, baseAttack INTEGER, baseDefense INTEGER,
                baseSpeed INTEGER, baseSpAttack INTEGER, baseSpDefense INTEGER,
                evYieldHP INTEGER, evYieldAttack INTEGER, evYieldDefense INTEGER,
                evYieldSpeed INTEGER, evYieldSpAttack INTEGER, evYieldSpDefense INTEGER,
                types TEXT, catchRate INTEGER, expYield INTEGER, genderRatio INTEGER,
                eggCycles INTEGER, friendship INTEGER, growthRate TEXT, eggGroups TEXT,
                abilities TEXT, bodyColor TEXT, noFlip INTEGER, height INTEGER,
                weight INTEGER, frontAnimId TEXT, backAnimId TEXT, cryId TEXT,
                flags TEXT, createdAt TEXT);
            CREATE TABLE Move (id TEXT PRIMARY KEY, projectId TEXT, constantName TEXT,
                moveId INTEGER, name TEXT, description TEXT, effect TEXT, power INTEGER,
                type TEXT, category TEXT, target TEXT, pp INTEGER, accuracy INTEGER,
                priority INTEGER, critStage INTEGER, flags TEXT, createdAt TEXT);
            CREATE TABLE LevelUpMove (id TEXT PRIMARY KEY, speciesId TEXT, level INTEGER,
                moveConstant TEXT, createdAt TEXT);
            CREATE TABLE Evolution (id TEXT PRIMARY KEY, speciesId TEXT, method TEXT,
                param TEXT, targetSpecies TEXT, createdAt TEXT);
            CREATE TABLE Type (id TEXT PRIMARY KEY, projectId TEXT, constantName TEXT,
                typeId INTEGER, name TEXT, description TEXT, colorHex TEXT,
                offensiveMatrix TEXT, defensiveMatrix TEXT, createdAt TEXT);
        """)
        con.execute("INSERT INTO Project VALUES('p1','Legacy Hack','2024-01-01')")
        con.execute(
            "INSERT INTO Species VALUES('s1','p1','SPECIES_LEGACY',3000,'Legacymon',"
            "'A legacy mon.',70,80,70,90,100,80,0,0,0,0,2,0,"
            "'[\"TYPE_NORMAL\"]',45,100,127,20,70,'GROWTH_MEDIUM_FAST',"
            "'[\"EGG_GROUP_FIELD\"]','[\"ABILITY_NONE\"]','BODY_COLOR_RED',0,10,250,"
            "'ANIM_V_JOLT','BACK_ANIM_NONE','CRY_MEW','[]','2024-01-01')")
        con.execute(
            "INSERT INTO LevelUpMove VALUES('l1','s1',1,'MOVE_TACKLE','2024-01-01')")
        con.execute(
            "INSERT INTO Move VALUES('m1','p1','MOVE_LEGACY_BEAM',950,'Legacy Beam',"
            "'Zap.','EFFECT_HIT',90,'TYPE_NORMAL','CATEGORY_SPECIAL',"
            "'MOVE_TARGET_SELECTED',10,100,0,0,'[]','2024-01-01')")
        con.execute(
            "INSERT INTO Type VALUES('t1','p1','TYPE_LEGEND',30,'Legend','x','#FF0000',"
            "'{\"TYPE_NORMAL\": 2}','{}','2024-01-01')")
        con.commit()
        con.close()

        target = self.db.create_project("LegacyImport")
        counters = exporter.import_from_legacy_db(self.db, target["id"], legacy_path)
        self.assertEqual(counters["species"][0], 1)
        self.assertEqual(counters["moves"][0], 1)
        self.assertEqual(counters["types"][0], 1)
        species = self.db.list_entities("species", target["id"])
        self.assertEqual(species[0]["constant_name"], "SPECIES_LEGACY")
        self.assertEqual(species[0]["learnset_moves"],
                         [{"level": 1, "move_constant": "MOVE_TACKLE"}])
        # second import skips existing
        counters2 = exporter.import_from_legacy_db(self.db, target["id"], legacy_path)
        self.assertEqual(counters2["species"][1], 1)


class TestProjects(unittest.TestCase):
    def test_is_checkout(self):
        tmp = tempfile.mkdtemp(prefix="pokeforge-proj-")
        try:
            empty = os.path.join(tmp, "empty")
            os.makedirs(empty)
            self.assertFalse(projects.is_expansion_checkout(empty))
            fake = os.path.join(tmp, "fake")
            for sub in ["include/constants", "src/data/pokemon"]:
                os.makedirs(os.path.join(fake, sub), exist_ok=True)
            open(os.path.join(fake, "Makefile"), "w").close()
            open(os.path.join(fake, "include", "constants", "species.h"), "w").close()
            open(os.path.join(fake, "include", "constants", "items.h"), "w").close()
            self.assertTrue(projects.is_expansion_checkout(fake))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_version_key(self):
        self.assertGreater(projects._version_key("1.15.2"), projects._version_key("1.9.0"))
        self.assertGreater(projects._version_key("2.0"), projects._version_key("1.99"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
