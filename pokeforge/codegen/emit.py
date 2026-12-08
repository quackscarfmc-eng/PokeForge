# PokeForge — C source emitters for pokeemerald-expansion
# (split out of codegen.py; see the package docstring there)

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from ..constants import (
    BACK_ANIM_IDS,
    BODY_COLORS,
    CRY_IDS,
    EGG_GROUPS,
    FRONT_ANIM_IDS,
    GROWTH_RATES,
    MOVE_CATEGORIES,
    MOVE_EFFECTS,
    MOVE_TARGETS,
    POKEMON_TYPES,
    WILD_MAP_BASE_LABELS,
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


def _esc(text: Optional[str]) -> str:
    return (text or "").replace('"', '\\"')


def _get(data: Dict[str, Any], key: str, default: Any = None) -> Any:
    v = data.get(key, default)
    if v is None:
        return default
    return v


def _c_text_lines(text: str, width: int = 32) -> str:
    """Wrap free text into C string literal lines ('...\\n" "...\\n')."""
    words = (text or "").split()
    lines: List[str] = []
    cur = ""
    for w in words:
        if len((cur + " " + w).strip()) > width and cur:
            lines.append(cur.strip())
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur.strip())
    if not lines:
        lines = ["..."]
    return "\n".join('"%s\\n"' % _esc(line) for line in lines)


# ---------------------------------------------------------------------------
# Graphics templates — custom species reuse an existing mon's sprites until
# real art is added, which keeps the base compiling with zero new assets.
# Values mirror the template species' entry (modern, non-GBA style sizes).
# ---------------------------------------------------------------------------

GRAPHICS_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Mudkip": {
        "front_pic": "gMonFrontPic_Mudkip", "front_w": 40, "front_h": 40, "front_y": 13,
        "back_pic": "gMonBackPic_Mudkip", "back_w": 48, "back_h": 48, "back_y": 10,
        "palette": "gMonPalette_Mudkip", "shiny_palette": "gMonShinyPalette_Mudkip",
        "icon": "gMonIcon_Mudkip", "icon_pal_index": 0, "footprint": "Mudkip",
        "front_anim": "ANIM_CIRCULAR_STRETCH_TWICE", "back_anim": "BACK_ANIM_H_SLIDE",
    },
    "Charmander": {
        "front_pic": "gMonFrontPic_Charmander", "front_w": 48, "front_h": 48, "front_y": 10,
        "back_pic": "gMonBackPic_Charmander", "back_w": 48, "back_h": 48, "back_y": 9,
        "palette": "gMonPalette_Charmander", "shiny_palette": "gMonShinyPalette_Charmander",
        "icon": "gMonIcon_Charmander", "icon_pal_index": 0, "footprint": "Charmander",
        "front_anim": "ANIM_V_JUMPS_SMALL", "back_anim": "BACK_ANIM_CONCAVE_ARC_SMALL",
    },
    "Staryu": {
        "front_pic": "gMonFrontPic_Staryu", "front_w": 40, "front_h": 48, "front_y": 11,
        "back_pic": "gMonBackPic_Staryu", "back_w": 56, "back_h": 56, "back_y": 6,
        "palette": "gMonPalette_Staryu", "shiny_palette": "gMonShinyPalette_Staryu",
        "icon": "gMonIcon_Staryu", "icon_pal_index": 2, "footprint": "Staryu",
        "front_anim": "ANIM_TWIST_TWICE", "back_anim": "BACK_ANIM_DIP_RIGHT_SIDE",
    },
    "Mew": {
        "front_pic": "gMonFrontPic_Mew", "front_w": 64, "front_h": 64, "front_y": 0,
        "back_pic": "gMonBackPic_Mew", "back_w": 64, "back_h": 64, "back_y": 0,
        "palette": "gMonPalette_Mew", "shiny_palette": "gMonShinyPalette_Mew",
        "icon": "gMonIcon_Mew", "icon_pal_index": 0, "footprint": "Mew",
        "front_anim": "ANIM_CIRCULAR_VIBRATE", "back_anim": "BACK_ANIM_NONE",
    },
    "Abra": {
        "front_pic": "gMonFrontPic_Abra", "front_w": 48, "front_h": 48, "front_y": 9,
        "back_pic": "gMonBackPic_Abra", "back_w": 48, "back_h": 48, "back_y": 5,
        "palette": "gMonPalette_Abra", "shiny_palette": "gMonShinyPalette_Abra",
        "icon": "gMonIcon_Abra", "icon_pal_index": 0, "footprint": "Abra",
        "front_anim": "ANIM_H_DIP", "back_anim": "BACK_ANIM_H_VIBRATE",
    },
}

