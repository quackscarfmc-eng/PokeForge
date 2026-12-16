# PokeForge — form system (roadmap F1.3)
#
# Custom forms (Mega Evolution, regional variants) for custom species:
#
#   * the form species itself is a REAL species entity in the project
#     database (its own constant, stats, types, abilities, graphics folder);
#   * the forms table records the relationship metadata (base species,
#     form index, template, trigger item);
#   * sync_form_tables() writes marker-wrapped blocks into
#     src/data/pokemon/form_species_tables.h and form_change_tables.h
#     (the exact static-table format the checkout uses, incl. the
#     FORM_SPECIES_END / FORM_CHANGE_TERMINATOR sentinels);
#   * the base species' generated entry gains .formSpeciesIdTable /
#     .formChangeTable fields pointing at the new tables, so the in-battle
#     form change actually fires through the chosen hold item.

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from ..compat import ensure_supported
from . import apply_engine
from ..db import Database
from ..codegen import to_pascal_case

FORM_SPECIES_TABLES = "src/data/pokemon/form_species_tables.h"
FORM_CHANGE_TABLES = "src/data/pokemon/form_change_tables.h"

MEGA_TEMPLATE = "mega"
REGIONAL_TEMPLATE = "regional"

# parsed from include/constants/form_change_types.h for the UI picker
_FORM_CHANGE_HEADER = "include/constants/form_change_types.h"


def form_change_types(base_path: Optional[str]) -> List[str]:
    if not base_path:
        return []
    path = os.path.join(base_path, _FORM_CHANGE_HEADER)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    return sorted(set(re.findall(r"\bFORM_CHANGE_[A-Z0-9_]+\b", text)))


def mega_change_type() -> str:
    return "FORM_CHANGE_BATTLE_MEGA_EVOLUTION_ITEM"


def _pascal(constant: str) -> str:
    return to_pascal_case(re.sub(r"^SPECIES_", "", constant))


def default_form_constant(base_constant: str, template: str,
                          existing: int = 0) -> str:
    if template == REGIONAL_TEMPLATE:
        suffixes = ["ALOLA", "GALAR", "HISUI", "PALDEA"]
        suffix = suffixes[min(existing, len(suffixes) - 1)]
    else:
        suffix = "MEGA" if existing == 0 else "MEGA%d" % (existing + 1)
    return base_constant + "_" + suffix


def _copy_base_stats(base_row: Dict[str, Any], overrides: Dict[str, Any]) -> Dict[str, Any]:
    """Seed the form species' stats from the base species (camelCase data)
    with per-field overrides."""
    data: Dict[str, Any] = {}
    for key in ("species_name", "constant_name", "species_id", "types",
                "abilities", "base_hp", "base_attack", "base_defense",
                "base_speed", "base_sp_attack", "base_sp_defense",
                "catch_rate", "exp_yield", "gender_ratio", "egg_cycles",
                "friendship", "growth_rate", "egg_groups", "body_color",
                "category_name", "height", "weight", "front_pic_symbol",
                "back_pic_symbol", "palette_symbol", "shiny_palette_symbol",
                "icon_symbol", "footprint_symbol", "front_pic_width",
                "front_pic_height", "back_pic_width", "back_pic_height",
                "cry_id", "icon_pal_index", "description"):
        data[key] = base_row.get(key)
    data.update(overrides or {})
    return data


def add_form(db: Database, project_id: str, base_constant: str,
             form_data: Dict[str, Any], template: str = MEGA_TEMPLATE,
             trigger_item: str = "") -> Dict[str, Any]:
    """Create a form species entity + metadata row + engine tables."""
    base_row = db.find_by_constant("species", base_constant, project_id)
    if not base_row:
        raise ValueError("base species %s not found" % base_constant)
    forms = db.list_forms(project_id, base_constant)
    form_index = len(forms) + 1
    constant = form_data.get("constant") or default_form_constant(
        base_constant, template, len(forms))
    if db.find_by_constant("species", constant, project_id):
        raise ValueError("species %s already exists" % constant)
    if db.find_form_by_constant(project_id, constant):
        raise ValueError("form %s already exists" % constant)

    overrides = dict(form_data)
    overrides["constant_name"] = constant
    if not (overrides.get("species_name") or "").strip():
        overrides["species_name"] = (base_row.get("species_name") or "Form")
    overrides["species_id"] = (base_row.get("species_id") or 0) + form_index
    data = _copy_base_stats(base_row, overrides)
    created = db.create_entity("species", project_id, data)

    form = db.create_form(project_id, {
        "species_constant": base_constant,
        "form_index": form_index,
        "constant": constant,
        "form_name": form_data.get("form_name") or template.capitalize(),
        "stats": {k: data.get(k) for k in
                  ("base_hp", "base_attack", "base_defense", "base_speed",
                   "base_sp_attack", "base_sp_defense")},
        "types": data.get("types") or [],
        "abilities": data.get("abilities") or [],
        "template": template,
        "graphics_prefix": to_pascal_case(constant.replace("SPECIES_", "")),
    })
    form["_trigger_item"] = trigger_item
    form["trigger_item"] = trigger_item
    sync_form_tables(db, project_id, base_path_opt(db, project_id),
                     base_constant, trigger_item)
    return form


