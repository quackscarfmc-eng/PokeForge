# PokeForge — data layer (SQLite): project repository

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .records import new_id, now_iso


class ProjectsMixin:
    """CRUD for the projects table. Requires DatabaseCore below it."""

    def list_projects(self) -> List[Dict[str, Any]]:
        return self._query("SELECT * FROM projects ORDER BY updated_at DESC")

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def create_project(
        self,
        name: str,
        description: Optional[str] = None,
        base_path: Optional[str] = None,
        expansion_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        pid = new_id()
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO projects(id, name, description, base_path, expansion_version,"
            " created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
            (pid, name, description, base_path, expansion_version, ts, ts),
        )
        self.conn.commit()
        return self.get_project(pid)

    def update_project(self, project_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {
            "name", "description", "base_path", "expansion_version",
            "next_species_id", "next_move_id", "next_type_id", "next_ability_id",
            "next_item_id", "next_status_id", "starter_area_distribution",
            # F3.1 emulator launcher + F0.3 build bookkeeping
            "emulator_path", "last_build_ok", "last_build_at",
            "last_build_duration_ms",
        }
        sets, params = [], []
        for k, v in fields.items():
            if k in allowed and v is not None:
                sets.append("%s = ?" % k)
                params.append(v)
        if sets:
            sets.append("updated_at = ?")
            params.append(now_iso())
            params.append(project_id)
            self.conn.execute("UPDATE projects SET %s WHERE id = ?" % ", ".join(sets), params)
            self.conn.commit()
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        self.conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.conn.commit()

    def project_counts(self, project_id: str) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for key, table in [
            ("species", "species"), ("moves", "moves"), ("types", "types"),
            ("abilities", "abilities"), ("items", "items"), ("statuses", "statuses"),
            ("encounters", "encounters"), ("trainers", "trainers"),
            ("backups", "backups"), ("buildChecks", "build_checks"),
        ]:
            row = self._query_one(
                "SELECT COUNT(*) AS n FROM %s WHERE project_id = ?" % table, (project_id,)
            )
            counts[key] = row["n"] if row else 0
        return counts
