# PokeForge — apply engine for the CURRENT pokeemerald-expansion layout
#
# Workflow ported from the web app: Validate -> Dry-Run plan -> Backup ->
# Apply -> (optional) Build check. The engine patches a real checkout on
# disk, wrapping every insertion in PokeForge marker comments so patches
# stay idempotent and reversible.
#
# Targets (rh-hideout/pokeemerald-expansion master, Dec 2026):
#   species  -> include/constants/species.h (enum, between SPECIES_CUSTOM_*)
#               src/data/pokemon/species_info/custom_pokeforge.h (+include)
#               src/data/pokemon/level_up_learnsets/custom_pokeforge.h
#               src/pokemon.c (learnset include)
#   move     -> include/constants/moves.h (enum, before MOVES_COUNT_DYNAMAX)
#               src/data/moves_info.h (gMovesInfo entry)
#   type     -> include/constants/pokemon.h (enum Type, before NUMBER_OF_MON_TYPES)
#               src/data/types_info.h (gTypeEffectivenessTable + gTypesInfo)
#   ability  -> include/constants/abilities.h (enum, before ABILITIES_COUNT_GEN9)
#               src/data/abilities.h (gAbilitiesInfo entry)
#   item     -> include/constants/items.h (enum, before ITEMS_COUNT)
#               src/data/items.h (gItemsInfo entry)
#   status   -> include/constants/battle.h (placeholder define)
#   encounters -> src/data/wild_encounters.json (real merge)
#   trainers -> src/data/trainers.party (trainerproc syntax)
#
# "Starter-area distribution": every custom species is automatically placed
# into the Route 101/102/103 wild encounter tables and (up to three) into
# the starter bag, so new content is playable the moment you start the ROM.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from .. import codegen
from ..constants import STARTER_AREA_MAPS, WILD_MAP_BASE_LABELS
from ..db import Database, row_to_camel
from ..codegen import to_pascal_case

MARKER_BEGIN = "// >>> PokeForge: {constant} >>>"
MARKER_END = "// <<< PokeForge: {constant} <<<"

# trainers.party only accepts C block comments, not //, so its markers
# use /* */ style.
PARTY_MARKER_BEGIN = "/* PokeForge: {constant} >>> */"
PARTY_MARKER_END = "/* PokeForge: {constant} <<< */"

SPECIES_INFO_CUSTOM = "src/data/pokemon/species_info/custom_pokeforge.h"
SPECIES_LEARNSETS_CUSTOM = "src/data/pokemon/level_up_learnsets/custom_pokeforge.h"
SPECIES_INFO_INCLUDE = "src/data/pokemon/species_info.h"
POKEMON_C = "src/pokemon.c"
WILD_ENCOUNTERS_JSON = "src/data/wild_encounters.json"
STARTER_CHOOSE_C = "src/starter_choose.c"
TRAINERS_PARTY = "src/data/trainers.party"
OPPONENTS_H = "include/constants/opponents.h"

# ---------------------------------------------------------------------------
# Plan display: where generated code lands in the checkout
# ---------------------------------------------------------------------------


def patch_targets(entity_type: str, constant: str) -> List[Dict[str, Any]]:
    """Describe where the generated code lands inside the checkout.

    Each target: {rel, kind} where kind is one of
    enum | array_entry | create_file | json | party | define.
    """
    if entity_type == "species":
        return [
            {"rel": "include/constants/species.h", "kind": "enum"},
            {"rel": SPECIES_INFO_INCLUDE, "kind": "include"},
            {"rel": SPECIES_INFO_CUSTOM, "kind": "create_file"},
            {"rel": POKEMON_C, "kind": "include"},
            {"rel": SPECIES_LEARNSETS_CUSTOM, "kind": "create_file"},
        ]
    if entity_type == "move":
        return [
            {"rel": "include/constants/moves.h", "kind": "enum"},
            {"rel": "src/data/moves_info.h", "kind": "array_entry"},
        ]
    if entity_type == "type":
        return [
            {"rel": "include/constants/pokemon.h", "kind": "enum"},
            {"rel": "src/data/types_info.h", "kind": "type_table"},
        ]
    if entity_type == "ability":
        return [
            {"rel": "include/constants/abilities.h", "kind": "enum"},
            {"rel": "src/data/abilities.h", "kind": "array_entry"},
        ]
    if entity_type == "item":
        return [
            {"rel": "include/constants/items.h", "kind": "enum"},
            {"rel": "src/data/items.h", "kind": "array_entry"},
        ]
    if entity_type == "status":
        return [
            {"rel": "include/constants/battle.h", "kind": "define"},
        ]
    if entity_type == "encounters":
        return [{"rel": WILD_ENCOUNTERS_JSON, "kind": "json"}]
    if entity_type == "trainers":
        return [
            {"rel": TRAINERS_PARTY, "kind": "party"},
            {"rel": OPPONENTS_H, "kind": "enum"},
        ]
    return []


def file_map_for_entity(entity_type: str) -> List[str]:
    return [t["rel"] for t in patch_targets(entity_type, "")]


# ---------------------------------------------------------------------------
# Plan generation (dry run) — port of POST /api/plan
# ---------------------------------------------------------------------------


_ENTITY_ALIASES = {
    "species": "species", "moves": "move", "types": "type",
    "abilities": "ability", "items": "item", "statuses": "status",
    "encounters": "encounters", "trainers": "trainers",
}


