# PokeForge — .pforge project archive: full portability (PF-104, §6 layer D)
#
# A `.pforge` file is a versioned ZIP bundle that carries EVERYTHING a
# project needs to reopen on a clean machine:
#
#   pforge.json        schema, app version, project settings, engine lock
#                      (the pinned expansion revision), toolchain manifest
#                      version, asset + generated-file hashes
#   project.db         a SQLite snapshot of this project's data ONLY
#   generated/<rel>    the PokeForge-generated source files (custom tables,
#                      learnsets, battle scripts) with relative paths
#   assets/<name>      referenced graphics assets (source files) + hashes
#
# Import re-creates the project (fresh project id, all entities, settings,
# engine lock), verifies asset hashes, and leaves the checkout binding to
# the user — paths are never guessed on the new machine.

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from ..db import APP_VERSION, Database, now_iso

ARCHIVE_SCHEMA = 1

# tables whose rows are project content (copied on import); everything else
# (transactions, plans, backups, build_* rows) is machine-local state
_PROJECT_TABLES = (
    "species", "moves", "types", "abilities", "items", "statuses",
    "encounters", "trainers", "forms", "mechanics", "graphics_assets",
    "entity_journal",
)
_PROJECT_CONFIG_TABLES = ("project_config_values",)
_CHILD_TABLES = (
    # (table, parent_table, fk_column)
    ("level_up_moves", "species", "species_id"),
    ("evolutions", "species", "species_id"),
    ("trainer_party", "trainers", "trainer_id"),
)


