# PokeForge — data layer (SQLite): indexed catalog tables (effects, forms, graphics, config, maps)

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .records import new_id, now_iso


class CatalogMixin:
    """Everything the editors look up instead of re-parsing the checkout:
    effect constants, forms, imported graphics assets, config options and
    the wild-encounter map index."""

    def replace_effects(self, project_id: str, kind: str,
                        rows: List[Dict[str, Any]]) -> int:
        """Re-index one catalog kind (moves/abilities/items hold-effects).

        PF-019: rows may carry a `condition` — the #if/#ifdef expression that
        guards the effect in the checkout — so callers can tell the user an
        effect is conditionally compiled."""
        self.conn.execute("DELETE FROM effects_cache WHERE project_id = ? AND kind = ?",
                          (project_id, kind))
        ts = now_iso()
        for r in rows:
            self.conn.execute(
                "INSERT INTO effects_cache(project_id, kind, constant, description,"
                " source_file, source_line, condition, indexed_at) VALUES(?,?,?,?,?,?,?,?)",
                (project_id, kind, r["constant"], r.get("description"),
                 r.get("source_file"), r.get("source_line"), r.get("condition"), ts),
            )
        self._commit()
        return len(rows)

    def list_effects(self, project_id: str, kind: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM effects_cache WHERE project_id = ? AND kind = ?"
            " ORDER BY constant", (project_id, kind))
        return rows

    def effect_condition(self, project_id: str, kind: str,
                         constant: str) -> Optional[str]:
        row = self._query_one(
            "SELECT condition FROM effects_cache WHERE project_id = ? AND kind = ?"
            " AND constant = ? LIMIT 1", (project_id, kind, constant))
        return (row or {}).get("condition") or None

    def effect_known(self, project_id: str, kind: str, constant: str) -> bool:
        return self._query_one(
            "SELECT id FROM effects_cache WHERE project_id = ? AND kind = ?"
            " AND constant = ? LIMIT 1", (project_id, kind, constant)) is not None

    def list_forms(self, project_id: str,
                   species_constant: Optional[str] = None) -> List[Dict[str, Any]]:
        if species_constant:
            return self._query(
                "SELECT * FROM forms WHERE project_id = ? AND species_constant = ?"
                " ORDER BY form_index", (project_id, species_constant))
        return self._query(
            "SELECT * FROM forms WHERE project_id = ? ORDER BY species_constant,"
            " form_index", (project_id,))

    def get_form(self, form_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM forms WHERE id = ?", (form_id,))
        if row:
            try:
                row["transformation"] = json.loads(row.get("transformation_json") or "null")
            except ValueError:
                row["transformation"] = None
        return row

    def create_form(self, project_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        fid = data.get("id") or new_id()
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO forms(id, project_id, species_constant, form_index,"
            " constant, form_name, stats_json, types_json, abilities_json,"
            " graphics_prefix, template, trigger_item, transformation_json,"
            " created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fid, project_id, data["species_constant"], int(data.get("form_index", 1)),
             data["constant"], data.get("form_name"),
             json.dumps(data.get("stats") or {}), json.dumps(data.get("types") or []),
             json.dumps(data.get("abilities") or []), data.get("graphics_prefix"),
             data.get("template"), data.get("trigger_item") or "",
             json.dumps(data.get("transformation")) if data.get("transformation") else None,
             ts, ts),
        )
        self._commit()
        return self.get_form(fid)

    def update_form(self, form_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_form(form_id)
        if not row:
            raise KeyError("form not found")
        sets, params = ["updated_at = ?"], [now_iso()]
        mapping = {"species_constant": "species_constant", "form_index": "form_index",
                   "constant": "constant", "form_name": "form_name",
                   "graphics_prefix": "graphics_prefix", "template": "template",
                   "trigger_item": "trigger_item"}
        for key, col in mapping.items():
            if key in data:
                sets.append("%s = ?" % col)
                params.append(data[key])
        for key, col in (("stats", "stats_json"), ("types", "types_json"),
                         ("abilities", "abilities_json"),
                         ("transformation", "transformation_json")):
            if key in data:
                sets.append("%s = ?" % col)
                params.append(json.dumps(data[key]) if data[key] is not None else None)
        params.append(form_id)
        self.conn.execute("UPDATE forms SET %s WHERE id = ?" % ", ".join(sets), params)
        self._commit()
        return self.get_form(form_id)

    def delete_form(self, form_id: str) -> None:
        self.conn.execute("DELETE FROM forms WHERE id = ?", (form_id,))
        self._commit()

    def find_form_by_constant(self, project_id: str, constant: str) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT * FROM forms WHERE project_id = ? AND constant = ?",
            (project_id, constant))

    def record_graphics_asset(self, project_id: str, entity_kind: str,
                              entity_constant: str, slot: str,
                              source_path: str = "", palette=None,
                              checksum: str = "") -> None:
        self.conn.execute(
            "DELETE FROM graphics_assets WHERE project_id = ? AND entity_kind = ?"
            " AND entity_constant = ? AND slot = ?",
            (project_id, entity_kind, entity_constant, slot))
        self.conn.execute(
            "INSERT INTO graphics_assets(id, project_id, entity_kind, entity_constant,"
            " slot, source_path, palette_json, checksum, imported_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (new_id(), project_id, entity_kind, entity_constant, slot, source_path,
             json.dumps(palette) if palette else None, checksum, now_iso()),
        )
        self._commit()

    def list_graphics_assets(self, project_id: str, entity_kind: str,
                             entity_constant: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM graphics_assets WHERE project_id = ? AND entity_kind = ?"
            " AND entity_constant = ?", (project_id, entity_kind, entity_constant))
        for r in rows:
            try:
                r["palette"] = json.loads(r.pop("palette_json") or "null")
            except ValueError:
                r["palette"] = None
        return rows

    def list_all_graphics_assets(self, project_id: str) -> List[Dict[str, Any]]:
        """Every graphics asset of a project (PF-104: the .pforge exporter
        walks them to bundle the source files)."""
        rows = self._query(
            "SELECT * FROM graphics_assets WHERE project_id = ?"
            " ORDER BY entity_constant, slot", (project_id,))
        for r in rows:
            try:
                r["palette"] = json.loads(r.pop("palette_json") or "null")
            except ValueError:
                r["palette"] = None
        return rows

    def replace_config_options(self, project_id: str,
                               rows: List[Dict[str, Any]]) -> int:
        self.conn.execute("DELETE FROM config_options WHERE project_id = ?",
                          (project_id,))
        ts = now_iso()
        for r in rows:
            self.conn.execute(
                "INSERT INTO config_options(project_id, header, name, default_value,"
                " description, is_conditional, condition, unsupported,"
                " unsupported_reason, indexed_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (project_id, r["header"], r["name"], r.get("default_value"),
                 r.get("description"),
                 1 if r.get("is_conditional") else 0, r.get("condition"),
                 1 if r.get("unsupported") else 0, r.get("unsupported_reason"), ts))
        self._commit()
        return len(rows)

    def list_config_options(self, project_id: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM config_options WHERE project_id = ?"
            " ORDER BY header, name", (project_id,))

    def set_config_value(self, project_id: str, header: str, name: str,
                         value: str) -> None:
        self.conn.execute(
            "DELETE FROM project_config_values WHERE project_id = ? AND header = ?"
            " AND name = ?", (project_id, header, name))
        self.conn.execute(
            "INSERT INTO project_config_values(project_id, header, name, value,"
            " updated_at) VALUES(?,?,?,?,?)",
            (project_id, header, name, value, now_iso()))
        self._commit()

    def list_config_values(self, project_id: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM project_config_values WHERE project_id = ?"
            " ORDER BY header, name", (project_id,))

    def clear_config_values(self, project_id: str, header: Optional[str] = None) -> None:
        if header:
            self.conn.execute(
                "DELETE FROM project_config_values WHERE project_id = ? AND header = ?",
                (project_id, header))
        else:
            self.conn.execute(
                "DELETE FROM project_config_values WHERE project_id = ?", (project_id,))
        self._commit()

    def replace_map_index(self, project_id: str, rows: List[Dict[str, Any]]) -> int:
        self.conn.execute("DELETE FROM map_index WHERE project_id = ?", (project_id,))
        ts = now_iso()
        for r in rows:
            self.conn.execute(
                "INSERT INTO map_index(project_id, map_label, map_name, section,"
                " source_path, status, error, indexed_at) VALUES(?,?,?,?,?,?,?,?)",
                (project_id, r["map_label"], r.get("map_name"), r.get("section"),
                 r.get("source_path"), r.get("status") or "ok",
                 r.get("error"), ts))
        self._commit()
        return len(rows)

    def list_maps(self, project_id: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM map_index WHERE project_id = ? ORDER BY map_label",
            (project_id,))

    def is_known_map(self, project_id: str, map_label: str) -> bool:
        return self._query_one(
            "SELECT id FROM map_index WHERE project_id = ? AND map_label = ? LIMIT 1",
            (project_id, map_label)) is not None