def build_plan(
    db: Database,
    project_id: str,
    mode: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Tuple[codegen.ChangePlan, str]:
    # views use plural entity names; the generator dispatch is singular
    entity_type = _ENTITY_ALIASES.get(entity_type, entity_type)
    type_rows = db.list_entities("types", project_id)
    ability_rows = db.list_entities("abilities", project_id)
    move_rows = db.list_entities("moves", project_id)

    from ..constants import BUILTIN_ABILITIES, POKEMON_TYPES
    known_types = [t["constant_name"] for t in type_rows] + [t["constant"] for t in POKEMON_TYPES]
    known_abilities = [a["constant_name"] for a in ability_rows] + [a["constant"] for a in BUILTIN_ABILITIES]
    known_moves = [m["constant_name"] for m in move_rows]

    entity_constant = ""
    generated_code = ""
    errors: List[str] = []
    warnings: List[str] = []
    steps: List[codegen.ChangeStep] = []

    if mode == "delete" and entity_id:
        plural = {v: k for k, v in _ENTITY_ALIASES.items()}.get(entity_type, entity_type)
        row = db.get_entity(plural, entity_id)
        if not row:
            raise KeyError("Entity not found")
        entity_constant = row["constant_name"]
        if entity_type == "species":
            referrers = db.evolution_referrers(entity_constant)
            if referrers:
                errors.append(
                    "Cannot delete: %d species evolve into %s" % (len(referrers), entity_constant)
                )
        for target in patch_targets(entity_type, entity_constant):
            steps.append(codegen.ChangeStep(
                target["rel"], "delete",
                "Remove PokeForge block for %s" % entity_constant, "medium", [],
            ))
        if entity_type == "species":
            steps.append(codegen.ChangeStep(
                WILD_ENCOUNTERS_JSON, "replace",
                "Refresh starter-area distribution", "medium",
                ["Custom species leave Route 101/102/103 encounters"],
            ))
            steps.append(codegen.ChangeStep(
                STARTER_CHOOSE_C, "replace",
                "Refresh starter bag entries", "low", [],
            ))
    else:
        data = data or {}
        # edit plans that only carry an entity_id: fetch fresh data from the DB
        if entity_id and not data.get("constantName"):
            plural = {v: k for k, v in _ENTITY_ALIASES.items()}.get(entity_type, entity_type)
            row = db.get_entity(plural, entity_id)
            if row:
                data = row_to_camel(plural, row)
                if entity_type == "species":
                    data["learnsetMoves"] = row.get("learnset_moves") or []
                    data["evolutions"] = row.get("evolutions") or []
        if entity_type == "species":
            entity_constant = str(data.get("constantName", ""))
            learnset = data.get("learnsetMoves") or data.get("learnset_moves") or []
            evolutions = data.get("evolutions") or []
            generated_code = codegen.generate_species_code(data, learnset, evolutions)
            issues = codegen.validate_species(data, known_types, known_abilities, known_moves)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            reasons = {
                "include/constants/species.h": "Enum entry between SPECIES_CUSTOM_START/END",
                SPECIES_INFO_INCLUDE: "#include for custom species info",
                SPECIES_INFO_CUSTOM: "gSpeciesInfo[] entry",
                POKEMON_C: "#include for custom learnsets",
                SPECIES_LEARNSETS_CUSTOM: "LevelUpMove array",
            }
            for target in patch_targets("species", entity_constant):
                risk = "medium" if "species_info" in target["rel"] or "learnsets" in target["rel"] else "low"
                steps.append(codegen.ChangeStep(target["rel"], "insert",
                                                reasons.get(target["rel"], target["rel"]), risk, []))
            project = db.get_project(project_id) or {}
            if project.get("starter_area_distribution", 1):
                steps.append(codegen.ChangeStep(
                    WILD_ENCOUNTERS_JSON, "replace",
                    "Starter-area distribution: add %s to Route 101/102/103 encounters"
                    % entity_constant, "medium", []))
                steps.append(codegen.ChangeStep(
                    STARTER_CHOOSE_C, "replace",
                    "Starter bag: offer %s to the player" % entity_constant, "low", []))
        elif entity_type == "move":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_move_code(data)
            issues = codegen.validate_move(data, known_types)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/moves.h", "insert",
                                   "Enum entry before MOVES_COUNT_DYNAMAX", "low", []),
                codegen.ChangeStep("src/data/moves_info.h", "insert",
                                   "gMovesInfo[] entry", "medium", []),
            ]
        elif entity_type == "type":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_type_code(data, known_types)
            issues = codegen.validate_type(data, known_types)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/pokemon.h", "insert",
                                   "enum Type entry before NUMBER_OF_MON_TYPES", "low", []),
                codegen.ChangeStep("src/data/types_info.h", "replace",
                                   "gTypeEffectivenessTable matrix extension", "high",
                                   ["Every type row gains a column for %s" % entity_constant]),
                codegen.ChangeStep("src/data/types_info.h", "insert",
                                   "gTypesInfo[] entry", "medium", []),
            ]
        elif entity_type == "ability":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_ability_code(data)
            issues = codegen.validate_ability(data, known_abilities)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/abilities.h", "insert",
                                   "Enum entry before ABILITIES_COUNT_GEN9", "low", []),
                codegen.ChangeStep("src/data/abilities.h", "insert",
                                   "gAbilitiesInfo[] entry (name + description)", "medium", []),
                codegen.ChangeStep("battle logic (battle_*.c)", "insert",
                                   "Ability behavior", "high", ["Manual C code required"]),
            ]
        elif entity_type == "item":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_item_code(data)
            issues = codegen.validate_item(data)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/items.h", "insert",
                                   "Enum entry before ITEMS_COUNT", "low", []),
                codegen.ChangeStep("src/data/items.h", "insert",
                                   "gItemsInfo[] entry (question-mark icon)", "medium", []),
            ]
        elif entity_type == "status":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_status_code(data)
            issues = codegen.validate_status(data)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/battle.h", "insert",
                                   "Placeholder #define", "low", []),
                codegen.ChangeStep("battle_util.c / battle_script_commands.c", "insert",
                                   "Status logic", "high", ["Manual C code required"]),
            ]
        else:
            raise ValueError("Unsupported entity type: %s" % entity_type)

    plan = codegen.ChangePlan(
        mode=mode,
        entity_type=entity_type,
        entity_constant=entity_constant,
        steps=steps,
        warnings=warnings,
        errors=errors,
        generated_code=generated_code,
        is_blocked=bool(errors),
    )
    plan_id = db.save_plan(project_id, plan)
    return plan, plan_id


# ---------------------------------------------------------------------------
# File patching primitives
# ---------------------------------------------------------------------------


def make_block(constant: str, content: str) -> str:
    return "%s\n%s\n%s" % (MARKER_BEGIN.format(constant=constant), content,
                           MARKER_END.format(constant=constant))


def remove_block(text: str, constant: str) -> Tuple[str, bool]:
    begin = MARKER_BEGIN.format(constant=constant)
    end = MARKER_END.format(constant=constant)
    return _remove_marked(text, begin, end)


