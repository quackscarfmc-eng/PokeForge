# PokeForge — data layer (SQLite): transaction journal + build artifacts +
# mechanics (battle-mechanics graphs)

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso

# states after which recovery must ROLL FORWARD (the database commit marker
# was durably reached inside the deferred SQLite transaction)
_ROLL_FORWARD_STATES = ("DB_COMMITTED", "COMMITTED")
_UNRESOLVED_STATES = ("PREPARING", "VALIDATING", "PREPARED", "COMMITTING",
                      "FILES_APPLIED", "DB_COMMITTED", "ROLLING_BACK")


class TxAuditMixin:
    """Rows for the central transaction manager (PF-001) and the exact build
    artifacts (PF-028). Journaling is best-effort: a failure here must never
    block the transaction itself — EXCEPT the DB_COMMITTED marker, which is
    critical (it is the durable roll-forward decision point and commits
    atomically with the deferred database operations)."""

    # -- transactions journal ------------------------------------------------

    def record_transaction(self, data: Dict[str, Any]) -> None:
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO transactions(id, project_id, label, category, state,"
            " state_history_json, files_json, hashes_json, error, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET state=excluded.state,"
            " state_history_json=excluded.state_history_json,"
            " files_json=excluded.files_json, hashes_json=excluded.hashes_json,"
            " error=excluded.error, updated_at=excluded.updated_at",
            (data.get("id") or new_id(), data["project_id"], data.get("label", ""),
             data.get("category", "apply"), data.get("state", ""),
             data.get("state_history_json", "[]"), data.get("files_json", "[]"),
             data.get("hashes_json", "{}"), data.get("error"), ts, ts),
        )
        self._commit()

    def update_transaction(self, tx_id: str, fields: Dict[str, Any],
                           _deferred_critical: bool = False) -> None:
        """Update a transaction row. `_deferred_critical=True` is used ONLY
        for the DB_COMMITTED marker inside the deferred SQLite transaction:
        failures propagate (never swallowed) so the marker cannot silently
        fail while the operations commit."""
        allowed = ("state", "state_history_json", "files_json", "hashes_json",
                   "error", "resolved", "recovered_state", "recovery_notes")
        sets, params = ["updated_at = ?"], [now_iso()]
        for k, v in fields.items():
            if k in allowed:
                sets.append("%s = ?" % k)
                params.append(v)
        params.append(tx_id)
        self.conn.execute(
            "UPDATE transactions SET %s WHERE id = ?" % ", ".join(sets), params)
        self._commit()

    def mark_transaction_resolved(self, tx_id: str, notes: str = "") -> None:
        """Acknowledge a recovered transaction in the Recovery Centre."""
        self.conn.execute(
            "UPDATE transactions SET resolved = 1, resolved_at = ?,"
            " recovery_notes = ? WHERE id = ?",
            (now_iso(), notes, tx_id))
        self._commit()

    def set_transaction_recovery(self, tx_id: str, state: str,
                                 notes: str = "") -> None:
        """Record what startup recovery did with an unresolved transaction
        (the row stays `resolved = 0` until the user acknowledges it)."""
        self.conn.execute(
            "UPDATE transactions SET recovered_state = ?, recovery_notes = ?,"
            " updated_at = ? WHERE id = ?",
            (state, notes, now_iso(), tx_id))
        self._commit()

    def list_transactions(self, project_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM transactions WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT ?", (project_id, limit))
        for r in rows:
            self._hydrate_tx_row(r)
        return rows

    def get_transaction(self, tx_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM transactions WHERE id = ?", (tx_id,))
        if row:
            self._hydrate_tx_row(row)
        return row

    def list_unresolved_transactions(self, project_id: str) -> List[Dict[str, Any]]:
        """Rows whose state is non-terminal: the crash-recovery scan owns
        these (startup + apply preflight)."""
        rows = self._query(
            "SELECT * FROM transactions WHERE project_id = ? AND state IN"
            " (%s) ORDER BY created_at" % ",".join("?" * len(_UNRESOLVED_STATES)),
            (project_id, *_UNRESOLVED_STATES))
        for r in rows:
            self._hydrate_tx_row(r)
        return rows

    def list_unacknowledged_recoveries(self, project_id: str) -> List[Dict[str, Any]]:
        """Transactions startup recovery resolved automatically but the user
        has not acknowledged yet (recovery report stays visible)."""
        rows = self._query(
            "SELECT * FROM transactions WHERE project_id = ?"
            " AND resolved = 0 AND recovered_state IS NOT NULL"
            " ORDER BY created_at DESC", (project_id,))
        for r in rows:
            self._hydrate_tx_row(r)
        return rows

    @staticmethod
    def _hydrate_tx_row(r: Dict[str, Any]) -> None:
        r["state_history"] = json.loads(r.pop("state_history_json") or "[]")
        r["files"] = json.loads(r.pop("files_json") or "[]")
        r["hashes"] = json.loads(r.pop("hashes_json") or "{}")

    # -- build artifacts ------------------------------------------------------

    def record_artifact(self, project_id: str, rom_path: str,
                        rom_sha1: str = "", rom_size: int = 0,
                        fingerprint: str = "", manifest: Optional[Dict] = None,
                        validation: Optional[Dict] = None,
                        build_check_id: str = "") -> Dict[str, Any]:
        aid = new_id()
        self.conn.execute(
            "INSERT INTO build_artifacts(id, project_id, build_check_id, rom_path,"
            " rom_sha1, rom_size, fingerprint, manifest_json, validation_json, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (aid, project_id, build_check_id or None, rom_path, rom_sha1,
             int(rom_size or 0), fingerprint,
             json.dumps(manifest) if manifest else None,
             json.dumps(validation) if validation else None, now_iso()),
        )
        self._commit()
        return self.get_artifact(aid)

    def get_artifact(self, artifact_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one(
            "SELECT * FROM build_artifacts WHERE id = ?", (artifact_id,))
        if row:
            row["manifest"] = json.loads(row.pop("manifest_json") or "null")
            row["validation"] = json.loads(row.pop("validation_json") or "null")
        return row

    def latest_artifact(self, project_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one(
            "SELECT * FROM build_artifacts WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT 1", (project_id,))
        if row:
            row["manifest"] = json.loads(row.pop("manifest_json") or "null")
            row["validation"] = json.loads(row.pop("validation_json") or "null")
        return row


class MechanicsMixin:
    """P2 battle-mechanics graphs (PF-020..025): one visual flow per move /
    ability / status / item / battle condition."""

    KINDS = ("move_effect", "ability", "status", "item", "condition")

    def save_mechanic(self, project_id: str, kind: str, entity_constant: str,
                      graph: Dict[str, Any], generated_script: str = "",
                      warnings: Optional[List[str]] = None) -> Dict[str, Any]:
        if kind not in self.KINDS:
            raise ValueError("unknown mechanics kind: %s" % kind)
        existing = self._query_one(
            "SELECT id FROM mechanics WHERE project_id = ? AND kind = ?"
            " AND entity_constant = ?", (project_id, kind, entity_constant))
        ts = now_iso()
        if existing:
            self.conn.execute(
                "UPDATE mechanics SET graph_json = ?, generated_script = ?,"
                " warnings_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(graph), generated_script,
                 json.dumps(warnings or []), ts, existing["id"]),
            )
            mid = existing["id"]
        else:
            mid = new_id()
            self.conn.execute(
                "INSERT INTO mechanics(id, project_id, kind, entity_constant,"
                " graph_json, generated_script, warnings_json, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (mid, project_id, kind, entity_constant, json.dumps(graph),
                 generated_script, json.dumps(warnings or []), ts, ts),
            )
        self._commit()
        return self.get_mechanic(mid)

    def get_mechanic(self, mechanic_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM mechanics WHERE id = ?", (mechanic_id,))
        if row:
            row["graph"] = json.loads(row.pop("graph_json") or '{"nodes": [], "edges": {}}')
            row["warnings"] = json.loads(row.pop("warnings_json") or "[]")
        return row

    def find_mechanic(self, project_id: str, kind: str,
                      entity_constant: str) -> Optional[Dict[str, Any]]:
        row = self._query_one(
            "SELECT * FROM mechanics WHERE project_id = ? AND kind = ?"
            " AND entity_constant = ?", (project_id, kind, entity_constant))
        if row:
            row["graph"] = json.loads(row.pop("graph_json") or '{"nodes": [], "edges": {}}')
            row["warnings"] = json.loads(row.pop("warnings_json") or "[]")
        return row

    def list_mechanics(self, project_id: str,
                      kind: Optional[str] = None) -> List[Dict[str, Any]]:
        if kind:
            rows = self._query(
                "SELECT * FROM mechanics WHERE project_id = ? AND kind = ?"
                " ORDER BY entity_constant", (project_id, kind))
        else:
            rows = self._query(
                "SELECT * FROM mechanics WHERE project_id = ?"
                " ORDER BY kind, entity_constant", (project_id,))
        for r in rows:
            r["graph"] = json.loads(r.pop("graph_json") or '{"nodes": [], "edges": {}}')
            r["warnings"] = json.loads(r.pop("warnings_json") or "[]")
        return rows

    def delete_mechanic(self, project_id: str, kind: str, entity_constant: str) -> None:
        self.conn.execute(
            "DELETE FROM mechanics WHERE project_id = ? AND kind = ?"
            " AND entity_constant = ?", (project_id, kind, entity_constant))
        self._commit()