def update_form(db: Database, project_id: str, form_id: str,
                form_data: Dict[str, Any],
                base_path: Optional[str] = None) -> Dict[str, Any]:
    form = db.update_form(form_id, form_data)
    constant = form["constant"]
    sp_updates = {k: v for k, v in form_data.items()
                  if k in ("types", "abilities", "base_hp", "base_attack",
                           "base_defense", "base_speed", "base_sp_attack",
                           "base_sp_defense", "species_name", "description")}
    if sp_updates:
        row = db.find_by_constant("species", constant, project_id)
        if row:
            payload = dict(sp_updates)
            if "species_name" in sp_updates:
                payload["species_name"] = sp_updates["species_name"]
            db.update_entity("species", row["id"], payload)
    base_path = base_path or base_path_opt(db, project_id)
    sync_form_tables(db, project_id, base_path, form["species_constant"],
                     form.get("trigger_item") or "")
    return form


def delete_form(db: Database, project_id: str, form_id: str,
                base_path: Optional[str] = None) -> None:
    form = db.get_form(form_id)
    if not form:
        return
    base_constant = form["species_constant"]
    row = db.find_by_constant("species", form["constant"], project_id)
    if row:
        db.delete_entity("species", row["id"])
    db.delete_form(form_id)
    base_path = base_path or base_path_opt(db, project_id)
    sync_form_tables(db, project_id, base_path, base_constant)


def base_path_opt(db: Database, project_id: str) -> Optional[str]:
    project = db.get_project(project_id) or {}
    return project.get("base_path")


# ---------------------------------------------------------------------------
# Engine table sync
# ---------------------------------------------------------------------------

def _form_species_table_content(base_constant: str,
                                forms: List[Dict[str, Any]]) -> str:
    rows = ["    %s," % base_constant]
    for f in forms:
        if f.get("template") == MEGA_TEMPLATE:
            rows.append("#if P_MEGA_EVOLUTIONS")
            rows.append("    %s," % f["constant"])
            rows.append("#endif")
        else:
            rows.append("    %s," % f["constant"])
    rows.append("    FORM_SPECIES_END,")
    return ("static const u16 s%sFormSpeciesIdTable[] = {\n%s\n};"
            % (_pascal(base_constant), "\n".join(rows)))


def _form_change_table_content(base_constant: str,
                               forms: List[Dict[str, Any]],
                               trigger_items: Dict[str, str]) -> str:
    rows: List[str] = []
    for f in forms:
        entry = "    {%s, %s, %s}," % (mega_change_type(), f["constant"],
                                       trigger_items.get(f["constant"]) or
                                       "ITEM_NONE")
        if f.get("template") == MEGA_TEMPLATE:
            rows.append("#if P_MEGA_EVOLUTIONS")
            rows.append(entry)
            rows.append("#endif")
        else:
            rows.append(entry)
    rows.append("    {FORM_CHANGE_FAINT, %s}," % base_constant)
    rows.append("    {FORM_CHANGE_END_BATTLE, %s}," % base_constant)
    rows.append("    {FORM_CHANGE_TERMINATOR},")
    return ("static const struct FormChange s%sFormChangeTable[] =\n{\n%s\n};"
            % (_pascal(base_constant), "\n".join(rows)))


def _write(path: str, text: str) -> None:
    # kept for legacy script callers; production writes go through the
    # transaction manager
    from . import atomic_io
    atomic_io.atomic_write(path, text)


# ---------------------------------------------------------------------------
# PF-024: advanced form transformation model
# ---------------------------------------------------------------------------

TRANSFORMATION_REVERSION = (
    "revert_on_switch_out",   # standard Mega behaviour
    "revert_end_of_battle",
    "revert_after_turns",     # temporary transformation (needs duration_turns)
    "revert_if_fainted",
    "revert_if_weather",     # needs weather constant
    "permanent",              # regional-style: no automatic reversion
)


