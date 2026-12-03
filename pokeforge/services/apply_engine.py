# PokeForge — apply engine
# The safe workflow ported from the web app: Validate -> Dry-Run plan ->
# Backup -> Apply -> (optional) Build check. Unlike the web app (which only
# recorded intent), the desktop engine can also patch a real
# pokeemerald-expansion checkout on disk, wrapping every insertion in
# PokeForge marker comments so it stays idempotent and reversible.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from .. import codegen
from ..constants import BUILTIN_ABILITIES, POKEMON_TYPES
from ..db import Database, camel_to_row, row_to_camel

MARKER_BEGIN = "// >>> PokeForge: {constant} >>>"
MARKER_END = "// <<< PokeForge: {constant} <<<"

# ---------------------------------------------------------------------------
# Section slicing from generated code blocks
# ---------------------------------------------------------------------------


def _section(code: str, n: int) -> str:
    """Extract section 'n' from a generated block.

    Sections are delimited by lines like '// ---- 3. src/... ----'.
    """
    lines = code.split("\n")
    start = None
    out: List[str] = []
    for i, line in enumerate(lines):
        m = re.match(r"^// ---- (\d+)\.", line.strip())
        if m:
            num = int(m.group(1))
            if num == n:
                start = i + 1
                continue
            if start is not None:
                break
        if start is not None:
            out.append(line)
    # strip leading/trailing blank lines
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Entity -> target file maps (relative to the expansion checkout)
# ---------------------------------------------------------------------------


def species_folder(constant: str) -> str:
    return constant.replace("SPECIES_", "").lower()


def patch_targets(entity_type: str, constant: str) -> List[Dict[str, Any]]:
    """Describe where the generated code lands inside the checkout.

    Each target: {rel, kind, section} where kind is one of
    define | array_entry | append | create_folder | json_wild | json_trainers.
    """
    if entity_type == "species":
        return [
            {"rel": "include/constants/species.h", "kind": "define", "section": 1,
             "prefix": "#define SPECIES_"},
            {"rel": "src/data/pokemon/species_info.h", "kind": "array_entry", "section": 3},
            {"rel": "src/data/graphics/pokemon.h", "kind": "append", "section": 4},
            {"rel": "src/data/pokemon/level_up_learnsets/gen_9.h", "kind": "append", "section": 5},
            {"rel": "src/data/pokemon/teachable_learnsets.h", "kind": "append", "section": 6},
            {"rel": "graphics/pokemon/%s/" % species_folder(constant), "kind": "create_folder",
             "section": None},
        ]
    if entity_type == "move":
        return [
            {"rel": "include/constants/moves.h", "kind": "define", "section": 1,
             "prefix": "#define MOVE_"},
            {"rel": "src/data/battle_moves.h", "kind": "array_entry", "section": 2},
            {"rel": "data/battle_scripts_1.s", "kind": "append", "section": 3},
            {"rel": "include/battle_scripts.h", "kind": "append", "section": 4},
        ]
    if entity_type == "type":
        return [
            {"rel": "include/constants/types.h", "kind": "define", "section": 1,
             "prefix": "#define TYPE_"},
            {"rel": "src/data/type_effectiveness.h", "kind": "append", "section": 2},
        ]
    if entity_type == "ability":
        return [
            {"rel": "include/constants/abilities.h", "kind": "define", "section": 1,
             "prefix": "#define ABILITY_"},
            {"rel": "src/data/text/abilities.h", "kind": "array_entry", "section": 2},
        ]
    if entity_type == "item":
        return [
            {"rel": "include/constants/items.h", "kind": "define", "section": 1,
             "prefix": "#define ITEM_"},
            {"rel": "src/data/items.h", "kind": "array_entry", "section": 2},
        ]
    if entity_type == "status":
        return [
            {"rel": "include/constants/battle.h", "kind": "define", "section": 1,
             "prefix": "#define STATUS_"},
            {"rel": "data/battle_scripts_1.s", "kind": "append", "section": 3},
        ]
    return []


def file_map_for_entity(entity_type: str) -> List[str]:
    if entity_type == "species":
        return [
            "include/constants/species.h", "src/data/pokemon/species_info.h",
            "src/data/graphics/pokemon.h", "graphics/pokemon/",
        ]
    if entity_type == "move":
        return ["include/constants/moves.h", "src/data/battle_moves.h", "data/battle_scripts_1.s"]
    if entity_type == "type":
        return ["include/constants/types.h", "src/data/type_effectiveness.h"]
    if entity_type == "ability":
        return ["include/constants/abilities.h", "src/data/text/abilities.h"]
    if entity_type == "item":
        return ["include/constants/items.h", "src/data/items.h", "graphics/items/"]
    if entity_type == "status":
        return ["include/constants/battle.h", "data/battle_scripts_1.s"]
    return []


