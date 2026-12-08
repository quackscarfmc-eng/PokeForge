# PokeForge — validation rules for custom content
# (split out of codegen.py; see the package docstring there)

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ..constants import (BACK_ANIM_IDS, BODY_COLORS, CRY_IDS, EGG_GROUPS,
                         FRONT_ANIM_IDS, GROWTH_RATES, MOVE_CATEGORIES,
                         MOVE_EFFECTS, MOVE_TARGETS, POKEMON_TYPES)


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
    if m.get("power", 0) < 0 or m.get("power", 0) > 511:
        issues.append(ValidationIssue("error", "Power must be 0-511"))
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
    if m.get("category") == "DAMAGE_CATEGORY_STATUS" and m.get("power", 0) != 0:
        issues.append(ValidationIssue("warning", "Status moves usually have power 0"))
    if m.get("category") != "DAMAGE_CATEGORY_STATUS" and m.get("power", 0) == 0:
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