def _remove_marked(text: str, begin: str, end: str) -> Tuple[str, bool]:
    if begin not in text or end not in text:
        return text, False
    start = text.index(begin)
    stop = text.index(end) + len(end)
    if stop < len(text) and text[stop] == "\n":
        stop += 1
    pre = text[:start]
    if pre.endswith("\n\n"):
        start -= 1
    return text[:start] + text[stop:], True


def _append_block(text: str, block: str) -> str:
    if not text.endswith("\n"):
        text += "\n"
    return text + "\n" + block + "\n"


def insert_before_line(text: str, block: str, pattern: str) -> str:
    """Insert a marker block before the first line matching `pattern`."""
    lines = text.split("\n")
    rx = re.compile(pattern)
    for i, line in enumerate(lines):
        if rx.search(line):
            lines.insert(i, block)
            return "\n".join(lines)
    return _append_block(text, block)


def insert_after_line(text: str, block: str, pattern: str) -> str:
    lines = text.split("\n")
    rx = re.compile(pattern)
    for i, line in enumerate(lines):
        if rx.search(line):
            lines.insert(i + 1, block)
            return "\n".join(lines)
    return _append_block(text, block)


def insert_array_entry(text: str, block: str) -> str:
    """Insert before the final '};' closing an array initializer."""
    idx = text.rfind("\n};")
    if idx == -1:
        lines = text.split("\n")
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "};":
                lines.insert(i, block)
                return "\n".join(lines)
        return _append_block(text, block)
    return text[:idx] + "\n" + block + text[idx:]


def apply_block(text: str, constant: str, content: str, kind: str,
                pattern: str = "") -> str:
    """Idempotently place a marker block into file text."""
    text, _removed = remove_block(text, constant)
    block = make_block(constant, content)
    if kind == "enum" or kind == "include":
        if not pattern:
            pattern = r"^\s*%s[,\s]" % re.escape(constant)
        return insert_before_line(text, block, pattern)
    if kind == "include_after":
        return insert_after_line(text, block, pattern)
    if kind == "array_entry":
        return insert_array_entry(text, block)
    return _append_block(text, block)


def replace_array_init(text: str, anchor: str, block_constant: str,
                       new_entries: str, keep: int = 0,
                       fallback: str = "") -> Tuple[str, bool]:
    """Replace the entries of the array initializer that follows `anchor`
    with a PokeForge block followed by `keep` of the original entries.

    Returns (new_text, changed). Re-applying strips the old block first.
    """
    lines = text.split("\n")
    anchor_idx = None
    for i, line in enumerate(lines):
        if anchor in line:
            anchor_idx = i
            break
    if anchor_idx is None:
        return text, False
    open_idx = None
    for j in range(anchor_idx, min(anchor_idx + 6, len(lines))):
        if "{" in lines[j]:
            open_idx = j
            break
    if open_idx is None:
        return text, False
    close_idx = None
    for j in range(open_idx, len(lines)):
        if lines[j].strip().startswith("};"):
            close_idx = j
            break
    if close_idx is None:
        return text, False

    inner = "\n".join(lines[open_idx + 1:close_idx])
    inner, _ = remove_block(inner, block_constant)
    original = [l for l in inner.split("\n") if l.strip()]
    if keep > 0:
        kept = original[-keep:] if len(original) > keep else original
    else:
        kept = []
    if not kept and fallback:
        kept = [l.strip() for l in fallback.split("\n") if l.strip()]

    block = make_block(block_constant, new_entries) if new_entries else None
    new_inner_lines: List[str] = []
    if block:
        new_inner_lines.extend(block.split("\n"))
    new_inner_lines.extend(kept)

    new_lines = lines[:open_idx + 1] + new_inner_lines + lines[close_idx:]
    return "\n".join(new_lines), True


# ---------------------------------------------------------------------------
# Type effectiveness table sync (gTypeEffectivenessTable)
# ---------------------------------------------------------------------------

_TABLE_START_RX = re.compile(
    r"const uq4_12_t gTypeEffectivenessTable\[NUMBER_OF_MON_TYPES\]"
    r"\[NUMBER_OF_MON_TYPES\]\s*=\s*\{")
_ROW_RX = re.compile(r"^\s*\[([A-Z0-9_]+)\]\s*=\s*\{([^}]*)\},?\s*$")


def _mult_token(mult: float) -> str:
    if abs(mult - 1.0) < 1e-9:
        return "______"
    if float(mult) == int(mult):
        return "X(%d.0)" % int(mult)
    return "X(%g)" % mult


def sync_type_table(text: str, custom_types: List[Dict[str, Any]]) -> str:
    """Extend gTypeEffectivenessTable with the project's custom types.

    Every existing row gains one new column per custom type (defensive
    multipliers) and a new offensive row is appended per custom type, wrapped
    in a PokeForge marker block. Fully idempotent: existing custom rows and
    columns are stripped before the table is re-extended.
    """
    m = _TABLE_START_RX.search(text)
    if not m:
        return text
    start = m.end()
    end = text.find("\n};", start)
    if end == -1:
        return text
    body = text[start:end]

    custom_keys = {t["constant_name"] for t in custom_types}
    rows: List[Tuple[str, List[str]]] = []
    header_lines: List[str] = []
    for line in body.split("\n"):
        rm = _ROW_RX.match(line)
        if rm and rm.group(1) not in custom_keys:
            rows.append((rm.group(1), [t.strip() for t in rm.group(2).split(",") if t.strip()]))
        elif not rm and not line.strip().startswith("["):
            header_lines.append(line)

    if not rows:
        return text

    # rebuild: strip any previously-added custom columns, then add one new
    # column per custom type (custom types are always the LAST enum entries,
    # so their columns are the trailing ones). The pristine table is square,
    # so the base column count equals the base row count.
    base_n = len(rows)
    order = [r[0] for r in rows]
    pad = max(len(k) for k in order) + 2
    out_lines: List[str] = []
    for key, tokens in rows:
        toks = list(tokens[:base_n])
        for ct in custom_types:
            defensive = (ct.get("decoded_defensive") or {}).get(key, 1.0)
            toks.append(_mult_token(float(defensive)))
        out_lines.append("    [%s]%s= {%s}," % (key, " " * (pad - len(key)), ", ".join(toks)))

    if custom_types:
        block_rows: List[str] = []
        for ct in custom_types:
            offensive = ct.get("decoded_offensive") or {}
            toks = [_mult_token(float(offensive.get(k, 1.0))) for k in order]
            # custom-vs-custom columns
            for other in custom_types:
                toks.append(_mult_token(float(offensive.get(other["constant_name"], 1.0))))
            block_rows.append("    [%s]%s= {%s}," % (
                ct["constant_name"], " " * (pad - len(ct["constant_name"])), ", ".join(toks)))
        block = make_block("TYPE_ROWS", "\n".join(block_rows))
        out_lines.append(block)

    new_body = "\n".join(out_lines)
    return text[:start] + "\n" + new_body + text[end:]


