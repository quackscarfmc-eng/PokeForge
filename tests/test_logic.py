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
        "nationalDexNum": None, "hoennDexNum": None, "categoryName": "Test",
        "description": "A test Pokemon with a long enough description.",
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
        "frontAnimId": "ANIM_H_SHAKE", "backAnimId": "BACK_ANIM_CONCAVE_ARC_SMALL",
        "frontPicWidth": 64, "frontPicHeight": 64,
        "backPicWidth": 64, "backPicHeight": 64,
        "cryId": "CRY_MEW", "flags": ["isMythical"],
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# Mini pokeemerald-expansion checkout mirroring the REAL master layout
# ---------------------------------------------------------------------------

MINI_SPECIES_H = """#ifndef GUARD_CONSTANTS_SPECIES_H
#define GUARD_CONSTANTS_SPECIES_H

enum Species
{
    SPECIES_NONE = 0,
    SPECIES_BULBASAUR = 1,
    SPECIES_MUDKIP = 300,

    SPECIES_CUSTOM_START = SPECIES_MUDKIP,
    // Add any custom species between here and SPECIES_CUSTOM_END
    SPECIES_CUSTOM_END,

    SPECIES_EGG = SPECIES_CUSTOM_END,
    NUM_SPECIES = SPECIES_EGG,
};

#endif
"""

MINI_MOVES_H = """#ifndef GUARD
#define GUARD

enum Move
{
    MOVE_NONE = 0,
    MOVE_POUND = 1,
    MOVE_TACKLE = 2,
    MOVE_G_MAX_RAPID_FLOW = 900,
    LAST_MAX_MOVE = MOVE_G_MAX_RAPID_FLOW,
    MOVES_COUNT_DYNAMAX,
    MOVES_COUNT_ALL = MOVES_COUNT_DYNAMAX,
};

#endif
"""

MINI_ABILITIES_H = """#ifndef GUARD
#define GUARD

enum Ability
{
    ABILITY_NONE = 0,
    ABILITY_BLAZE = 60,
    ABILITY_SPECIAL_ORDER = 320,
    ABILITIES_COUNT_GEN9,
    ABILITIES_COUNT = ABILITIES_COUNT_GEN9,
};

#endif
"""

MINI_ITEMS_H = """#ifndef GUARD
#define GUARD

enum Item
{
    ITEM_NONE = 0,
    ITEM_STARDUST = 90,
    ITEM_GLIMMORANITE = 873,

    ITEMS_COUNT,
    ITEM_FIELD_ARROW = ITEMS_COUNT,
};

#endif
"""

MINI_POKEMON_H = """#ifndef GUARD_CONSTANTS_POKEMON_H
#define GUARD_CONSTANTS_POKEMON_H

enum __attribute__((packed)) Type
{
    TYPE_NONE = 0,
    TYPE_NORMAL = 1,
    TYPE_FIRE = 11,
    TYPE_WATER = 12,
    TYPE_FAIRY = 19,
    TYPE_STELLAR = 20,
    NUMBER_OF_MON_TYPES
};

enum __attribute__((packed)) EggGroup
{
    EGG_GROUP_NONE,
    EGG_GROUP_MONSTER,
    EGG_GROUP_FIELD,
};

#endif
"""

MINI_POKEMON_C = """#include "global.h"

#include "data/graphics/pokemon.h"

#if P_LVL_UP_LEARNSETS >= GEN_9
#include "data/pokemon/level_up_learnsets/gen_9.h"
#elif P_LVL_UP_LEARNSETS >= GEN_3
#include "data/pokemon/level_up_learnsets/gen_3.h"
#endif

#include "data/pokemon/teachable_learnsets.h"
#include "data/pokemon/egg_moves.h"

#include "data/pokemon/species_info.h"
"""

MINI_SPECIES_INFO_H = """#include "constants/abilities.h"

const struct SpeciesInfo gSpeciesInfo[] =
{
    [SPECIES_NONE] =
    {
        .baseHP = 1,
    },

    #include "species_info/gen_1_families.h"
    #include "species_info/gen_9_families.h"

    [SPECIES_EGG] =
    {
        .baseHP = 1,
    },
};
"""

MINI_MOVES_INFO_H = """#include "constants/moves.h"

const struct MoveInfo gMovesInfo[MOVES_COUNT_ALL] =
{
    [MOVE_NONE] =
    {
        .name = COMPOUND_STRING("-"),
    },

    [MOVE_TACKLE] =
    {
        .name = COMPOUND_STRING("Tackle"),
    },
};
"""

MINI_ABILITIES_DATA_H = """#include "constants/abilities.h"

const struct AbilityInfo gAbilitiesInfo[ABILITIES_COUNT] =
{
    [ABILITY_NONE] =
    {
        .name = _("-------"),
    },
};
"""

