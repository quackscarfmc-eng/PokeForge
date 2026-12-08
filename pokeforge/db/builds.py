# PokeForge — data layer (SQLite): build checks & events

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso


class BuildsMixin:
    """Smart-build results and the streamed build journal."""

    def save_build_check(
        self,
        project_id: str,
        ok: bool,
        returncode: int,
        stdout: str,
        stderr: str,
        errors: List[Dict[str, Any]],
        warnings: List[str],
        duration_ms: int,
        triggered_by: str = "manual",
        fixes: Optional[List[Dict[str, Any]]] = None,
        build_mode: str = "",
        iterations: int = 0,
        log_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = new_id()
        self.conn.execute(
            "INSERT INTO build_checks(id, project_id, ok, returncode, stdout, stderr,"
            " errors_json, warnings_json, duration_ms, triggered_by, created_at,"
            " fixes_json, build_mode, iterations, log_file)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid, project_id, 1 if ok else 0, returncode, stdout, stderr,
                json.dumps(errors), json.dumps(warnings), duration_ms, triggered_by,
                now_iso(), json.dumps(fixes or []), build_mode, iterations, log_file,
            ),
        )
        self.conn.commit()
        return self._query_one("SELECT * FROM build_checks WHERE id = ?", (cid,))

    def list_build_checks(self, project_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM build_checks WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        for r in rows:
            r["errors"] = json.loads(r.pop("errors_json") or "[]")
            r["warnings"] = json.loads(r.pop("warnings_json") or "[]")
            r["fixes"] = json.loads(r.pop("fixes_json") or "[]")
            r["build_mode"] = r.pop("build_mode") or ""
            r["iterations"] = r.pop("iterations") or 0
            r["ok"] = bool(r["ok"])
        return rows

    def add_build_event(self, check_id: str, seq: int, stream: str,
                        message: str) -> None:
        self.conn.execute(
            "INSERT INTO build_events(check_id, seq, stream, message, created_at)"
            " VALUES(?,?,?,?,?)",
            (check_id, seq, stream, message or "", now_iso()),
        )
        self.conn.commit()

    def list_build_events(self, check_id: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM build_events WHERE check_id = ? ORDER BY seq",
            (check_id,),
        )
