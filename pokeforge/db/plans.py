# PokeForge — data layer (SQLite): change plans (codegen review records)

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso


class PlansMixin:
    """Persisted codegen.ChangePlan records (validated/blocked/applied)."""

    def save_plan(
        self,
        project_id: str,
        plan,  # codegen.ChangePlan
    ) -> str:
        plan_id = new_id()
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO change_plans(id, project_id, mode, entity_type, entity_constant,"
            " status, steps_json, warnings_json, errors_json, generated_code, summary,"
            " is_blocked, before_hashes_json, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                plan_id, project_id, plan.mode, plan.entity_type, plan.entity_constant,
                "failed" if plan.is_blocked else "validated",
                json.dumps([s.__dict__ for s in plan.steps]),
                json.dumps(plan.warnings), json.dumps(plan.errors), plan.generated_code,
                "%s %s %s" % (plan.mode, plan.entity_type, plan.entity_constant),
                1 if plan.is_blocked else 0,
                json.dumps(getattr(plan, "before_hashes", None) or {}),
                ts, ts,
            ),
        )
        self._commit()
        return plan_id

    def get_plan(self, plan_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM change_plans WHERE id = ?", (plan_id,))
        if row:
            row["steps"] = json.loads(row.pop("steps_json") or "[]")
            row["warnings"] = json.loads(row.pop("warnings_json") or "[]")
            row["errors"] = json.loads(row.pop("errors_json") or "[]")
            row["before_hashes"] = json.loads(row.pop("before_hashes_json") or "{}")
        return row

    def list_plans(self, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM change_plans WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )

    def mark_plan_applied(self, plan_id: str) -> None:
        self.conn.execute(
            "UPDATE change_plans SET status = 'applied', applied_at = ?, updated_at = ?"
            " WHERE id = ?",
            (now_iso(), now_iso(), plan_id),
        )
        self._commit()