MINI_ITEMS_DATA_H = """#include "constants/items.h"

const struct ItemInfo gItemsInfo[] =
{
    [ITEM_NONE] =
    {
        .name = gQuestionMarksItemName,
    },
};
"""

MINI_TYPES_INFO_H = """#include "constants/battle.h"
#include "constants/pokemon.h"

#define X UQ_4_12
#define ______ X(1.0)

const uq4_12_t gTypeEffectivenessTable[NUMBER_OF_MON_TYPES][NUMBER_OF_MON_TYPES] =
{//                   Defender -->
 //  Attacker           None   Normal   Fire   Water   Fairy   Stellar
    [TYPE_NONE]     = {______, ______, ______, ______, ______, ______},
    [TYPE_NORMAL]   = {______, ______, ______, ______, ______, ______},
    [TYPE_FIRE]     = {______, ______, ______, X(0.5), ______, ______},
    [TYPE_WATER]    = {______, ______, X(2.0), ______, ______, ______},
    [TYPE_FAIRY]    = {______, ______, X(0.5), ______, ______, ______},
    [TYPE_STELLAR]  = {______, ______, ______, ______, ______, ______},
};

#undef ______
#undef X

const struct TypeInfo gTypesInfo[NUMBER_OF_MON_TYPES] =
{
    [TYPE_NONE] =
    {
        .name = _("None"),
        .generic = _("a move"),
    },
};
"""

MINI_STARTER_CHOOSE_C = """#include "global.h"

#define GRASS_STARTER SPECIES_TREECKO
#define FIRE_STARTER  SPECIES_TORCHIC
#define WATER_STARTER SPECIES_MUDKIP

static const u16 sStarterMon[STARTER_MON_COUNT] =
{
    GRASS_STARTER,
    FIRE_STARTER,
    WATER_STARTER,
};

void CB2_InitStarterChoose(void)
{
}
"""

MINI_WILD_ENCOUNTERS = {
    "wild_encounter_groups": [
        {
            "label": "gWildMonHeaders",
            "for_maps": True,
            "fields": [],
            "encounters": [
                {
                    "map": "MAP_ROUTE101",
                    "base_label": "gRoute101",
                    "land_mons": {
                        "encounter_rate": 20,
                        "mons": [
                            {"min_level": 2, "max_level": 2, "species": "SPECIES_WURMPLE"},
                            {"min_level": 2, "max_level": 2, "species": "SPECIES_POOCHYENA"},
                            {"min_level": 3, "max_level": 3, "species": "SPECIES_POOCHYENA"},
                        ],
                    },
                },
                {
                    "map": "MAP_ROUTE102",
                    "base_label": "gRoute102",
                    "land_mons": {
                        "encounter_rate": 20,
                        "mons": [
                            {"min_level": 3, "max_level": 3, "species": "SPECIES_LOTAD"},
                            {"min_level": 4, "max_level": 4, "species": "SPECIES_ZIGZAGOON"},
                        ],
                    },
                },
                {
                    "map": "MAP_ROUTE103",
                    "base_label": "gRoute103",
                    "land_mons": {
                        "encounter_rate": 20,
                        "mons": [
                            {"min_level": 2, "max_level": 4, "species": "SPECIES_POOCHYENA"},
                        ],
                    },
                    "fishing_mons": {
                        "encounter_rate": 30,
                        "mons": [
                            {"min_level": 5, "max_level": 10, "species": "SPECIES_MAGIKARP"},
                            {"min_level": 5, "max_level": 10, "species": "SPECIES_TENTACOOL"},
                            {"min_level": 10, "max_level": 30, "species": "SPECIES_MAGIKARP"},
                        ],
                    },
                },
            ],
        },
        {
            "label": "other",
            "for_maps": False,
            "encounters": [],
        },
    ]
}

MINI_OPPONENTS_H = """#ifndef GUARD_CONSTANTS_OPPONENTS_H
#define GUARD_CONSTANTS_OPPONENTS_H

#define TRAINER_NONE                          0
#define TRAINER_SAWYER_1                      1
#define TRAINER_CALVIN_1                      2

#define TRAINERS_COUNT_EMERALD     3
#define MAX_TRAINERS_COUNT_EMERALD 12

#endif
"""

MINI_TRAINERS_PARTY = """/*
Trainers and their parties defined with Competetive Syntax.
*/

=== TRAINER_CALVIN_1 ===
Name: CALVIN
Class: Youngster
Pic: Youngster
Gender: Male
Music: Male
Double Battle: No
AI: Check Bad Move

Poochyena
Level: 5
IVs: 0 HP / 0 Atk / 0 Def / 0 SpA / 0 SpD / 0 Spe
"""


