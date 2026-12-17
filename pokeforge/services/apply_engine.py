# PokeForge — apply engine for the CURRENT pokeemerald-expansion layout
#
# Workflow ported from the web app: Validate -> Dry-Run plan -> Backup ->
# Apply -> (optional) Build check. The engine patches a real checkout on
# disk, wrapping every insertion in PokeForge marker comments so patches
# stay idempotent and reversible.
#
# SAFETY MODEL (schema v4 reliability rework):
#   * every file modification goes through the central transaction manager
#     (services/transactions.py): preflight -> stage -> validate -> atomic
#     replace -> DB ops, with automatic rollback (PF-001..003);
#   * the backup row (full versioned snapshot manifest, PF-004) is created
#     BEFORE the first byte of the checkout changes (PF-003);
#   * the structural compatibility of the checkout is verified per feature
#     BEFORE patching (compat.ensure_supported — PF-009/011/012); a missing
#     anchor raises AnchorNotFound instead of appending blindly;
#   * staged outputs pass structural generated-code validation before the
#     commit (PF-014).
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
from ..compat import IncompatibleExpansion, ensure_supported
from ..constants import STARTER_AREA_MAPS, WILD_MAP_BASE_LABELS
from ..db import Database, row_to_camel
from ..codegen import to_pascal_case
from . import atomic_io, transactions
from .patch_text import (MARKER_BEGIN, MARKER_END, _append_block,
                         _remove_marked, apply_block, apply_starter_area_distribution,
                         apply_starter_override, insert_after_line,
                         insert_array_entry, insert_before_line, make_block,
                         merge_wild_encounters, remove_block,
                         replace_array_init, sync_opponents_header,
                         sync_type_table)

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
# Errors
# ---------------------------------------------------------------------------


class PlanBlocked(Exception):
    pass


class PlanConflictError(Exception):
    """PF-105: the expansion source changed between plan creation and this
    apply. The plan is invalidated; the user re-plans or inspects the diff."""


class PlanApplyError(Exception):
    """The transactional apply failed; the checkout is unchanged."""


class MissingTarget(RuntimeError):
    """A required target file disappeared between preflight and staging."""


def _read(path: str) -> str:
    return atomic_io.read_text(path)


def _write(path: str, content: str) -> None:
    atomic_io.atomic_write(path, content)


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
# Feature keys for the compatibility preflight
# ---------------------------------------------------------------------------

