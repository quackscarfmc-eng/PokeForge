# PokeForge tests — the pinned mini-expansion fixture builder (PF-013)
#
# One authoritative, programmatic miniature of the rh-hideout/pokeemerald
# -expansion master layout (Dec 2026 family). Every structural anchor the
# apply engine + compat profiles expect is present, so the FULL workflow
# (create -> plan -> apply -> build-check -> restore) runs end-to-end in
# tests without cloning gigabytes.
#
# Variants:
#   "master"  the complete supported layout (compat profile
#             expansion-master-2026-12 matches)
#   "legacy"  an older layout WITHOUT the custom-species anchors: applying
#             must be rejected with IncompatibleExpansion, never patched
#             blindly (PF-009/011)
#   "broken"  master plus one deliberately corrupted file (bad JSON) for
#             smart-builder + repair-policy tests

from __future__ import annotations

import json
import os
import subprocess

# ---------------------------------------------------------------------------
# Header/file contents — mirrors of the real expansion layout
# ---------------------------------------------------------------------------

MINI_SPECIES_H = """#ifndef GUARD_CONSTANTS_SPECIES_H
#define GUARD_CONSTANTS_SPECIES_H

enum Species
{
    SPECIES_NONE = 0,
    SPECIES_BULBASAUR = 1,
    SPECIES_CHARMANDER = 4,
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
#include "data/pokemon/level_up_learnsets/gen_3.h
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
    [TYPE_FIRE]     = {______, ______, X(0.5), ______, ______, ______},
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

MINI_BATTLE_H = """#ifndef GUARD_CONSTANTS_BATTLE_H
#define GUARD_CONSTANTS_BATTLE_H

#define STATUS1_SLEEP (1 << 0)
#define STATUS1_POISON (1 << 1)

#endif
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

# --- catalogue / config / graphics / forms / mechanics extras -----------------

MINI_BATTLE_MOVE_EFFECTS_H = """#ifndef GUARD
#define GUARD
enum BattleMoveEffects {
    EFFECT_PLACEHOLDER,
    EFFECT_HIT, // Plain damaging move
    EFFECT_SLEEP, // Puts the target to sleep
};
#endif
"""

MINI_HOLD_EFFECTS_H = """#ifndef GUARD
#define GUARD
enum HoldEffect {
    HOLD_EFFECT_NONE,
    HOLD_EFFECT_RESTORE_HP, // Restores HP each turn
};
#endif
"""

MINI_CRIES_H = """#ifndef GUARD
#define GUARD
enum PokemonCry {
    CRY_NONE,
    CRY_BULBASAUR,
    CRY_CHARMANDER,
};
#endif
"""

MINI_CONFIG_BATTLE_H = """#ifndef GUARD_CONFIG_BATTLE_H
#define GUARD_CONFIG_BATTLE_H

#define B_CRIT_CHANCE GEN_LATEST // Crit chance generation
#define B_SPLIT_EXP GEN_LATEST // Split experience

#if B_EXPANSION_FEATURE_FLAGS
#define B_FLAG_EXP_NATURAL_CURE FALSE
#endif

#define P_GEN_3 3
#define GEN_LATEST P_GEN_3

#endif
"""

MINI_CONFIG_OVERWORLD_H = """#ifndef GUARD_CONFIG_OVERWORLD_H
#define GUARD_CONFIG_OVERWORLD_H

#define OW_RUNNING_INDOORS FALSE // Allow running indoors
#define OW_PROLOGUE_SKIP FALSE
#endif
"""

MINI_GRAPHICS_POKEMON_H = """// pokemon graphics symbol registrations
"""

MINI_GRAPHICS_C = """const u16 gMonIconPalettes[][16] =
{
    INCGFX_U16("graphics/pokemon/icon_palettes/pal0.pal", ".gbapal"),
    INCGFX_U16("graphics/pokemon/icon_palettes/pal1.pal", ".gbapal"),
};
"""

MINI_FORM_SPECIES_TABLES_H = """// form species tables
"""

MINI_FORM_CHANGE_TABLES_H = """// form change tables
"""

MINI_FORM_CHANGE_TYPES_H = """#ifndef GUARD
#define GUARD
#define FORM_CHANGE_FAINT 0
#define FORM_CHANGE_END_BATTLE 1
#define FORM_CHANGE_TERMINATOR 2
#define FORM_CHANGE_BATTLE_MEGA_EVOLUTION_ITEM 3
#endif
"""

