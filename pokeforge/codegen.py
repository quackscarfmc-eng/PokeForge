# PokeForge — code generators for pokeemerald-expansion
# Python port of src/lib/poke-codegen.ts
# Produces C-header / JSON snippets that the user copies into their project,
# plus the full change-plan markdown.

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .constants import (
    BACK_ANIM_IDS,
    BODY_COLORS,
    BUILTIN_ABILITIES,
    CRY_IDS,
    EGG_GROUPS,
    FRONT_ANIM_IDS,
    GROWTH_RATES,
    MOVE_CATEGORIES,
    MOVE_EFFECTS,
    MOVE_TARGETS,
    POKEMON_TYPES,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def to_pascal_case(s: str) -> str:
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", s) if w]
    return "".join(w[0].upper() + w[1:].lower() for w in words)


def constant_to_folder(constant: str) -> str:
    # SPECIES_MY_COOL_MON -> my_cool_mon
    return re.sub(r"^SPECIES_", "", constant).lower()


def compound_string(text: str, per_line: int = 22) -> str:
    words = text.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        if len((cur + " " + w).strip()) > per_line:
            lines.append(cur.strip())
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur.strip())
    out_lines = []
    for line in lines:
        body = ('"%s\\n"' % line).ljust(2)
        out_lines.append("_" + body)
    return "\n    ".join(out_lines)


def _esc(text: Optional[str]) -> str:
    return (text or "").replace('"', '\\"')


def _get(data: Dict[str, Any], key: str, default: Any = None) -> Any:
    v = data.get(key, default)
    if v is None:
        return default
    return v


# ---------------------------------------------------------------------------
# Species code generator
# ---------------------------------------------------------------------------