def _compat_features(entity_type: str, project: Dict[str, Any]) -> List[str]:
    features = [{"species": "species", "move": "move", "type": "type",
                 "ability": "ability", "item": "item", "status": "status",
                 "encounters": "encounters", "trainers": "trainers",
                 }.get(entity_type, entity_type)]
    if entity_type == "species" and project.get("starter_area_distribution", 1):
        features.append("starter_distribution")
    return features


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
            if db.find_mechanic(project_id, "move_effect", entity_constant):
                steps.append(codegen.ChangeStep(
                    "src/data/battle_scripts/pokeforge_effects.s", "replace",
                    "Custom battle script for the move's visual effect graph", "medium", []))
                steps.append(codegen.ChangeStep(
                    "include/constants/battle_move_effects.h", "insert",
                    "EFFECT_ enum entry for the custom move effect", "low", []))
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
            ]
            if db.find_mechanic(project_id, "ability", entity_constant):
                steps.append(codegen.ChangeStep(
                    "src/data/battle_scripts/pokeforge_effects.s", "replace",
                    "Ability trigger script for the visual event model", "high",
                    ["Generated battle-script; C hooks documented in the source preview"]))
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
            ]
            if db.find_mechanic(project_id, "status", entity_constant):
                steps.append(codegen.ChangeStep(
                    "src/data/battle_scripts/pokeforge_effects.s", "replace",
                    "Status tick/removal script for the functional status model",
                    "high", []))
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
    # PF-036: plugin validation hooks — extra rules without forking.
    # PF-106: a failing plugin is quarantined and REPORTED (the plan's
    # validation is degraded, never silently skipped) — a failed
    # validation hook must be distinguishable from "no warnings".
    try:
        from .. import plugins
        extras = []
        for result in plugins.manager().run_hook("validate_entity",
                                                 entity_type, data or {}):
            if isinstance(result, str):
                extras.append(result)
            elif isinstance(result, (list, tuple)):
                extras.extend(str(r) for r in result)
        for extra in extras:
            if extra.startswith("error"):
                plan.errors.append(extra)
                plan.is_blocked = True
            elif extra:
                plan.warnings.append(extra)
        failures = [f for f in plugins.manager().plugin_failures()
                    if f.get("hook") in ("validate_entity", "load")]
        if failures:
            plan.validation_degraded = True
            policy = "fail-open"
            try:
                policy = (db.get_setting("plugin_validation_policy")
                          or "fail-open")
            except Exception:
                pass
            for failure in failures:
                version = (" v%s" % failure["version"]) if failure.get("version") else ""
                message = ("plugin validation degraded: %s%s (%s): %s"
                           % (failure["plugin"], version, failure["hook"],
                              failure["error"]))
                plan.warnings.append(message)
                if (failure.get("validation_critical")
                        and policy == "fail-closed"):
                    plan.errors.append(
                        message + " — fail-closed policy blocks the apply "
                        "until the plugin is fixed/disabled")
                    plan.is_blocked = True
    except Exception as e:
        # the plugin subsystem itself must never break plan creation, but
        # unavailability is now VISIBLE (PF-106), never a silent pass
        plan.validation_degraded = True
        plan.warnings.append("plugin validation unavailable: %s" % e)

    # PF-105 source conflict guard: record the SHA-256 of every target file
    # at plan-creation time; apply re-verifies and refuses on external drift
    try:
        project = db.get_project(project_id) or {}
        base_path = project.get("base_path")
        if base_path and os.path.isdir(base_path):
            from . import tx_journal as _txj
            before_hashes: Dict[str, str] = {}
            for rel in sorted({s.target_file for s in plan.steps}):
                full = os.path.join(base_path, rel)
                if os.path.isfile(full):
                    digest = _txj.sha256_file(full)
                    if digest:
                        before_hashes[rel] = digest
            plan.before_hashes = before_hashes
    except Exception:
        plan.before_hashes = {}

    plan_id = db.save_plan(project_id, plan)
    return plan, plan_id


# ---------------------------------------------------------------------------
# Apply — port of POST /api/apply + transactional file patching
# ---------------------------------------------------------------------------


class _Patcher:
    """Collects staged writes for every touched file (into the transaction).

    Nothing is written to disk until the transaction commits; before-content
    for each staged file lives in the transaction's snapshot."""

    def __init__(self, tx: "transactions.Transaction", base_path: str):
        self.tx = tx
        self.base_path = base_path
        self.files: List[Dict[str, Any]] = []
        self.warnings: List[str] = []

    def read(self, rel: str) -> str:
        full = os.path.join(self.base_path, rel)
        if not os.path.isfile(full):
            # preflight (compat + transaction) guarantees required files; a
            # missing file here is a race or a stale requirement list — fatal.
            raise MissingTarget("file missing from the checkout during apply: %s" % rel)
        return _read(full)

    def write(self, rel: str, after: str, before: Optional[str] = None,
              required: bool = False) -> None:
        changed = self.tx.stage_write(rel, after, required=required)
        if changed:
            self.files.append({"path": rel, "before": before, "after": after})

    def delete_file(self, rel: str, before: str) -> None:
        if self.tx.stage_delete(rel):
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
        after, _ = remove_block(before, "POKEFORGE_SPECIES")
        if constants:
            after = apply_block(after, "POKEFORGE_SPECIES", include_line, kind, pattern)
        p.write(rel, after, before)

    return constants


def _sync_generated_file(p: _Patcher, rel: str, content: str) -> None:
    """Stage a create/update (or removal when content is empty) of a
    generated file owned by PokeForge."""
    full = os.path.join(p.base_path, rel)
    if content:
        before = _read(full) if os.path.isfile(full) else None
        if before != content:
            p.write(rel, content, before)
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
        raise MissingTarget(
            "could not update wild encounters (the checkout's "
            "%s is not valid JSON): %s" % (WILD_ENCOUNTERS_JSON, e))

    # starter bag
    before = p.read(STARTER_CHOOSE_C)
    after = apply_starter_override(before, constants)
    p.write(STARTER_CHOOSE_C, after, before)