def make_mini_checkout(root: str) -> str:
    """Create a miniature checkout with the real master file layout."""
    def w(rel, content):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)

    os.makedirs(root, exist_ok=True)
    w("Makefile", "all:\n\t@echo ok\n")
    w("include/constants/species.h", MINI_SPECIES_H)
    w("include/constants/moves.h", MINI_MOVES_H)
    w("include/constants/abilities.h", MINI_ABILITIES_H)
    w("include/constants/items.h", MINI_ITEMS_H)
    w("include/constants/pokemon.h", MINI_POKEMON_H)
    w("include/constants/battle.h", "#ifndef GUARD\n#define GUARD\n"
                                    "#define STATUS1_SLEEP (1 << 0)\n#endif\n")
    w("src/pokemon.c", MINI_POKEMON_C)
    w("src/data/pokemon/species_info.h", MINI_SPECIES_INFO_H)
    w("src/data/moves_info.h", MINI_MOVES_INFO_H)
    w("src/data/abilities.h", MINI_ABILITIES_DATA_H)
    w("src/data/items.h", MINI_ITEMS_DATA_H)
    w("src/data/types_info.h", MINI_TYPES_INFO_H)
    w("src/starter_choose.c", MINI_STARTER_CHOOSE_C)
    w("src/data/wild_encounters.json", json.dumps(MINI_WILD_ENCOUNTERS, indent=2) + "\n")
    w("src/data/trainers.party", MINI_TRAINERS_PARTY)
    w("include/constants/opponents.h", MINI_OPPONENTS_H)
    return root