def generate_species_code(
    s: Dict[str, Any],
    learnset: Optional[List[Dict[str, Any]]] = None,
    evolutions: Optional[List[Dict[str, Any]]] = None,
) -> str:
    learnset = learnset or []
    evolutions = evolutions or []

    def gv(key, default):
        return _get(s, key, default)

    constant_name = s["constantName"]
    bare = constant_name.replace("SPECIES_", "")
    folder = constant_to_folder(constant_name)
    pascal = to_pascal_case(bare)
    symbol = "gMonFrontPic_" + pascal
    back_symbol = "gMonBackPic_" + pascal
    palette_symbol = "gMonPalette_" + pascal
    shiny_symbol = "gMonShinyPalette_" + pascal
    icon_symbol = "gMonIcon_" + pascal
    footprint_macro = "FOOTPRINT(" + pascal + ")"
    learnset_symbol = "s" + pascal + "LevelUpLearnset"
    teachable_symbol = "s" + pascal + "TeachableLearnset"

    s_types: List[str] = list(gv("types", []) or [])
    if len(s_types) == 1:
        types = s_types + ["TYPE_NONE"]
    else:
        types = s_types[:2]
    if len(types) < 2:
        types = types + ["TYPE_NONE"] * (2 - len(types))

    s_eggs: List[str] = list(gv("eggGroups", []) or [])
    if len(s_eggs) == 1:
        egg_groups = s_eggs + ["EGG_GROUP_NONE"]
    else:
        egg_groups = s_eggs[:2]
    if len(egg_groups) < 2:
        egg_groups = egg_groups + ["EGG_GROUP_NONE"] * (2 - len(egg_groups))

    s_abilities: List[str] = list(gv("abilities", []) or [])
    if len(s_abilities) >= 3:
        abilities = s_abilities[:3]
    else:
        abilities = s_abilities + ["ABILITY_NONE"] * (3 - len(s_abilities))

    description = gv("description", None) or "A mysterious creature."
    desc_lines = "\n".join(
        '    _("%s\\n")' % line.replace('"', '\\"')
        for line in description.split("\n")
    )

    if learnset:
        learnset_str = "\n".join(
            "    LEVEL_UP_MOVE(%s, %s)," % (
                int(l["level"]),
                l.get("moveConstant", l.get("move_constant", "")),
            )
            for l in learnset
        )
    else:
        learnset_str = "    LEVEL_UP_MOVE(1, MOVE_TACKLE),"

    if evolutions:
        evo_str = ",\n".join(
            "    EVOLUTION({%s, %s, %s})" % (
                e["method"], e["param"],
                e.get("targetSpecies", e.get("target_species", "")),
            )
            for e in evolutions
        )
    else:
        evo_str = "EVOLUTION({EVO_NONE})"

    s_flags: List[str] = list(gv("flags", []) or [])
    flags_str = "\n".join("    .%s = TRUE," % f for f in s_flags) if s_flags else ""

    gender_ratio = int(gv("genderRatio", 127))
    if gender_ratio >= 255:
        gender_str = "MON_GENDERLESS"
    else:
        gender_str = "PERCENT_FEMALE(%d)" % round(gender_ratio * 100 / 254)

    national_dex = gv("nationalDexNum", None)
    hoenn_dex = gv("hoennDexNum", None)

    dex_national = (
        "#define NATIONAL_DEX_%s %s" % (bare, national_dex)
        if national_dex
        else "// (no national dex)"
    )
    dex_hoenn = (
        "#define HOENN_DEX_%s %s" % (bare, hoenn_dex)
        if hoenn_dex
        else "// (no hoenn dex)"
    )

    return f"""// ============================================================
// {constant_name} ({s.get("speciesName", "")})
// Generated by PokeForge — paste into your pokeemerald-expansion project
// ============================================================

// ---- 1. include/constants/species.h (append after last species) ----
#define {constant_name} {s.get("speciesId", 0)}

// ---- 2. include/constants/pokedex.h (if using Pokédex) ----
{dex_national}
{dex_hoenn}

// ---- 3. src/data/pokemon/species_info.h (gSpeciesInfo[] entry) ----
[{constant_name}] =
{{
    .baseHP = {gv("baseHP", 50)},
    .baseAttack = {gv("baseAttack", 50)},
    .baseDefense = {gv("baseDefense", 50)},
    .baseSpeed = {gv("baseSpeed", 50)},
    .baseSpAttack = {gv("baseSpAttack", 50)},
    .baseSpDefense = {gv("baseSpDefense", 50)},
    .types = MON_TYPES({types[0]}, {types[1]}),
    .catchRate = {gv("catchRate", 45)},
    .expYield = {gv("expYield", 100)},
    .evYield_HP = {gv("evYieldHP", 0)},
    .evYield_Attack = {gv("evYieldAttack", 0)},
    .evYield_Defense = {gv("evYieldDefense", 0)},
    .evYield_Speed = {gv("evYieldSpeed", 0)},
    .evYield_SpAttack = {gv("evYieldSpAttack", 0)},
    .evYield_SpDefense = {gv("evYieldSpDefense", 0)},
    .genderRatio = {gender_str},
    .eggCycles = {gv("eggCycles", 20)},
    .friendship = {gv("friendship", 70)},
    .growthRate = {gv("growthRate", "GROWTH_MEDIUM_FAST")},
    .eggGroups = MON_EGG_GROUPS({egg_groups[0]}, {egg_groups[1]}),
    .abilities = {{{abilities[0]}, {abilities[1]}, {abilities[2]}}},
    .bodyColor = {gv("bodyColor", "BODY_COLOR_RED")},
    .noFlip = {"TRUE" if gv("noFlip", False) else "FALSE"},

    // Graphics
    .frontPic = {gv("frontPicSymbol", None) or symbol},
    .frontPicSize = MON_COORDS_SIZE({gv("frontPicWidth", 64)}, {gv("frontPicHeight", 64)}),
    .frontPicYOffset = 0,
    .frontAnimFrames = ANIM_FRAMES(ANIMCMD_FRAME(0, 1)),
    .frontAnimId = {gv("frontAnimId", "ANIM_V_JOLT")},
    .frontAnimDelay = 10,
    .enemyMonElevation = 0,
    .backPic = {gv("backPicSymbol", None) or back_symbol},
    .backPicSize = MON_COORDS_SIZE({gv("backPicWidth", 64)}, {gv("backPicHeight", 64)}),
    .backPicYOffset = 0,
    .backAnimId = {gv("backAnimId", "BACK_ANIM_CONCAVE_ARC_SMALL")},
    .palette = {gv("paletteSymbol", None) or palette_symbol},
    .shinyPalette = {gv("shinyPaletteSymbol", None) or shiny_symbol},
    .iconSprite = {gv("iconSymbol", None) or icon_symbol},
    .iconPalIndex = 1,
    {footprint_macro},

    // Species metadata
    .speciesName = _("{s.get('speciesName', '')}"),
    .cryId = {gv("cryId", "CRY_BULBASAUR")},
    .categoryName = _("{gv('categoryName', None) or 'Pokémon'}"),
    .height = {gv("height", 10)},
    .weight = {gv("weight", 250)},
    .description = COMPOUND_STRING(
{desc_lines}
    ),
    .pokemonScale = 256,
    .pokemonOffset = 0,
    .trainerScale = 256,
    .trainerOffset = 0,
{flags_str + chr(10) if flags_str else ""}
    // Learnsets
    .levelUpLearnset = {learnset_symbol},
    .teachableLearnset = {teachable_symbol},
    .evolutions = {evo_str},
}},

// ---- 4. src/data/graphics/pokemon.h (register graphics) ----
const u32 {gv("frontPicSymbol", None) or symbol}[] = INCGFX_U32("graphics/pokemon/{folder}/anim_front.png", ".4bpp.lz");
const u32 {gv("backPicSymbol", None) or back_symbol}[] = INCGFX_U32("graphics/pokemon/{folder}/back.png", ".4bpp.lz");
const u16 {gv("paletteSymbol", None) or palette_symbol}[] = INCGFX_U16("graphics/pokemon/{folder}/normal.pal", ".gbapal");
const u16 {gv("shinyPaletteSymbol", None) or shiny_symbol}[] = INCGFX_U16("graphics/pokemon/{folder}/shiny.pal", ".gbapal");
const u8 {gv("iconSymbol", None) or icon_symbol}[] = INCGFX_U8("graphics/pokemon/{folder}/icon.png", ".4bpp");
const u8 gMonFootprint_{pascal}[] = INCGFX_U8("graphics/pokemon/{folder}/footprint.png", ".1bpp");

// ---- 5. src/data/pokemon/level_up_learnsets/gen_9.h ----
static const struct LevelUpMove {learnset_symbol}[] = {{
{learnset_str}
    LEVEL_UP_MOVE(0, MOVE_UNAVAILABLE),
}};

// ---- 6. src/data/pokemon/teachable_learnsets.h ----
static const u16 {teachable_symbol}[] = {{
    MOVE_TACKLE, // TODO: add TM/HM/tutor moves
    MOVE_UNAVAILABLE,
}};

// ---- 7. src/data/pokemon/pokedex_orders.h ----
// (insert {"NATIONAL_DEX_" + bare if national_dex else "// —"} in alphabetical/weight/height arrays)

// ---- 8. graphics/pokemon/{folder}/ (asset folder) ----
// Required files: anim_front.png, back.png, normal.pal, shiny.pal, icon.png, footprint.png
"""