DEFAULT_GFX_TEMPLATE = "Mudkip"


def resolve_gfx(s: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve graphics values for a species dict (camelCase keys). When the
    species reuses a known template mon's front pic, the template's
    coordinates and palette indexes are inherited; anything the species sets
    explicitly wins. Falls back to the default template otherwise.

    F1.1 sprite import: when a species has its own imported art, the
    frontPicSymbol/backPicSymbol/paletteSymbol/iconSymbol fields point at
    the custom gMon* symbols (with matching widths/heights), and iconPalIndex
    selects the imported icon palette appended to gMonIconPalettes."""
    tpl = None
    fp = _get(s, "frontPicSymbol")
    if fp:
        for candidate in GRAPHICS_TEMPLATES.values():
            if candidate["front_pic"] == fp:
                tpl = candidate
                break
    if tpl is None:
        tpl = GRAPHICS_TEMPLATES[DEFAULT_GFX_TEMPLATE]
    out = dict(tpl)
    if _get(s, "frontPicSymbol"):
        out["front_pic"] = _get(s, "frontPicSymbol")
    if _get(s, "backPicSymbol"):
        out["back_pic"] = _get(s, "backPicSymbol")
    if _get(s, "paletteSymbol"):
        out["palette"] = _get(s, "paletteSymbol")
    if _get(s, "shinyPaletteSymbol"):
        out["shiny_palette"] = _get(s, "shinyPaletteSymbol")
    if _get(s, "iconSymbol"):
        out["icon"] = _get(s, "iconSymbol")
    fp = _get(s, "footprintSymbol")
    if fp:
        out["footprint"] = re.sub(r"^gMonFootprint_", "", fp)
    if _get(s, "frontPicWidth") and _get(s, "frontPicHeight"):
        out["front_w"] = int(_get(s, "frontPicWidth"))
        out["front_h"] = int(_get(s, "frontPicHeight"))
    if _get(s, "backPicWidth") and _get(s, "backPicHeight"):
        out["back_w"] = int(_get(s, "backPicWidth"))
        out["back_h"] = int(_get(s, "backPicHeight"))
    # F1.1: imported icon palette index appended to gMonIconPalettes
    if _get(s, "iconPalIndex") is not None:
        try:
            out["icon_pal_index"] = int(_get(s, "iconPalIndex"))
        except (TypeError, ValueError):
            pass
    return out


# ---------------------------------------------------------------------------
# Species — real SpeciesInfo entry (src/data/pokemon/species_info/…)
# ---------------------------------------------------------------------------


def species_info_entry(s: Dict[str, Any], learnset: List[Dict[str, Any]],
                       evolutions: List[Dict[str, Any]]) -> str:
    """One gSpeciesInfo[] designated initializer in the CURRENT expansion
    format (see e.g. src/data/pokemon/species_info/gen_3_families.h)."""
    constant_name = s["constantName"]

    s_types: List[str] = [t for t in (_get(s, "types", []) or []) if t]
    types = "MON_TYPES(%s)" % ", ".join(s_types[:2]) if s_types else "MON_TYPES(TYPE_NONE)"

    s_eggs: List[str] = [g for g in (_get(s, "eggGroups", []) or []) if g
                         and g != "EGG_GROUP_NONE"]
    if not s_eggs:
        s_eggs = ["EGG_GROUP_NO_EGGS_DISCOVERED"]
    egg_groups = "MON_EGG_GROUPS(%s)" % ", ".join(s_eggs[:2])

    s_abilities: List[str] = list(_get(s, "abilities", []) or [])
    abilities = (s_abilities + ["ABILITY_NONE"] * 3)[:3]

    gender_ratio = int(_get(s, "genderRatio", 127) or 0)
    if gender_ratio >= 255:
        gender_str = "MON_GENDERLESS"
    elif gender_ratio <= 0:
        gender_str = "PERCENT_FEMALE(0)"
    else:
        gender_str = "PERCENT_FEMALE(%g)" % (round(gender_ratio * 100 / 254, 1))

    gfx = resolve_gfx(s)

    evolutions = evolutions or []
    if evolutions:
        evo_parts = []
        for e in evolutions:
            method = e.get("method", "EVO_LEVEL")
            param = str(e.get("param", "1"))
            if method in ("EVO_LEVEL", "EVO_LEVEL_MALE", "EVO_LEVEL_FEMALE",
                          "EVO_FRIENDSHIP", "EVO_FRIENDSHIP_DAY", "EVO_FRIENDSHIP_NIGHT"):
                try:
                    param = str(int(param))
                except ValueError:
                    param = "1"
            evo_parts.append("{%s, %s, %s}" % (method, param, e.get("targetSpecies", "")))
        evo_str = "EVOLUTION(%s)" % ", ".join(evo_parts)
    else:
        evo_str = "EVOLUTION({EVO_NONE})"

    flags: List[str] = [f for f in (_get(s, "flags", []) or [])
                        if re.fullmatch(r"[a-z][a-zA-Z0-9]*", str(f))]
    flags_str = "".join("        .%s = TRUE,\n" % f for f in flags)

    pascal = to_pascal_case(constant_name.replace("SPECIES_", ""))
    learnset_symbol = "s%sLevelUpLearnset" % pascal

    # F1.3 form system: emit the table references when the species has forms
    form_fields = ""
    if _get(s, "formSpeciesIdTable"):
        form_fields += "        .formSpeciesIdTable = %s,\n" % _get(s, "formSpeciesIdTable")
    if _get(s, "formChangeTable"):
        form_fields += "        .formChangeTable = %s,\n" % _get(s, "formChangeTable")

    return f"""    [{constant_name}] =
    {{
        .baseHP        = {_get(s, 'baseHP', 50)},
        .baseAttack    = {_get(s, 'baseAttack', 50)},
        .baseDefense   = {_get(s, 'baseDefense', 50)},
        .baseSpeed     = {_get(s, 'baseSpeed', 50)},
        .baseSpAttack  = {_get(s, 'baseSpAttack', 50)},
        .baseSpDefense = {_get(s, 'baseSpDefense', 50)},
        .types = {types},
        .catchRate = {_get(s, 'catchRate', 45)},
        .expYield = {_get(s, 'expYield', 100)},
        .evYield_HP = {_get(s, 'evYieldHP', 0)},
        .evYield_Attack = {_get(s, 'evYieldAttack', 0)},
        .evYield_Defense = {_get(s, 'evYieldDefense', 0)},
        .evYield_Speed = {_get(s, 'evYieldSpeed', 0)},
        .evYield_SpAttack = {_get(s, 'evYieldSpAttack', 0)},
        .evYield_SpDefense = {_get(s, 'evYieldSpDefense', 0)},
        .genderRatio = {gender_str},
        .eggCycles = {_get(s, 'eggCycles', 20)},
        .friendship = {_get(s, 'friendship', 70)},
        .growthRate = {_get(s, 'growthRate', 'GROWTH_MEDIUM_FAST')},
        .eggGroups = {egg_groups},
        .abilities = {{ {abilities[0]}, {abilities[1]}, {abilities[2]} }},
        .bodyColor = {_get(s, 'bodyColor', 'BODY_COLOR_RED')},
        .speciesName = _("{_esc(_get(s, 'speciesName', ''))}"),
        .cryId = {_get(s, 'cryId', 'CRY_MUDKIP')},
        .natDexNum = NATIONAL_DEX_NONE,
        .categoryName = _("{_esc(_get(s, 'categoryName', '') or 'Pokemon')}"),
        .height = {_get(s, 'height', 10)},
        .weight = {_get(s, 'weight', 250)},
        .description = COMPOUND_STRING(
{_c_text_lines(_get(s, 'description', ''))}
        ),
        .pokemonScale = 256,
        .pokemonOffset = 0,
        .trainerScale = 256,
        .trainerOffset = 0,
{flags_str}        .frontPic = {gfx['front_pic']},
        .frontPicSize = MON_COORDS_SIZE({gfx['front_w']}, {gfx['front_h']}),
        .frontPicYOffset = {gfx['front_y']},
        .frontAnimFrames = ANIM_FRAMES(
            ANIMCMD_FRAME(0, 2),
        ),
        .frontAnimId = {_get(s, 'frontAnimId', gfx['front_anim'])},
        .backPic = {gfx['back_pic']},
        .backPicSize = MON_COORDS_SIZE({gfx['back_w']}, {gfx['back_h']}),
        .backPicYOffset = {gfx['back_y']},
        .backAnimId = {_get(s, 'backAnimId', gfx['back_anim'])},
        .palette = {gfx['palette']},
        .shinyPalette = {gfx['shiny_palette']},
        .iconSprite = {gfx['icon']},
        .iconPalIndex = {gfx['icon_pal_index']},
        FOOTPRINT({gfx['footprint']})
{form_fields}        .levelUpLearnset = {learnset_symbol},
        .teachableLearnset = sNoneTeachableLearnset,
        .eggMoveLearnset = sNoneEggMoveLearnset,
        .evolutions = {evo_str},
    }},"""


def level_up_learnset_array(constant_name: str,
                            learnset: List[Dict[str, Any]]) -> str:
    pascal = to_pascal_case(constant_name.replace("SPECIES_", ""))
    moves = learnset or [{"level": 1, "move_constant": "MOVE_TACKLE"}]
    rows = []
    for m in moves:
        mc = m.get("moveConstant", m.get("move_constant", "MOVE_TACKLE"))
        rows.append("    LEVEL_UP_MOVE(%d, %s)," % (int(m["level"]), mc))
    return ("static const struct LevelUpMove s%sLevelUpLearnset[] = {\n"
            "%s\n    LEVEL_UP_END\n};" % (pascal, "\n".join(rows)))


def generate_species_code(s: Dict[str, Any],
                          learnset: Optional[List[Dict[str, Any]]] = None,
                          evolutions: Optional[List[Dict[str, Any]]] = None) -> str:
    learnset = learnset or []
    evolutions = evolutions or []
    constant_name = s["constantName"]
    entry = species_info_entry(s, learnset, evolutions)
    learnset_code = level_up_learnset_array(constant_name, learnset)
    gfx = resolve_gfx(s)
    return f"""// ============================================================
// {constant_name} ({_get(s, 'speciesName', '')})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/species.h ----
// Add inside the enum, between SPECIES_CUSTOM_START and SPECIES_CUSTOM_END:
{constant_name},

// ---- 2. src/data/pokemon/species_info/custom_pokeforge.h ----
// (registered via #include inside gSpeciesInfo[])
{entry}

// ---- 3. src/data/pokemon/level_up_learnsets/custom_pokeforge.h ----
{learnset_code}

// ---- 4. Teachable / egg moves ----
// .teachableLearnset and .eggMoveLearnset reuse sNone* placeholders.
// To make the species TM-compatible, add an entry for it to
// src/data/pokemon/all_learnables.json (learnset_helpers regenerates
// teachable_learnsets.h at build time).

// ---- 5. Graphics ----
// Reuses {gfx['front_pic'].replace('gMonFrontPic_', '')}'s sprites
// ({gfx['front_pic']}, {gfx['palette']}, ...). Drop-in upgrade: place real
// art in graphics/pokemon/{constant_to_folder(constant_name)}/ and register
// new symbols in src/data/graphics/pokemon.h.
"""


# ---------------------------------------------------------------------------
# Move — real MoveInfo entry (src/data/moves_info.h)
# ---------------------------------------------------------------------------


def _move_anim(m: Dict[str, Any]) -> str:
    anim = _get(m, "battleScript")
    if anim and anim.startswith("gBattleAnimMove_"):
        return anim
    if _get(m, "category") == "DAMAGE_CATEGORY_SPECIAL":
        return "gBattleAnimMove_Swift"
    if _get(m, "category") == "DAMAGE_CATEGORY_STATUS":
        return "gBattleAnimMove_Growl"
    return "gBattleAnimMove_Pound"


def move_info_entry(m: Dict[str, Any]) -> str:
    raw_flags: List[str] = list(m.get("flags") or [])
    # legacy MOVE_FLAG_* names -> real MoveInfo bitfields
    legacy = {
        "MOVE_FLAG_MAKES_CONTACT": "makesContact",
        "MOVE_FLAG_PROTECT_AFFECTED": None,
        "MOVE_FLAG_MAGIC_COAT_AFFECTED": "magicCoatAffected",
        "MOVE_FLAG_SNATCH_AFFECTED": "snatchAffected",
    }
    mapped: List[str] = []
    for f in raw_flags:
        if f in legacy:
            if legacy[f]:
                mapped.append(legacy[f])
        else:
            mapped.append(f)
    flags = sorted({f for f in mapped if re.fullmatch(r"[a-z][a-zA-Z0-9]*", str(f))})
    flags_str = "".join("        .%s = TRUE,\n" % f for f in flags)
    addl = m.get("additionalEffects") or m.get("additional_effects")
    addl_str = ""
    if isinstance(addl, dict) and addl.get("moveEffect"):
        fields = "".join("            .%s = %s,\n" % (k, v)
                          for k, v in addl.items())
        addl_str = ("        .additionalEffects = ADDITIONAL_EFFECTS({\n"
                    + fields + "        }),\n")
    desc = _c_text_lines(m.get("description") or "", 30)
    return f"""    [{m['constantName']}] =
    {{
        .name = COMPOUND_STRING("{_esc(m.get('name', ''))}"),
        .description = COMPOUND_STRING(
{desc}
        ),
        .effect = {_get(m, 'effect', 'EFFECT_HIT')},
        .power = {_get(m, 'power', 40)},
        .type = {_get(m, 'type', 'TYPE_NORMAL')},
        .accuracy = {_get(m, 'accuracy', 100)},
        .pp = {_get(m, 'pp', 35)},
        .target = {_get(m, 'target', 'TARGET_SELECTED')},
        .priority = {_get(m, 'priority', 0)},
        .category = {_get(m, 'category', 'DAMAGE_CATEGORY_PHYSICAL')},
{flags_str}{addl_str}        .battleAnimScript = {_move_anim(m)},
    }},"""


def generate_move_code(m: Dict[str, Any]) -> str:
    entry = move_info_entry(m)
    return f"""// ============================================================
// {m["constantName"]} ({m.get("name", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/moves.h ----
// Add inside the enum, just before MOVES_COUNT_DYNAMAX:
{m["constantName"]},

// ---- 2. src/data/moves_info.h ----
{entry}

// ---- 3. Notes ----
// effect uses an existing battle move effect; for a brand-new effect add
// it to include/constants/battle_move_effects.h and implement it in
// src/battle scripts. battleAnimScript reuses an existing animation.
"""


# ---------------------------------------------------------------------------
# Type — real TypeInfo entry (src/data/types_info.h)
# ---------------------------------------------------------------------------


def type_info_entry(t: Dict[str, Any]) -> str:
    return f"""    [{t['constantName']}] =
    {{
        .name = _("{_esc(t.get('name', ''))}"),
        .generic = _("a {_esc((t.get('name') or '').upper())} move"),
        .palette = 14, // reuses the Psychic type icon palette
        .zMove = MOVE_BREAKNECK_BLITZ,
        .maxMove = MOVE_MAX_STRIKE,
        .teraTypeRGBValue = RGB(18, 14, 31),
        .damageCategory = DAMAGE_CATEGORY_SPECIAL,
        .paletteTMHM = gItemIconPalette_PsychicTMHM,
        .useSecondTypeIconPalette = TRUE,
        .isSpecialCaseType = FALSE,
        .isHiddenPowerType = FALSE,
    }},"""


def generate_type_code(t: Dict[str, Any], all_types: Optional[List[str]] = None) -> str:
    offensive = t.get("offensiveMatrix") or {}
    defensive = t.get("defensiveMatrix") or {}
    off_rows = "\n".join("//   vs %s: x%s" % (k, v) for k, v in sorted(offensive.items()))
    def_rows = "\n".join("//   from %s: x%s" % (k, v) for k, v in sorted(defensive.items()))
    return f"""// ============================================================
// {t["constantName"]} ({t.get("name", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/pokemon.h ----
// Add inside "enum __attribute__((packed)) Type", before NUMBER_OF_MON_TYPES:
{t["constantName"]},

// ---- 2. src/data/types_info.h ----
{type_info_entry(t)}

// ---- 3. src/data/types_info.h — gTypeEffectivenessTable ----
// The apply engine rewrites the whole effectiveness matrix, extending every
// existing row with a new column and appending the offensive row:
{off_rows or '//   (neutral vs everything by default)'}
// Defensive column:
{def_rows or '//   (takes neutral damage by default)'}

// ---- 4. Notes ----
// The type icon reuses palette 14 (Psychic). A dedicated palette can be
// added to the shared type icon sheet later.
"""


# ---------------------------------------------------------------------------
# Ability — real AbilityInfo entry (src/data/abilities.h)
# ---------------------------------------------------------------------------


def ability_entry(a: Dict[str, Any]) -> str:
    return f"""    [{a['constantName']}] =
    {{
        .name = _("{_esc(a.get('name', ''))}"),
        .description = COMPOUND_STRING(
{_c_text_lines(a.get('description') or '', 34)}
        ),
        .aiRating = 5,
    }},"""


def generate_ability_code(a: Dict[str, Any]) -> str:
    return f"""// ============================================================
// {a["constantName"]} ({a.get("name", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/abilities.h ----
// Add inside the enum, just before ABILITIES_COUNT_GEN9:
{a["constantName"]},

// ---- 2. src/data/abilities.h ----
{ability_entry(a)}

// ---- 3. Battle logic ----
// The data entry alone compiles, but the ability does nothing in battle
// until behaviour is implemented (battle scr / ability hooks in
// src/battle_*). See the plan warnings for the manual steps.
"""


# ---------------------------------------------------------------------------
# Item — real ItemInfo entry (src/data/items.h)
# ---------------------------------------------------------------------------


def item_entry(i: Dict[str, Any]) -> str:
    hold = _get(i, "holdEffect", "HOLD_EFFECT_NONE")
    if not str(hold).startswith("HOLD_EFFECT_"):
        hold = "HOLD_EFFECT_NONE"
    return f"""    [{i['constantName']}] =
    {{
        .name = ITEM_NAME("{_esc(i.get('name', ''))}"),
        .price = {_get(i, 'price', 0)},
        .description = COMPOUND_STRING(
{_c_text_lines(i.get('description') or '', 30)}
        ),
        .pocket = {_get(i, 'pocket', 'POCKET_ITEMS')},
        .sortType = ITEM_TYPE_UNCATEGORIZED,
        .type = ITEM_USE_BAG_MENU,
        .fieldUseFunc = ItemUseOutOfBattle_CannotUse,
        .holdEffect = {hold},
        .flingPower = {_get(i, 'flingPower', 0)},
        .iconPic = gItemIcon_QuestionMark,
        .iconPalette = gItemIconPalette_QuestionMark,
    }},"""


def generate_item_code(i: Dict[str, Any]) -> str:
    return f"""// ============================================================
// {i["constantName"]} ({i.get("name", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/items.h ----
// Add inside the enum, just before ITEMS_COUNT:
{i["constantName"]},

// ---- 2. src/data/items.h ----
{item_entry(i)}

// ---- 3. Icon ----
// Reuses the question-mark icon (gItemIcon_QuestionMark). A custom icon
// goes to graphics/items/ + src/data/graphics/items.h.
"""


# ---------------------------------------------------------------------------
# Status condition (data-only placeholder define)
# ---------------------------------------------------------------------------


def generate_status_code(s: Dict[str, Any]) -> str:
    desc = _esc(s.get("description"))
    return f"""// ============================================================
// {s["constantName"]} ({s.get("name", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================

// ---- 1. include/constants/battle.h ----
// Registered as a placeholder define (volatile statuses live in
// STATUS1/STATUS2 bitfields and require manual battle code):
#define {s["constantName"]} {s.get("statusId", 0)}

// ---- 2. Battle logic (manual) ----
// {desc}
// Implement the effect in src/battle_util.c / battle_script_commands.c and
// add any battle scripts to data/battle_scripts_1.s.
"""


# ---------------------------------------------------------------------------
# Trainer — src/data/trainers.party (Showdown-like syntax)
# ---------------------------------------------------------------------------

# class display name -> (pic, encounter music)
TRAINER_CLASS_META: Dict[str, Dict[str, str]] = {
    "TRAINER_CLASS_YOUNGSTER": {"pic": "Youngster", "music": "Male"},
    "TRAINER_CLASS_LASS": {"pic": "Lass", "music": "Female"},
    "TRAINER_CLASS_CAMPER": {"pic": "Camper", "music": "Male"},
    "TRAINER_CLASS_PICNICKER": {"pic": "Picnicker", "music": "Female"},
    "TRAINER_CLASS_BUG_CATCHER": {"pic": "Bug Catcher", "music": "Male"},
    "TRAINER_CLASS_SCHOOL_KID": {"pic": "School Kid M", "music": "Male"},
    "TRAINER_CLASS_HIKER": {"pic": "Hiker", "music": "Hiker"},
    "TRAINER_CLASS_SAILOR": {"pic": "Sailor", "music": "Male"},
    "TRAINER_CLASS_FISHERMAN": {"pic": "Fisherman", "music": "Male"},
    "TRAINER_CLASS_SWIMMER_M": {"pic": "Swimmer M", "music": "Male"},
    "TRAINER_CLASS_SWIMMER_F": {"pic": "Swimmer F", "music": "Female"},
    "TRAINER_CLASS_LEADER": {"pic": "Leader Roxanne", "music": "Female"},
    "TRAINER_CLASS_ELITE_FOUR": {"pic": "Elite Four Sidney", "music": "Elite Four"},
    "TRAINER_CLASS_CHAMPION": {"pic": "Champion Steven", "music": "Champion"},
    "TRAINER_CLASS_PSYCHIC": {"pic": "Psychic M", "music": "Intense"},
    "TRAINER_CLASS_HEX_MANIAC": {"pic": "Hex Maniac", "music": "Girl"},
    "TRAINER_CLASS_NINJA_BOY": {"pic": "Ninja Boy", "music": "Intense"},
    "TRAINER_CLASS_BATTLE_GIRL": {"pic": "Battle Girl", "music": "Girl"},
    "TRAINER_CLASS_RICH_BOY": {"pic": "Rich Boy", "music": "Cool"},
    "TRAINER_CLASS_LADY": {"pic": "Lady", "music": "Girl"},
    "TRAINER_CLASS_BEAUTY": {"pic": "Beauty", "music": "Beauty"},
    "TRAINER_CLASS_AROMA_LADY": {"pic": "Aroma Lady", "music": "Girl"},
    "TRAINER_CLASS_GUITARIST": {"pic": "Guitarist", "music": "Intense"},
    "TRAINER_CLASS_BIRD_KEEPER": {"pic": "Bird Keeper", "music": "Cool"},
    "TRAINER_CLASS_TEAM_AQUA_LEADER": {"pic": "Aqua Leader Archie", "music": "Aqua"},
    "TRAINER_CLASS_TEAM_MAGMA_LEADER": {"pic": "Magma Leader Maxie", "music": "Magma"},
    "TRAINER_CLASS_AQUA_GRUNT": {"pic": "Aqua Grunt M", "music": "Aqua"},
    "TRAINER_CLASS_MAGMA_GRUNT": {"pic": "Magma Grunt M", "music": "Magma"},
    "TRAINER_CLASS_RIVAL": {"pic": " Brendan", "music": "Male"},
}

# AI flag constant -> human spelling accepted by trainerproc
AI_FLAG_DISPLAY = {
    "AI_FLAG_CHECK_BAD_MOVE": "Check Bad Move",
    "AI_FLAG_CHECK_VIABILITY": "Check Viability",
    "AI_FLAG_TRY_TO_FAINT": "Try To Faint",
    "AI_FLAG_SET_UP_FIRST_TURN": "Setup First Turn",
    "AI_FLAG_RISKY": "Risky",
    "AI_FLAG_PREFER_BATON_PASS": "Prefer Baton Pass",
    "AI_FLAG_DOUBLE_BATTLE": "Double Battle",
    "AI_FLAG_HP_AWARE": "HP AWARE",
    "AI_FLAG_NEGATE_UNAWARE": "Negate Unaware",
    "AI_FLAG_WILL_SUICIDE": "Will Suicide",
    "AI_FLAG_HIT_COUNTER": "Hit Counter",
    "AI_FLAG_OBSERVE_ABILITY": "Observe Ability",
    "AI_FLAG_POWERFUL_STATUS": "Powerful Status",
    "AI_FLAG_SMART_SWITCHING": "Smart Switching",
    "AI_FLAG_OMNISCIENT": "Omniscient",
    "AI_FLAG_BASIC_TRAINER": "Basic Trainer",
}


def trainer_party_label(trainer_row: Dict[str, Any]) -> str:
    """C identifier label for the === TRAINER_XXX === header. All PokeForge
    trainers carry a POKEFORGE_ prefix so they can never collide with
    existing Emerald or FRLG trainer ids."""
    cls = (trainer_row.get("trainer_class") or "TRAINER_CLASS_YOUNGSTER")
    cls = cls.replace("TRAINER_CLASS_", "")
    name = (trainer_row.get("trainer_name") or "Trainer")
    raw = "%s_%s" % (cls, name)
    label = re.sub(r"[^A-Za-z0-9]+", "_", raw).upper().strip("_")
    return "TRAINER_POKEFORGE_%s" % label


def trainer_party_block(trainer_row: Dict[str, Any]) -> str:
    """Render a full === TRAINER_XXX === block for src/data/trainers.party."""
    cls = (trainer_row.get("trainer_class") or "TRAINER_CLASS_YOUNGSTER")
    meta = TRAINER_CLASS_META.get(cls) or {"pic": "Youngster", "music": "Male"}
    name = (trainer_row.get("trainer_name") or "Trainer").upper()
    party = trainer_row.get("party") or []

    ai_flags = trainer_row.get("ai_flags") or ["AI_FLAG_CHECK_BAD_MOVE"]
    ai_names = [AI_FLAG_DISPLAY.get(f, f.replace("AI_FLAG_", "").replace("_", " "))
                for f in ai_flags]

    items = trainer_row.get("items") or []
    gender = "Female" if any((p.get("gender") or "").upper() == "F" for p in party) else "Male"

    lines = [
        "=== %s ===" % trainer_party_label(trainer_row),
        "Name: %s" % name,
        "Class: %s" % cls.replace("TRAINER_CLASS_", "").replace("_", " ").title(),
        "Pic: %s" % meta["pic"],
        "Gender: %s" % gender,
        "Music: %s" % meta["music"],
    ]
    if items:
        lines.append("Items: %s" % " / ".join(
            i.replace("ITEM_", "").replace("_", " ").title() if i.startswith("ITEM_") else i
            for i in items))
    lines.append("Double Battle: %s" % ("Yes" if trainer_row.get("double_battle") else "No"))
    lines.append("AI: %s" % " / ".join(ai_names))
    lines.append("")

    for p in party:
        head = p.get("species_constant", "SPECIES_NONE")
        if p.get("held_item_constant"):
            head += " @ %s" % p["held_item_constant"]
        lines.append(head)
        lines.append("Level: %d" % int(p.get("level", 50)))
        iv = int(p.get("iv", 0))
        lines.append("IVs: %d HP / %d Atk / %d Def / %d SpA / %d SpD / %d Spe"
                     % (iv, iv, iv, iv, iv, iv))
        if p.get("ability_constant"):
            lines.append("Ability: %s" % p["ability_constant"])
        if p.get("nature_constant"):
            lines.append("Nature: %s" % p["nature_constant"])
        if p.get("is_shiny"):
            lines.append("Shiny: Yes")
        for mv in (p.get("moves") or [])[:4]:
            lines.append("- %s" % mv)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def generate_trainer_code(t: Dict[str, Any]) -> str:
    return f"""// ============================================================
// Trainer: {t.get("trainer_name", "")} ({t.get("trainer_class", "")})
// Generated by PokeForge for pokeemerald-expansion (current master)
// ============================================================
// Paste into src/data/trainers.party (or let Apply do it for you).

{trainer_party_block(t)}"""


def _party_member_str(p: Dict[str, Any], i: int, total: int) -> str:
    moves = (p.get("moves") or [])[:4]
    if not moves:
        moves = ["MOVE_NONE", "MOVE_NONE", "MOVE_NONE", "MOVE_NONE"]
    return "\n".join("          %s" % m for m in moves)


# ---------------------------------------------------------------------------
# Wild encounters (mirrors src/data/wild_encounters.json, current layout)
# ---------------------------------------------------------------------------


def generate_encounters_code(encounters: List[Dict[str, Any]]) -> str:
    if not encounters:
        return "// No wild encounters defined yet."
    def _f(e, snake, camel, default=""):
        return e.get(snake, e.get(camel, default))
    by_map: Dict[str, List[Dict[str, Any]]] = {}
    for e in encounters:
        by_map.setdefault(_f(e, "map_label", "mapLabel"), []).append(e)
    out: List[str] = ["// Wild encounters preview (real wild_encounters.json layout)"]
    for map_label, encs in by_map.items():
        base = WILD_MAP_BASE_LABELS.get(map_label, "g" + map_label.replace("MAP_", ""))
        out.append('// %s ("%s"): %d slot(s)' % (map_label, base, len(encs)))
        for e in encs:
            out.append("//   %-12s lv %s-%s  %s" % (
                _f(e, "method", "method"),
                _f(e, "min_level", "minLevel"), _f(e, "max_level", "maxLevel"),
                _f(e, "species_constant", "speciesConstant")))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