# ---------------------------------------------------------------------------
# Wild encounters (real wild_encounters.json layout)
# ---------------------------------------------------------------------------

_METHOD_KEYS = {
    "grass": "land_mons",
    "water": "water_mons",
    "rock_smash": "rock_smash_mons",
    "fishing_old": "fishing_mons",
    "fishing_good": "fishing_mons",
    "fishing_super": "fishing_mons",
}
_FISHING_SLOTS = {"fishing_old": (0, 3), "fishing_good": (3, 6), "fishing_super": (6, 10)}


def _maps_group(data: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    for group in data.get("wild_encounter_groups", []):
        if group.get("for_maps"):
            return group.get("encounters")
    return None


def _find_map_entry(encounters: List[Dict[str, Any]], map_label: str) -> Optional[Dict[str, Any]]:
    base = WILD_MAP_BASE_LABELS.get(map_label, "g" + map_label.replace("MAP_", ""))
    for e in encounters:
        if e.get("map") == map_label or e.get("base_label") == base:
            return e
    return None


def merge_wild_encounters(existing: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge encounter rows (snake_case) into the real wild_encounters.json
    structure: wild_encounter_groups[for_maps].encounters[map].land_mons..."""
    encounters = _maps_group(existing)
    if encounters is None:
        raise ValueError("wild_encounters.json has no for_maps group")

    by_map: Dict[str, List[Dict[str, Any]]] = {}
    for e in rows:
        by_map.setdefault(e["map_label"], []).append(e)

    for map_label, encs in by_map.items():
        entry = _find_map_entry(encounters, map_label)
        if entry is None:
            continue  # unknown map — cannot create new maps here
        for method, m_encs in _group_by(encs, "method").items():
            key = _METHOD_KEYS.get(method)
            if not key:
                continue
            mons = [{"min_level": e["min_level"], "max_level": e["max_level"],
                     "species": e["species_constant"]} for e in m_encs]
            if key == "fishing_mons":
                table = entry.setdefault("fishing_mons", {"encounter_rate": 30, "mons": []})
                lo, hi = _FISHING_SLOTS.get(method, (0, 10))
                slots = table.setdefault("mons", [])
                while len(slots) < hi:
                    slots.append({"min_level": 5, "max_level": 10,
                                  "species": "SPECIES_MAGIKARP"})
                for i, mon in enumerate(mons):
                    idx = lo + (i % (hi - lo))
                    slots[idx] = mon
            else:
                table = entry.setdefault(key, {"encounter_rate": m_encs[0]["encounter_rate"],
                                               "mons": []})
                slots = table.setdefault("mons", [])
                for i, mon in enumerate(mons):
                    if i < len(slots):
                        slots[i] = mon
                    else:
                        slots.append(mon)
    return existing


def _group_by(rows: List[Dict[str, Any]], key: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r[key], []).append(r)
    return out


def apply_starter_area_distribution(data: Dict[str, Any],
                                    custom_species: List[str],
                                    slot_levels: Dict[str, Tuple[int, int]],
                                    originals: Optional[Dict[str, List[Dict[str, Any]]]] = None,
                                    ) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]]]:
    """Put every custom species into the Route 101/102/103 land encounter
    tables (first slots, so they are easy to find immediately).

    `originals` maps map_label -> pristine mons list; entries not present are
    captured on first run and returned so the caller can persist them. The
    pristine slots are restored before the custom species are overlaid, which
    keeps the patch idempotent and reversible when species are removed.
    """
    encounters = _maps_group(data)
    if encounters is None:
        return data, originals or {}
    originals = dict(originals or {})
    for map_label in STARTER_AREA_MAPS:
        entry = _find_map_entry(encounters, map_label)
        if entry is None:
            continue
        table = entry.setdefault("land_mons", {"encounter_rate": 20, "mons": []})
        slots = table.setdefault("mons", [])
        if not slots:
            continue
        if map_label not in originals:
            originals[map_label] = [dict(s) for s in slots]
        restored = [dict(s) for s in originals[map_label]]
        lo, hi = slot_levels.get(map_label, (2, 4))
        for i, species in enumerate(custom_species[:len(restored)]):
            restored[i] = {"min_level": lo, "max_level": hi, "species": species}
        table["mons"] = restored
    return data, originals


# ---------------------------------------------------------------------------
# Starter bag (src/starter_choose.c)
# ---------------------------------------------------------------------------


def apply_starter_override(text: str, custom_species: List[str]) -> str:
    """Replace the first starter-bag slots with custom species (the player
    is offered them in the very first battle on Route 101); the remaining
    slots keep the original starter macros. Fully deterministic: the array
    body is always rebuilt as [customs..., original macros...]."""
    customs = [c for c in custom_species[:3]]
    canonical = ["GRASS_STARTER", "FIRE_STARTER", "WATER_STARTER"]
    entries = customs + canonical[len(customs):]
    block_content = "\n".join("    %s," % e for e in entries)
    new_text, changed = replace_array_init(
        text,
        anchor="static const u16 sStarterMon[STARTER_MON_COUNT]",
        block_constant="POKEFORGE_STARTERS",
        new_entries=block_content,
        keep=0,
    )
    return new_text if changed else text


# ---------------------------------------------------------------------------
# Apply — port of POST /api/apply + real file patching
# ---------------------------------------------------------------------------


class PlanBlocked(Exception):
    pass


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(content)


def apply_plan(
    db: Database,
    plan_id: str,
    patch_files: bool = True,
) -> Dict[str, Any]:
    """Apply a change plan: snapshot backup, then (optionally) patch the
    expansion checkout, then mark the plan applied."""
    plan = db.get_plan(plan_id)
    if not plan:
        raise KeyError("Plan not found")
    if plan["is_blocked"]:
        raise PlanBlocked("Plan is blocked by errors — fix and re-plan")

    project_id = plan["project_id"]
    project = db.get_project(project_id)
    base_path = (project or {}).get("base_path") if project else None

    files_record: List[Dict[str, Any]] = []
    warnings: List[str] = []

    if patch_files and base_path and os.path.isdir(base_path):
        result = _patch_files_for_plan(db, plan, base_path, project or {})
        files_record = result["files"]
        warnings.extend(result["warnings"])
    elif patch_files:
        warnings.append(
            "No expansion checkout configured — change recorded in the database only. "
            "Set a checkout path in Settings to patch files directly."
        )

    backup = db.create_backup(
        project_id,
        "Before applying %s %s %s" % (plan["mode"], plan["entity_type"], plan["entity_constant"]),
        entity_type=plan["entity_type"],
        entity_constant=plan["entity_constant"],
        files=files_record,
    )
    db.mark_plan_applied(plan_id)

    return {"ok": True, "backup": backup, "files": files_record, "warnings": warnings}


class _Patcher:
    """Collects before/after for every touched file."""

    def __init__(self, base_path: str):
        self.base_path = base_path
        self.files: List[Dict[str, Any]] = []
        self.warnings: List[str] = []

    def read(self, rel: str) -> Optional[str]:
        full = os.path.join(self.base_path, rel)
        if not os.path.isfile(full):
            self.warnings.append("File not found in checkout, skipped: %s" % rel)
            return None
        return _read(full)

    def write(self, rel: str, after: str, before: Optional[str] = None) -> None:
        if before is not None and after == before:
            return
        full = os.path.join(self.base_path, rel)
        _write(full, after)
        self.files.append({"path": rel, "before": before, "after": after})

    def delete_file(self, rel: str, before: str) -> None:
        full = os.path.join(self.base_path, rel)
        if os.path.isfile(full):
            os.remove(full)
            self.files.append({"path": rel, "before": before, "after": None})


def _custom_species_rows(db: Database, project_id: str,
                         exclude: Optional[str] = None) -> List[Dict[str, Any]]:
    rows = db.list_entities("species", project_id)
    if exclude:
        rows = [r for r in rows if r["constant_name"] != exclude]
    return rows


def _regenerate_species_files(db: Database, project_id: str, p: _Patcher,
                              exclude: Optional[str] = None) -> List[str]:
    """Regenerate the shared custom species files from the DB. Returns the
    list of custom species constants."""
    rows = _custom_species_rows(db, project_id, exclude)
    constants = [r["constant_name"] for r in rows]

    # 1. species_info custom file
    entries = []
    for r in rows:
        data = row_to_camel("species", r)
        # F1.3 forms: when the species has declared forms, reference the
        # marker-wrapped static tables the forms service wrote
        try:
            forms = db.list_forms(project_id, r["constant_name"])
        except Exception:
            forms = []
        if forms:
            pascal = to_pascal_case(r["constant_name"].replace("SPECIES_", ""))
            data["formSpeciesIdTable"] = "s%sFormSpeciesIdTable" % pascal
            data["formChangeTable"] = "s%sFormChangeTable" % pascal
        entries.append(codegen.species_info_entry(
            data, r.get("learnset_moves") or [], r.get("evolutions") or []))
    info_content = (
        "// ---------------------------------------------------------------------------\n"
        "// PokeForge custom species — gSpeciesInfo[] entries.\n"
        "// Auto-generated; edit your species in PokeForge and re-apply instead.\n"
        "// ---------------------------------------------------------------------------\n"
        + "\n\n".join(entries) + "\n"
    ) if entries else ""
    _sync_generated_file(p, SPECIES_INFO_CUSTOM, info_content)

    # 2. learnset custom file
    learnsets = []
    for r in rows:
        learnsets.append(codegen.level_up_learnset_array(
            r["constant_name"], r.get("learnset_moves") or []))
    learn_content = (
        "// ---------------------------------------------------------------------------\n"
        "// PokeForge custom species — level-up learnsets.\n"
        "// Auto-generated; edit your species in PokeForge and re-apply instead.\n"
        "// ---------------------------------------------------------------------------\n"
        "#define LEVEL_UP_MOVE(lvl, moveLearned) {.move = moveLearned, .level = lvl}\n"
        "#define LEVEL_UP_END {.move = LEVEL_UP_MOVE_END, .level = 0}\n\n"
        + "\n\n".join(learnsets) + "\n"
    ) if learnsets else ""
    _sync_generated_file(p, SPECIES_LEARNSETS_CUSTOM, learn_content)

    # 3. includes in species_info.h and pokemon.c
    for rel, pattern, include_line, kind in [
        (SPECIES_INFO_INCLUDE, r'#include "species_info/gen_9_families\.h"',
         '    #include "species_info/custom_pokeforge.h"', "include_after"),
        (POKEMON_C, r'#include "data/pokemon/teachable_learnsets\.h"',
         '#include "data/pokemon/level_up_learnsets/custom_pokeforge.h"', "enum"),
    ]:
        before = p.read(rel)
        if before is None:
            continue
        after, _ = remove_block(before, "POKEFORGE_SPECIES")
        if constants:
            after = apply_block(after, "POKEFORGE_SPECIES", include_line, kind, pattern)
        p.write(rel, after, before)

    return constants


def _sync_generated_file(p: _Patcher, rel: str, content: str) -> None:
    """Create/update (or remove when content is empty) a generated file."""
    full = os.path.join(p.base_path, rel)
    if content:
        os.makedirs(os.path.dirname(full), exist_ok=True)
        before = _read(full) if os.path.isfile(full) else None
        if before != content:
            _write(full, content)
            p.files.append({"path": rel, "before": before, "after": content})
    elif os.path.isfile(full):
        p.delete_file(rel, _read(full))


def _refresh_starter_area(db: Database, project_id: str, project: Dict[str, Any],
                          p: _Patcher, exclude: Optional[str] = None) -> None:
    if not project.get("starter_area_distribution", 1):
        return
    constants = [r["constant_name"] for r in
                 _custom_species_rows(db, project_id, exclude)]

    # wild encounters (restore pristine starter-area slots, then overlay the
    # project's custom species; originals are persisted in the DB)
    before = p.read(WILD_ENCOUNTERS_JSON)
    if before is not None:
        try:
            data = json.loads(before)
            originals: Dict[str, List[Dict[str, Any]]] = {}
            for map_label in STARTER_AREA_MAPS:
                key = "wild_original:%s:%s" % (project_id, map_label)
                stored = db.get_setting(key)
                if stored:
                    try:
                        originals[map_label] = json.loads(stored)
                    except (ValueError, TypeError):
                        pass
            data, captured = apply_starter_area_distribution(
                data, constants,
                {"MAP_ROUTE101": (2, 4), "MAP_ROUTE102": (3, 6), "MAP_ROUTE103": (4, 7)},
                originals)
            for map_label, slots in captured.items():
                key = "wild_original:%s:%s" % (project_id, map_label)
                if db.get_setting(key) is None:
                    db.set_setting(key, json.dumps(slots))
            after = json.dumps(data, indent=2) + "\n"
            p.write(WILD_ENCOUNTERS_JSON, after, before)
        except (ValueError, TypeError) as e:
            p.warnings.append("Could not update wild encounters: %s" % e)

    # starter bag
    before = p.read(STARTER_CHOOSE_C)
    if before is not None:
        after = apply_starter_override(before, constants)
        p.write(STARTER_CHOOSE_C, after, before)


def _apply_species(db: Database, plan: Dict[str, Any], p: _Patcher,
                   project: Dict[str, Any], mode: str) -> None:
    constant = plan["entity_constant"]

    # 1. enum entry in include/constants/species.h
    before = p.read("include/constants/species.h")
    if before is not None:
        after, _ = remove_block(before, constant)
        if mode != "delete":
            after = apply_block(
                after, constant, "    %s," % constant, "enum",
                pattern=r"^\s*SPECIES_CUSTOM_END,")
        p.write("include/constants/species.h", after, before)

    # 2. regenerate shared custom files (+ includes)
    exclude = constant if mode == "delete" else None
    _regenerate_species_files(db, plan["project_id"], p, exclude=exclude)

    # 3. starter-area distribution
    _refresh_starter_area(db, plan["project_id"], project, p, exclude=exclude)


def _apply_move(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/moves.h")
    if before is not None:
        after, _ = remove_block(before, constant)
        if plan["mode"] != "delete":
            after = apply_block(after, constant, "    %s," % constant, "enum",
                                pattern=r"^\s*MOVES_COUNT_DYNAMAX,")
        p.write("include/constants/moves.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/moves_info.h")
        if before is not None:
            after, _ = remove_block(before, constant)
            after = apply_block(after, constant, codegen.move_info_entry(data),
                                "array_entry")
            p.write("src/data/moves_info.h", after, before)


def _apply_type(db: Database, plan: Dict[str, Any], p: _Patcher, mode: str) -> None:
    constant = plan["entity_constant"]

    # 1. enum Type in include/constants/pokemon.h
    before = p.read("include/constants/pokemon.h")
    if before is not None:
        after, _ = remove_block(before, constant)
        if mode != "delete":
            after = apply_block(after, constant, "    %s," % constant, "enum",
                                pattern=r"^\s*NUMBER_OF_MON_TYPES")
        p.write("include/constants/pokemon.h", after, before)

    # 2. types_info.h — effectiveness table + gTypesInfo entry
    before = p.read("src/data/types_info.h")
    if before is None:
        return
    after = before

    # gather all custom types from the DB
    type_rows = db.list_entities("types", plan["project_id"])
    custom_types = []
    for t in type_rows:
        def _as_dict(v):
            if isinstance(v, str):
                try:
                    return json.loads(v)
                except (ValueError, TypeError):
                    return {}
            return v if isinstance(v, dict) else {}
        custom_types.append({"constant_name": t["constant_name"],
                             "decoded_offensive": _as_dict(t.get("offensive_matrix")),
                             "decoded_defensive": _as_dict(t.get("defensive_matrix")),
                             "row": t})

    after = sync_type_table(after, custom_types if mode != "delete" else
                            [ct for ct in custom_types
                             if ct["constant_name"] != constant or mode != "delete"])
    # note: on delete, the removed type is already gone from the DB, so
    # custom_types reflects the remaining set.
    for ct in custom_types:
        after, _removed = remove_block(after, ct["constant_name"])
        if not (mode == "delete" and ct["constant_name"] == constant):
            after = apply_block(
                after, ct["constant_name"],
                codegen.type_info_entry(row_to_camel("types", ct["row"])),
                "array_entry")
    p.write("src/data/types_info.h", after, before)


def _apply_ability(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/abilities.h")
    if before is not None:
        after, _ = remove_block(before, constant)
        if plan["mode"] != "delete":
            after = apply_block(after, constant, "    %s," % constant, "enum",
                                pattern=r"^\s*ABILITIES_COUNT_GEN9,")
        p.write("include/constants/abilities.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/abilities.h")
        if before is not None:
            after, _ = remove_block(before, constant)
            after = apply_block(after, constant, codegen.ability_entry(data),
                                "array_entry")
            p.write("src/data/abilities.h", after, before)


def _apply_item(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/items.h")
    if before is not None:
        after, _ = remove_block(before, constant)
        if plan["mode"] != "delete":
            after = apply_block(after, constant, "    %s," % constant, "enum",
                                pattern=r"^\s*ITEMS_COUNT,")
        p.write("include/constants/items.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/items.h")
        if before is not None:
            after, _ = remove_block(before, constant)
            after = apply_block(after, constant, codegen.item_entry(data),
                                "array_entry")
            p.write("src/data/items.h", after, before)


def _apply_status(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/battle.h")
    if before is None:
        return
    after, _ = remove_block(before, constant)
    if plan["mode"] != "delete":
        status_id = (data or {}).get("statusId") or 1
        content = ("// PokeForge custom status (logic requires manual battle code)\n"
                   "#define %s %s" % (constant, status_id))
        after = apply_block(after, constant, content, "append")
    p.write("include/constants/battle.h", after, before)


_COUNT_LINES_RX = re.compile(
    r"#define TRAINERS_COUNT_EMERALD\s+(\d+)\s*\n"
    r"#define MAX_TRAINERS_COUNT_EMERALD\s+(\d+)")


def sync_opponents_header(text: str, labels: List[str]) -> str:
    """Register custom trainer ids in include/constants/opponents.h.

    The trainer enum is a hand-maintained header (NOT generated by
    trainerproc), so new trainers need #define entries plus bumped
    TRAINERS_COUNT_EMERALD / MAX_TRAINERS_COUNT_EMERALD. Fully idempotent:
    an existing PokeForge block is stripped (restoring the pristine count
    lines) before the new one is written.
    """
    # 1. strip an existing PokeForge block, restoring the pristine counts
    begin = MARKER_BEGIN.format(constant="TRAINERS")
    end = MARKER_END.format(constant="TRAINERS")
    if begin in text and end in text:
        span = text[text.index(begin):text.index(end) + len(end)]
        ids = [int(v) for _, v in re.findall(
            r"#define (TRAINER_POKEFORGE_[A-Z0-9_]+)\s+(\d+)", span)]
        m_max = re.search(r"#define MAX_TRAINERS_COUNT_EMERALD\s+(\d+)", span)
        if ids and m_max:
            base_count = min(ids)
            base_max = int(m_max.group(1)) - len(ids)
            restored = ("#define TRAINERS_COUNT_EMERALD     %d\n"
                        "#define MAX_TRAINERS_COUNT_EMERALD %d"
                        % (base_count, base_max))
            text = text.replace(span, restored)

    m = _COUNT_LINES_RX.search(text)
    if not m or not labels:
        return text
    base_count, base_max = int(m.group(1)), int(m.group(2))
    defines = "\n".join("#define %s %d" % (l, base_count + i)
                        for i, l in enumerate(labels))
    block = make_block("TRAINERS", "%s\n"
                       "#define TRAINERS_COUNT_EMERALD     %d\n"
                       "#define MAX_TRAINERS_COUNT_EMERALD %d"
                       % (defines, base_count + len(labels), base_max + len(labels)))
    return text[:m.start()] + block + text[m.end():]


def _apply_trainers(db: Database, plan: Dict[str, Any], p: _Patcher) -> None:
    """Rebuild every PokeForge trainer block in src/data/trainers.party from
    the project's trainer rows, and register their ids in opponents.h."""
    rows = db.list_entities("trainers", plan["project_id"])
    labels = [codegen.trainer_party_label(t) for t in rows]

    before = p.read(TRAINERS_PARTY)
    if before is not None:
        text = before
        # strip every existing PokeForge party block
        for label in set(re.findall(r"/\* PokeForge: (TRAINER_[A-Z0-9_]+) >>> \*/", text)):
            text, _ = _remove_marked(
                text,
                PARTY_MARKER_BEGIN.format(constant=label),
                PARTY_MARKER_END.format(constant=label),
            )
        # re-add blocks for current trainers
        for t, label in zip(rows, labels):
            block = "%s\n%s%s" % (
                PARTY_MARKER_BEGIN.format(constant=label),
                codegen.trainer_party_block(t),
                PARTY_MARKER_END.format(constant=label),
            )
            if not text.endswith("\n"):
                text += "\n"
            text += "\n" + block + "\n"
        p.write(TRAINERS_PARTY, text, before)

    # register the trainer ids in the (hand-maintained) opponents header
    before = p.read(OPPONENTS_H)
    if before is not None:
        after = sync_opponents_header(before, labels)
        p.write(OPPONENTS_H, after, before)


def _patch_files_for_plan(
    db: Database, plan: Dict[str, Any], base_path: str, project: Dict[str, Any],
) -> Dict[str, Any]:
    p = _Patcher(base_path)
    entity_type = plan["entity_type"]
    mode = plan["mode"]

    # fresh data for the entity being applied (delete plans carry no data)
    data: Optional[Dict[str, Any]] = None
    if mode != "delete":
        plural = {v: k for k, v in _ENTITY_ALIASES.items()}.get(entity_type, entity_type)
        row = None
        if plural in ("species", "moves", "types", "abilities", "items", "statuses"):
            row = db.find_by_constant(plural, plan["entity_constant"],
                                      plan["project_id"])
        if row:
            data = row_to_camel(plural, row)
            if entity_type == "species":
                data["learnsetMoves"] = row.get("learnset_moves") or []
                data["evolutions"] = row.get("evolutions") or []

    if entity_type == "species":
        _apply_species(db, plan, p, project, mode)
    elif entity_type == "move":
        _apply_move(plan, p, data)
    elif entity_type == "type":
        _apply_type(db, plan, p, mode)
    elif entity_type == "ability":
        _apply_ability(plan, p, data)
    elif entity_type == "item":
        _apply_item(plan, p, data)
    elif entity_type == "status":
        _apply_status(plan, p, data)
    elif entity_type == "encounters":
        rows = db.list_entities("encounters", plan["project_id"])
        before = p.read(WILD_ENCOUNTERS_JSON)
        if rows and before is not None:
            try:
                merged = merge_wild_encounters(json.loads(before), rows)
                p.write(WILD_ENCOUNTERS_JSON, json.dumps(merged, indent=2) + "\n", before)
            except (ValueError, TypeError) as e:
                p.warnings.append("Could not merge %s: %s" % (WILD_ENCOUNTERS_JSON, e))
    elif entity_type == "trainers":
        _apply_trainers(db, plan, p)

    return {"files": p.files, "warnings": p.warnings}


# ---------------------------------------------------------------------------
# Backup file restore
# ---------------------------------------------------------------------------


def restore_backup_files(db: Database, backup_id: str) -> Dict[str, Any]:
    """Revert file changes recorded in a backup. Only files whose current
    content still matches the recorded 'after' are reverted (user edits are
    preserved)."""
    backup = db.get_backup(backup_id)
    if not backup:
        raise KeyError("Backup not found")
    project = db.get_project(backup["project_id"])
    base_path = (project or {}).get("base_path")
    files = json.loads(backup.get("files_json") or "[]")
    reverted: List[str] = []
    skipped: List[str] = []
    if not base_path:
        return {"reverted": reverted, "skipped": ["Project has no checkout path configured"]}
    for f in files:
        full = os.path.join(base_path, f["path"])
        before = f.get("before")
        after = f.get("after")
        if not os.path.isfile(full):
            if before is None and after is not None:
                skipped.append(f["path"])
            continue
        current = _read(full)
        if current == after:
            if before is None:
                os.remove(full)
            else:
                _write(full, before)
            reverted.append(f["path"])
        else:
            skipped.append("%s (modified since apply)" % f["path"])
    return {"reverted": reverted, "skipped": skipped}


# ---------------------------------------------------------------------------
# Smart-builder hooks — re-apply patches straight from the database, outside
# the normal plan flow. All of these are idempotent: blocks are removed
# before being re-added, and shared files are regenerated wholesale.
# ---------------------------------------------------------------------------

def reapply_entity(
    db: Database,
    project_id: str,
    entity_type: str,
    constant: str,
    mode: str = "update",
) -> Dict[str, Any]:
    """Re-run the file patcher for one entity straight from the database.

    Used by the smart builder to regenerate drifted patches after a fix.
    For `trainers` and `encounters` the constant is ignored — those kinds
    always rebuild every project row in one pass.
    """
    entity_type = _ENTITY_ALIASES.get(entity_type, entity_type)
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}
    plan = {
        "entity_type": entity_type,
        "mode": mode,
        "entity_constant": constant,
        "project_id": project_id,
    }
    return _patch_files_for_plan(db, plan, base_path, project)


def resync_all_files(db: Database, project_id: str) -> Dict[str, Any]:
    """Regenerate every PokeForge patch in the checkout from the database.

    Idempotent full resync used by the smart builder when files have drifted
    (hand edits, half-applied patches, deleted generated files)."""
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    files: List[Dict[str, Any]] = []
    warnings: List[str] = []
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}

    for kind in ("species", "moves", "types", "abilities", "items", "statuses"):
        for row in db.list_entities(kind, project_id):
            r = reapply_entity(db, project_id, kind, row["constant_name"], "update")
            files.extend(r["files"])
            warnings.extend(r.get("warnings") or [])
    # encounters & trainers rebuild every row in one pass each
    for kind in ("encounters", "trainers"):
        r = reapply_entity(db, project_id, kind, "ALL", "update")
        files.extend(r["files"])
        warnings.extend(r.get("warnings") or [])
    return {"files": files, "warnings": warnings}