# ---------------------------------------------------------------------------
# Move code generator
# ---------------------------------------------------------------------------


def generate_move_code(m: Dict[str, Any]) -> str:
    m_flags: List[str] = list(m.get("flags") or [])
    flags = " | ".join(m_flags) if m_flags else "MOVE_FLAG_MAKES_CONTACT"
    desc = _esc(m.get("description"))
    battle_script = m.get("battleScript") or (
        "BattleScript_" + m["constantName"].replace("MOVE_", "") + "::"
    )
    pascal = to_pascal_case(m["constantName"].replace("MOVE_", ""))
    return f"""// ============================================================
// {m["constantName"]} ({m.get("name", "")})
// Generated by PokeForge
// ============================================================

// ---- 1. include/constants/moves.h ----
#define {m["constantName"]} {m.get("moveId", 0)}

// ---- 2. src/data/battle_moves.h (gBattleMoves[] entry) ----
[{m["constantName"]}] =
{{
    .name = COMPOUND_STRING("{m.get('name', '')}"),
    .description = COMPOUND_STRING(
        "{desc}"
    ),
    .effect = {m.get("effect", "EFFECT_HIT")},
    .power = {m.get("power", 40)},
    .type = {m.get("type", "TYPE_NORMAL")},
    .accuracy = {m.get("accuracy", 100)},
    .pp = {m.get("pp", 35)},
    .priority = {m.get("priority", 0)},
    .category = {m.get("category", "CATEGORY_PHYSICAL")},
    .target = {m.get("target", "MOVE_TARGET_SELECTED")},
    .critStage = {m.get("critStage", 0)},
    .flags = {flags},
}},

// ---- 3. data/battle_scripts_1.s (battle script) ----
{battle_script}
    attackcanceler
    accuracycheck BattleScript_MoveMissed, {m.get("type", "TYPE_NORMAL")}
    attackstring
    ppreduce
    critcalc
    damagecalc
    typecalc
    adjustdamage
    attackanimation
    waitmessage B_WAIT_TIME_LONG
    tryfaintmon
    movesequence
    end2
BattleScript_MoveMissed::
    attackstring
    ppreduce
    pause B_WAIT_TIME_LONG
    end2

// ---- 4. include/battle_scripts.h (declare the label) ----
extern const u8 BattleScript_{pascal}[];
"""


# ---------------------------------------------------------------------------
# Type code generator
# ---------------------------------------------------------------------------


def generate_type_code(t: Dict[str, Any], all_types: List[str]) -> str:
    bare = t["constantName"].replace("TYPE_", "")
    offensive = t.get("offensiveMatrix") or {}
    defensive = t.get("defensiveMatrix") or {}
    offensive_rows = "\n".join(
        "    [TYPE_%s][%s] = %s," % (bare, deft, offensive.get(deft, 1))
        for deft in all_types
    )
    defensive_rows = "\n".join(
        "    [%s][TYPE_%s] = %s," % (atkt, bare, defensive.get(atkt, 1))
        for atkt in all_types
    )
    return f"""// ============================================================
// {t["constantName"]} ({t.get("name", "")})
// Generated by PokeForge
// ============================================================

// ---- 1. include/constants/types.h ----
#define {t["constantName"]} {t.get("typeId", 0)}
#define NUMBER_OF_TYPES ({t.get("typeId", 0)} + 1)

// ---- 2. src/data/type_effectiveness.h (extend chart) ----
// Offensive row (what {t.get('name', '')} deals to other types):
{offensive_rows}

// Defensive column (what {t.get('name', '')} takes from other types):
{defensive_rows}

// ---- 3. (Optional) Update display name in src/data/types.c ----
// gTypeNames[TYPE_{bare}] = COMPOUND_STRING("{t.get('name', '')}");

// ---- 4. (Optional) Add type icon + battle animation ----
// See data/battle_anim_scripts.s and graphics/types/
"""


# ---------------------------------------------------------------------------
# Ability code generator
# ---------------------------------------------------------------------------


