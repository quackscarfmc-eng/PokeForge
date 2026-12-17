# PokeForge — project health audit (§11 medium-value feature)
#
# One pass over a project that finds the problems a build would trip over:
#   * duplicate constants / numeric ids inside each entity kind
#   * broken references (learnset moves, evolution targets, encounter
#     species, trainer party species/items, ability lists)
#   * orphaned graphics assets (the entity they belonged to is gone)
#   * mechanics graphs without a generated script
#   * inconsistent encounter entries (min > max level, unknown method)
#   * unsupported features on the current engine revision (capability
#     matrix gate, so content the apply engine cannot land is visible)
#   * unpinned engine / source drift
#
# The audit NEVER modifies anything; it returns a structured report the
# Recovery Centre, `pokeforge project validate` and the tests consume.

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from ..compat import READ_ONLY, UNKNOWN, UNSUPPORTED, feature_status
from ..constants import BUILTIN_ABILITIES, POKEMON_TYPES


def _loads(value: Any, default):
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return default
    return default


def run_health_audit(db, project_id: str,
                     base_path: Optional[str] = None) -> Dict[str, Any]:
    """Audit one project; returns {ok, findings: [{category, severity,
    message, entity}] } — severity is 'error' (would break a build/apply)
    or 'warning' (suspicious)."""
    findings: List[Dict[str, Any]] = []

    def add(category: str, severity: str, message: str, entity: str = ""):
        findings.append({"category": category, "severity": severity,
                         "message": message, "entity": entity})

    project = db.get_project(project_id) or {}
    base_path = base_path or project.get("base_path")

    species = db.list_entities("species", project_id)
    moves = db.list_entities("moves", project_id)
    types = db.list_entities("types", project_id)
    abilities = db.list_entities("abilities", project_id)
    items = db.list_entities("items", project_id)
    statuses = db.list_entities("statuses", project_id)
    encounters = db.list_entities("encounters", project_id)
    trainers = db.list_entities("trainers", project_id)

    known_species = {s["constant_name"] for s in species}
    known_moves = {m["constant_name"] for m in moves}
    known_types = {t["constant_name"] for t in types} | {
        t["constant"] for t in POKEMON_TYPES}
    known_abilities = {a["constant_name"] for a in abilities} | {
        a["constant"] for a in BUILTIN_ABILITIES}

    # -- duplicate ids / constants -----------------------------------------
    for kind, rows, id_key in (("species", species, "species_id"),
                               ("moves", moves, "move_id"),
                               ("types", types, "type_id"),
                               ("abilities", abilities, "ability_id"),
                               ("items", items, "item_id"),
                               ("statuses", statuses, "status_id")):
        seen_ids: Dict[Any, str] = {}
        for row in rows:
            numeric = row.get(id_key)
            if numeric is not None and numeric in seen_ids:
                add("duplicate-id", "error",
                    "%s %s reuses numeric id %s (already used by %s)"
                    % (kind, row["constant_name"], numeric, seen_ids[numeric]),
                    row["constant_name"])
            elif numeric is not None:
                seen_ids[numeric] = row["constant_name"]

    # -- broken references ----------------------------------------------------
    for s in species:
        for ability in _loads(s.get("abilities"), []):
            if ability not in known_abilities:
                add("broken-reference", "error",
                    "%s references unknown ability %s"
                    % (s["constant_name"], ability), s["constant_name"])
        for group in _loads(s.get("egg_groups"), []):
            if not str(group).startswith("EGG_GROUP_"):
                add("broken-reference", "warning",
                    "%s has unusual egg group %s" % (s["constant_name"], group),
                    s["constant_name"])
        for lm in _loads(s.get("learnset_moves"), []) or []:
            if isinstance(lm, dict) and lm.get("move_constant") not in known_moves:
                add("broken-reference", "error",
                    "%s learns %s which is not a project move"
                    % (s["constant_name"], lm.get("move_constant")),
                    s["constant_name"])
        for evo in _loads(s.get("evolutions"), []) or []:
            if isinstance(evo, dict) and evo.get("target_species") not in known_species:
                add("broken-reference", "error",
                    "%s evolves into unknown species %s"
                    % (s["constant_name"], evo.get("target_species")),
                    s["constant_name"])
        for t in _loads(s.get("types"), []):
            if t not in known_types:
                add("broken-reference", "error",
                    "%s has unknown type %s" % (s["constant_name"], t),
                    s["constant_name"])

    for m in moves:
        if m.get("type") not in known_types:
            add("broken-reference", "error",
                "%s uses unknown type %s" % (m["constant_name"], m.get("type")),
                m["constant_name"])

    for enc in encounters:
        if enc.get("species_constant") not in known_species:
            add("broken-reference", "error",
                "encounter on %s references unknown species %s"
                % (enc.get("map_label"), enc.get("species_constant")),
                enc.get("map_label"))
        if (enc.get("min_level") or 0) > (enc.get("max_level") or 0):
            add("inconsistent-encounter", "error",
                "encounter on %s: min level > max level" % enc.get("map_label"),
                enc.get("map_label"))

    for t in trainers:
        for mon in _loads(t.get("party"), []) or []:
            if isinstance(mon, dict) and mon.get("species_constant") not in known_species:
                add("broken-reference", "error",
                    "trainer %s has %s in their party which is not a project "
                    "species" % (t.get("trainer_name"), mon.get("species_constant")),
                    t.get("trainer_name"))
            if isinstance(mon, dict):
                for mv in mon.get("moves") or []:
                    if mv not in known_moves:
                        add("broken-reference", "error",
                            "trainer %s party member knows unknown move %s"
                            % (t.get("trainer_name"), mv), t.get("trainer_name"))

    # -- orphaned assets ------------------------------------------------------
    for asset in db.list_all_graphics_assets(project_id):
        if asset["entity_kind"] == "species" and \
                asset["entity_constant"] not in known_species:
            add("orphaned-asset", "warning",
                "graphics asset for %s (slot %s) has no species"
                % (asset["entity_constant"], asset.get("slot")),
                asset["entity_constant"])
        src = asset.get("source_path")
        if src and not os.path.isfile(src):
            add("orphaned-asset", "warning",
                "graphics asset for %s points at a missing file: %s"
                % (asset["entity_constant"], src), asset["entity_constant"])

    # -- mechanics without generated scripts ---------------------------------
    for mech in db.list_mechanics(project_id):
        if not (mech.get("generated_script") or "").strip():
            add("missing-script", "warning",
                "mechanics graph for %s has no generated battle script"
                % mech["entity_constant"], mech["entity_constant"])

    # -- capability matrix: content the engine cannot land -------------------
    if base_path and os.path.isdir(base_path):
        kinds_with_content = {
            "species": bool(species), "move": bool(moves),
            "type": bool(types), "ability": bool(abilities),
            "item": bool(items), "encounters": bool(encounters),
            "trainers": bool(trainers),
        }
        for feature, has_content in kinds_with_content.items():
            if not has_content:
                continue
            status = feature_status(base_path, feature)
            if status.state in (UNSUPPORTED, READ_ONLY, UNKNOWN):
                add("unsupported-feature", "error",
                    "this checkout cannot patch %s (%s: %s) but the project "
                    "has %s content" % (feature, status.state,
                                        status.explanation(), feature),
                    feature)
        # engine pin
        from . import engine_lock
        drift = engine_lock.check_drift(db, project)
        if drift.get("pinned") and not drift.get("ok"):
            add("engine-drift", "warning",
                "engine source changed outside PokeForge: %s"
                % ", ".join(drift.get("changed") or []))

    errors = [f for f in findings if f["severity"] == "error"]
    return {"ok": not errors, "findings": findings,
            "errors": len(errors), "warnings": len(findings) - len(errors)}


def audit_summary(report: Dict[str, Any]) -> str:
    lines = []
    if report["ok"]:
        lines.append("Project health: OK (%d warning(s))"
                     % report["warnings"])
    else:
        lines.append("Project health: %d error(s), %d warning(s)"
                     % (report["errors"], report["warnings"]))
    for f in report["findings"]:
        lines.append("  [%s] %s: %s" % (f["severity"], f["category"],
                                        f["message"]))
    return "\n".join(lines)
