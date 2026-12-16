# PokeForge — compatibility requirement data (PF-011, PF-013)
#
# Pure data: what each supported feature needs from the expansion checkout.
# Every requirement is verified structurally at apply time; nothing here
# assumes the layout is right — it is DETECTED.
#
# Requirement kinds:
#   "file"    - the path must exist
#   "regex"   - the pattern must match somewhere in the file (an insertion
#               anchor, a declaration, a table row ...)
#   "symbol"  - the pattern must exist in ONE of the candidate files; the
#               file that contains it wins (structural detection across
#               layout variants)
#   "json_group" - the file must parse as JSON and contain the top-level
#               structure named in `pattern`

from __future__ import annotations

from typing import Dict, List


class Requirement:
    def __init__(self, key: str, rel: str, kind: str, pattern: str = "",
                 description: str = "", optional: bool = False):
        self.key = key
        self.rel = rel          # relative path or, for kind="symbol", a "|"-joined candidate list
        self.kind = kind
        self.pattern = pattern
        self.description = description
        self.optional = optional

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "Requirement(%s, %s)" % (self.key, self.rel)


def R(key: str, rel: str, kind: str = "file", pattern: str = "",
      description: str = "", optional: bool = False) -> Requirement:
    return Requirement(key, rel, kind, pattern, description, optional)


class Requirements:
    """The structural requirement sets, one list per supported feature.

    These describe the rh-hideout/pokeemerald-expansion layout the apply
    engine targets (master, Dec 2026; 1.7+ family). New expansion revisions
    are supported by ADDING a profile, never by weakening detection."""

    # -- per-feature requirement lists ---------------------------------------

    SPECIES: List[Requirement] = [
        R("species.h", "include/constants/species.h", "file",
          description="species enum header"),
        R("species.h:custom-range", "include/constants/species.h", "regex",
          r"SPECIES_CUSTOM_END,",
          "SPECIES_CUSTOM_START/END enum range for custom species"),
        R("species_info.h", "src/data/pokemon/species_info.h", "file",
          description="species info table aggregator"),
        R("species_info.h:include", "src/data/pokemon/species_info.h", "regex",
          r'#include "species_info/gen_9_families\.h"',
          "anchor include line after which custom species info is added"),
        R("pokemon.c:learnsets", "src/pokemon.c", "regex",
          r'#include "data/pokemon/teachable_learnsets\.h"',
          "anchor include line for the custom learnsets include"),
        R("moves.h", "include/constants/moves.h", "file", optional=True,
          description="move constants (learnset validation)"),
    ]

    STARTER_DISTRIBUTION: List[Requirement] = [
        R("wild_encounters.json", "src/data/wild_encounters.json", "json_group",
          "wild_encounter_groups",
          "the wild encounter tables the starter-area distribution merges into"),
        R("starter_choose.c", "src/starter_choose.c", "regex",
          r"sStarterMon\[STARTER_MON_COUNT\]",
          "the starter-bag array the starter override rewrites"),
    ]

    MOVE: List[Requirement] = [
        R("moves.h", "include/constants/moves.h", "file",
          description="move enum header"),
        R("moves.h:count", "include/constants/moves.h", "regex",
          r"^\s*MOVES_COUNT_DYNAMAX,", "enum insertion anchor before MOVES_COUNT_DYNAMAX"),
        R("moves_info.h", "src/data/moves_info.h", "file",
          description="gMovesInfo table"),
        R("moves_info.h:close", "src/data/moves_info.h", "regex", r"\n};",
          "the array initializer the new entry is inserted into"),
    ]

    TYPE: List[Requirement] = [
        R("pokemon.h", "include/constants/pokemon.h", "file",
          description="enum Type header"),
        R("pokemon.h:count", "include/constants/pokemon.h", "regex",
          r"^\s*NUMBER_OF_MON_TYPES",
          "enum Type insertion anchor before NUMBER_OF_MON_TYPES"),
        R("types_info.h", "src/data/types_info.h", "file",
          description="type info + effectiveness tables"),
        R("types_info.h:table", "src/data/types_info.h", "regex",
          r"gTypeEffectivenessTable\[NUMBER_OF_MON_TYPES\]\[NUMBER_OF_MON_TYPES\]",
          "the effectiveness matrix the custom type columns extend"),
    ]

    ABILITY: List[Requirement] = [
        R("abilities.h", "include/constants/abilities.h", "file",
          description="ability enum header"),
        R("abilities.h:count", "include/constants/abilities.h", "regex",
          r"^\s*ABILITIES_COUNT_GEN9,",
          "enum insertion anchor before ABILITIES_COUNT_GEN9"),
        R("abilities_info.h", "src/data/abilities.h", "file",
          description="gAbilitiesInfo table"),
        R("abilities_info.h:close", "src/data/abilities.h", "regex", r"\n};",
          "the array initializer the new entry is inserted into"),
    ]

    ITEM: List[Requirement] = [
        R("items.h", "include/constants/items.h", "file",
          description="item enum header"),
        R("items.h:count", "include/constants/items.h", "regex",
          r"^\s*ITEMS_COUNT,",
          "enum insertion anchor before ITEMS_COUNT"),
        R("items_table.h", "src/data/items.h", "file",
          description="gItemsInfo table"),
        R("items_table.h:close", "src/data/items.h", "regex", r"\n};",
          "the array initializer the new entry is inserted into"),
    ]

    STATUS: List[Requirement] = [
        R("battle.h", "include/constants/battle.h", "file",
          description="battle constants the status define appends to"),
    ]

    ENCOUNTERS: List[Requirement] = [
        R("wild_encounters.json", "src/data/wild_encounters.json", "json_group",
          "wild_encounter_groups",
          "wild encounter tables the encounter rows merge into"),
        R("wild_encounters.json:for_maps", "src/data/wild_encounters.json",
          "json_group", "for_maps",
          "the for_maps group entries (per-map land/water/fishing tables)"),
    ]

    TRAINERS: List[Requirement] = [
        R("trainers.party", "src/data/trainers.party", "file",
          description="trainerproc party definitions"),
        R("opponents.h", "include/constants/opponents.h", "file",
          description="trainer id defines"),
        R("opponents.h:counts", "include/constants/opponents.h", "regex",
          r"#define TRAINERS_COUNT_EMERALD\s+\d+",
          "the trainer-count defines the registration bumps"),
    ]

    FORMS: List[Requirement] = [
        R("form_species_tables.h", "src/data/pokemon/form_species_tables.h",
          "file", description="form species id tables"),
        R("form_change_tables.h", "src/data/pokemon/form_change_tables.h",
          "file", description="form change tables"),
        R("form_change_types.h", "include/constants/form_change_types.h",
          "file", optional=True, description="FORM_CHANGE_* constants"),
    ]

    CONFIG: List[Requirement] = [
        R("config_dir", "include/config", "file",
          description="expansion config headers directory"),
    ]

    GRAPHICS: List[Requirement] = [
        R("pokemon_gfx.h", "src/data/graphics/pokemon.h", "file",
          description="pokemon graphics symbol registrations"),
        R("graphics.c:iconpalettes", "src/graphics.c", "regex",
          r"gMonIconPalettes",
          "the icon palette table the icon import registers into"),
    ]

    MECHANICS: List[Requirement] = [
        R("battle_scripts_effects_table",
          "src/battle_scripts.c|src/battle_script_commands.c|src/data/battle_scripts.c",
          "symbol", r"gBattleScriptsForMoveEffects",
          "the effect -> battle-script table a custom move effect registers into"),
        R("battle_move_effects.h", "include/constants/battle_move_effects.h",
          "file", description="EFFECT_* enum header"),
        R("moves.h", "include/constants/moves.h", "file",
          description="move constants (script table references the effect)"),
    ]

    MAPS: List[Requirement] = [
        R("maps_dir", "data/maps", "file",
          description="map directory parsed by the map index"),
    ]