def strip_orphan_marker_blocks(base_path: str) -> List[str]:
    """Remove PokeForge marker blocks that lost their closing (or opening)
    marker — the result of hand edits or interrupted applies.

    Returns the list of stripped constants."""
    # insertion-run sentinels: upstream lines that legitimately follow a
    # run of PokeForge blocks and must never be stripped as block content
    sentinels = ("SPECIES_CUSTOM_END", "MOVES_COUNT_DYNAMAX", "NUMBER_OF_MON_TYPES",
                 "ABILITIES_COUNT_GEN9", "ITEMS_COUNT", "OPPONENT_COUNT")
    targets = {
        "include/constants/species.h",
        "include/constants/moves.h",
        "include/constants/pokemon.h",
        "include/constants/abilities.h",
        "include/constants/items.h",
        "include/constants/battle.h",
        "include/constants/opponents.h",
        "src/data/moves_info.h",
        "src/data/types_info.h",
        "src/data/abilities.h",
        "src/data/items.h",
        "src/data/pokemon/species_info.h",
        "src/pokemon.c",
        "src/starter_choose.c",
        "src/data/trainers.party",
    }
    stripped: List[str] = []
    for rel in targets:
        full = os.path.join(base_path, rel)
        if not os.path.isfile(full):
            continue
        text = _read(full)
        lines = text.split("\n")
        out: List[str] = []
        i = 0
        changed = False
        while i < len(lines):
            line = lines[i]
            begin_c = begin_party = None
            if "// >>> PokeForge: " in line and " >>>" in line:
                begin_c = line.split("PokeForge: ", 1)[1].split(" >>>", 1)[0]
            elif "/* PokeForge: " in line and " >>> */" in line:
                begin_party = line.split("PokeForge: ", 1)[1].split(" >>>", 1)[0]
            constant = begin_c or begin_party
            if constant:
                end_marker = ("// <<< PokeForge: %s <<<" % constant
                              if begin_c else "/* PokeForge: %s <<< */" % constant)
                # find the closing marker
                j = i + 1
                while j < len(lines) and end_marker not in lines[j]:
                    j += 1
                if j >= len(lines):
                    # unbalanced block: strip only up to the next marker of
                    # any kind, a sentinel line, a bounded number of lines,
                    # or EOF — never a runaway through upstream content; the
                    # block is regenerated afterwards anyway.
                    stripped.append("%s:%s" % (rel, constant))
                    changed = True
                    j = i + 1
                    cap = i + 61
                    while j < len(lines):
                        if j >= cap:
                            break
                        line_j = lines[j]
                        if "PokeForge: " in line_j and (">>>" in line_j or "<<<" in line_j):
                            break
                        if any(s in line_j for s in sentinels):
                            break
                        j += 1
                    i = j
                    continue
                out.extend(lines[i:j + 1])
                i = j + 1
                continue
            if ("// <<< PokeForge:" in line
                    or ("/* PokeForge:" in line and " <<< */" in line)):
                # stray end marker without a begin: drop it
                stripped.append("%s:(stray end marker)" % rel)
                changed = True
                i += 1
                continue
            out.append(line)
            i += 1
        if changed:
            _write(full, "\n".join(out))
    return stripped


def regenerate_species_files(db: Database, project_id: str) -> Dict[str, Any]:
    """Regenerate the shared custom-species files (info + learnsets +
    includes) without touching anything else."""
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}
    p = _Patcher(base_path)
    _regenerate_species_files(db, project_id, p)
    return {"files": p.files, "warnings": p.warnings}