def generate_ability_code(a: Dict[str, Any]) -> str:
    desc = _esc(a.get("description"))
    effect_flags: List[str] = list(a.get("effectFlags") or [])
    script = a.get("battleScript") or (
        "// TODO: implement %s behavior in battle_main.c or battle_abilities.c"
        % a.get("name", "")
    )
    flags_section = (
        "\n".join("// " + f for f in effect_flags) if effect_flags else "// (no flags)"
    )
    return f"""// ============================================================
// {a["constantName"]} ({a.get("name", "")})
// Generated by PokeForge
// ============================================================

// ---- 1. include/constants/abilities.h ----
#define {a["constantName"]} {a.get("abilityId", 0)}
#define ABILITIES_COUNT ({a.get("abilityId", 0)} + 1)

// ---- 2. src/data/text/abilities.h (name + description) ----
[{a["constantName"]}] =
{{
    .name = COMPOUND_STRING("{a.get('name', '')}"),
    .description = COMPOUND_STRING(
        "{desc}"
    ),
}},

// ---- 3. Battle logic (add to src/data/battle_scripts/ and battle_*.c) ----
{script}

// ---- 4. Effect flags ----
{flags_section}

// ---- 5. include/constants/ability_constants.h (if needed) ----
// extern const u16 {a['constantName'].replace('ABILITY_', '')}_AbilityFlag;
"""


# ---------------------------------------------------------------------------
# Item code generator
# ---------------------------------------------------------------------------


def generate_item_code(i: Dict[str, Any]) -> str:
    desc = _esc(i.get("description"))
    is_tm = bool(i.get("isTM"))
    return f"""// ============================================================
// {i["constantName"]} ({i.get("name", "")})
// Generated by PokeForge
// ============================================================

// ---- 1. include/constants/items.h ----
#define {i["constantName"]} {i.get("itemId", 0)}
#define ITEMS_COUNT ({i.get("itemId", 0)} + 1)

// ---- 2. src/data/items.h (gItems[] entry) ----
[{i["constantName"]}] =
{{
    .name = COMPOUND_STRING("{i.get('name', '')}"),
    .itemId = {i.get("itemId", 0)},
    .price = {i.get("price", 0)},
    .pocket = {i.get("pocket", "POCKET_ITEMS")},
    .type = {i.get("effect", "ITEM_EFFECT_NONE")},
    .fieldUseFunc = ItemFieldUse_{i.get("effect", "ITEM_EFFECT_NONE")},
    .battleUsage = {"ITEM_BATTLE_USAGE_TM" if is_tm else "0"},
    .battleUseFunc = ItemBattleUse_{i.get("effect", "ITEM_EFFECT_NONE")},
    .secondaryId = 0,
    .holdEffect = {i.get("holdEffect", "HOLD_EFFECT_NONE")},
    .flingPower = {i.get("flingPower", 0)},
    .importance = {i.get("importance", 0)},
    .description = COMPOUND_STRING(
        "{desc}"
    ),
}},

// ---- 3. TM/HM linkage (if TM) ----
{"// TM learns move: " + str(i.get("tmMoveConstant")) if is_tm else "// (not a TM)"}

// ---- 4. graphics/items/{i["constantName"].lower().replace("item_", "")}.png ----
// (place icon here, register via src/data/graphics/items.h with INCGFX_U8)
"""


# ---------------------------------------------------------------------------
# Status condition code generator
# ---------------------------------------------------------------------------


def generate_status_code(s: Dict[str, Any]) -> str:
    desc = _esc(s.get("description"))
    script = s.get("battleScript") or (
        "BattleScript_%sApply::\n    // TODO: implement %s tick-down / effect\n    end2"
        % (s["constantName"], s.get("name", ""))
    )
    return f"""// ============================================================
// {s["constantName"]} ({s.get("name", "")})
// Generated by PokeForge
// ============================================================

// ---- 1. include/constants/battle.h ----
#define {s["constantName"]} {s.get("statusId", 0)}

// ---- 2. (if non-volatile) extend STATUS1/STATUS2 bitmasks ----
{"// volatile status: add to STATUS2_*" if s.get("isVolatile", True) else "// non-volatile status: add to STATUS1_*"}

// ---- 3. Battle scripts (data/battle_scripts_1.s) ----
{script}

// ---- 4. Battle logic ----
// Update src/battle_util.c, src/battle_script_commands.c to handle {s.get('name', '')}.
// Add icon/animation in data/battle_anim_scripts.s.

// ---- 5. Description text ----
const u8 {s["constantName"]}_Description[] = _("{desc}");
"""


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


@dataclass
class ValidationIssue:
    severity: str  # "error" | "warning"
    message: str


def validate_constant_name(name: str, prefix: str) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    if not name.startswith(prefix):
        issues.append(
            ValidationIssue("error", 'Constant must start with "%s"' % prefix)
        )
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name or ""):
        issues.append(
            ValidationIssue("error", "Constant must be UPPER_SNAKE_CASE (A-Z, 0-9, _)")
        )
    if len(name or "") > 41:
        issues.append(
            ValidationIssue("error", "Constant name must be <= 41 characters")
        )
    if len(name or "") < len(prefix) + 2:
        issues.append(ValidationIssue("warning", "Constant name is very short"))
    return issues