# feature name -> requirement list
FEATURES: Dict[str, List[Requirement]] = {
    "species": Requirements.SPECIES,
    "starter_distribution": Requirements.STARTER_DISTRIBUTION,
    "move": Requirements.MOVE,
    "type": Requirements.TYPE,
    "ability": Requirements.ABILITY,
    "item": Requirements.ITEM,
    "status": Requirements.STATUS,
    "encounters": Requirements.ENCOUNTERS,
    "trainers": Requirements.TRAINERS,
    "forms": Requirements.FORMS,
    "config": Requirements.CONFIG,
    "graphics": Requirements.GRAPHICS,
    "mechanics": Requirements.MECHANICS,
    "maps": Requirements.MAPS,
}


# ---------------------------------------------------------------------------
# Versioned profiles (PF-013: pinned expansion test matrix)
# ---------------------------------------------------------------------------
# A profile names a family of expansion revisions whose structure satisfies
# the feature requirements above. `profile_for_checkout()` recognises which
# profile a checkout matches by looking at structural markers ONLY (never
# at version strings, which lie).

PROFILES: List[Dict] = [
    {
        "id": "expansion-master-2026-12",
        "label": "pokeemerald-expansion master (Dec 2026 family, 1.7+)",
        "markers": [
            ("include/constants/species.h", "SPECIES_CUSTOM_END"),
            ("src/data/pokemon/species_info.h", "gen_9_families.h"),
            ("include/constants/moves.h", "MOVES_COUNT_DYNAMAX"),
        ],
        "notes": "The layout the current apply engine targets. Supported "
                 "end-to-end by the pinned fixture matrix in tests.",
    },
    {
        "id": "expansion-legacy-1.6",
        "label": "pokeemerald-expansion 1.6.x (legacy)",
        "markers": [
            ("include/constants/species.h", "SPECIES_NONE"),
        ],
        "notes": "Older layouts are DETECTED but not patched: the apply "
                 "engine refuses with an incompatibility report instead of "
                 "guessing. Migrate the checkout forward (or add a profile) "
                 "to edit it with PokeForge.",
    },
]