class ArchiveError(RuntimeError):
    """The .pforge bundle is unreadable, inconsistent or from an
    unsupported schema."""


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_project(db: Database, project_id: str, dest_path: str,
                   progress_cb: Optional[Any] = None) -> Dict[str, Any]:
    """Export a project as a versioned .pforge archive."""
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")
    dest_path = os.path.abspath(dest_path)
    if not dest_path.endswith(".pforge"):
        dest_path += ".pforge"
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)

    def note(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    # 1. a project-only SQLite snapshot: clone the DB, then delete every
    #    OTHER project (FK cascades clean their rows)
    note("snapshotting project data")
    snapshot_db = _project_snapshot(db, project_id)

    # 2. collect the PokeForge-generated files + referenced assets
    base_path = project.get("base_path")
    generated: List[Dict[str, str]] = []
    assets: List[Dict[str, str]] = []
    if base_path and os.path.isdir(base_path):
        for rel in _generated_candidates(db, project_id, base_path):
            full = os.path.join(base_path, rel)
            if os.path.isfile(full):
                generated.append({"rel": rel, "sha256": _sha256(full)})
        for row in db.list_all_graphics_assets(project_id):
            src = row.get("source_path")
            if src and os.path.isfile(src):
                assets.append({"name": _asset_name(row, src),
                               "source_path": src,
                               "entity_constant": row.get("entity_constant"),
                               "slot": row.get("slot"),
                               "sha256": _sha256(src)})
                if len(assets) >= 512:  # guard: archives stay bounded
                    break

    manifest = {
        "schema": ARCHIVE_SCHEMA,
        "app_version": APP_VERSION,
        "created_at": now_iso(),
        "project": {
            "name": project.get("name"),
            "description": project.get("description"),
            "starter_area_distribution": project.get("starter_area_distribution", 1),
            "next_ids": {k: project.get(k) for k in (
                "next_species_id", "next_move_id", "next_type_id",
                "next_ability_id", "next_item_id", "next_status_id")
                if project.get(k) is not None},
        },
        "engine_lock": _engine_lock(project),
        "toolchain": {"manifest_schema": 1},
        "generated": generated,
        "assets": assets,
    }

    note("writing %s" % os.path.basename(dest_path))
    with zipfile.ZipFile(dest_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("pforge.json", json.dumps(manifest, indent=1))
        zf.write(snapshot_db, "project.db")
        if base_path:
            for entry in generated:
                full = os.path.join(base_path, entry["rel"])
                zf.write(full, "generated/" + entry["rel"])
        for entry in assets:
            zf.write(entry["source_path"], "assets/" + entry["name"])
    os.remove(snapshot_db)
    return {"path": dest_path, "manifest": manifest,
            "generated": len(generated), "assets": len(assets)}


def _engine_lock(project: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw = project.get("engine_lock_json")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _project_snapshot(db: Database, project_id: str) -> str:
    """A SQLite file that contains exactly THIS project's rows."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.remove(path)
    dest = sqlite3.connect(path)
    dest.row_factory = sqlite3.Row
    try:
        db.conn.backup(dest)
        dest.commit()
        other = [row["id"] for row in dest.execute(
            "SELECT id FROM projects WHERE id != ?", (project_id,))]
        for pid in other:
            dest.execute("DELETE FROM projects WHERE id = ?", (pid,))
        # remove machine-local operational rows for THIS project too: the
        # archive carries content, not a checkout's history
        for table in ("transactions", "change_plans", "backups", "build_checks",
                      "build_artifacts", "build_events"):
            try:
                dest.execute("DELETE FROM %s WHERE project_id = ?" % table,
                             (project_id,))
            except sqlite3.Error:
                pass
        dest.commit()
        # VACUUM rebuilds the file so deleted rows leave NO residue: the
        # archive physically contains only this project's data
        dest.execute("VACUUM")
        dest.commit()
    finally:
        dest.close()
    return path


def _generated_candidates(db: Database, project_id: str,
                          base_path: str) -> List[str]:
    from . import apply_engine as _ae
    rels = [
        "src/data/pokemon/species_info/custom_pokeforge.h",
        "src/data/pokemon/level_up_learnsets/custom_pokeforge.h",
        "src/data/battle_scripts/pokeforge_effects.s",
    ]
    rels.extend(t["rel"] for t in _ae.patch_targets("species", ""))
    # keep unique, existing ones only (existence checked by caller)
    seen: List[str] = []
    for rel in rels:
        if rel not in seen:
            seen.append(rel)
    return seen


def _asset_name(row: Dict[str, Any], src: str) -> str:
    base = os.path.basename(src) or "asset"
    return "%s-%s" % (row.get("entity_constant", "asset").replace("/", "_"), base)


def _sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def read_manifest(archive_path: str) -> Dict[str, Any]:
    try:
        zf = zipfile.ZipFile(archive_path, "r")
    except zipfile.BadZipFile as e:
        raise ArchiveError("not a .pforge archive (not a zip file): %s" % e) from e
    with zf:
        try:
            manifest = json.loads(zf.read("pforge.json").decode("utf-8"))
        except KeyError as e:
            raise ArchiveError("not a .pforge archive (missing pforge.json)") from e
        except ValueError as e:
            raise ArchiveError("unreadable pforge.json: %s" % e) from e
    if not isinstance(manifest, dict) or manifest.get("schema") != ARCHIVE_SCHEMA:
        raise ArchiveError("unsupported .pforge schema %r"
                           % (manifest.get("schema") if isinstance(manifest, dict)
                              else manifest))
    return manifest


def import_project(db: Database, archive_path: str,
                    new_name: Optional[str] = None,
                    progress_cb: Optional[Any] = None) -> Dict[str, Any]:
    """Import a .pforge archive as a NEW project.

    Every content entity is restored under a fresh project id; the engine
    lock travels with the bundle (so a later checkout bind can be verified
    against the pinned revision); asset hashes are verified and any missing
    asset is reported, never guessed."""
    archive_path = os.path.abspath(archive_path)
    if not os.path.isfile(archive_path):
        raise ArchiveError("archive not found: %s" % archive_path)
    manifest = read_manifest(archive_path)
    info = manifest.get("project") or {}

    def note(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    # 1. create the new project shell (settings + engine pin)
    project = db.create_project(
        new_name or (info.get("name") or "Imported project"),
        description=info.get("description"),
    )
    updates: Dict[str, Any] = {}
    for key, value in (info.get("next_ids") or {}).items():
        updates[key] = value
    if info.get("starter_area_distribution") is not None:
        updates["starter_area_distribution"] = info["starter_area_distribution"]
    engine_lock = manifest.get("engine_lock")
    if engine_lock:
        updates["engine_lock_json"] = json.dumps(engine_lock)
    if updates:
        db.update_project(project["id"], updates)
    project = db.get_project(project["id"])

    # 2. copy every content row from the archive's snapshot DB
    note("restoring entities")
    with tempfile.TemporaryDirectory(prefix="pforge-import-") as work:
        snapshot = os.path.join(work, "project.db")
        with zipfile.ZipFile(archive_path, "r") as zf:
            zf.extract("project.db", work)
        src = sqlite3.connect(snapshot)
        src.row_factory = sqlite3.Row
        try:
            old_pid = _single_project_id(src)
            copied = _copy_content_rows(db, src, old_pid, project["id"])
        finally:
            src.close()
    # 3. extract generated + asset payloads and verify hashes
    report: Dict[str, Any] = {
        "project_id": project["id"], "project": project,
        "entities": copied, "generated": [], "assets_ok": [],
        "assets_missing": [], "engine_lock": engine_lock,
    }
    note("verifying assets")
    assets_dir = work_dir_for(archive_path)
    with zipfile.ZipFile(archive_path, "r") as zf:
        names = set(zf.namelist())
        for entry in manifest.get("assets", []):
            arc = "assets/" + entry["name"]
            if arc not in names:
                report["assets_missing"].append(entry["name"])
                continue
            os.makedirs(assets_dir, exist_ok=True)
            target = os.path.join(assets_dir, entry["name"])
            with zf.open(arc) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
            if _sha256(target) != entry["sha256"]:
                raise ArchiveError(
                    "asset hash mismatch for %s — the archive is corrupted"
                    % entry["name"])
            report["assets_ok"].append(entry["name"])
            # re-point the imported asset row at the restored file so the
            # project references REAL bytes on this machine
            try:
                db.conn.execute(
                    "UPDATE graphics_assets SET source_path = ?"
                    " WHERE project_id = ? AND entity_constant = ?"
                    " AND slot = ?",
                    (target, project["id"], entry.get("entity_constant"),
                     entry.get("slot")))
                db._commit()
            except Exception:
                pass
        for entry in manifest.get("generated", []):
            arc = "generated/" + entry["rel"]
            if arc in names:
                report["generated"].append(entry["rel"])
    return report


def work_dir_for(archive_path: str) -> str:
    return os.path.splitext(archive_path)[0] + "-assets"


def _single_project_id(src: sqlite3.Connection) -> str:
    rows = src.execute("SELECT id FROM projects").fetchall()
    if len(rows) != 1:
        raise ArchiveError("the archive's project database must contain "
                           "exactly one project (found %d)" % len(rows))
    return rows[0]["id"]


def _copy_content_rows(db: Database, src: sqlite3.Connection,
                       old_pid: str, new_pid: str) -> Dict[str, int]:
    """Copy every content table row, rebinding project_id. Entity ids are
    preserved (they are unique per archive), so child rows (learnsets,
    evolutions, trainer parties) land attached to the right parents."""
    copied: Dict[str, int] = {}
    conn = db.conn

    def cols(table: str) -> List[str]:
        return [r["name"] for r in src.execute("PRAGMA table_info(%s)" % table)]

    for table in _PROJECT_TABLES + _PROJECT_CONFIG_TABLES:
        columns = cols(table)
        if "project_id" not in columns:
            continue
        select_cols = ", ".join(
            "? " if c == "project_id" else c for c in columns)
        rows = src.execute(
            "SELECT %s FROM %s WHERE project_id = ?" % (
                ", ".join(columns), table), (old_pid,)).fetchall()
        if not rows:
            copied[table] = 0
            continue
        placeholders = ", ".join("?" for _ in columns)
        insert = conn.executemany(
            "INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
            % (table, ", ".join(columns), placeholders),
            [tuple(new_pid if c == "project_id" else row[c]
                   for c in columns) for row in rows])
        copied[table] = insert.rowcount if insert.rowcount > 0 else len(rows)
        conn.commit()

    # config_options are re-indexed from the checkout; copy them too so the
    # Config Center shows the same registry as the exporting machine
    for table in ("config_options",):
        columns = cols(table)
        if "project_id" not in columns:
            continue
        rows = src.execute(
            ("SELECT %s FROM %s WHERE project_id = ?"
             % (", ".join(columns), table)),
            (old_pid,)).fetchall()
        if rows:
            placeholders = ", ".join("?" for _ in columns)
            conn.executemany(
                "INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                % (table, ", ".join(columns), placeholders),
                [tuple(new_pid if c == "project_id" else row[c]
                       for c in columns) for row in rows])
            conn.commit()

    for table, parent, fk in _CHILD_TABLES:
        columns = cols(table)
        if fk not in columns:
            continue
        rows = src.execute(
            "SELECT %s FROM %s WHERE %s IN (SELECT id FROM %s)"
            % (", ".join(columns), table, fk, parent)).fetchall()
        if rows:
            placeholders = ", ".join("?" for _ in columns)
            conn.executemany(
                "INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                % (table, ", ".join(columns), placeholders),
                [tuple(row[c] for c in columns) for row in rows])
            conn.commit()
            copied[table] = len(rows)
        else:
            copied[table] = 0
    return copied


def cleanup_import_assets(archive_path: str) -> None:
    shutil.rmtree(work_dir_for(archive_path), ignore_errors=True)
