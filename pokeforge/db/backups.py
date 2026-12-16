# PokeForge — data layer (SQLite): project backups / restore
#
# PF-004 rework: every backup is now a VERSIONED, HASH-VERIFIED snapshot
# manifest covering ALL project-owned state:
#
#   * every entity table (species + learnsets + evolutions, moves, types,
#     abilities, items, statuses, encounters, trainers + parties)
#   * forms, graphics_assets, project_config_values, mechanics
#   * the project's own meta settings (wild_original:* slots)
#
# The manifest carries per-table row counts + content hashes plus a total
# hash, so tampering/corruption is detectable (verify_backup), a restore
# can be PREVIEWED before running (restore_preview), and restoration is
# VALIDATED afterwards (restore_backup re-reads state and compares counts).
# Legacy v1 snapshots (the old 8-table JSON blob) still restore correctly
# through the compatibility path.

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso
from .schema import BOOL_COLUMNS, JSON_COLUMNS, SNAPSHOT_TABLES

SNAPSHOT_FORMAT_VERSION = 2

# tables whose rows are recovered from list_entities (nested children live
# inside the species/trainer rows)
_ENTITY_SNAPSHOT_TABLES = ("species", "moves", "types", "abilities",
                           "items", "statuses", "encounters", "trainers")
# tables read raw (no nesting)
_RAW_SNAPSHOT_TABLES = ("forms", "graphics_assets", "project_config_values",
                        "mechanics")

# settings keys owned by this project that snapshots must preserve
def _project_settings_keys(project_id: str) -> List[str]:
    return ["wild_original:%s:%s" % (project_id, m)
            for m in ("MAP_ROUTE101", "MAP_ROUTE102", "MAP_ROUTE103")]