def validate_species(
    s: Dict[str, Any],
    known_types: List[str],
    known_abilities: List[str],
    known_moves: List[str],
) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(s.get("constantName", ""), "SPECIES_"))

    species_id = s.get("speciesId", 0)
    if species_id < 0 or species_id > 65535:
        issues.append(ValidationIssue("error", "Species ID must be 0-65535"))

    stat_bounds = [
        ("baseHP", 1, 255), ("baseAttack", 1, 255), ("baseDefense", 1, 255),
        ("baseSpeed", 1, 255), ("baseSpAttack", 1, 255), ("baseSpDefense", 1, 255),
    ]
    for key, lo, hi in stat_bounds:
        v = s.get(key, 50)
        if v < lo or v > hi:
            issues.append(ValidationIssue("error", "%s must be %d-%d" % (key, lo, hi)))

    for key, label in [
        ("catchRate", "Catch rate"), ("expYield", "EXP yield"),
        ("genderRatio", "Gender ratio"), ("eggCycles", "Egg cycles"),
        ("friendship", "Friendship"),
    ]:
        v = s.get(key, 0)
        if v < 0 or v > 255:
            issues.append(ValidationIssue("error", "%s must be 0-255" % label))

    s_types: List[str] = list(s.get("types") or [])
    if len(s_types) == 0:
        issues.append(ValidationIssue("error", "Species must have at least 1 type"))
    if len(s_types) > 2:
        issues.append(ValidationIssue("error", "Species can have at most 2 types"))
    for t in s_types:
        if t not in known_types and not any(pt["constant"] == t for pt in POKEMON_TYPES):
            issues.append(ValidationIssue("error", "Unknown type: %s" % t))

    s_abilities: List[str] = list(s.get("abilities") or [])
    if len(s_abilities) == 0 or len(s_abilities) > 3:
        issues.append(ValidationIssue("error", "Species must have 1-3 abilities"))
    for a in s_abilities:
        if a not in known_abilities and a != "ABILITY_NONE":
            issues.append(ValidationIssue("error", "Unknown ability: %s" % a))

    if s.get("growthRate") not in GROWTH_RATES:
        issues.append(
            ValidationIssue("error", "Unknown growth rate: %s" % s.get("growthRate"))
        )
    s_eggs: List[str] = list(s.get("eggGroups") or [])
    if len(s_eggs) == 0 or len(s_eggs) > 2:
        issues.append(ValidationIssue("error", "Must have 1-2 egg groups"))
    for eg in s_eggs:
        if eg not in EGG_GROUPS:
            issues.append(ValidationIssue("error", "Unknown egg group: %s" % eg))
    if s.get("bodyColor") not in BODY_COLORS:
        issues.append(
            ValidationIssue("error", "Unknown body color: %s" % s.get("bodyColor"))
        )
    if s.get("cryId") not in CRY_IDS:
        issues.append(
            ValidationIssue("warning", "Cry %s not in known list (may still be valid)" % s.get("cryId"))
        )
    if s.get("frontAnimId") not in FRONT_ANIM_IDS:
        issues.append(ValidationIssue("warning", "Unknown frontAnimId: %s" % s.get("frontAnimId")))
    if s.get("backAnimId") not in BACK_ANIM_IDS:
        issues.append(ValidationIssue("warning", "Unknown backAnimId: %s" % s.get("backAnimId")))

    name = s.get("speciesName") or ""
    if len(name) == 0:
        issues.append(ValidationIssue("error", "Species name is required"))
    if len(name) > 11:
        issues.append(ValidationIssue("warning", "Species name > 11 chars may overflow battle UI"))
    if (s.get("height") or 0) <= 0:
        issues.append(ValidationIssue("warning", "Height should be > 0 (decimetres)"))
    if (s.get("weight") or 0) <= 0:
        issues.append(ValidationIssue("warning", "Weight should be > 0 (hectograms)"))

    desc = s.get("description") or ""
    if len(desc) < 10:
        issues.append(ValidationIssue("warning", "Description is short or missing"))

    return issues