def validate_transformation(model: Dict[str, Any]) -> List[str]:
    """Validate the advanced transformation model of one form (PF-024)."""
    issues: List[str] = []
    reversion = model.get("reversion", "revert_on_switch_out")
    if reversion not in TRANSFORMATION_REVERSION:
        issues.append("ERROR: unknown reversion %r (known: %s)"
                      % (reversion, ", ".join(TRANSFORMATION_REVERSION)))
    if reversion == "revert_after_turns":
        try:
            turns = int(model.get("duration_turns", 0))
            if not 1 <= turns <= 16:
                issues.append("ERROR: duration_turns must be 1..16")
        except (TypeError, ValueError):
            issues.append("ERROR: duration_turns must be an integer")
    if reversion == "revert_if_weather" and not (model.get("weather") or "").strip():
        issues.append("ERROR: revert_if_weather needs a WEATHER_ constant")
    if model.get("temporary") and reversion not in (
            "revert_after_turns", "revert_if_fainted", "revert_if_weather"):
        issues.append("ERROR: temporary transformations need a timed/conditional "
                      "reversion (revert_after_turns / revert_if_fainted / "
                      "revert_if_weather)")
    return issues


def transformation_notes(form: Dict[str, Any]) -> str:
    """Human-readable summary of the transformation model, shown in the UI
    and stored with the form."""
    model = form.get("transformation") or {}
    reversion = model.get("reversion", "revert_on_switch_out")
    lines = ["transformation model (PF-024):",
             "  trigger: %s" % (model.get("trigger") or "hold item (Mega-style)"),
             "  reversion: %s" % reversion]
    if reversion == "revert_after_turns":
        lines.append("  duration: %s turn(s)" % model.get("duration_turns", "?"))
    if reversion == "revert_if_weather":
        lines.append("  while weather is: %s" % (model.get("weather") or "?"))
    if model.get("temporary"):
        lines.append("  temporary transformation: yes")
    if model.get("revert_stats_restore") is False:
        lines.append("  HP is NOT restored on revert (PP remains, vanilla-style)")
    lines.append("  generated table: s%sFormChangeTable (form_change_tables.h)"
                 % _pascal(form.get("species_constant", "SPECIES_")))
    return "\n".join(lines)


def set_form_transformation(db: Database, project_id: str, form_id: str,
                            model: Dict[str, Any]) -> Dict[str, Any]:
    """Validate + persist the advanced transformation model for a form and
    re-sync the engine tables."""
    form = db.get_form(form_id)
    if not form:
        raise KeyError("form not found")
    issues = validate_transformation(model)
    blocking = [i for i in issues if i.startswith("ERROR:")]
    if blocking:
        raise ValueError("; ".join(blocking))
    updated = db.update_form(form_id, {"transformation": model})
    base_path = base_path_opt(db, project_id)
    if base_path:
        ensure_supported(base_path, "forms")
        sync_form_tables(db, project_id, base_path, updated["species_constant"],
                         updated.get("trigger_item") or "")
    return updated


def sync_form_tables(db: Database, project_id: str,
                     base_path: Optional[str], base_constant: str,
                     trigger_item: str = "") -> List[str]:
    """Marker-wrapped blocks in both form table headers; idempotent per
    base species. Returns the list of files written.

    Every write goes through the central transaction manager; the species
    entry regeneration is staged into the SAME transaction."""
    if not base_path:
        return []
    from . import generated_checks, transactions
    forms = db.list_forms(project_id, base_constant)
    trigger_items = {f["constant"]: trigger_item for f in forms}
    # per-form trigger item stored in metadata takes precedence
    for f in forms:
        item = f.get("trigger_item") or f.get("_trigger_item")
        if item:
            trigger_items[f["constant"]] = item
    written: List[str] = []
    block_id = "forms-" + base_constant

    tx = transactions.Transaction(
        db, project_id, base_path,
        "sync form tables for %s" % base_constant, category="forms")

    for rel, make_content in (
        (FORM_SPECIES_TABLES,
         lambda: _form_species_table_content(base_constant, forms)),
        (FORM_CHANGE_TABLES,
         lambda: _form_change_table_content(base_constant, forms, trigger_items)),
    ):
        path = os.path.join(base_path, rel)
        if os.path.isfile(path):
            tx.require_file(rel)
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            text, _ = apply_engine.remove_block(text, block_id)
            if forms:
                content = make_content()
                text = apply_engine._append_block(
                    text, apply_engine.make_block(block_id, content))
            tx.stage_write(rel, text, required=True)
            written.append(rel)
    tx.add_validator(generated_checks.staged_files_validator(tx),
                     "form table output validation")

    # the generated species entry must reference the tables — staged into
    # the same transaction so a failure rolls everything back
    project = db.get_project(project_id) or {}
    try:
        apply_engine._patch_files_for_plan(
            db, {"entity_type": "species", "mode": "update",
                 "entity_constant": base_constant, "project_id": project_id},
            base_path, project, tx=tx)
        tx.commit()
    except transactions.TransactionError:
        pass  # the form metadata is still saved; the tables re-sync on apply
    return written