class TestCodegen(unittest.TestCase):
    def test_species_code_contains_sections(self):
        code = codegen.generate_species_code(
            make_species_data(),
            [{"level": 1, "moveConstant": "MOVE_TACKLE"}],
            [{"method": "EVO_LEVEL", "param": "16", "targetSpecies": "SPECIES_X"}],
        )
        self.assertIn("SPECIES_TESTMON,", code)
        self.assertIn("[SPECIES_TESTMON] =", code)
        self.assertIn(".baseHP        = 60", code)
        self.assertIn("MON_TYPES(TYPE_FIRE, TYPE_WATER)", code)
        self.assertIn("LEVEL_UP_MOVE(1, MOVE_TACKLE),", code)
        self.assertIn("EVOLUTION({EVO_LEVEL, 16, SPECIES_X})", code)
        self.assertIn(".isMythical = TRUE,", code)
        self.assertIn("PERCENT_FEMALE(50)", code)
        self.assertIn("sTestmonLevelUpLearnset", code)
        self.assertIn("sNoneTeachableLearnset", code)
        self.assertIn("FOOTPRINT(Mudkip)", code)  # default graphics template
        self.assertIn("ANIM_H_SHAKE", code)

    def test_species_genderless(self):
        code = codegen.generate_species_code(make_species_data(genderRatio=255))
        self.assertIn("MON_GENDERLESS", code)

    def test_species_single_type_macro(self):
        code = codegen.generate_species_code(make_species_data(types=["TYPE_FIRE"]))
        self.assertIn("MON_TYPES(TYPE_FIRE)", code)

    def test_species_graphics_override(self):
        code = codegen.generate_species_code(make_species_data(
            frontPicSymbol="gMonFrontPic_Staryu", paletteSymbol="gMonPalette_Staryu",
            footprintSymbol="gMonFootprint_Staryu"))
        self.assertIn("gMonFrontPic_Staryu", code)
        self.assertIn("gMonPalette_Staryu", code)
        self.assertIn("FOOTPRINT(Staryu)", code)

    def test_move_code(self):
        code = codegen.generate_move_code({
            "constantName": "MOVE_TEST", "moveId": 900, "name": "Test",
            "description": 'Say "hi"', "effect": "EFFECT_HIT", "power": 40,
            "type": "TYPE_FIRE", "category": "DAMAGE_CATEGORY_PHYSICAL",
            "target": "TARGET_SELECTED", "pp": 35, "accuracy": 100,
            "priority": 0, "critStage": 0,
            "flags": ["MOVE_FLAG_MAKES_CONTACT", "soundMove"], "battleScript": None,
            "additionalEffects": {"moveEffect": "MOVE_EFFECT_STAT_MINUS",
                                  "spDef": 1, "chance": 20},
        })
        self.assertIn("MOVE_TEST,", code)
        self.assertIn("[MOVE_TEST] =", code)
        self.assertIn('.description = COMPOUND_STRING(', code)
        self.assertIn('\\"hi\\"', code)  # quotes escaped
        self.assertIn(".makesContact = TRUE,", code)   # legacy flag mapped
        self.assertIn(".soundMove = TRUE,", code)      # real field passthrough
        self.assertIn(".additionalEffects = ADDITIONAL_EFFECTS({", code)
        self.assertIn(".spDef = 1,", code)
        self.assertIn(".battleAnimScript = gBattleAnimMove_Pound,", code)

    def test_type_code_matrix(self):
        code = codegen.generate_type_code({
            "constantName": "TYPE_COSMIC", "typeId": 21, "name": "Cosmic",
            "colorHex": "#9333EA",
            "offensiveMatrix": {"TYPE_PSYCHIC": 2, "TYPE_STEEL": 0.5},
            "defensiveMatrix": {"TYPE_DARK": 2},
        })
        self.assertIn("TYPE_COSMIC,", code)
        self.assertIn("[TYPE_COSMIC] =", code)
        self.assertIn('.name = _("Cosmic")', code)
        self.assertIn("//   vs TYPE_PSYCHIC: x2", code)
        self.assertIn("//   from TYPE_DARK: x2", code)

    def test_encounters_json(self):
        code = codegen.generate_encounters_code([
            {"map_label": "MAP_ROUTE101", "location": "Route 101", "method": "grass",
             "species_constant": "SPECIES_A", "min_level": 2, "max_level": 4,
             "encounter_rate": 20, "held_item_constant": "ITEM_ORB", "form_id": None},
            {"map_label": "MAP_ROUTE101", "location": "Route 101", "method": "grass",
             "species_constant": "SPECIES_B", "min_level": 3, "max_level": 5,
             "encounter_rate": 20, "held_item_constant": None, "form_id": None},
        ])
        self.assertIn("MAP_ROUTE101", code)
        self.assertIn("gRoute101", code)
        self.assertIn("SPECIES_A", code)

    def test_trainer_code(self):
        code = codegen.generate_trainer_code({
            "trainer_class": "TRAINER_CLASS_YOUNGSTER", "trainer_name": "Joey",
            "intro_text": "hi", "defeat_text": "bye", "rematch_defeat_text": None,
            "rematch_num": 0, "party_size": 1,
            "ai_flags": ["AI_FLAG_CHECK_BAD_MOVE"], "double_battle": False,
            "items": [], "party": [{
                "species_constant": "SPECIES_A", "level": 20, "iv": 5,
                "ability_constant": None, "held_item_constant": "ITEM_X",
                "gender": "M", "nature_constant": None, "is_shiny": True,
                "moves": ["MOVE_A"], "ball_constant": None, "form_id": None,
            }],
        })
        self.assertIn("=== TRAINER_POKEFORGE_YOUNGSTER_JOEY ===", code)
        self.assertIn("Name: JOEY", code)
        self.assertIn("Class: Youngster", code)
        self.assertIn("Pic: Youngster", code)
        self.assertIn("AI: Check Bad Move", code)
        self.assertIn("SPECIES_A @ ITEM_X", code)
        self.assertIn("Shiny: Yes", code)
        self.assertIn("- MOVE_A", code)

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
            "power": 40, "type": "TYPE_FIRE", "category": "DAMAGE_CATEGORY_PHYSICAL",
            "target": "TARGET_SELECTED", "pp": 35, "accuracy": 100,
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

    def test_seed_uses_real_repo_constants(self):
        p = seed_demo_project(self.db)
        pid = p["id"]
        species = {s["constant_name"]: s for s in self.db.list_entities("species", pid)}
        self.assertIn("gMonFrontPic_Staryu", species["SPECIES_STELLUXE"]["front_pic_symbol"])
        self.assertIn("gMonFrontPic_Charmander", species["SPECIES_EMBRIX"]["front_pic_symbol"])
        moves = self.db.list_entities("moves", pid)
        self.assertEqual(moves[0]["category"], "DAMAGE_CATEGORY_SPECIAL")
        self.assertEqual(moves[0]["target"], "TARGET_SELECTED")
        encounters = self.db.list_entities("encounters", pid)
        maps = {e["map_label"] for e in encounters}
        self.assertIn("MAP_ROUTE101", maps)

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

    def test_starter_area_distribution_column(self):
        p = self.db.create_project("DistTest")
        self.assertEqual(p["starter_area_distribution"], 1)  # default on
        p2 = self.db.update_project(p["id"], {"starter_area_distribution": 0})
        self.assertEqual(p2["starter_area_distribution"], 0)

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

    def test_move_additional_effects_column(self):
        row = camel_to_row("moves", {
            "constantName": "MOVE_X", "name": "X",
            "additionalEffects": {"moveEffect": "MOVE_EFFECT_STAT_MINUS", "chance": 10},
        })
        self.assertIn("MOVE_EFFECT_STAT_MINUS", row["additional_effects"])
        back = row_to_camel("moves", row)
        self.assertEqual(back["additionalEffects"]["chance"], 10)


class TestApplyEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-apply-")
        self.db = Database(os.path.join(self.tmp, "test.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("ApplyTest", base_path=self.checkout,
                                              expansion_version="master")

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_species_entity(self, data=None):
        data = data or make_species_data()
        row = camel_to_row("species", data)
        row["learnset_moves"] = [{"level": 1, "move_constant": "MOVE_TACKLE"}]
        row["evolutions"] = []
        return self.db.create_entity("species", self.project["id"], row)

    def _read(self, rel):
        with open(os.path.join(self.checkout, rel)) as f:
            return f.read()

    def test_plan_add_species(self):
        data = make_species_data()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        self.assertFalse(plan.is_blocked)
        targets = [s.target_file for s in plan.steps]
        self.assertIn("include/constants/species.h", targets)
        self.assertIn(apply_engine.SPECIES_INFO_CUSTOM, targets)
        self.assertIn(apply_engine.WILD_ENCOUNTERS_JSON, targets)  # distribution
        self.assertIn(apply_engine.STARTER_CHOOSE_C, targets)

    def test_plan_blocked_on_errors(self):
        data = make_species_data(constantName="bad_name", types=["TYPE_WAT"])
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "add",
                                                "species", data=data)
        self.assertTrue(plan.is_blocked)
        with self.assertRaises(apply_engine.PlanBlocked):
            apply_engine.apply_plan(self.db, plan_id)

    def test_apply_species_full_pipeline(self):
        entity = self._add_species_entity()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "species", entity_id=entity["id"])
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        patched = {f["path"] for f in result["files"]}
        self.assertIn("include/constants/species.h", patched)
        self.assertIn(apply_engine.SPECIES_INFO_CUSTOM, patched)
        self.assertIn(apply_engine.SPECIES_INFO_INCLUDE, patched)
        self.assertIn(apply_engine.POKEMON_C, patched)
        self.assertIn(apply_engine.WILD_ENCOUNTERS_JSON, patched)
        self.assertIn(apply_engine.STARTER_CHOOSE_C, patched)

        # enum entry inserted between the CUSTOM markers
        species_h = self._read("include/constants/species.h")
        self.assertIn("SPECIES_TESTMON,", species_h)
        slines = species_h.splitlines()
        idx_test = next(i for i, l in enumerate(slines) if l.strip() == "SPECIES_TESTMON,")
        idx_start = next(i for i, l in enumerate(slines) if "SPECIES_CUSTOM_START" in l)
        idx_end = next(i for i, l in enumerate(slines) if l.strip() == "SPECIES_CUSTOM_END,")
        self.assertLess(idx_start, idx_test)
        self.assertLess(idx_test, idx_end)

        # custom species info file registered + populated
        info = self._read(apply_engine.SPECIES_INFO_CUSTOM)
        self.assertIn("[SPECIES_TESTMON] =", info)
        self.assertIn(".teachableLearnset = sNoneTeachableLearnset,", info)
        include = self._read(apply_engine.SPECIES_INFO_INCLUDE)
        self.assertIn('#include "species_info/custom_pokeforge.h"', include)

        # learnsets registered in pokemon.c
        learn = self._read(apply_engine.SPECIES_LEARNSETS_CUSTOM)
        self.assertIn("sTestmonLevelUpLearnset", learn)
        self.assertIn("LEVEL_UP_MOVE(1, MOVE_TACKLE),", learn)
        pokemon_c = self._read(apply_engine.POKEMON_C)
        self.assertIn('#include "data/pokemon/level_up_learnsets/custom_pokeforge.h"',
                      pokemon_c)

        # starter-area distribution: Route 101 first slot + starter bag
        wild = json.loads(self._read(apply_engine.WILD_ENCOUNTERS_JSON))
        group = next(g for g in wild["wild_encounter_groups"] if g.get("for_maps"))
        r101 = next(e for e in group["encounters"] if e["map"] == "MAP_ROUTE101")
        self.assertEqual(r101["land_mons"]["mons"][0]["species"], "SPECIES_TESTMON")
        starter_c = self._read(apply_engine.STARTER_CHOOSE_C)
        self.assertIn("SPECIES_TESTMON,", starter_c)
        self.assertIn("FIRE_STARTER,", starter_c)  # remaining originals kept
        self.assertIn("WATER_STARTER,", starter_c)

        # idempotent re-apply
        plan2, plan_id2 = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                  "species", entity_id=entity["id"])
        apply_engine.apply_plan(self.db, plan_id2, patch_files=True)
        species_h2 = self._read("include/constants/species.h")
        self.assertEqual(species_h2.count("SPECIES_TESTMON,"), 1)
        starter2 = self._read(apply_engine.STARTER_CHOOSE_C)
        self.assertEqual(starter2.count("SPECIES_TESTMON,"), 1)

        self.assertEqual(self.db.get_plan(plan_id)["status"], "applied")

    def test_distribution_disabled(self):
        self.db.update_project(self.project["id"], {"starter_area_distribution": 0})
        entity = self._add_species_entity()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "species", entity_id=entity["id"])
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        patched = {f["path"] for f in result["files"]}
        self.assertNotIn(apply_engine.WILD_ENCOUNTERS_JSON, patched)
        wild = json.loads(self._read(apply_engine.WILD_ENCOUNTERS_JSON))
        group = next(g for g in wild["wild_encounter_groups"] if g.get("for_maps"))
        r101 = next(e for e in group["encounters"] if e["map"] == "MAP_ROUTE101")
        self.assertEqual(r101["land_mons"]["mons"][0]["species"], "SPECIES_WURMPLE")

    def test_delete_species(self):
        entity = self._add_species_entity()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "species", entity_id=entity["id"])
        apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        # delete plan runs while the entity still exists; apply removes its
        # blocks and regenerates the shared files without it
        dplan, dplan_id = apply_engine.build_plan(self.db, self.project["id"], "delete",
                                                  "species", entity_id=entity["id"])
        self.assertFalse(dplan.is_blocked)
        apply_engine.apply_plan(self.db, dplan_id, patch_files=True)
        self.db.delete_entity("species", entity["id"])
        species_h = self._read("include/constants/species.h")
        self.assertNotIn("SPECIES_TESTMON", species_h)
        # shared custom files removed once no species remain
        self.assertFalse(os.path.exists(os.path.join(
            self.checkout, apply_engine.SPECIES_INFO_CUSTOM)))
        include = self._read(apply_engine.SPECIES_INFO_INCLUDE)
        self.assertNotIn("custom_pokeforge", include)
        # distribution refreshed: Route 101 back to Wurmple
        wild = json.loads(self._read(apply_engine.WILD_ENCOUNTERS_JSON))
        group = next(g for g in wild["wild_encounter_groups"] if g.get("for_maps"))
        r101 = next(e for e in group["encounters"] if e["map"] == "MAP_ROUTE101")
        self.assertEqual(r101["land_mons"]["mons"][0]["species"], "SPECIES_WURMPLE")
        starter_c = self._read(apply_engine.STARTER_CHOOSE_C)
        self.assertNotIn("SPECIES_TESTMON", starter_c)
        self.assertIn("GRASS_STARTER", starter_c)

    def test_file_restore(self):
        entity = self._add_species_entity()
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "species", entity_id=entity["id"])
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        backup_id = result["backup"]["id"]
        apply_engine.restore_backup_files(self.db, backup_id)
        self.assertNotIn("SPECIES_TESTMON", self._read("include/constants/species.h"))
        # the generated custom file was created by the apply, so the restore
        # removes it entirely
        self.assertFalse(os.path.exists(os.path.join(
            self.checkout, apply_engine.SPECIES_INFO_CUSTOM)))
        self.assertEqual(self._read("src/starter_choose.c"), MINI_STARTER_CHOOSE_C)

    def test_apply_move(self):
        row = camel_to_row("moves", {
            "constantName": "MOVE_SPARKLER", "moveId": 901, "name": "Sparkler",
            "description": "Fizzes.", "effect": "EFFECT_HIT", "power": 40,
            "type": "TYPE_FIRE", "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED", "pp": 20, "accuracy": 100, "priority": 0,
            "critStage": 0, "flags": [],
        })
        self.db.create_entity("moves", self.project["id"], row)
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "moves", data=row_to_camel("moves", row))
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        self.assertIn("include/constants/moves.h",
                      {f["path"] for f in result["files"]})
        moves_h = self._read("include/constants/moves.h")
        # inserted before the count marker
        self.assertLess(moves_h.index("MOVE_SPARKLER,"),
                        moves_h.index("MOVES_COUNT_DYNAMAX"))
        info = self._read("src/data/moves_info.h")
        self.assertIn("[MOVE_SPARKLER] =", info)
        self.assertIn(".battleAnimScript = gBattleAnimMove_Swift,", info)

    def test_apply_type_extends_matrix(self):
        row = camel_to_row("types", {
            "constantName": "TYPE_COSMIC", "typeId": 21, "name": "Cosmic",
            "description": "star", "colorHex": "#9333EA",
            "offensiveMatrix": {"TYPE_FIRE": 2, "TYPE_WATER": 0.5},
            "defensiveMatrix": {"TYPE_WATER": 2},
        })
        self.db.create_entity("types", self.project["id"], row)
        plan, plan_id = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                "types", data=row_to_camel("types", row))
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        self.assertIn("include/constants/pokemon.h",
                      {f["path"] for f in result["files"]})

        pokemon_h = self._read("include/constants/pokemon.h")
        self.assertIn("TYPE_COSMIC,", pokemon_h)
        self.assertLess(pokemon_h.index("TYPE_COSMIC,"),
                        pokemon_h.index("NUMBER_OF_MON_TYPES"))

        types_info = self._read("src/data/types_info.h")
        # every base row gained one column (6 -> 7 tokens)
        fire_row = next(l for l in types_info.splitlines() if l.startswith("    [TYPE_FIRE]"))
        self.assertEqual(len([t for t in fire_row.split("{")[1].split("}")[
            0].split(",") if t.strip()]), 7)
        # defensive value applied: Water row vs Cosmic = X(2.0)
        water_row = next(l for l in types_info.splitlines()
                         if l.startswith("    [TYPE_WATER]"))
        self.assertIn("X(2.0)", water_row)
        # custom offensive row appended inside markers
        self.assertIn("[TYPE_COSMIC]", types_info)
        cosmic_row = next(l for l in types_info.splitlines()
                          if l.startswith("    [TYPE_COSMIC]"))
        self.assertIn("X(2.0)", cosmic_row)       # vs Fire
        self.assertIn("X(0.5)", cosmic_row)       # vs Water
        # TypeInfo entry inserted
        self.assertIn('[TYPE_COSMIC] =', types_info)
        self.assertIn('.name = _("Cosmic")', types_info)

        # idempotent re-apply keeps one column only
        plan2, plan_id2 = apply_engine.build_plan(self.db, self.project["id"], "edit",
                                                  "types", data=row_to_camel("types", row))
        apply_engine.apply_plan(self.db, plan_id2, patch_files=True)
        types_info2 = self._read("src/data/types_info.h")
        fire_row2 = next(l for l in types_info2.splitlines()
                         if l.startswith("    [TYPE_FIRE]"))
        self.assertEqual(len([t for t in fire_row2.split("{")[1].split("}")[
            0].split(",") if t.strip()]), 7)

    def test_apply_trainers_party(self):
        row = {
            "trainer_class": "TRAINER_CLASS_YOUNGSTER", "trainer_name": "Joey",
            "intro_text": "hi", "defeat_text": "bye", "rematch_defeat_text": None,
            "rematch_num": 0, "party_size": 1,
            "ai_flags": json.dumps(["AI_FLAG_CHECK_BAD_MOVE"]),
            "double_battle": 0, "items": json.dumps([]),
            "party": [{"species_constant": "SPECIES_TESTMON", "level": 30, "iv": 15,
                       "ability_constant": "ABILITY_BLAZE", "held_item_constant": None,
                       "gender": None, "nature_constant": "NATURE_MODEST",
                       "is_shiny": True, "moves": ["MOVE_TACKLE"],
                       "ball_constant": None, "form_id": None}],
        }
        self.db.create_entity("trainers", self.project["id"], row)
        plan = codegen.ChangePlan(
            mode="edit", entity_type="trainers", entity_constant="TRAINER_POKEFORGE_YOUNGSTER_JOEY",
            steps=[], generated_code="", is_blocked=False)
        plan_id = self.db.save_plan(self.project["id"], plan)
        result = apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        self.assertIn(apply_engine.TRAINERS_PARTY, {f["path"] for f in result["files"]})
        party = self._read(apply_engine.TRAINERS_PARTY)
        self.assertIn("=== TRAINER_POKEFORGE_YOUNGSTER_JOEY ===", party)
        self.assertIn("SPECIES_TESTMON", party)
        self.assertIn("TRAINER_CALVIN_1", party)  # original content kept
        self.assertIn("/* PokeForge: TRAINER_POKEFORGE_YOUNGSTER_JOEY >>> */", party)
        # ids registered in opponents.h with bumped counts
        opponents = self._read(apply_engine.OPPONENTS_H)
        self.assertIn("#define TRAINER_POKEFORGE_YOUNGSTER_JOEY 3", opponents)
        self.assertIn("#define TRAINERS_COUNT_EMERALD     4", opponents)
        self.assertIn("#define MAX_TRAINERS_COUNT_EMERALD 13", opponents)
        # re-apply is idempotent (party + opponents)
        apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        party2 = self._read(apply_engine.TRAINERS_PARTY)
        self.assertEqual(party2.count("=== TRAINER_POKEFORGE_YOUNGSTER_JOEY ==="), 1)
        opponents2 = self._read(apply_engine.OPPONENTS_H)
        self.assertEqual(opponents2.count("#define TRAINER_POKEFORGE_YOUNGSTER_JOEY"), 1)
        self.assertIn("#define TRAINERS_COUNT_EMERALD     4", opponents2)

    def test_encounters_json_merge(self):
        rows = [
            {"map_label": "MAP_ROUTE101", "location": "Route 101", "method": "grass",
             "species_constant": "SPECIES_EMBRIX", "min_level": 2, "max_level": 5,
             "encounter_rate": 20, "held_item_constant": None, "form_id": None},
            {"map_label": "MAP_ROUTE103", "location": "Route 103", "method": "fishing_old",
             "species_constant": "SPECIES_TENTACOOL", "min_level": 5, "max_level": 10,
             "encounter_rate": 30, "held_item_constant": None, "form_id": None},
        ]
        plan = codegen.ChangePlan(
            mode="edit", entity_type="encounters", entity_constant="wild_encounters",
            steps=[], generated_code="", is_blocked=False)
        plan_id = self.db.save_plan(self.project["id"], plan)
        for r in rows:
            self.db.create_entity("encounters", self.project["id"], r)
        apply_engine.apply_plan(self.db, plan_id, patch_files=True)
        wild = json.loads(self._read(apply_engine.WILD_ENCOUNTERS_JSON))
        group = next(g for g in wild["wild_encounter_groups"] if g.get("for_maps"))
        r101 = next(e for e in group["encounters"] if e["map"] == "MAP_ROUTE101")
        self.assertEqual(r101["land_mons"]["mons"][0]["species"], "SPECIES_EMBRIX")
        self.assertEqual(r101["land_mons"]["mons"][1]["species"], "SPECIES_POOCHYENA")
        r103 = next(e for e in group["encounters"] if e["map"] == "MAP_ROUTE103")
        self.assertEqual(r103["fishing_mons"]["mons"][0]["species"], "SPECIES_TENTACOOL")
        self.assertEqual(r103["fishing_mons"]["mons"][1]["species"], "SPECIES_TENTACOOL")

    def test_merge_wild_encounters_unknown_map_is_safe(self):
        existing = json.loads(json.dumps(MINI_WILD_ENCOUNTERS))
        merged = apply_engine.merge_wild_encounters(existing, [
            {"map_label": "MAP_NOWHERE", "location": "X", "method": "grass",
             "species_constant": "SPECIES_A", "min_level": 2, "max_level": 4,
             "encounter_rate": 20, "held_item_constant": None, "form_id": None},
        ])
        group = next(g for g in merged["wild_encounter_groups"] if g.get("for_maps"))
        self.assertEqual(len(group["encounters"]), 3)  # nothing added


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
        checkout = make_mini_checkout(os.path.join(self.tmp, "exp"))
        p = self.db.create_project("MakeTest", base_path=checkout)
        result = build_check.run_build_check(self.db, p["id"], prefer_make=True)
        self.assertEqual(result["mode"], "make")
        self.assertTrue(result["ok"])

    def test_real_make_failure(self):
        checkout = make_mini_checkout(os.path.join(self.tmp, "expfail"))
        with open(os.path.join(checkout, "Makefile"), "w") as f:
            f.write("all:\n\t@echo 'src/data/pokemon/foo.c:12:5: error: boom' >&2\n\t@exit 2\n")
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
        self.assertIn("patch/trainers.party", paths)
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
            "'ANIM_H_SHAKE','BACK_ANIM_NONE','CRY_MEW','[]','2024-01-01')")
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

    def test_detect_next_ids(self):
        tmp = tempfile.mkdtemp(prefix="pokeforge-ids-")
        try:
            checkout = make_mini_checkout(os.path.join(tmp, "exp"))
            ids = projects.detect_next_ids(checkout)
            self.assertEqual(ids["next_species_id"], 301)   # CUSTOM_START=300 + 1
            self.assertEqual(ids["next_move_id"], 901)      # MOVE_G_MAX_RAPID_FLOW=900
            self.assertEqual(ids["next_type_id"], 21)       # TYPE_STELLAR=20
            self.assertEqual(ids["next_ability_id"], 321)   # ABILITY_SPECIAL_ORDER=320
            self.assertEqual(ids["next_item_id"], 874)      # ITEM_GLIMMORANITE=873
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_detect_next_ids_real_checkout(self):
        """When the real cloned expansion is present, parse its headers."""
        real = "/home/z/my-project/workspace/AxoloteDemoHack/base"
        if not os.path.isdir(real):
            self.skipTest("real expansion checkout not available")
        ids = projects.detect_next_ids(real)
        self.assertGreater(ids["next_species_id"], 1500)
        self.assertGreater(ids["next_move_id"], 900)
        self.assertEqual(ids["next_type_id"], 21)


if __name__ == "__main__":
    unittest.main(verbosity=2)
