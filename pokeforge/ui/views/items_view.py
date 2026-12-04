# PokeForge — Items view (port of items-view.tsx + item-editor.tsx)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ...constants import HOLD_EFFECTS, ITEM_CATEGORIES, ITEM_EFFECTS, ITEM_POCKETS
from ..theme import MUTED, SURFACE
from .entity import EntityView, SimpleEditor


class ItemsView(EntityView):
    entity = "items"
    title = "Items"
    description = ("Custom items — Poké Balls, held items, TMs, key items. Generates the "
                   "items.h #define and the gItems[] entry.")
    columns = [
        ("item_id", "ID", 60),
        ("constant_name", "Constant", 240),
        ("name", "Name", 160),
        ("pocket", "Pocket", 150),
        ("price", "Price", 80),
    ]

    def default_data(self):
        return {
            "constantName": "ITEM_MYITEM",
            "itemId": self.app.db.next_id_for("items", self.project_id()),
            "name": "My Item",
            "description": "",
            "pocket": "POCKET_ITEMS",
            "price": 0,
            "effect": "ITEM_EFFECT_NONE",
            "holdEffect": "HOLD_EFFECT_NONE",
            "flingPower": 0,
            "importance": 0,
            "category": "ITEM_CATEGORY_ITEMS",
            "isTM": False,
            "tmMoveConstant": None,
        }

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "itemId": row["item_id"],
            "name": row["name"], "description": row.get("description") or "",
            "pocket": row["pocket"], "price": row["price"], "effect": row["effect"],
            "holdEffect": row["hold_effect"], "flingPower": row["fling_power"],
            "importance": row["importance"], "category": row["category"],
            "isTM": bool(row["is_tm"]), "tmMoveConstant": row.get("tm_move_constant") or "",
        }

    def _fields(self):
        return [
            {"key": "constantName", "label": "Constant (ITEM_*)", "kind": "entry", "mono": True},
            {"key": "name", "label": "Display name", "kind": "entry"},
            {"key": "itemId", "label": "Item ID", "kind": "spin", "from": 0, "to": 65535},
            {"key": "pocket", "label": "Pocket", "kind": "combo",
             "values": [p["constant"] for p in ITEM_POCKETS]},
            {"key": "price", "label": "Price", "kind": "spin", "from": 0, "to": 999999},
            {"key": "effect", "label": "Effect", "kind": "combo", "values": ITEM_EFFECTS},
            {"key": "holdEffect", "label": "Hold effect", "kind": "combo", "values": HOLD_EFFECTS},
            {"key": "category", "label": "Category", "kind": "combo", "values": ITEM_CATEGORIES},
            {"key": "flingPower", "label": "Fling power", "kind": "spin", "from": 0, "to": 255},
            {"key": "importance", "label": "Importance", "kind": "spin", "from": 0, "to": 255},
            {"key": "tmMoveConstant", "label": "TM move constant (if TM)", "kind": "entry",
             "mono": True},
            {"key": "description", "label": "Description", "kind": "text", "height": 3},
        ]

    def make_editor(self, parent, row, data):
        initial = self._camel(row) if row else data
        return SimpleEditor(parent, "Item editor", self._fields(), initial,
                            on_save=lambda d: self.save_entity(row["id"] if row else None, d))

    def detail(self, parent, row):
        super().detail(parent, row)
        extras = []
        if row.get("is_tm"):
            extras.append("TM")
        extras.append(row.get("pocket", "").replace("POCKET_", "").replace("_", " ").title())
        tk_lbl = tk.Label(parent, text=" · ".join(extras), bg=SURFACE, fg=MUTED,
                          font=("DejaVu Sans", 8, "bold"))
        tk_lbl.pack(anchor="w", pady=(8, 0))
        if row.get("is_tm"):
            tk.Label(parent, text="Teaches: %s" % (row.get("tm_move_constant") or "?"),
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")