def validate_move(m: Dict[str, Any], known_types: List[str]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(m.get("constantName", ""), "MOVE_"))
    if m.get("moveId", 0) < 0 or m.get("moveId", 0) > 65535:
        issues.append(ValidationIssue("error", "Move ID must be 0-65535"))
    if m.get("power", 0) < 0 or m.get("power", 0) > 255:
        issues.append(ValidationIssue("error", "Power must be 0-255"))
    if m.get("accuracy", 0) < 0 or m.get("accuracy", 0) > 100:
        issues.append(ValidationIssue("error", "Accuracy must be 0-100"))
    if m.get("pp", 0) < 1 or m.get("pp", 0) > 40:
        issues.append(ValidationIssue("warning", "PP is typically 1-40"))
    if m.get("priority", 0) < -7 or m.get("priority", 0) > 5:
        issues.append(ValidationIssue("error", "Priority must be -7...+5"))
    if m.get("critStage", 0) < 0 or m.get("critStage", 0) > 24:
        issues.append(ValidationIssue("error", "Crit stage must be 0-24"))

    if not any(t["constant"] == m.get("type") for t in POKEMON_TYPES) and m.get("type") not in known_types:
        issues.append(ValidationIssue("error", "Unknown type: %s" % m.get("type")))
    if not any(e["constant"] == m.get("effect") for e in MOVE_EFFECTS):
        issues.append(ValidationIssue("warning", "Effect %s may be unknown" % m.get("effect")))
    if not any(c["constant"] == m.get("category") for c in MOVE_CATEGORIES):
        issues.append(ValidationIssue("error", "Unknown category: %s" % m.get("category")))
    if not any(t["constant"] == m.get("target") for t in MOVE_TARGETS):
        issues.append(ValidationIssue("error", "Unknown target: %s" % m.get("target")))

    name = m.get("name") or ""
    if not name:
        issues.append(ValidationIssue("error", "Move name is required"))
    if len(name) > 12:
        issues.append(ValidationIssue("warning", "Move name > 12 chars may overflow battle UI"))
    if m.get("category") == "CATEGORY_STATUS" and m.get("power", 0) != 0:
        issues.append(ValidationIssue("warning", "Status moves usually have power 0"))
    if m.get("category") != "CATEGORY_STATUS" and m.get("power", 0) == 0:
        issues.append(ValidationIssue("warning", "Damaging move with 0 power"))

    return issues


def validate_type(t: Dict[str, Any], known_types: List[str]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(t.get("constantName", ""), "TYPE_"))
    if t.get("typeId", 0) < 0 or t.get("typeId", 0) > 255:
        issues.append(ValidationIssue("error", "Type ID must be 0-255"))
    if not t.get("name"):
        issues.append(ValidationIssue("error", "Type name is required"))

    all_types = [pt["constant"] for pt in POKEMON_TYPES] + list(known_types)
    valid_mults = [0, 0.25, 0.5, 1, 2, 4]
    for atk, mult in (t.get("offensiveMatrix") or {}).items():
        if atk not in all_types and atk != t.get("constantName"):
            issues.append(ValidationIssue("warning", "Offensive matrix references unknown type: %s" % atk))
        if float(mult) not in valid_mults:
            issues.append(ValidationIssue("warning", "Offensive mult for %s is unusual: %s" % (atk, mult)))
    for atk, mult in (t.get("defensiveMatrix") or {}).items():
        if atk not in all_types and atk != t.get("constantName"):
            issues.append(ValidationIssue("warning", "Defensive matrix references unknown type: %s" % atk))
        if float(mult) not in valid_mults:
            issues.append(ValidationIssue("warning", "Defensive mult for %s is unusual: %s" % (atk, mult)))

    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", t.get("colorHex") or ""):
        issues.append(ValidationIssue("warning", "colorHex should be #RRGGBB"))
    return issues


def validate_ability(a: Dict[str, Any], known_abilities: List[str]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(a.get("constantName", ""), "ABILITY_"))
    if a.get("abilityId", 0) < 0 or a.get("abilityId", 0) > 65535:
        issues.append(ValidationIssue("error", "Ability ID must be 0-65535"))
    if not a.get("name"):
        issues.append(ValidationIssue("error", "Ability name is required"))
    desc = a.get("description") or ""
    if len(desc) < 5:
        issues.append(ValidationIssue("warning", "Description is short/missing"))
    return issues


def validate_item(i: Dict[str, Any]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(i.get("constantName", ""), "ITEM_"))
    if i.get("itemId", 0) < 0 or i.get("itemId", 0) > 65535:
        issues.append(ValidationIssue("error", "Item ID must be 0-65535"))
    if not i.get("name"):
        issues.append(ValidationIssue("error", "Item name is required"))
    if i.get("price", 0) < 0:
        issues.append(ValidationIssue("error", "Price cannot be negative"))
    if i.get("isTM") and not i.get("tmMoveConstant"):
        issues.append(ValidationIssue("error", "TM items must specify tmMoveConstant"))
    if i.get("flingPower", 0) < 0 or i.get("flingPower", 0) > 255:
        issues.append(ValidationIssue("error", "Fling power must be 0-255"))
    return issues