MINI_BATTLE_SCRIPT_MACROS_S = """// battle script command macros (miniature)
.macro attackcanceler
.byte 0x00
.endm
.macro accuracycheck label:req, accuracy:req
.byte 0x01, \\accuracy
.word \\label
.endm
.macro attackstring
.byte 0x02
.endm
.macro ppreduce
.byte 0x03
.endm
.macro critcalc
.byte 0x04
.endm
.macro damagecalc
.byte 0x05
.endm
.macro adjustdamage
.byte 0x06
.endm
.macro attackanimation
.byte 0x07
.endm
.macro waitanimation
.byte 0x08
.endm
.macro setbyte address:req, value:req
.byte 0x09
.word \\address
.byte \\value
.endm
.macro statbuffchange
.byte 0x0a
.endm
.macro seteffectprimary status:req
.byte 0x0b, \\status
.endm
.macro seteffectsecondary status:req
.byte 0x0c, \\status
.endm
.macro setweather weather:req
.byte 0x0d, \\weather
.endm
.macro setterrain terrain:req
.byte 0x0e, \\terrain
.endm
.macro goto label:req
.word \\label
.endm
.macro call label:req
.byte 0x10
.word \\label
.endm
.macro return
.byte 0x11
.endm
.macro end
.byte 0x12
.endm
"""

MINI_BATTLE_SCRIPTS_C = """#include "global.h"
#include "constants/battle_move_effects.h"

// effect -> battle script table
const u8 *const gBattleScriptsForMoveEffects[] =
{
    [EFFECT_HIT] = BattleScript_EffectHit,
    [EFFECT_SLEEP] = BattleScript_EffectSleep,
};

#include "data/battle_scripts_1.inc"
"""

MINI_BATTLE_SCRIPTS_INC = """BattleScript_EffectHit:
    attackcanceler
    return

BattleScript_EffectSleep:
    attackcanceler
    return
"""


def _files_master() -> dict:
    return {
        "Makefile": "all:\n\t@echo ok\n",
        "include/constants/species.h": MINI_SPECIES_H,
        "include/constants/moves.h": MINI_MOVES_H,
        "include/constants/abilities.h": MINI_ABILITIES_H,
        "include/constants/items.h": MINI_ITEMS_H,
        "include/constants/pokemon.h": MINI_POKEMON_H,
        "include/constants/battle.h": MINI_BATTLE_H,
        "include/constants/opponents.h": MINI_OPPONENTS_H,
        "include/constants/battle_move_effects.h": MINI_BATTLE_MOVE_EFFECTS_H,
        "include/constants/hold_effects.h": MINI_HOLD_EFFECTS_H,
        "include/constants/cries.h": MINI_CRIES_H,
        "include/constants/form_change_types.h": MINI_FORM_CHANGE_TYPES_H,
        "src/pokemon.c": MINI_POKEMON_C,
        "src/starter_choose.c": MINI_STARTER_CHOOSE_C,
        "src/data/pokemon/species_info.h": MINI_SPECIES_INFO_H,
        "src/data/moves_info.h": MINI_MOVES_INFO_H,
        "src/data/abilities.h": MINI_ABILITIES_DATA_H,
        "src/data/items.h": MINI_ITEMS_DATA_H,
        "src/data/types_info.h": MINI_TYPES_INFO_H,
        "src/data/trainers.party": MINI_TRAINERS_PARTY,
        "src/data/wild_encounters.json": json.dumps(MINI_WILD_ENCOUNTERS, indent=2) + "\n",
        "src/data/pokemon/form_species_tables.h": MINI_FORM_SPECIES_TABLES_H,
        "src/data/pokemon/form_change_tables.h": MINI_FORM_CHANGE_TABLES_H,
        "src/data/graphics/pokemon.h": MINI_GRAPHICS_POKEMON_H,
        "src/graphics.c": MINI_GRAPHICS_C,
        "src/battle_script_macros.s": MINI_BATTLE_SCRIPT_MACROS_S,
        "src/battle_scripts.c": MINI_BATTLE_SCRIPTS_C,
        "src/data/battle_scripts_1.inc": MINI_BATTLE_SCRIPTS_INC,
        "include/config/battle.h": MINI_CONFIG_BATTLE_H,
        "include/config/overworld.h": MINI_CONFIG_OVERWORLD_H,
    }


def _files_legacy() -> dict:
    """An OLDER layout without the custom-species anchor range: applying a
    species must be REJECTED, not guessed (PF-009/011)."""
    files = _files_master()
    files["include/constants/species.h"] = (
        "#ifndef GUARD\n#define GUARD\n"
        "enum Species { SPECIES_NONE, SPECIES_BULBASAUR, NUM_SPECIES };\n#endif\n")
    files["src/data/pokemon/species_info.h"] = (
        "#include \"constants/abilities.h\"\n"
        "const struct SpeciesInfo gSpeciesInfo[] = {\n"
        "    [SPECIES_NONE] = { .baseHP = 1, },\n};\n")
    return files


