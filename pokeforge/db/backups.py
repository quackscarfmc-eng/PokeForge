# PokeForge — data layer (SQLite): project backups / restore

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso
from .schema import BOOL_COLUMNS, JSON_COLUMNS


class BackupsMixin:
    """Whole-project snapshots stored as JSON blobs."""

    def snapshot_project(self, project_id: str) -> Dict[str, Any]:
        return {
            "species": self.list_entities("species", project_id),
            "moves": self.list_entities("moves", project_id),
            "types": self.list_entities("types", project_id),
            "abilities": self.list_entities("abilities", project_id),
            "items": self.list_entities("items", project_id),
            "statuses": self.list_entities("statuses", project_id),
            "encounters": self.list_entities("encounters", project_id),
            "trainers": self.list_entities("trainers", project_id),
        }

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
        self.conn.commit()
        return self._query_one("SELECT * FROM backups WHERE id = ?", (bid,))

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

    def delete_backup(self, backup_id: str) -> None:
        self.conn.execute("DELETE FROM backups WHERE id = ?", (backup_id,))
        self.conn.commit()

    def restore_backup(self, backup_id: str) -> str:
        """Restore DB state from a backup. Returns the backup label."""
        backup = self.get_backup(backup_id)
        if not backup:
            raise KeyError("Backup not found")
        project_id = backup["project_id"]
        snapshot = json.loads(backup["snapshot_json"])

        # Auto-backup current state first so the restore can be undone.
        self.create_backup(project_id, 'Auto-backup before restoring "%s"' % backup["label"])

        for table in ["species", "moves", "types", "abilities", "items", "statuses",
                      "encounters", "trainers"]:
            self.conn.execute("DELETE FROM %s WHERE project_id = ?" % table, (project_id,))

        def reinsert(entity: str, records: List[Dict[str, Any]]) -> None:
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
                # Re-encode JSON columns back to text
                for col in JSON_COLUMNS.get(entity, []):
                    if col in data and not isinstance(data[col], str):
                        data[col] = json.dumps(data[col])
                for col in BOOL_COLUMNS.get(entity, []):
                    if col in data and isinstance(data[col], bool):
                        data[col] = 1 if data[col] else 0
                self.create_entity(entity, project_id, data)

        reinsert("species", snapshot.get("species", []))
        reinsert("moves", snapshot.get("moves", []))
        reinsert("types", snapshot.get("types", []))
        reinsert("abilities", snapshot.get("abilities", []))
        reinsert("items", snapshot.get("items", []))
        reinsert("statuses", snapshot.get("statuses", []))
        reinsert("encounters", snapshot.get("encounters", []))
        reinsert("trainers", snapshot.get("trainers", []))
        return backup["label"]