def validate_status(s: Dict[str, Any]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    issues.extend(validate_constant_name(s.get("constantName", ""), "STATUS_"))
    if s.get("statusId", 0) < 0 or s.get("statusId", 0) > 65535:
        issues.append(ValidationIssue("error", "Status ID must be 0-65535"))
    if not s.get("name"):
        issues.append(ValidationIssue("error", "Status name is required"))
    if s.get("category") not in ("volatile", "non_volatile", "field"):
        issues.append(ValidationIssue("error", "Unknown status category: %s" % s.get("category")))
    return issues


# ---------------------------------------------------------------------------
# Change-plan markdown generator
# ---------------------------------------------------------------------------


@dataclass
class ChangeStep:
    target_file: str
    action: str  # insert | replace | delete | create_folder
    reason: str
    risk_level: str  # low | medium | high
    warnings: List[str] = field(default_factory=list)


@dataclass
class ChangePlan:
    mode: str  # add | edit | delete
    entity_type: str
    entity_constant: str
    steps: List[ChangeStep] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    generated_code: str = ""
    is_blocked: bool = False


def plan_to_markdown(p: ChangePlan) -> str:
    lines: List[str] = []
    lines.append("# Change Plan")
    lines.append("")
    lines.append("- **Mode:** `%s`" % p.mode)
    lines.append("- **Entity type:** `%s`" % p.entity_type)
    lines.append("- **Entity constant:** `%s`" % p.entity_constant)
    lines.append("- **Blocked:** `%s`" % ("YES" if p.is_blocked else "no"))
    lines.append("- **Steps:** %d" % len(p.steps))
    lines.append("")
    if p.errors:
        lines.append("## Errors (apply blocked)")
        for e in p.errors:
            lines.append("- %s" % e)
        lines.append("")
    if p.warnings:
        lines.append("## Warnings")
        for w in p.warnings:
            lines.append("- %s" % w)
        lines.append("")
    if p.steps:
        lines.append("## Steps")
        for i, s in enumerate(p.steps):
            lines.append("### %d. `%s` — `%s`" % (i + 1, s.action, s.target_file))
            lines.append("- **Reason:** %s" % s.reason)
            lines.append("- **Risk:** `%s`" % s.risk_level)
            if s.warnings:
                for w in s.warnings:
                    lines.append("  - %s" % w)
            lines.append("")
    if p.generated_code:
        lines.append("## Generated code (preview)")
        lines.append("```c")
        lines.append(p.generated_code)
        lines.append("```")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Wild encounters code generator (mirrors src/data/wild_encounters.json)
# ---------------------------------------------------------------------------


def generate_encounters_code(encounters: List[Dict[str, Any]]) -> str:
    if len(encounters) == 0:
        return "// No wild encounters defined yet."
    by_map: Dict[str, List[Dict[str, Any]]] = {}
    for e in encounters:
        by_map.setdefault(e["mapLabel"], []).append(e)
    lines = [
        "// ============================================================",
        "// Wild encounters (paste into src/data/wild_encounters.json)",
        "// Generated by PokeForge",
        "// ============================================================",
        "{",
    ]
    first_map = True
    for map_label, encs in by_map.items():
        if not first_map:
            lines.append(",")
        first_map = False
        lines.append('  "%s": {' % map_label)
        lines.append('    "label": "%s",' % encs[0]["location"])
        by_method: Dict[str, List[Dict[str, Any]]] = {}
        for e in encs:
            by_method.setdefault(e["method"], []).append(e)
        first_method = True
        for method, m_encs in by_method.items():
            if not first_method:
                lines.append(",")
            first_method = False
            lines.append('    "%s_mn": {' % method)
            lines.append('      "encounter_rate": %s,' % m_encs[0]["encounterRate"])
            lines.append('      "mons": [')
            for i, e in enumerate(m_encs):
                comma = "," if i < len(m_encs) - 1 else ""
                held = (
                    ',\n            "held_item": "%s"' % e["heldItemConstant"]
                    if e.get("heldItemConstant")
                    else ""
                )
                form = (
                    ",\n            \"form\": %s" % e["formId"]
                    if e.get("formId") is not None
                    else ""
                )
                lines.append("        {")
                lines.append('          "min_level": %s,' % e["minLevel"])
                lines.append('          "max_level": %s,' % e["maxLevel"])
                lines.append('          "species": "%s"%s%s' % (e["speciesConstant"], held, form))
                lines.append("        }%s" % comma)
            lines.append("      ]")
            lines.append("    }")
        lines.append("  }")
    lines.append("}")
    return "\n".join(lines)


def validate_encounter(e: Dict[str, Any], known_species: List[str]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    map_label = e.get("mapLabel") or ""
    species = e.get("speciesConstant") or ""
    if not map_label.startswith("MAP_"):
        issues.append(ValidationIssue("warning", "Map label should start with MAP_"))
    if not species.startswith("SPECIES_"):
        issues.append(ValidationIssue("error", "speciesConstant must start with SPECIES_"))
    if species not in known_species and not species.startswith("SPECIES_"):
        issues.append(ValidationIssue("warning", "Species %s may not exist" % species))
    if e.get("minLevel", 0) < 1 or e.get("minLevel", 0) > 100:
        issues.append(ValidationIssue("error", "minLevel must be 1-100"))
    if e.get("maxLevel", 0) < 1 or e.get("maxLevel", 0) > 100:
        issues.append(ValidationIssue("error", "maxLevel must be 1-100"))
    if e.get("minLevel", 0) > e.get("maxLevel", 0):
        issues.append(ValidationIssue("error", "minLevel cannot exceed maxLevel"))
    if e.get("encounterRate", 0) < 0 or e.get("encounterRate", 0) > 100:
        issues.append(ValidationIssue("error", "encounterRate must be 0-100"))
    valid_methods = ["grass", "water", "rock_smash", "fishing_old", "fishing_good", "fishing_super"]
    if e.get("method") not in valid_methods:
        issues.append(ValidationIssue("error", "Unknown method: %s" % e.get("method")))
    return issues


# ---------------------------------------------------------------------------
# Trainer code generator (mirrors src/data/trainers.json)
# ---------------------------------------------------------------------------


def generate_trainer_code(t: Dict[str, Any]) -> str:
    party = t.get("party") or []
    if party:
        party_str = "\n".join(_party_member_str(p, i, len(party)) for i, p in enumerate(party))
    else:
        party_str = "          // empty party"

    items = t.get("items") or []
    if items:
        items_str = "\n".join('      "%s"' % i for i in items)
    else:
        items_str = "      // no items"

    ai_flags = t.get("aiFlags") or []
    if ai_flags:
        ai_flags_str = "\n".join('      "%s"' % f for f in ai_flags)
    else:
        ai_flags_str = '      "AI_FLAG_CHECK_BAD_MOVE"'

    intro = _esc(t.get("introText"))
    defeat = _esc(t.get("defeatText"))
    rematch = _esc(t.get("rematchDefeatText"))
    party_size = t.get("partySize") or len(party)

    return f"""// ============================================================
// Trainer: {t.get("trainerName", "")} ({t.get("trainerClass", "")})
// Generated by PokeForge — paste into src/data/trainers.json
// ============================================================
{{
  "trainer_class": "{t.get("trainerClass", "")}",
  "name": "{t.get("trainerName", "")}",
  "party_size": {party_size},
  "party_type": "{"Double" if t.get("doubleBattle") else "Single"}",
  "ai_flags": [
{ai_flags_str}
  ],
  "items": [
{items_str}
  ],
  "intro": "{intro}",
  "defeat": "{defeat}",
  "rematch_defeat": "{rematch}",
  "rematch_num": {t.get("rematchNum", 0)},
  "party": [
{party_str}
  ]
}}"""


def _party_member_str(p: Dict[str, Any], i: int, total: int) -> str:
    moves = (p.get("moves") or [])[:4]
    if not moves:
        moves = ["MOVE_NONE", "MOVE_NONE", "MOVE_NONE", "MOVE_NONE"]
    moves_str = ",\n".join('              "%s"' % m for m in moves)
    extras = ""
    if p.get("abilityConstant"):
        extras += '\n            "ability": "%s",' % p["abilityConstant"]
    if p.get("heldItemConstant"):
        extras += '\n            "held_item": "%s",' % p["heldItemConstant"]
    extras += '\n            "species": "%s",' % p.get("speciesConstant", "")
    extras += '\n            "nature": "%s",' % (p.get("natureConstant") or "NATURE_HARDY")
    if p.get("gender"):
        extras += '\n            "gender": "%s",' % p["gender"]
    if p.get("isShiny"):
        extras += '\n            "is_shiny": true,'
    if p.get("ballConstant"):
        extras += '\n            "ball": "%s",' % p["ballConstant"]
    if p.get("formId") is not None:
        extras += '\n            "form": %s,' % p["formId"]
    comma = "," if i < total - 1 else ""
    return (
        "          {\n"
        '            "iv": %s,\n'
        '            "level": %s,%s\n'
        '            "moves": [\n'
        "%s\n"
        "            ]\n"
        "          }%s" % (p.get("iv", 0), p.get("level", 50), extras, moves_str, comma)
    )


def validate_trainer(t: Dict[str, Any], known_species: List[str], known_moves: List[str]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    if not t.get("trainerName"):
        issues.append(ValidationIssue("error", "Trainer name is required"))
    trainer_class = t.get("trainerClass") or ""
    if not trainer_class.startswith("TRAINER_CLASS_"):
        issues.append(ValidationIssue("warning", "Trainer class should start with TRAINER_CLASS_"))
    party = t.get("party") or []
    if len(party) == 0:
        issues.append(ValidationIssue("warning", "Party is empty"))
    if len(party) > 6:
        issues.append(ValidationIssue("error", "Party cannot exceed 6 Pokémon"))
    for i, p in enumerate(party):
        species = p.get("speciesConstant") or ""
        if not species.startswith("SPECIES_"):
            issues.append(ValidationIssue("error", "Party member %d: species must start with SPECIES_" % (i + 1)))
        elif species not in known_species:
            issues.append(ValidationIssue("warning", "Party member %d: %s may not exist" % (i + 1, species)))
        if p.get("level", 0) < 1 or p.get("level", 0) > 100:
            issues.append(ValidationIssue("error", "Party member %d: level must be 1-100" % (i + 1)))
        if p.get("iv", 0) < 0 or p.get("iv", 0) > 31:
            issues.append(ValidationIssue("error", "Party member %d: IV must be 0-31" % (i + 1)))
        if len(p.get("moves") or []) > 4:
            issues.append(ValidationIssue("error", "Party member %d: max 4 moves" % (i + 1)))
    return issues