# ---------------------------------------------------------------------------
# Plan generation (dry run) — port of POST /api/plan
# ---------------------------------------------------------------------------


def build_plan(
    db: Database,
    project_id: str,
    mode: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Tuple[codegen.ChangePlan, str]:
    type_rows = db.list_entities("types", project_id)
    ability_rows = db.list_entities("abilities", project_id)
    move_rows = db.list_entities("moves", project_id)

    known_types = [t["constant_name"] for t in type_rows] + [t["constant"] for t in POKEMON_TYPES]
    known_abilities = [a["constant_name"] for a in ability_rows] + [a["constant"] for a in BUILTIN_ABILITIES]
    known_moves = [m["constant_name"] for m in move_rows]

    entity_constant = ""
    generated_code = ""
    errors: List[str] = []
    warnings: List[str] = []
    steps: List[codegen.ChangeStep] = []

    if mode == "delete" and entity_id:
        row = db.get_entity(entity_type, entity_id)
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
            if target["kind"] == "create_folder":
                steps.append(codegen.ChangeStep(
                    target["rel"], "delete", "Remove asset folder", "high",
                    ["Backup recommended"],
                ))
            else:
                steps.append(codegen.ChangeStep(
                    target["rel"], "delete",
                    "Remove PokeForge block for %s" % entity_constant, "medium", [],
                ))
    else:
        data = data or {}
        if entity_type == "species":
            entity_constant = str(data.get("constantName", ""))
            learnset = data.get("learnsetMoves") or []
            evolutions = data.get("evolutions") or []
            generated_code = codegen.generate_species_code(data, learnset, evolutions)
            issues = codegen.validate_species(data, known_types, known_abilities, known_moves)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            for target in patch_targets("species", entity_constant):
                reason = {
                    "include/constants/species.h": "#define %s" % entity_constant,
                    "src/data/pokemon/species_info.h": "gSpeciesInfo[] entry",
                    "src/data/graphics/pokemon.h": "INCGFX_* macros",
                    "src/data/pokemon/level_up_learnsets/gen_9.h": "LevelUpMove array",
                    "src/data/pokemon/teachable_learnsets.h": "Teachable list",
                }.get(target["rel"], target["rel"])
                risk = "medium" if "species_info" in target["rel"] or "learnsets" in target["rel"] else "low"
                step_warnings = []
                if target["kind"] == "create_folder":
                    step_warnings = [
                        "Add: anim_front.png, back.png, normal.pal, shiny.pal, icon.png, footprint.png"
                    ]
                steps.append(codegen.ChangeStep(target["rel"], "insert", reason, risk, step_warnings))
        elif entity_type == "move":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_move_code(data)
            issues = codegen.validate_move(data, known_types)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/moves.h", "insert",
                                   "#define %s" % entity_constant, "low", []),
                codegen.ChangeStep("src/data/battle_moves.h", "insert",
                                   "gBattleMoves[] entry", "medium", []),
                codegen.ChangeStep("data/battle_scripts_1.s", "insert",
                                   "BattleScript label", "medium", []),
                codegen.ChangeStep("include/battle_scripts.h", "insert",
                                   "extern declaration", "low", []),
            ]
        elif entity_type == "type":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_type_code(data, known_types)
            issues = codegen.validate_type(data, known_types)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/types.h", "insert",
                                   "#define %s" % entity_constant, "low", []),
                codegen.ChangeStep("src/data/type_effectiveness.h", "insert",
                                   "Extend type chart", "high", ["Affects all type matchups"]),
            ]
        elif entity_type == "ability":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_ability_code(data)
            issues = codegen.validate_ability(data, known_abilities)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/abilities.h", "insert",
                                   "#define %s" % entity_constant, "low", []),
                codegen.ChangeStep("src/data/text/abilities.h", "insert",
                                   "Name/description text", "low", []),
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
                                   "#define %s" % entity_constant, "low", []),
                codegen.ChangeStep("src/data/items.h", "insert",
                                   "gItems[] entry", "medium", []),
                codegen.ChangeStep("graphics/items/", "create_folder",
                                   "Icon PNG", "low", []),
            ]
        elif entity_type == "status":
            entity_constant = str(data.get("constantName", ""))
            generated_code = codegen.generate_status_code(data)
            issues = codegen.validate_status(data)
            errors = [i.message for i in issues if i.severity == "error"]
            warnings = [i.message for i in issues if i.severity == "warning"]
            steps = [
                codegen.ChangeStep("include/constants/battle.h", "insert",
                                   "#define %s" % entity_constant, "medium", []),
                codegen.ChangeStep("data/battle_scripts_1.s", "insert",
                                   "Status tick-down script", "high", []),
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
    return "%s\n%s\n%s" % (MARKER_BEGIN.format(constant=constant), content, MARKER_END.format(constant=constant))


def remove_block(text: str, constant: str) -> Tuple[str, bool]:
    begin = MARKER_BEGIN.format(constant=constant)
    end = MARKER_END.format(constant=constant)
    if begin not in text or end not in text:
        return text, False
    start = text.index(begin)
    stop = text.index(end) + len(end)
    # swallow one trailing newline
    if stop < len(text) and text[stop] == "\n":
        stop += 1
    # swallow the blank line before, if any
    pre = text[:start]
    if pre.endswith("\n\n"):
        start -= 1
    return text[:start] + text[stop:], True


def insert_define(text: str, block: str, prefix: str) -> str:
    """Insert after the last '#define <PREFIX>...' line; append at EOF otherwise."""
    lines = text.split("\n")
    last_idx = None
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            last_idx = i
    if last_idx is None:
        return _append_block(text, block)
    lines.insert(last_idx + 1, block)
    return "\n".join(lines)


def insert_array_entry(text: str, block: str) -> str:
    """Insert before the final '};' closing an array initializer."""
    idx = text.rfind("\n};")
    if idx == -1:
        idx = text.rfind("\n};") if "}; " not in text else -1
    if idx == -1:
        # try last line that is exactly '};'
        lines = text.split("\n")
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "};":
                lines.insert(i, block)
                return "\n".join(lines)
        return _append_block(text, block)
    return text[:idx] + "\n" + block + text[idx:]


def _append_block(text: str, block: str) -> str:
    if not text.endswith("\n"):
        text += "\n"
    return text + "\n" + block + "\n"


def apply_block(text: str, constant: str, content: str, kind: str, prefix: str = "") -> str:
    """Idempotently place a marker block into file text."""
    text, _removed = remove_block(text, constant)
    block = make_block(constant, content)
    if kind == "define":
        return insert_define(text, block, prefix)
    if kind == "array_entry":
        return insert_array_entry(text, block)
    return _append_block(text, block)


# ---------------------------------------------------------------------------
# JSON merging for wild encounters / trainers
# ---------------------------------------------------------------------------


def merge_wild_encounters(existing: Dict[str, Any], encounters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge encounter rows (snake_case) into the expansion wild_encounters.json
    structure: {"wild_mons": [{"map": ..., "label": ..., "grass_mn": {...}}]}"""
    wild = existing
    if not isinstance(wild, dict):
        raise ValueError("wild_encounters.json is not a JSON object")
    mons_list = wild.setdefault("wild_mons", [])

    by_map: Dict[str, List[Dict[str, Any]]] = {}
    for e in encounters:
        by_map.setdefault(e["map_label"], []).append(e)

    for map_label, encs in by_map.items():
        entry = None
        for candidate in mons_list:
            if candidate.get("map") == map_label:
                entry = candidate
                break
        if entry is None:
            entry = {"map": map_label, "label": encs[0]["location"]}
            mons_list.append(entry)
        by_method: Dict[str, List[Dict[str, Any]]] = {}
        for e in encs:
            by_method.setdefault(e["method"], []).append(e)
        for method, m_encs in by_method.items():
            key = method + "_mn"
            mons = []
            for e in m_encs:
                mon = {
                    "min_level": e["min_level"],
                    "max_level": e["max_level"],
                    "species": e["species_constant"],
                }
                if e.get("held_item_constant"):
                    mon["held_item"] = e["held_item_constant"]
                if e.get("form_id") is not None:
                    mon["form"] = e["form_id"]
                mons.append(mon)
            entry[key] = {"encounter_rate": m_encs[0]["encounter_rate"], "mons": mons}
    return wild


def trainer_json_object(trainer_row: Dict[str, Any]) -> Dict[str, Any]:
    """Build a trainers.json object from a trainer row (snake_case, decoded)."""
    party = []
    for p in trainer_row.get("party") or []:
        mon: Dict[str, Any] = {
            "iv": p["iv"],
            "level": p["level"],
            "species": p["species_constant"],
            "nature": p.get("nature_constant") or "NATURE_HARDY",
            "moves": p.get("moves") or [],
        }
        if p.get("ability_constant"):
            mon["ability"] = p["ability_constant"]
        if p.get("held_item_constant"):
            mon["held_item"] = p["held_item_constant"]
        if p.get("gender"):
            mon["gender"] = p["gender"]
        if p.get("is_shiny"):
            mon["is_shiny"] = True
        if p.get("ball_constant"):
            mon["ball"] = p["ball_constant"]
        if p.get("form_id") is not None:
            mon["form"] = p["form_id"]
        party.append(mon)
    return {
        "trainer_class": trainer_row["trainer_class"],
        "name": trainer_row["trainer_name"],
        "party_size": trainer_row.get("party_size") or len(party),
        "party_type": "Double" if trainer_row.get("double_battle") else "Single",
        "ai_flags": trainer_row.get("ai_flags") or ["AI_FLAG_CHECK_BAD_MOVE"],
        "items": trainer_row.get("items") or [],
        "intro": trainer_row.get("intro_text") or "",
        "defeat": trainer_row.get("defeat_text") or "",
        "rematch_defeat": trainer_row.get("rematch_defeat_text") or "",
        "rematch_num": trainer_row.get("rematch_num", 0),
        "party": party,
    }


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
        result = _patch_files_for_plan(db, plan, base_path)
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


def _patch_files_for_plan(
    db: Database, plan: Dict[str, Any], base_path: str
) -> Dict[str, Any]:
    entity_type = plan["entity_type"]
    constant = plan["entity_constant"]
    mode = plan["mode"]
    files_record: List[Dict[str, Any]] = []
    warnings: List[str] = []

    def record(rel: str, before: Optional[str], after: Optional[str]) -> None:
        files_record.append({"path": rel, "before": before, "after": after})

    if mode == "delete":
        for target in patch_targets(entity_type, constant):
            rel = target["rel"]
            full = os.path.join(base_path, rel)
            if target["kind"] == "create_folder":
                if os.path.isdir(full):
                    # leave the folder; removing art irreversibly is too risky
                    warnings.append("Asset folder left in place: %s (remove manually)" % rel)
                continue
            if not os.path.isfile(full):
                continue
            before = _read(full)
            after, removed = remove_block(before, constant)
            if removed:
                _write(full, after)
                record(rel, before, after)
        return {"files": files_record, "warnings": warnings}

    generated = plan["generated_code"] or ""

    # species / move / type / ability / item / status — marker-block patching
    if entity_type in ("species", "move", "type", "ability", "item", "status"):
        for target in patch_targets(entity_type, constant):
            rel = target["rel"]
            kind = target["kind"]
            full = os.path.join(base_path, rel)
            if kind == "create_folder":
                if not os.path.isdir(full):
                    os.makedirs(full, exist_ok=True)
                    readme = os.path.join(full, "README.txt")
                    if not os.path.exists(readme):
                        _write(
                            readme,
                            "Asset folder created by PokeForge for %s.\n"
                            "Required files: anim_front.png, back.png, normal.pal, "
                            "shiny.pal, icon.png, footprint.png\n" % constant,
                        )
                continue
            content = _section(generated, target["section"])
            if not content:
                warnings.append("No generated content for %s (section %s)" % (rel, target["section"]))
                continue
            if not os.path.isfile(full):
                warnings.append("File not found in checkout, skipped: %s" % rel)
                continue
            before = _read(full)
            after = apply_block(before, constant, content, kind, target.get("prefix", ""))
            if after != before:
                _write(full, after)
                record(rel, before, after)
        return {"files": files_record, "warnings": warnings}

    # encounters / trainers — JSON merge patching
    if entity_type == "encounters":
        rel = "src/data/wild_encounters.json"
        full = os.path.join(base_path, rel)
        rows = db.list_entities("encounters", plan["project_id"])
        if rows and os.path.isfile(full):
            before = _read(full)
            try:
                data = json.loads(before)
                merged = merge_wild_encounters(data, rows)
                after = json.dumps(merged, indent=2) + "\n"
                _write(full, after)
                record(rel, before, after)
            except (ValueError, TypeError) as e:
                warnings.append("Could not merge %s: %s" % (rel, e))
        return {"files": files_record, "warnings": warnings}

    if entity_type == "trainers":
        rel = "src/data/trainers.json"
        full = os.path.join(base_path, rel)
        rows = db.list_entities("trainers", plan["project_id"])
        if rows and os.path.isfile(full):
            before = _read(full)
            try:
                data = json.loads(before)
                if not isinstance(data, list):
                    raise ValueError("trainers.json is not a JSON array")
                existing_keys = {
                    (t.get("trainer_class"), t.get("name")) for t in data if isinstance(t, dict)
                }
                for row in rows:
                    obj = trainer_json_object(row)
                    key = (obj["trainer_class"], obj["name"])
                    # replace existing entry with same class+name, else append
                    replaced = False
                    for i, t in enumerate(data):
                        if isinstance(t, dict) and (t.get("trainer_class"), t.get("name")) == key:
                            data[i] = obj
                            replaced = True
                            break
                    if not replaced and key not in existing_keys:
                        data.append(obj)
                after = json.dumps(data, indent=2) + "\n"
                _write(full, after)
                record(rel, before, after)
            except (ValueError, TypeError) as e:
                warnings.append("Could not merge %s: %s" % (rel, e))
        return {"files": files_record, "warnings": warnings}

    return {"files": files_record, "warnings": warnings}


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
                # file created by apply and later removed — nothing to do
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