def _apply_species(db: Database, plan: Dict[str, Any], p: _Patcher,
                   project: Dict[str, Any], mode: str) -> None:
    constant = plan["entity_constant"]

    # 1. enum entry in include/constants/species.h
    before = p.read("include/constants/species.h")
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
    after, _ = remove_block(before, constant)
    if plan["mode"] != "delete":
        after = apply_block(after, constant, "    %s," % constant, "enum",
                            pattern=r"^\s*MOVES_COUNT_DYNAMAX,")
    p.write("include/constants/moves.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/moves_info.h")
        after, _ = remove_block(before, constant)
        after = apply_block(after, constant, codegen.move_info_entry(data),
                            "array_entry")
        p.write("src/data/moves_info.h", after, before)


def _apply_type(db: Database, plan: Dict[str, Any], p: _Patcher, mode: str) -> None:
    constant = plan["entity_constant"]

    # 1. enum Type in include/constants/pokemon.h
    before = p.read("include/constants/pokemon.h")
    after, _ = remove_block(before, constant)
    if mode != "delete":
        after = apply_block(after, constant, "    %s," % constant, "enum",
                            pattern=r"^\s*NUMBER_OF_MON_TYPES")
    p.write("include/constants/pokemon.h", after, before)

    # 2. types_info.h — effectiveness table + gTypesInfo entry
    before = p.read("src/data/types_info.h")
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
    after, _ = remove_block(before, constant)
    if plan["mode"] != "delete":
        after = apply_block(after, constant, "    %s," % constant, "enum",
                            pattern=r"^\s*ABILITIES_COUNT_GEN9,")
    p.write("include/constants/abilities.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/abilities.h")
        after, _ = remove_block(before, constant)
        after = apply_block(after, constant, codegen.ability_entry(data),
                            "array_entry")
        p.write("src/data/abilities.h", after, before)