def make_mini_checkout(path: str, variant: str = "master") -> str:
    """Build the pinned fixture checkout. variant in master|legacy|broken."""
    os.makedirs(path, exist_ok=True)
    files = {"master": _files_master, "legacy": _files_legacy,
             "broken": _files_master}[variant]()
    for rel, content in files.items():
        full = os.path.join(path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(content)
    if variant == "broken":
        with open(os.path.join(path, "src/data/wild_encounters.json"), "w") as f:
            f.write("{ this is NOT valid JSON ,,")
    # minimal map data for the map index: one good map, one malformed map
    for dirname, payload in [
        ("Route101", {"id": "MAP_ROUTE101", "name": "Route 101",
                      "region_map_section": "MAPSEC_ROUTE_101"}),
        ("BrokenCave", {"id": 12, "name": None}),
    ]:
        mapdir = os.path.join(path, "data", "maps", dirname)
        os.makedirs(mapdir, exist_ok=True)
        with open(os.path.join(mapdir, "map.json"), "w") as f:
            json.dump(payload, f)
    # a map folder WITHOUT map.json: counted as missing by the index
    os.makedirs(os.path.join(path, "data", "maps", "NoJson"), exist_ok=True)
    return path


def make_git_checkout(path: str, variant: str = "master") -> str:
    """Fixture + a real git repository, for expansion-revision manifests."""
    make_mini_checkout(path, variant)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
               GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "init", "-q"], cwd=path, env=env, check=True)
    subprocess.run(["git", "add", "-A"], cwd=path, env=env, check=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-q",
                    "-m", "fixture"], cwd=path, env=env, check=True)
    return path


def make_rgba_png(width: int, height: int, n_colors: int,
                  transparent: bool = True) -> bytes:
    """A deterministic indexed-ish RGBA PNG for graphics tests."""
    import struct
    import zlib

    palette = [(255, 0, 0), (0, 200, 60), (40, 80, 240), (255, 240, 0),
               (200, 60, 200), (120, 120, 120), (250, 150, 60), (20, 200, 200)]
    colors = palette[:n_colors]
    rgba = bytearray()
    for y in range(height):
        for x in range(width):
            if transparent and x == 0 and y == 0:
                rgba += b"\x00\x00\x00\x00"
                continue
            r, g, b = palette[(x // 8 + y // 8) % len(colors)]
            rgba += bytes((r, g, b, 255))

    def chunk(t, p):
        return (struct.pack(">I", len(p)) + t + p
                + struct.pack(">I", zlib.crc32(t + p) & 0xFFFFFFFF))

    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter: none
        raw.extend(rgba[y * width * 4:(y + 1) * width * 4])
    from pokeforge.services import graphics  # noqa: PLC0415 (local import ok)
    return (graphics._PNG_SIG
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw)))
            + chunk(b"IEND", b""))


def make_fake_rom(path: str, size_mb: int = 32) -> str:
    """A structurally valid GBA ROM image for artifact validation tests:
    Nintendo logo bytes, header checksum, ARM entry point."""
    import struct

    logo = bytes((
        0x24, 0xFF, 0xAE, 0x51, 0x69, 0x9A, 0xA2, 0x21, 0x3D, 0x84,
        0x82, 0x0A, 0x84, 0xE4, 0x09, 0xAD, 0x11, 0x24, 0x8B, 0x98,
        0xC0, 0x81, 0x7F, 0x21, 0xA3, 0x52, 0xBE, 0x19, 0x93, 0x09,
        0xCE, 0x2B))  # 32 bytes: matches rom_validate._LOGO_PREFIX
    data = bytearray(b"\x00" * (size_mb * 1024 * 1024))
    data[0x04:0x04 + len(logo)] = logo       # Nintendo logo at 0x04
    data[0x00:0x04] = struct.pack("<I", 0x08000000)  # ARM entry point
    data[0xA0:0xAB] = b"POKEFORGE".ljust(0xB, b"\x00")  # title
    data[0xAC:0xB0] = b"PFGE"               # game code
    # header complement checksum at 0xBD over 0xA0..0xBC
    chk = 0
    for i in range(0xA0, 0xBD):
        chk += -data[i] - 1
    data[0xBD] = chk & 0xFF
    with open(path, "wb") as f:
        f.write(data)
    return path
