# PokeForge — export / import service
# Exports the generated C/JSON patch bundle (port of GET /api/export) and a
# full data bundle for backup/transfer, plus importers for:
#   * PokeForge Desktop data bundles (JSON)
#   * raw record arrays in the original web-app camelCase shape (POST /api/import)
#   * the original web app's Prisma SQLite database (db/custom.db)

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .. import codegen
from ..db import Database, camel_to_row, row_to_camel

# ---------------------------------------------------------------------------
# Code bundle export (mirrors the web app's /api/export)
# ---------------------------------------------------------------------------


def export_code_bundle(db: Database, project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")

    species = db.list_entities("species", project_id)
    moves = db.list_entities("moves", project_id)
    types = db.list_entities("types", project_id)
    abilities = db.list_entities("abilities", project_id)
    items = db.list_entities("items", project_id)
    statuses = db.list_entities("statuses", project_id)
    encounters = db.list_entities("encounters", project_id)
    trainers = db.list_entities("trainers", project_id)

    known_type_consts = [t["constant_name"] for t in types]

    files: List[Dict[str, str]] = []

    for s in species:
        s_data = row_to_camel("species", s)
        learnset = s.get("learnset_moves") or []
        evos = s.get("evolutions") or []
        files.append({
            "path": "patch/species/%s.c.patch" % s["constant_name"],
            "content": codegen.generate_species_code(s_data, learnset, evos),
            "language": "c",
        })
    for m in moves:
        files.append({
            "path": "patch/moves/%s.c.patch" % m["constant_name"],
            "content": codegen.generate_move_code(row_to_camel("moves", m)),
            "language": "c",
        })
    for t in types:
        files.append({
            "path": "patch/types/%s.c.patch" % t["constant_name"],
            "content": codegen.generate_type_code(row_to_camel("types", t), known_type_consts),
            "language": "c",
        })
    for a in abilities:
        files.append({
            "path": "patch/abilities/%s.c.patch" % a["constant_name"],
            "content": codegen.generate_ability_code(row_to_camel("abilities", a)),
            "language": "c",
        })
    for i in items:
        files.append({
            "path": "patch/items/%s.c.patch" % i["constant_name"],
            "content": codegen.generate_item_code(row_to_camel("items", i)),
            "language": "c",
        })
    for s in statuses:
        files.append({
            "path": "patch/statuses/%s.c.patch" % s["constant_name"],
            "content": codegen.generate_status_code(row_to_camel("statuses", s)),
            "language": "c",
        })
    if encounters:
        enc_camel = [
            {
                "mapLabel": e["map_label"], "location": e["location"], "method": e["method"],
                "speciesConstant": e["species_constant"], "minLevel": e["min_level"],
                "maxLevel": e["max_level"], "encounterRate": e["encounter_rate"],
                "heldItemConstant": e.get("held_item_constant"), "formId": e.get("form_id"),
            }
            for e in encounters
        ]
        files.append({
            "path": "patch/wild_encounters.json",
            "content": codegen.generate_encounters_code(enc_camel),
            "language": "json",
        })
    if trainers:
        trainer_texts = []
        for t in trainers:
            t_row = dict(t)
            t_row["party"] = t.get("party") or []
            trainer_texts.append(codegen.generate_trainer_code(t_row))
        files.append({
            "path": "patch/trainers.party",
            "content": "\n\n".join(trainer_texts),
            "language": "text",
        })

    readme = (
        "# PokeForge export — %s\n\n"
        "Generated: %s\n"
        "Expansion version: %s\n\n"
        "## Contents\n"
        "- %d custom species\n"
        "- %d custom moves\n"
        "- %d custom types\n"
        "- %d custom abilities\n"
        "- %d custom items\n"
        "- %d custom status conditions\n\n"
        "## How to apply\n"
        "1. Copy each `.c.patch` snippet into the file noted in the comment header.\n"
        "2. Add the asset PNGs/palettes to `graphics/pokemon/<mon>/` (species).\n"
        "3. Run `make -j$(nproc)` to build `pokeemerald.gba`.\n\n"
        "## Safety\n"
        "A backup snapshot of all custom content is stored in the PokeForge app under\n"
        "Safety Center -> Backups. Roll back there if a build breaks.\n"
        % (
            project["name"], datetime.now(timezone.utc).isoformat(),
            project.get("expansion_version") or "(unspecified)",
            len(species), len(moves), len(types), len(abilities), len(items), len(statuses),
        )
    )

    return {
        "project": {"name": project["name"], "expansionVersion": project.get("expansion_version")},
        "readme": readme,
        "files": files,
        "stats": {
            "species": len(species), "moves": len(moves), "types": len(types),
            "abilities": len(abilities), "items": len(items), "statuses": len(statuses),
            "encounters": len(encounters), "trainers": len(trainers),
        },
    }


def write_code_bundle(bundle: Dict[str, Any], out_dir: str) -> str:
    """Write a code bundle to disk (patch/species/..., README.md, all.txt)."""
    os.makedirs(out_dir, exist_ok=True)
    for f in bundle["files"]:
        path = os.path.join(out_dir, f["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f["content"])
    with open(os.path.join(out_dir, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(bundle["readme"])
    combined = bundle["readme"] + "\n\n"
    for f in bundle["files"]:
        combined += "\n%s\n# FILE: %s\n%s\n\n%s" % ("=" * 70, f["path"], "=" * 70, f["content"])
    all_path = os.path.join(out_dir, "pokeforge-export.txt")
    with open(all_path, "w", encoding="utf-8") as fh:
        fh.write(combined)
    return out_dir


# ---------------------------------------------------------------------------
# Data bundle export/import (backup & transfer between machines)
# ---------------------------------------------------------------------------

BUNDLE_FORMAT = "pokeforge-desktop-bundle"
BUNDLE_VERSION = 1


def export_data_bundle(db: Database, project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")
    return {
        "format": BUNDLE_FORMAT,
        "version": BUNDLE_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "project": {
            "name": project["name"],
            "description": project.get("description"),
            "base_path": project.get("base_path"),
            "expansion_version": project.get("expansion_version"),
            "next_species_id": project["next_species_id"],
            "next_move_id": project["next_move_id"],
            "next_type_id": project["next_type_id"],
            "next_ability_id": project["next_ability_id"],
            "next_item_id": project["next_item_id"],
            "next_status_id": project["next_status_id"],
        },
        "data": {
            "species": [_species_bundle_dict(s)
                        for s in db.list_entities("species", project_id)],
            "moves": [row_to_camel("moves", m) for m in db.list_entities("moves", project_id)],
            "types": [row_to_camel("types", t) for t in db.list_entities("types", project_id)],
            "abilities": [row_to_camel("abilities", a) for a in db.list_entities("abilities", project_id)],
            "items": [row_to_camel("items", i) for i in db.list_entities("items", project_id)],
            "statuses": [row_to_camel("statuses", s) for s in db.list_entities("statuses", project_id)],
            "encounters": db.list_entities("encounters", project_id),
            "trainers": db.list_entities("trainers", project_id),
            # PF-031: the bundle is now COMPLETE — forms, graphics asset
            # records, config values and mechanics graphs travel with it
            "forms": db.list_forms(project_id),
            "graphics_assets": _all_assets(db, project_id),
            "config_values": db.list_config_values(project_id),
            "mechanics": db.list_mechanics(project_id),
        },
    }


def _all_assets(db: Database, project_id: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in db._query(
            "SELECT * FROM graphics_assets WHERE project_id = ?", (project_id,)):
        try:
            row["palette"] = json.loads(row.pop("palette_json") or "null")
        except ValueError:
            row["palette"] = None
        out.append(row)
    return out


def _species_bundle_dict(s: Dict[str, Any]) -> Dict[str, Any]:
    d = row_to_camel("species", s)
    d["learnsetMoves"] = [
        {"level": m["level"], "moveConstant": m["move_constant"]}
        for m in (s.get("learnset_moves") or [])
    ]
    d["evolutions"] = [
        {"method": e["method"], "param": e["param"], "targetSpecies": e["target_species"]}
        for e in (s.get("evolutions") or [])
    ]
    return d


def import_data_bundle(
    db: Database, project_id: str, bundle: Dict[str, Any], replace: bool = False
) -> Dict[str, Any]:
    """Import a desktop data bundle into a project. When replace=True the
    project's current content is wiped first (a backup is created)."""
    if bundle.get("format") != BUNDLE_FORMAT:
        raise ValueError("Not a PokeForge Desktop bundle (format=%r)" % bundle.get("format"))
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")

    if replace:
        db.create_backup(project_id, "Auto-backup before bundle import")
        for table in ["species", "moves", "types", "abilities", "items", "statuses",
                      "encounters", "trainers", "forms", "graphics_assets",
                      "project_config_values", "mechanics"]:
            db.conn.execute("DELETE FROM %s WHERE project_id = ?" % table, (project_id,))
        db.conn.commit()

    data = bundle.get("data", {})
    counters = {}

    counters["species"] = _import_species_records(db, project_id, data.get("species", []))
    counters["moves"] = _import_move_records(db, project_id, data.get("moves", []))
    for entity in ("types", "abilities", "items", "statuses"):
        counters[entity] = _import_simple_records(db, project_id, entity, data.get(entity, []))
    counters["encounters"] = _import_encounter_records(db, project_id, data.get("encounters", []))
    counters["trainers"] = _import_trainer_records(db, project_id, data.get("trainers", []))
    # PF-031: forms / config values / mechanics / asset records import with
    # the same skip-on-conflict rule (re-apply after import regenerates files)
    counters["forms"] = _import_forms(db, project_id, data.get("forms", []))
    counters["config"] = _import_config_values(db, project_id, data.get("config_values", []))
    counters["mechanics"] = _import_mechanics(db, project_id, data.get("mechanics", []))
    counters["assets"] = _import_assets(db, project_id, data.get("graphics_assets", []))
    return counters


def _import_forms(db: Database, project_id: str,
                  records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for f in records:
        try:
            if db.find_form_by_constant(project_id, f.get("constant") or ""):
                skipped += 1
                continue
            db.create_form(project_id, {
                "species_constant": f.get("species_constant"),
                "form_index": int(f.get("form_index") or 1),
                "constant": f.get("constant"),
                "form_name": f.get("form_name"),
                "stats": f.get("stats") or f.get("stats_json") or {},
                "types": f.get("types") or [],
                "abilities": f.get("abilities") or [],
                "graphics_prefix": f.get("graphics_prefix"),
                "template": f.get("template"),
                "trigger_item": f.get("trigger_item") or "",
            })
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_config_values(db: Database, project_id: str,
                          records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for r in records:
        if not r.get("header") or not r.get("name"):
            skipped += 1
            continue
        db.set_config_value(project_id, r["header"], r["name"], r.get("value") or "")
        imported += 1
    return imported, skipped


def _import_mechanics(db: Database, project_id: str,
                      records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for m in records:
        try:
            db.save_mechanic(project_id, m.get("kind") or "move_effect",
                             m.get("entity_constant") or "",
                             m.get("graph") or {"nodes": []},
                             generated_script=m.get("generated_script") or "")
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_assets(db: Database, project_id: str,
                   records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for a in records:
        try:
            palette = a.get("palette") or a.get("palette_json")
            if isinstance(palette, str):
                palette = json.loads(palette or "null")
            db.record_graphics_asset(
                project_id, a.get("entity_kind") or "species",
                a.get("entity_constant") or "", a.get("slot") or "",
                source_path=a.get("source_path") or "",
                palette=palette,
                checksum=a.get("checksum") or "")
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_species_records(db: Database, project_id: str, records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for item in records:
        try:
            constant = item.get("constantName", "")
            if not constant.startswith("SPECIES_"):
                skipped += 1
                continue
            if db.find_by_constant("species", constant, project_id):
                skipped += 1
                continue
            project = db.get_project(project_id)
            species_id = item.get("speciesId") or project["next_species_id"]
            row = camel_to_row("species", {
                "constantName": constant,
                "speciesId": species_id,
                "speciesName": item.get("speciesName") or constant.replace("SPECIES_", ""),
                "nationalDexNum": item.get("nationalDexNum"),
                "hoennDexNum": item.get("hoennDexNum"),
                "categoryName": item.get("categoryName"),
                "description": item.get("description"),
                "baseHP": item.get("baseHP", 50),
                "baseAttack": item.get("baseAttack", 50),
                "baseDefense": item.get("baseDefense", 50),
                "baseSpeed": item.get("baseSpeed", 50),
                "baseSpAttack": item.get("baseSpAttack", 50),
                "baseSpDefense": item.get("baseSpDefense", 50),
                "evYieldHP": item.get("evYieldHP", 0),
                "evYieldAttack": item.get("evYieldAttack", 0),
                "evYieldDefense": item.get("evYieldDefense", 0),
                "evYieldSpeed": item.get("evYieldSpeed", 0),
                "evYieldSpAttack": item.get("evYieldSpAttack", 0),
                "evYieldSpDefense": item.get("evYieldSpDefense", 0),
                "types": item.get("types") or ["TYPE_NORMAL"],
                "catchRate": item.get("catchRate", 45),
                "expYield": item.get("expYield", 100),
                "genderRatio": item.get("genderRatio", 127),
                "eggCycles": item.get("eggCycles", 20),
                "friendship": item.get("friendship", 70),
                "growthRate": item.get("growthRate", "GROWTH_MEDIUM_FAST"),
                "eggGroups": item.get("eggGroups") or ["EGG_GROUP_NONE"],
                "abilities": item.get("abilities") or ["ABILITY_NONE"],
                "bodyColor": item.get("bodyColor", "BODY_COLOR_RED"),
                "noFlip": item.get("noFlip", False),
                "height": item.get("height", 10),
                "weight": item.get("weight", 250),
                "frontAnimId": item.get("frontAnimId", "ANIM_V_JOLT"),
                "backAnimId": item.get("backAnimId", "BACK_ANIM_CONCAVE_ARC_SMALL"),
                "cryId": item.get("cryId", "CRY_BULBASAUR"),
                "flags": item.get("flags") or [],
            })
            row["learnset_moves"] = [
                {"level": m["level"], "move_constant": m["moveConstant"]}
                for m in item.get("learnsetMoves") or []
            ]
            row["evolutions"] = [
                {"method": e["method"], "param": e["param"], "target_species": e["targetSpecies"]}
                for e in item.get("evolutions") or []
            ]
            db.create_entity("species", project_id, row)
            db.bump_next_id("species", project_id, species_id)
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_move_records(db: Database, project_id: str, records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for item in records:
        try:
            constant = item.get("constantName", "")
            if not constant.startswith("MOVE_"):
                skipped += 1
                continue
            if db.find_by_constant("moves", constant, project_id):
                skipped += 1
                continue
            project = db.get_project(project_id)
            move_id = item.get("moveId") or project["next_move_id"]
            row = camel_to_row("moves", {
                "constantName": constant,
                "moveId": move_id,
                "name": item.get("name") or constant.replace("MOVE_", ""),
                "description": item.get("description"),
                "effect": item.get("effect", "EFFECT_HIT"),
                "power": item.get("power", 40),
                "type": item.get("type", "TYPE_NORMAL"),
                "category": item.get("category", "DAMAGE_CATEGORY_PHYSICAL"),
                "target": item.get("target", "TARGET_SELECTED"),
                "pp": item.get("pp", 35),
                "accuracy": item.get("accuracy", 100),
                "priority": item.get("priority", 0),
                "critStage": item.get("critStage", 0),
                "flags": item.get("flags") or [],
                "battleScript": item.get("battleScript"),
            })
            db.create_entity("moves", project_id, row)
            db.bump_next_id("moves", project_id, move_id)
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


_SIMPLE_CAMEL = {
    "types": ["constantName", "typeId", "name", "description", "colorHex", "iconEmoji",
              "offensiveMatrix", "defensiveMatrix"],
    "abilities": ["constantName", "abilityId", "name", "description", "effectFlags",
                  "battleScript"],
    "items": ["constantName", "itemId", "name", "description", "pocket", "price", "effect",
              "holdEffect", "flingPower", "importance", "category", "isTM", "tmMoveConstant"],
    "statuses": ["constantName", "statusId", "name", "description", "category", "isVolatile",
                 "battleScript", "iconEmoji", "colorHex"],
}


def _import_simple_records(db: Database, project_id: str, entity: str, records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    id_field = {"types": "typeId", "abilities": "abilityId", "items": "itemId", "statuses": "statusId"}[entity]
    for item in records:
        try:
            constant = item.get("constantName", "")
            prefix = {"types": "TYPE_", "abilities": "ABILITY_", "items": "ITEM_", "statuses": "STATUS_"}[entity]
            if not constant.startswith(prefix):
                skipped += 1
                continue
            if db.find_by_constant(entity, constant, project_id):
                skipped += 1
                continue
            filtered = {k: item[k] for k in _SIMPLE_CAMEL[entity] if k in item}
            row = camel_to_row(entity, filtered)
            db.create_entity(entity, project_id, row)
            db.bump_next_id(entity, project_id, item.get(id_field) or 0)
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_encounter_records(db: Database, project_id: str, records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for item in records:
        try:
            row = {
                "map_label": item.get("map_label") or item.get("mapLabel") or "",
                "location": item.get("location") or "",
                "method": item.get("method") or "grass",
                "species_constant": item.get("species_constant") or item.get("speciesConstant") or "",
                "min_level": item.get("min_level", item.get("minLevel", 2)),
                "max_level": item.get("max_level", item.get("maxLevel", 5)),
                "encounter_rate": item.get("encounter_rate", item.get("encounterRate", 20)),
                "held_item_constant": item.get("held_item_constant", item.get("heldItemConstant")),
                "form_id": item.get("form_id", item.get("formId")),
            }
            if not row["map_label"] or not row["species_constant"]:
                skipped += 1
                continue
            db.create_entity("encounters", project_id, row)
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


def _import_trainer_records(db: Database, project_id: str, records: List[Dict[str, Any]]) -> Tuple[int, int]:
    imported, skipped = 0, 0
    for item in records:
        try:
            party = item.get("party") or []
            row = {
                "trainer_class": item.get("trainer_class") or item.get("trainerClass") or "TRAINER_CLASS_YOUNGSTER",
                "trainer_name": item.get("trainer_name") or item.get("trainerName") or "",
                "intro_text": item.get("intro_text", item.get("introText")),
                "defeat_text": item.get("defeat_text", item.get("defeatText")),
                "rematch_defeat_text": item.get("rematch_defeat_text", item.get("rematchDefeatText")),
                "rematch_num": item.get("rematch_num", item.get("rematchNum", 0)),
                "party_size": item.get("party_size", item.get("partySize")) or max(1, len(party)),
                "ai_flags": item.get("ai_flags", item.get("aiFlags")) or ["AI_FLAG_CHECK_BAD_MOVE"],
                "double_battle": 1 if (item.get("double_battle") or item.get("doubleBattle")) else 0,
                "items": item.get("items") or [],
                "party": party,
            }
            if not row["trainer_name"]:
                skipped += 1
                continue
            db.create_entity("trainers", project_id, row)
            imported += 1
        except Exception:
            skipped += 1
    return imported, skipped


# ---------------------------------------------------------------------------
# Import from the original web app's Prisma SQLite database (db/custom.db)
# ---------------------------------------------------------------------------

_PRISMA_TABLES = {
    "species": ("Species", "speciesId"),
    "moves": ("Move", "moveId"),
    "types": ("Type", "typeId"),
    "abilities": ("Ability", "abilityId"),
    "items": ("Item", "itemId"),
    "statuses": ("StatusCondition", "statusId"),
}


def import_from_legacy_db(
    db: Database, project_id: str, legacy_db_path: str, legacy_project_id: Optional[str] = None
) -> Dict[str, Any]:
    """Import all entities from the original web app's custom.db (Prisma
    schema, camelCase columns, first project by default)."""
    if not os.path.isfile(legacy_db_path):
        raise FileNotFoundError(legacy_db_path)
    legacy = sqlite3.connect(legacy_db_path)
    legacy.row_factory = sqlite3.Row
    try:
        if not legacy_project_id:
            row = legacy.execute("SELECT id FROM Project ORDER BY createdAt LIMIT 1").fetchone()
            if not row:
                raise ValueError("No projects found in legacy database")
            legacy_project_id = row["id"]

        def q(sql: str, params: Any = ()) -> List[Dict[str, Any]]:
            try:
                return [dict(r) for r in legacy.execute(sql, params).fetchall()]
            except sqlite3.OperationalError:
                # tolerate partially-created legacy databases
                return []

        # camelCase records straight out of Prisma
        species_records = []
        for s in q("SELECT * FROM Species WHERE projectId = ?", (legacy_project_id,)):
            s["learnsetMoves"] = [
                {"level": m["level"], "moveConstant": m["moveConstant"]}
                for m in q("SELECT level, moveConstant FROM LevelUpMove WHERE speciesId = ? ORDER BY level", (s["id"],))
            ]
            s["evolutions"] = [
                {"method": e["method"], "param": e["param"], "targetSpecies": e["targetSpecies"]}
                for e in q("SELECT method, param, targetSpecies FROM Evolution WHERE speciesId = ?", (s["id"],))
            ]
            species_records.append(s)

        counters: Dict[str, Any] = {
            "species": _import_species_records(db, project_id, species_records),
            "moves": _import_move_records(db, project_id, q(
                "SELECT * FROM Move WHERE projectId = ?", (legacy_project_id,))),
        }
        for entity, (table, id_col) in _PRISMA_TABLES.items():
            if entity in ("species", "moves"):
                continue
            records = q("SELECT * FROM %s WHERE projectId = ?" % table, (legacy_project_id,))
            counters[entity] = _import_simple_records(db, project_id, entity, records)

        encounter_records = q(
            "SELECT * FROM WildEncounter WHERE projectId = ?", (legacy_project_id,)
        )
        counters["encounters"] = _import_encounter_records(db, project_id, encounter_records)

        trainer_records = []
        for t in q("SELECT * FROM Trainer WHERE projectId = ?", (legacy_project_id,)):
            t["party"] = q(
                "SELECT * FROM TrainerPartyMember WHERE trainerId = ? ORDER BY position", (t["id"],)
            )
            for p in t["party"]:
                p["moves"] = json.loads(p.get("movesJson") or "[]")
            t["aiFlags"] = json.loads(t.get("aiFlags") or "[]")
            t["items"] = json.loads(t.get("itemsJson") or "[]")
            trainer_records.append(t)
        counters["trainers"] = _import_trainer_records(db, project_id, trainer_records)
        return counters
    finally:
        legacy.close()


def load_bundle_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Bundle root must be a JSON object")
    return data
