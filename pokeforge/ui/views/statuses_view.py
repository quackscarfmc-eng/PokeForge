# PokeForge — Status conditions view (port of statuses-view.tsx + status-editor.tsx)

from __future__ import annotations

import tkinter as tk

from ...constants import STATUS_CATEGORIES
from ..theme import MUTED, SURFACE
from .entity import EntityView, SimpleEditor


class StatusesView(EntityView):
    entity = "statuses"
    title = "Status Conditions"
    description = ("Custom status conditions (volatile / non-volatile / field). Generates the "
                   "battle.h #define and a battle-script skeleton.")
    columns = [
        ("status_id", "ID", 50),
        ("constant_name", "Constant", 250),
        ("name", "Name", 150),
        ("category", "Category", 120),
    ]

    def default_data(self):
        return {
            "constantName": "STATUS_MYSTATUS",
            "statusId": self.app.db.next_id_for("statuses", self.project_id()),
            "name": "Mystatus",
            "description": "",
            "category": "volatile",
            "isVolatile": True,
            "battleScript": None,
        }

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "statusId": row["status_id"],
            "name": row["name"], "description": row.get("description") or "",
            "category": row["category"], "isVolatile": bool(row["is_volatile"]),
            "battleScript": row.get("battle_script") or "",
        }

    def _fields(self):
        return [
            {"key": "constantName", "label": "Constant (STATUS_*)", "kind": "entry", "mono": True},
            {"key": "name", "label": "Display name", "kind": "entry"},
            {"key": "statusId", "label": "Status ID", "kind": "spin", "from": 0, "to": 65535},
            {"key": "category", "label": "Category", "kind": "combo",
             "values": [c["constant"] for c in STATUS_CATEGORIES]},
            {"key": "isVolatile", "label": "Volatile", "kind": "check",
             "default": True},
            {"key": "battleScript", "label": "Battle script (optional)", "kind": "entry",
             "mono": True},
            {"key": "description", "label": "Description", "kind": "text", "height": 3},
        ]

    def make_editor(self, parent, row, data):
        initial = self._camel(row) if row else data
        return SimpleEditor(parent, "Status editor", self._fields(), initial,
                            on_save=lambda d: self.save_entity(row["id"] if row else None, d))

    def detail(self, parent, row):
        super().detail(parent, row)
        tk.Label(parent, text="%s · %s" % (
            row["category"].replace("_", " ").title(),
            "volatile" if row["is_volatile"] else "non-volatile"),
            bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8, "bold")).pack(anchor="w", pady=(8, 0))