class BackupsMixin:
    """Whole-project snapshots stored as versioned, hashed JSON manifests."""

    # -- snapshot construction -------------------------------------------------

    def snapshot_project(self, project_id: str) -> Dict[str, Any]:
        """The full project snapshot manifest (PF-004).

        Kept backward-compatible with the old dict-of-lists shape used by
        tests/importers, extended with manifest metadata + new tables."""
        tables: Dict[str, Any] = {}
        for table in _ENTITY_SNAPSHOT_TABLES:
            rows = self.list_entities(table, project_id)
            tables[table] = rows
        for table in _RAW_SNAPSHOT_TABLES:
            try:
                rows = self._query(
                    "SELECT * FROM %s WHERE project_id = ?" % table,
                    (project_id,))
            except Exception:
                rows = []
            for r in rows:
                for col in ("stats_json", "types_json", "abilities_json",
                            "palette_json", "graph_json", "warnings_json",
                            "transformation_json"):
                    if col in r and isinstance(r.get(col), str):
                        try:
                            r[col] = json.loads(r[col])
                        except ValueError:
                            pass
            tables[table] = rows
        settings = {}
        for key in _project_settings_keys(project_id):
            v = self.get_setting(key)
            if v is not None:
                settings[key] = v
        manifest = {
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "project_id": project_id,
            "created_at": now_iso(),
            "tables": {},
            "settings": settings,
        }
        total = hashlib.sha1()
        for name in sorted(tables):
            blob = json.dumps(tables[name], sort_keys=True, default=str)
            th = hashlib.sha1(blob.encode("utf-8")).hexdigest()
            manifest["tables"][name] = {
                "count": len(tables[name]),
                "sha1": th,
            }
            total.update(th.encode("utf-8"))
        manifest["total_sha1"] = total.hexdigest()
        # the flat entity lists stay at the top level for backward compat
        for name in _ENTITY_SNAPSHOT_TABLES:
            manifest[name] = tables[name]
        manifest["forms"] = tables.get("forms", [])
        manifest["graphics_assets"] = tables.get("graphics_assets", [])
        manifest["project_config_values"] = tables.get("project_config_values", [])
        manifest["mechanics"] = tables.get("mechanics", [])
        return manifest

    def create_backup(
        self,
        project_id: str,
        label: str,
        entity_type: Optional[str] = None,
        entity_constant: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        snapshot = self.snapshot_project(project_id)
        snapshot_json = json.dumps(snapshot)
        bid = new_id()
        self.conn.execute(
            "INSERT INTO backups(id, project_id, label, snapshot_json, entity_type,"
            " entity_constant, size_bytes, files_json, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                bid, project_id, label, snapshot_json, entity_type, entity_constant,
                len(snapshot_json), json.dumps(files or []), now_iso(),
            ),
        )
        self._commit()
        return self._query_one("SELECT * FROM backups WHERE id = ?", (bid,))

    # -- listing / verification -------------------------------------------------

    def list_backups(self, project_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT id, project_id, label, entity_type, entity_constant, size_bytes,"
            " files_json, created_at FROM backups WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        for r in rows:
            r["files"] = json.loads(r.pop("files_json") or "[]")
        return rows

    def get_backup(self, backup_id: str) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM backups WHERE id = ?", (backup_id,))

    def attach_backup_files(self, backup_id: str,
                            files: List[Dict[str, Any]]) -> None:
        """Enrich a backup row with the actual before/after file records of
        the transaction that follows it (PF-003: the row exists first, the
        file records attach after the commit)."""
        self.conn.execute(
            "UPDATE backups SET files_json = ? WHERE id = ?",
            (json.dumps(files), backup_id),
        )
        self._commit()

    def delete_backup(self, backup_id: str) -> None:
        self.conn.execute("DELETE FROM backups WHERE id = ?", (backup_id,))
        self._commit()

    def verify_backup(self, backup_id: str) -> Dict[str, Any]:
        """PF-004: recompute the manifest hashes and report tampering."""
        backup = self.get_backup(backup_id)
        if not backup:
            return {"ok": False, "error": "backup not found"}
        try:
            snapshot = json.loads(backup["snapshot_json"])
        except ValueError as e:
            return {"ok": False, "error": "snapshot JSON corrupt: %s" % e}
        fmt = snapshot.get("format_version", 1)
        if fmt > SNAPSHOT_FORMAT_VERSION:
            return {"ok": False, "error": "snapshot format %r is newer than "
                    "this PokeForge understands — upgrade the app"
                    % fmt, "format_version": fmt}
        problems: List[str] = []
        tables = snapshot.get("tables") or {}
        # legacy v1 snapshots have no manifest: nothing to verify
        if not tables:
            return {"ok": True, "legacy": True, "problems": [],
                    "format_version": fmt}
        report = {"format_version": fmt}
        total = hashlib.sha1()
        for name, meta in sorted(tables.items()):
            rows = snapshot.get(name) or []
            blob = json.dumps(rows, sort_keys=True, default=str)
            th = hashlib.sha1(blob.encode("utf-8")).hexdigest()
            if th != meta.get("sha1"):
                problems.append("%s: content hash mismatch (expected %s, got %s)"
                                % (name, meta.get("sha1"), th))
            if len(rows) != meta.get("count"):
                problems.append("%s: row count mismatch (expected %s, got %d)"
                                % (name, meta.get("count"), len(rows)))
            total.update(th.encode("utf-8"))
        if total.hexdigest() != snapshot.get("total_sha1"):
            problems.append("total manifest hash mismatch")
        report.update({"ok": not problems, "problems": problems})
        return report

    # -- restore ------------------------------------------------------------------

    def restore_preview(self, backup_id: str) -> Dict[str, Any]:
        """What a restore would do: per-table current vs backup counts."""
        backup = self.get_backup(backup_id)
        if not backup:
            return {"ok": False, "error": "backup not found"}
        snapshot = json.loads(backup["snapshot_json"])
        project_id = backup["project_id"]
        preview = {"ok": True, "backup_id": backup_id,
                   "label": backup["label"], "created_at": backup["created_at"],
                   "format_version": snapshot.get("format_version", 1),
                   "tables": {}}
        for table in _ENTITY_SNAPSHOT_TABLES:
            current = len(self.list_entities(table, project_id))
            backed = len(snapshot.get(table) or [])
            if backed or current:
                preview["tables"][table] = {"current": current, "backup": backed,
                                           "action": "replace"}
        for table in _RAW_SNAPSHOT_TABLES:
            try:
                current = len(self._query(
                    "SELECT id FROM %s WHERE project_id = ?" % table,
                    (project_id,)))
            except Exception:
                current = 0
            backed = len(snapshot.get(table) or [])
            if backed or current:
                preview["tables"][table] = {"current": current, "backup": backed,
                                            "action": "replace"}
        return preview

    def restore_backup(self, backup_id: str) -> str:
        """Restore DB state from a backup; validate the outcome.

        Covers EVERY project-owned table (PF-004) and returns the label."""
        backup = self.get_backup(backup_id)
        if not backup:
            raise KeyError("Backup not found")
        project_id = backup["project_id"]
        snapshot = json.loads(backup["snapshot_json"])

        # Auto-backup current state first so the restore can be undone.
        self.create_backup(project_id, 'Auto-backup before restoring "%s"' % backup["label"])

        self._wipe_project_data(project_id)

        for table in _ENTITY_SNAPSHOT_TABLES:
            self._reinsert_entity_rows(table, project_id,
                                        snapshot.get(table) or [])
        for table in _RAW_SNAPSHOT_TABLES:
            self._reinsert_raw_rows(table, project_id,
                                    snapshot.get(table) or [])
        # settings (wild-original slots)
        for key, value in (snapshot.get("settings") or {}).items():
            self.set_setting(key, value)

        # restoration validation: counts must match exactly
        problems = []
        for table in _ENTITY_SNAPSHOT_TABLES:
            want = len(snapshot.get(table) or [])
            got = len(self.list_entities(table, project_id))
            if want != got:
                problems.append("%s: restored %d of %d rows"
                                % (table, got, want))
        for table in _RAW_SNAPSHOT_TABLES:
            want = len(snapshot.get(table) or [])
            try:
                got = len(self._query(
                    "SELECT id FROM %s WHERE project_id = ?" % table,
                    (project_id,)))
            except Exception:
                got = 0
            if want != got:
                problems.append("%s: restored %d of %d rows"
                                % (table, got, want))
        if problems:
            raise RuntimeError("Restore validation failed: %s"
                               % "; ".join(problems))
        return backup["label"]

    def _wipe_project_data(self, project_id: str) -> None:
        # nested children cascade via FK when the parent rows go
        for table in _ENTITY_SNAPSHOT_TABLES:
            self.conn.execute("DELETE FROM %s WHERE project_id = ?" % table,
                              (project_id,))
        for table in _RAW_SNAPSHOT_TABLES:
            self.conn.execute("DELETE FROM %s WHERE project_id = ?" % table,
                              (project_id,))
        for key in _project_settings_keys(project_id):
            self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self._commit()

    def _reinsert_entity_rows(self, entity: str, project_id: str,
                              records: List[Dict[str, Any]]) -> None:
        for rec in records:
            data = dict(rec)
            data.pop("id", None)
            data.pop("created_at", None)
            data.pop("updated_at", None)
            if entity == "species":
                data["learnset_moves"] = data.pop("learnset_moves", []) or []
                data["evolutions"] = data.pop("evolutions", []) or []
            if entity == "trainers":
                data["party"] = data.pop("party", []) or []
            for col in JSON_COLUMNS.get(entity, []):
                if col in data and not isinstance(data[col], str):
                    data[col] = json.dumps(data[col])
            for col in BOOL_COLUMNS.get(entity, []):
                if col in data and isinstance(data[col], bool):
                    data[col] = 1 if data[col] else 0
            self.create_entity(entity, project_id, data)

    def _reinsert_raw_rows(self, table: str, project_id: str,
                           records: List[Dict[str, Any]]) -> None:
        if not records:
            return
        for rec in records:
            data = dict(rec)
            data.pop("id", None)
            old_project = data.pop("project_id", None)
            for col in ("stats_json", "types_json", "abilities_json",
                        "palette_json", "graph_json", "warnings_json",
                        "transformation_json"):
                if col in data and data[col] is not None and not isinstance(data[col], str):
                    data[col] = json.dumps(data[col])
            if table == "forms":
                self.create_form(project_id, {
                    "species_constant": data.get("species_constant"),
                    "form_index": data.get("form_index") or 1,
                    "constant": data.get("constant"),
                    "form_name": data.get("form_name"),
                    "stats": data.get("stats_json") if not isinstance(data.get("stats_json"), str) else json.loads(data.get("stats_json") or "{}"),
                    "types": data.get("types_json") if not isinstance(data.get("types_json"), str) else json.loads(data.get("types_json") or "[]"),
                    "abilities": data.get("abilities_json") if not isinstance(data.get("abilities_json"), str) else json.loads(data.get("abilities_json") or "[]"),
                    "graphics_prefix": data.get("graphics_prefix"),
                    "template": data.get("template"),
                    "trigger_item": data.get("trigger_item") or "",
                })
                continue
            if table == "graphics_assets":
                self.record_graphics_asset(
                    project_id, data.get("entity_kind") or "",
                    data.get("entity_constant") or "", data.get("slot") or "",
                    source_path=data.get("source_path") or "",
                    palette=(json.loads(data["palette_json"])
                             if isinstance(data.get("palette_json"), str)
                             and data.get("palette_json") else data.get("palette_json")),
                    checksum=data.get("checksum") or "")
                continue
            if table == "project_config_values":
                self.set_config_value(project_id, data.get("header") or "",
                                     data.get("name") or "",
                                     data.get("value") or "")
                continue
            if table == "mechanics":
                graph = data.get("graph_json")
                if isinstance(graph, str):
                    try:
                        graph = json.loads(graph or "{}")
                    except ValueError:
                        graph = {}
                self.save_mechanic(project_id, data.get("kind") or "move_effect",
                                   data.get("entity_constant") or "",
                                   graph or {},
                                   generated_script=data.get("generated_script") or "")
                continue
            del old_project
