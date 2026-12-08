# PokeForge — data layer (SQLite): entity journal (reviewable undo)

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from .records import now_iso
from .schema import ENTITY_TABLES


class JournalMixin:
    """Every entity mutation is recorded so the last one can be undone."""

    def _journal(self, project_id, entity, entity_id, constant, action,
                 fields, before=None, summary="") -> None:
        """Record one entity operation for the reviewable journal. Recursion
        guard: undo() replays through the same repository methods."""
        if self._journaling or not project_id:
            return
        try:
            self.conn.execute(
                "INSERT INTO entity_journal(project_id, entity, entity_id,"
                " entity_constant, action, fields_json, before_json, summary, created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (project_id, entity, entity_id, constant, action,
                 json.dumps(fields or {}, default=str),
                 json.dumps(before, default=str) if before is not None else None,
                 summary, now_iso()),
            )
            # cap the journal so huge projects / smart-build runs cannot grow it
            self.conn.execute(
                "DELETE FROM entity_journal WHERE id NOT IN"
                " (SELECT id FROM entity_journal ORDER BY id DESC LIMIT 500)")
            self.conn.commit()
        except sqlite3.Error:
            pass

    def list_journal(self, project_id: str, limit: int = 60) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM entity_journal WHERE project_id = ?"
            " ORDER BY id DESC LIMIT ?", (project_id, limit))
        for r in rows:
            try:
                r["fields"] = json.loads(r.pop("fields_json") or "{}")
            except ValueError:
                r["fields"] = {}
        return rows

    def undo_last_journal(self, project_id: str) -> Optional[str]:
        """Revert the most recent journalled entity operation. Returns a
        human-readable summary, or None when the journal is empty."""
        row = self._query_one(
            "SELECT * FROM entity_journal WHERE project_id = ?"
            " ORDER BY id DESC LIMIT 1", (project_id,))
        if not row:
            return None
        self._journaling = True
        try:
            try:
                before = json.loads(row["before_json"]) if row["before_json"] else None
            except ValueError:
                before = None
            entity, eid = row["entity"], row["entity_id"]
            if row["action"] == "create":
                self.conn.execute("DELETE FROM %s WHERE id = ?"
                                  % ENTITY_TABLES[entity], (eid,))
                summary = "undid create of %s" % (row["entity_constant"] or entity)
            elif row["action"] == "delete" and before:
                data = dict(before)
                data.pop("project_id", None)
                data.pop("created_at", None)
                data.pop("updated_at", None)
                self.create_entity(entity, project_id, data)
                summary = "restored %s" % (row["entity_constant"] or entity)
            elif row["action"] == "update" and before:
                try:
                    fields = json.loads(row["fields_json"] or "{}")
                except ValueError:
                    fields = {}
                revert = {k: v for k, v in (before or {}).items() if k in fields}
                if revert:
                    self.update_entity(entity, eid, revert)
                summary = "reverted %s (%s)" % (row["entity_constant"] or entity,
                                                 ", ".join(sorted(fields)) or "nested")
            else:
                summary = None
            if summary:
                self.conn.execute("DELETE FROM entity_journal WHERE id = ?", (row["id"],))
            self.conn.commit()
            return summary
        finally:
            self._journaling = False
