# PokeForge — data layer (SQLite): generic entity repository

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso, row_decode
from .schema import BOOL_COLUMNS, ENTITY_TABLES, JSON_COLUMNS


class EntitiesMixin:
    """Generic CRUD over the eight entity tables, including the nested
    learnset/evolution/party rows for species and trainers."""

    def list_entities(self, entity: str, project_id: str) -> List[Dict[str, Any]]:
        table = ENTITY_TABLES[entity]
        order = {
            "species": "species_id ASC",
            "moves": "move_id ASC",
            "types": "type_id ASC",
            "abilities": "ability_id ASC",
            "items": "item_id ASC",
            "statuses": "status_id ASC",
            "encounters": "map_label ASC, method ASC",
            "trainers": "created_at ASC",
        }.get(entity, "created_at ASC")
        rows = self._query(
            "SELECT * FROM %s WHERE project_id = ? ORDER BY %s" % (table, order),
            (project_id,),
        )
        out = []
        for r in rows:
            r = row_decode(entity, r)
            if entity == "species":
                r["learnset_moves"] = self._list_learnset(r["id"])
                r["evolutions"] = self._list_evolutions(r["id"])
            elif entity == "trainers":
                r["party"] = self._list_party(r["id"])
            out.append(r)
        return out

    def get_entity(self, entity: str, entity_id: str) -> Optional[Dict[str, Any]]:
        table = ENTITY_TABLES[entity]
        row = self._query_one("SELECT * FROM %s WHERE id = ?" % table, (entity_id,))
        if not row:
            return None
        row = row_decode(entity, row)
        if entity == "species":
            row["learnset_moves"] = self._list_learnset(row["id"])
            row["evolutions"] = self._list_evolutions(row["id"])
        elif entity == "trainers":
            row["party"] = self._list_party(row["id"])
        return row

    def find_by_constant(self, entity: str, constant: str,
                         project_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Find an entity by constant name. Scope by project when given
        (constants are unique per project, not globally)."""
        table = ENTITY_TABLES[entity]
        if project_id:
            return self._query_one(
                "SELECT * FROM %s WHERE constant_name = ? AND project_id = ?" % table,
                (constant, project_id),
            )
        return self._query_one(
            "SELECT * FROM %s WHERE constant_name = ?" % table, (constant,)
        )

    def create_entity(self, entity: str, project_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """data is snake_case column dict; nested learnset/evolutions/party for
        species/trainers are given as 'learnset_moves'/'evolutions'/'party' lists."""
        table = ENTITY_TABLES[entity]
        data = self._encode_values(entity, data)
        eid = data.get("id") or new_id()
        ts = now_iso()
        cols = [k for k in data.keys() if k not in ("id", "project_id", "created_at", "updated_at",
                                                    "learnset_moves", "evolutions", "party")]
        col_names = ["id", "project_id", "created_at", "updated_at"] + cols
        placeholders = ["?"] * len(col_names)
        values = [eid, project_id, ts, ts] + [data[c] for c in cols]
        self.conn.execute(
            "INSERT INTO %s(%s) VALUES(%s)" % (table, ", ".join(col_names), ", ".join(placeholders)),
            values,
        )
        if entity == "species":
            for m in data.get("learnset_moves") or []:
                self.conn.execute(
                    "INSERT INTO level_up_moves(id, species_id, level, move_constant, created_at)"
                    " VALUES(?,?,?,?,?)",
                    (new_id(), eid, int(m["level"]), m["move_constant"], ts),
                )
            for e in data.get("evolutions") or []:
                self.conn.execute(
                    "INSERT INTO evolutions(id, species_id, method, param, target_species, created_at)"
                    " VALUES(?,?,?,?,?,?)",
                    (new_id(), eid, e["method"], e["param"], e["target_species"], ts),
                )
        elif entity == "trainers":
            for i, p in enumerate(data.get("party") or []):
                self._insert_party_member(eid, p, i, ts)
        self.conn.commit()
        row = self.get_entity(entity, eid)
        self._journal(project_id, entity, eid,
                      (row or {}).get("constant_name"), "create", {},
                      before=None, summary="created %s" % (row or {}).get("constant_name", entity))
        return row

    def update_entity(self, entity: str, entity_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        table = ENTITY_TABLES[entity]
        before = self.get_entity(entity, entity_id) if not self._journaling else None
        data = self._encode_values(entity, data)
        skip = {"id", "project_id", "created_at", "updated_at",
                "learnset_moves", "evolutions", "party"}
        sets, params = [], []
        for k, v in data.items():
            if k in skip:
                continue
            sets.append("%s = ?" % k)
            params.append(v)
        if sets:
            sets.append("updated_at = ?")
            params.append(now_iso())
            params.append(entity_id)
            self.conn.execute("UPDATE %s SET %s WHERE id = ?" % (table, ", ".join(sets)), params)
        ts = now_iso()
        if entity == "species":
            if data.get("learnset_moves") is not None:
                self.conn.execute("DELETE FROM level_up_moves WHERE species_id = ?", (entity_id,))
                for m in data["learnset_moves"]:
                    self.conn.execute(
                        "INSERT INTO level_up_moves(id, species_id, level, move_constant, created_at)"
                        " VALUES(?,?,?,?,?)",
                        (new_id(), entity_id, int(m["level"]), m["move_constant"], ts),
                    )
            if data.get("evolutions") is not None:
                self.conn.execute("DELETE FROM evolutions WHERE species_id = ?", (entity_id,))
                for e in data["evolutions"]:
                    self.conn.execute(
                        "INSERT INTO evolutions(id, species_id, method, param, target_species, created_at)"
                        " VALUES(?,?,?,?,?,?)",
                        (new_id(), entity_id, e["method"], e["param"], e["target_species"], ts),
                    )
        elif entity == "trainers" and data.get("party") is not None:
            self.conn.execute("DELETE FROM trainer_party WHERE trainer_id = ?", (entity_id,))
            for i, p in enumerate(data["party"]):
                self._insert_party_member(entity_id, p, i, ts)
        self.conn.commit()
        if before is not None:
            changed = {k: v for k, v in data.items() if k not in
                       ("id", "project_id", "created_at", "updated_at")}
            before_fields = {k: before.get(k) for k in changed} if isinstance(before, dict) else {}
            self._journal(before.get("project_id") if isinstance(before, dict) else None,
                          entity, entity_id, (before or {}).get("constant_name"),
                          "update", changed, before=before_fields,
                          summary="updated %s (%s)" % ((before or {}).get("constant_name", entity),
                                                        ", ".join(sorted(changed)) or "nested"))
        return self.get_entity(entity, entity_id)

    def delete_entity(self, entity: str, entity_id: str) -> None:
        table = ENTITY_TABLES[entity]
        snapshot = None
        if not self._journaling:
            snapshot = self.get_entity(entity, entity_id)
        self.conn.execute("DELETE FROM %s WHERE id = ?" % table, (entity_id,))
        self.conn.commit()
        if snapshot is not None:
            self._journal(snapshot.get("project_id"), entity, entity_id,
                          snapshot.get("constant_name"), "delete", {},
                          before=snapshot,
                          summary="deleted %s" % snapshot.get("constant_name", entity))

    def _encode_values(self, entity: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Defensively JSON-encode list/dict values in JSON columns and coerce
        booleans for int-bool columns, so callers may pass decoded values."""
        out = dict(data)
        for col in JSON_COLUMNS.get(entity, []):
            if col in out and out[col] is not None and not isinstance(out[col], str):
                out[col] = json.dumps(out[col])
        for col in BOOL_COLUMNS.get(entity, []):
            if col in out and isinstance(out[col], bool):
                out[col] = 1 if out[col] else 0
        if entity == "trainers":
            for col in ("ai_flags", "items"):
                if col in out and out[col] is not None and not isinstance(out[col], str):
                    out[col] = json.dumps(out[col])
        if entity == "trainer_party" and "moves" in out and out["moves"] is not None \
                and not isinstance(out["moves"], str):
            out["moves"] = json.dumps(out["moves"])
        return out

    def _insert_party_member(self, trainer_id: str, p: Dict[str, Any], position: int, ts: str) -> None:
        moves = p.get("moves") or []
        if not isinstance(moves, str):
            moves = json.dumps(moves)
        self.conn.execute(
            "INSERT INTO trainer_party(id, trainer_id, species_constant, level, iv,"
            " ability_constant, held_item_constant, gender, nature_constant, is_shiny,"
            " moves, ball_constant, form_id, position, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                new_id(), trainer_id, p.get("species_constant", ""), p.get("level", 50),
                p.get("iv", 0), p.get("ability_constant"), p.get("held_item_constant"),
                p.get("gender"), p.get("nature_constant"),
                1 if p.get("is_shiny") else 0, moves, p.get("ball_constant"),
                p.get("form_id"), position, ts,
            ),
        )

    def _list_learnset(self, species_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT level, move_constant FROM level_up_moves WHERE species_id = ?"
            " ORDER BY level ASC, created_at ASC",
            (species_id,),
        )
        return [{"level": r["level"], "move_constant": r["move_constant"]} for r in rows]

    def _list_evolutions(self, species_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT method, param, target_species FROM evolutions WHERE species_id = ?"
            " ORDER BY created_at ASC",
            (species_id,),
        )
        return [
            {"method": r["method"], "param": r["param"], "target_species": r["target_species"]}
            for r in rows
        ]

    def evolution_referrers(self, constant_name: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT e.*, s.constant_name AS source_constant, s.species_name AS source_name"
            " FROM evolutions e JOIN species s ON s.id = e.species_id"
            " WHERE e.target_species = ?",
            (constant_name,),
        )

    def _list_party(self, trainer_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM trainer_party WHERE trainer_id = ? ORDER BY position ASC",
            (trainer_id,),
        )
        out = []
        for r in rows:
            r = row_decode("trainer_party", r)
            out.append(r)
        return out

    # -- next-id helpers ------------------------------------------------------

    NEXT_ID_COLUMN = {
        "species": "next_species_id",
        "moves": "next_move_id",
        "types": "next_type_id",
        "abilities": "next_ability_id",
        "items": "next_item_id",
        "statuses": "next_status_id",
    }

    def next_id_for(self, entity: str, project_id: str) -> int:
        project = self.get_project(project_id)
        col = self.NEXT_ID_COLUMN[entity]
        return project[col] if project else 0

    def bump_next_id(self, entity: str, project_id: str, used_id: int) -> None:
        project = self.get_project(project_id)
        col = self.NEXT_ID_COLUMN[entity]
        if project and project[col] <= used_id:
            self.update_project(project_id, {col: used_id + 1})