def _apply_item(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/items.h")
    after, _ = remove_block(before, constant)
    if plan["mode"] != "delete":
        after = apply_block(after, constant, "    %s," % constant, "enum",
                            pattern=r"^\s*ITEMS_COUNT,")
    p.write("include/constants/items.h", after, before)
    if plan["mode"] != "delete" and data:
        before = p.read("src/data/items.h")
        after, _ = remove_block(before, constant)
        after = apply_block(after, constant, codegen.item_entry(data),
                            "array_entry")
        p.write("src/data/items.h", after, before)


def _apply_status(plan: Dict[str, Any], p: _Patcher, data: Optional[Dict[str, Any]]) -> None:
    constant = plan["entity_constant"]
    before = p.read("include/constants/battle.h")
    after, _ = remove_block(before, constant)
    if plan["mode"] != "delete":
        status_id = (data or {}).get("statusId") or 1
        content = ("// PokeForge custom status (logic requires manual battle code)\n"
                   "#define %s %s" % (constant, status_id))
        after = apply_block(after, constant, content, "append")
    p.write("include/constants/battle.h", after, before)


def _apply_trainers(db: Database, plan: Dict[str, Any], p: _Patcher) -> None:
    """Rebuild every PokeForge trainer block in src/data/trainers.party from
    the project's trainer rows, and register their ids in opponents.h."""
    rows = db.list_entities("trainers", plan["project_id"])
    labels = [codegen.trainer_party_label(t) for t in rows]

    before = p.read(TRAINERS_PARTY)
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
    after = sync_opponents_header(before, labels)
    p.write(OPPONENTS_H, after, before)


def _apply_mechanics(db: Database, plan: Dict[str, Any], p: _Patcher) -> None:
    """Stage the battle-script files for any visual mechanics graph attached
    to the entity being applied (PF-020..025). The mechanics module owns
    generation; this only routes the write through the transaction."""
    from . import mechanics
    mech = db.find_mechanic(plan["project_id"],
                            mechanics.KIND_FOR_ENTITY.get(plan["entity_type"], ""),
                            plan["entity_constant"])
    if not mech:
        return
    records = mechanics.stage_script_files(db, plan["project_id"], p.tx,
                                            p.base_path)
    p.files.extend(records)


def _patch_files_for_plan(
    db: Database, plan: Dict[str, Any], base_path: str, project: Dict[str, Any],
    tx: Optional["transactions.Transaction"] = None,
) -> Dict[str, Any]:
    """Stage every file change the plan needs into a transaction."""
    own_tx = tx is None
    if own_tx:
        tx = transactions.Transaction(db, plan["project_id"], base_path,
                                      "patch %s %s" % (plan["mode"], plan["entity_type"]),
                                      category="apply")
    p = _Patcher(tx, base_path)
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
        if rows:
            merged = merge_wild_encounters(json.loads(before), rows)
            p.write(WILD_ENCOUNTERS_JSON, json.dumps(merged, indent=2) + "\n", before)
    elif entity_type == "trainers":
        _apply_trainers(db, plan, p)

    _apply_mechanics(db, plan, p)

    if own_tx:
        _add_structural_validators(tx, db, plan["project_id"], base_path)
        tx.commit()
        # PF-101: our own (verified) write to the anchors is a KNOWN
        # transition — teach the pin so drift keeps meaning "external edit"
        _refresh_pin(db, project, "reapply %s %s" % (mode, entity_type))
    return {"files": p.files, "warnings": p.warnings, "tx": tx}


def _add_structural_validators(tx: "transactions.Transaction", db: Database,
                               project_id: str, base_path: str) -> None:
    """PF-014: validate every staged output BEFORE any file is replaced."""
    from . import generated_checks
    tx.add_validator(generated_checks.staged_files_validator(tx),
                     "generated-code structural validation")


def _plan_conflicts(db: Database, plan: Dict[str, Any],
                   base_path: str) -> List[str]:
    """PF-105: paths whose live content no longer matches the hash captured
    when the plan was created (another tool — or another apply — changed the
    source in between)."""
    before_hashes = plan.get("before_hashes") or {}
    if not before_hashes:
        return []  # legacy plans without a hash capture: nothing to check
    drifted: List[str] = []
    from . import tx_journal
    for rel, expected in before_hashes.items():
        full = os.path.join(base_path, rel)
        current = tx_journal.sha256_file(full) if os.path.isfile(full) else None
        if current != expected:
            drifted.append(rel)
    return drifted


def _refresh_pin(db: Database, project: Dict[str, Any], reason: str) -> None:
    """PF-101 known-transition bookkeeping: teach the engine pin the state
    PokeForge itself just wrote (applies, re-applies, restores), so drift
    detection keeps meaning "changed OUTSIDE PokeForge". The transaction
    layer already verified every target hash before commit."""
    try:
        from . import engine_lock
        engine_lock.refresh_anchors(db, project, reason=reason)
    except Exception:
        pass  # pin bookkeeping must never break a completed change


def apply_plan(
    db: Database,
    plan_id: str,
    patch_files: bool = True,
) -> Dict[str, Any]:
    """Apply a change plan.

    Order of operations (PF-003 + Phase 0):
      0. startup-equivalent crash recovery for this project + single-writer
         project lock (Phase 0: no apply ever coexists with an unresolved
         transaction or a second PokeForge process);
      1. structural compatibility preflight for the plan's feature;
      1b. PF-105 source conflict guard: every target must still hash to its
         plan-creation value;
      2. create the recovery-point backup row (full snapshot manifest)
         BEFORE any checkout file changes;
      3. stage all file modifications in a transaction, validate the staged
         outputs, atomically replace, then run the deferred DB operations;
      4. attach the actual file records to the backup row.

    On ANY failure the transaction rolls every file back and raises
    PlanApplyError; the checkout is unchanged (the pre-modification backup
    remains as an audit record)."""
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
    tx_info: Dict[str, Any] = {"state": "skipped"}

    if patch_files and base_path and os.path.isdir(base_path):
        # 0. Phase 0: resolve crashed transactions first, then take the
        #    single-writer lock for the whole apply
        from . import project_lock, tx_recovery
        recovery = tx_recovery.recover_project(db, project or {})
        if recovery.quarantined:
            raise PlanApplyError(
                "This project has quarantined transaction(s) awaiting manual "
                "recovery (%s). Resolve them in the Recovery Centre before "
                "applying changes." % ", ".join(
                    q["id"] for q in recovery.quarantined))
        lock = project_lock.ProjectLock(base_path)
        lock.acquire(purpose="apply")
        try:
            # 1. compatibility preflight — missing anchors are fatal, never skips
            for feature in _compat_features(plan["entity_type"], project or {}):
                ensure_supported(base_path, feature)

            # 1b. PF-105: the source must not have drifted since planning
            drifted = _plan_conflicts(db, plan, base_path)
            if drifted:
                raise PlanConflictError(
                    "The expansion source changed after this plan was created "
                    "(edited outside PokeForge or by another apply):\n  - %s\n"
                    "The plan is invalidated. Build the plan again, or inspect "
                    "the diff in Build & Safety first." % "\n  - ".join(drifted))

            # 2. recovery point BEFORE modification (full versioned snapshot)
            backup = db.create_backup(
                project_id,
                "Before applying %s %s %s" % (plan["mode"], plan["entity_type"],
                                              plan["entity_constant"]),
                entity_type=plan["entity_type"],
                entity_constant=plan["entity_constant"],
                files=[],
            )

            # 3. transactional patching
            tx = transactions.Transaction(
                db, project_id, base_path,
                "apply %s %s %s" % (plan["mode"], plan["entity_type"],
                                    plan["entity_constant"]),
                category="apply")
            try:
                result = _patch_files_for_plan(db, plan, base_path, project or {}, tx=tx)
                _add_structural_validators(tx, db, project_id, base_path)
                tx.add_db_op(db.mark_plan_applied, plan_id)
                tx.add_db_op(db.attach_backup_files, backup["id"], result["files"])
                commit = tx.commit()
                files_record = result["files"]
                warnings.extend(result["warnings"])
                tx_info = {"id": commit["id"], "state": "COMMITTED"}
                # PF-101: this verified write is a known anchor transition
                _refresh_pin(db, project or {}, "apply %s %s"
                             % (plan["mode"], plan["entity_type"]))
            except (transactions.TransactionError, IncompatibleExpansion,
                    MissingTarget, transactions.ExternalEditConflict) as e:
                raise PlanApplyError(str(e)) from e
        finally:
            lock.release()
    elif patch_files:
        warnings.append(
            "No expansion checkout configured — change recorded in the database only. "
            "Set a checkout path in Settings to patch files directly."
        )
        backup = db.create_backup(
            project_id,
            "Before applying %s %s %s" % (plan["mode"], plan["entity_type"],
                                          plan["entity_constant"]),
            entity_type=plan["entity_type"],
            entity_constant=plan["entity_constant"],
            files=[],
        )
        db.mark_plan_applied(plan_id)
    else:
        backup = db.create_backup(
            project_id,
            "Before applying %s %s %s" % (plan["mode"], plan["entity_type"],
                                          plan["entity_constant"]),
            entity_type=plan["entity_type"],
            entity_constant=plan["entity_constant"],
            files=[],
        )
        db.mark_plan_applied(plan_id)

    return {"ok": True, "backup": backup, "files": files_record,
            "warnings": warnings, "transaction": tx_info}


# ---------------------------------------------------------------------------
# Backup file restore
# ---------------------------------------------------------------------------


def restore_backup_files(db: Database, backup_id: str) -> Dict[str, Any]:
    """Revert file changes recorded in a backup. Only files whose current
    content still matches the recorded 'after' are reverted (user edits are
    preserved). Every write is atomic, guarded by the single-writer lock
    and preceded by the crash-recovery scan."""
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
    from . import project_lock, tx_recovery
    tx_recovery.recover_project(db, project or {})
    lock = project_lock.ProjectLock(base_path)
    lock.acquire(purpose="restore")
    try:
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
                    atomic_io.atomic_delete(full)
                else:
                    _write(full, before)
                reverted.append(f["path"])
            else:
                skipped.append("%s (modified since apply)" % f["path"])
    finally:
        lock.release()
    if reverted:
        # PF-101: a restore is a known transition too (files returned to
        # their recorded pre-apply bytes)
        _refresh_pin(db, project or {}, "restore backup")
    return {"reverted": reverted, "skipped": skipped}


# ---------------------------------------------------------------------------
# Smart-builder hooks — re-apply patches straight from the database, outside
# the normal plan flow. All of these are idempotent: blocks are removed
# before being re-added, and shared files are regenerated wholesale.
# Every write is transactional (stage -> validate -> atomic replace).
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
    always rebuild every project row in one pass."""
    entity_type = _ENTITY_ALIASES.get(entity_type, entity_type)
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}
    from . import project_lock
    plan = {
        "entity_type": entity_type,
        "mode": mode,
        "entity_constant": constant,
        "project_id": project_id,
    }
    lock = project_lock.ProjectLock(base_path)
    lock.acquire(purpose="reapply")
    try:
        try:
            for feature in _compat_features(entity_type, project):
                ensure_supported(base_path, feature)
            return _patch_files_for_plan(db, plan, base_path, project)
        except IncompatibleExpansion as e:
            return {"files": [], "warnings": [str(e)]}
        except transactions.TransactionError as e:
            return {"files": [], "warnings": ["re-apply failed: %s" % e]}
    finally:
        lock.release()


def resync_all_files(db: Database, project_id: str) -> Dict[str, Any]:
    """Regenerate every PokeForge patch in the checkout from the database.

    Idempotent full resync used by the smart builder when files have drifted
    (hand edits, half-applied patches, deleted generated files). Holds the
    single-writer lock for the whole pass and runs the crash-recovery scan
    first (Phase 0)."""
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    files: List[Dict[str, Any]] = []
    warnings: List[str] = []
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}

    from . import project_lock, tx_recovery
    tx_recovery.recover_project(db, project)
    lock = project_lock.ProjectLock(base_path)
    lock.acquire(purpose="resync")
    try:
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
    finally:
        lock.release()
    return {"files": files, "warnings": warnings}


def strip_orphan_marker_blocks(base_path: str,
                               db: Optional[Database] = None,
                               project_id: str = "") -> List[str]:
    """Remove PokeForge marker blocks that lost their closing (or opening)
    marker — the result of hand edits or interrupted applies — transactionally.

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
    touched: Dict[str, str] = {}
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
            touched[rel] = "\n".join(out)
    if touched and db and project_id:
        from . import project_lock
        lock = project_lock.ProjectLock(base_path)
        lock.acquire(purpose="strip-orphans")
        try:
            tx = transactions.Transaction(db, project_id, base_path,
                                          "strip orphan marker blocks",
                                          category="repair")
            for rel, content in touched.items():
                tx.stage_write(rel, content, required=True)
            _add_structural_validators(tx, db, project_id, base_path)
            tx.commit()
        finally:
            lock.release()
    elif touched:  # no DB context (standalone script use): atomic writes
        for rel, content in touched.items():
            _write(os.path.join(base_path, rel), content)
    return stripped


def regenerate_species_files(db: Database, project_id: str) -> Dict[str, Any]:
    """Regenerate the shared custom-species files (info + learnsets +
    includes) without touching anything else."""
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return {"files": [], "warnings": ["No expansion checkout configured."]}
    ensure_supported(base_path, "species")
    tx = transactions.Transaction(db, project_id, base_path,
                                  "regenerate custom species files",
                                  category="apply")
    p = _Patcher(tx, base_path)
    try:
        _regenerate_species_files(db, project_id, p)
        _add_structural_validators(tx, db, project_id, base_path)
        tx.commit()
    except (transactions.TransactionError, IncompatibleExpansion) as e:
        raise PlanApplyError(str(e)) from e
    return {"files": p.files, "warnings": p.warnings}
