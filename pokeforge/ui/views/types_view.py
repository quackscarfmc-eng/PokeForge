# PokeForge — Types view (port of types-view.tsx + type-editor.tsx)

from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List

from ...constants import EFFECTIVENESS_OPTIONS, POKEMON_TYPES
from ..theme import BG, BORDER, FG, MUTED, SURFACE
from ..widgets import EditorDialog, Form, TypeBadge
from .entity import EntityView


class TypeEditor(EditorDialog):
    def __init__(self, parent, initial: Dict[str, Any], on_save):
        self.initial = initial
        self.offensive: Dict[str, float] = dict(initial.get("offensiveMatrix") or {})
        self.defensive: Dict[str, float] = dict(initial.get("defensiveMatrix") or {})
        super().__init__(parent, "Type editor — %s" % initial.get("name", ""), on_save=on_save)

        basic = Form(self.body, columns=2)
        basic.pack(fill="x")
        self.var_constant = tk.StringVar(value=initial.get("constantName", "TYPE_MYTYPE"))
        self.var_name = tk.StringVar(value=initial.get("name", "Mytype"))
        self.var_color = tk.StringVar(value=initial.get("colorHex", "#8B5CF6"))
        self.var_type_id = tk.IntVar(value=int(initial.get("typeId") or 20))
        var_desc = tk.StringVar(value=initial.get("description") or "")

        basic.add_entry("Constant (TYPE_*)", self.var_constant, mono=True)
        basic.add_entry("Display name", self.var_name)
        basic.add_spin("Type ID", self.var_type_id, 0, 255)
        basic.add_entry("Color (hex)", self.var_color)
        self.desc_text = basic.add_text("Description", var_desc, height=2)

        tk.Label(self.body, text="Effectiveness matrices", bg=BG, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", pady=(10, 2))
        tk.Label(self.body,
                 text="Offensive: what this type DEALS to others.  Defensive: what this type TAKES. "
                      "Blank = 1× (default).",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")

        self.off_combos = self._build_matrix("Offensive vs...", self.offensive)
        self.def_combos = self._build_matrix("Defensive vs...", self.defensive)

    def _build_matrix(self, label: str, store: Dict[str, float]) -> List[Any]:
        card = tk.Frame(self.body, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="x", pady=6)
        tk.Label(card, text=label, bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        grid = tk.Frame(card, bg=SURFACE)
        grid.pack(anchor="w", padx=10, pady=(0, 10))
        options = ["", "0", "0.25", "0.5", "2", "4"]
        combos = []
        targets = [t["constant"] for t in POKEMON_TYPES[:18]]
        targets += self.initial.get("_project_types") or []
        for i, constant in enumerate(targets):
            col = i % 9
            row = (i // 9) * 2
            cell = tk.Frame(grid, bg=SURFACE)
            cell.grid(row=row, column=col, padx=4, pady=2)
            TypeBadge(cell, constant, small=True).pack()
            current = store.get(constant)
            var = tk.StringVar(value=("%g" % current) if current is not None else "")
            cb = ttk.Combobox(grid, textvariable=var, values=options, width=5,
                              state="readonly")
            cb.grid(row=row + 1, column=col, padx=4, pady=1)
            combos.append((var, constant))
        return combos

    def collect(self) -> Dict[str, Any]:
        def dump(combos):
            out: Dict[str, float] = {}
            for var, constant in combos:
                v = var.get().strip()
                if v:
                    out[constant] = float(v)
            return out

        return {
            "constantName": self.var_constant.get().strip(),
            "name": self.var_name.get().strip(),
            "typeId": int(self.var_type_id.get()),
            "description": self.desc_text.get("1.0", "end").strip(),
            "colorHex": self.var_color.get().strip(),
            "offensiveMatrix": dump(self.off_combos),
            "defensiveMatrix": dump(self.def_combos),
        }


class TypesView(EntityView):
    entity = "types"
    title = "Types"
    description = ("Custom elemental types with an offensive/defensive effectiveness matrix. "
                   "Extends type_effectiveness.h in the expansion.")
    columns = [
        ("type_id", "ID", 50),
        ("constant_name", "Constant", 220),
        ("name", "Name", 140),
    ]

    def project_types(self, exclude: str = None):
        return [t["constant_name"] for t in
                self.app.db.list_entities("types", self.project_id())
                if t["constant_name"] != exclude]

    def default_data(self):
        return {
            "constantName": "TYPE_MYTYPE",
            "typeId": self.app.db.next_id_for("types", self.project_id()),
            "name": "Mytype",
            "description": "",
            "colorHex": "#8B5CF6",
            "offensiveMatrix": {},
            "defensiveMatrix": {},
            "_project_types": self.project_types(),
        }

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "typeId": row["type_id"],
            "name": row["name"], "description": row.get("description") or "",
            "colorHex": row.get("color_hex") or "#8B5CF6",
            "offensiveMatrix": row.get("offensive_matrix") or {},
            "defensiveMatrix": row.get("defensive_matrix") or {},
            "_project_types": self.project_types(exclude=row["constant_name"]),
        }

    def make_editor(self, parent, row, data):
        initial = self._camel(row) if row else data
        return TypeEditor(parent, initial,
                          on_save=lambda d: self.save_entity(row["id"] if row else None, d))

    def detail(self, parent, row):
        super().detail(parent, row)
        TypeBadge(parent, row["constant_name"]).pack(anchor="w", pady=(8, 4))
        off = row.get("offensive_matrix") or {}
        deff = row.get("defensive_matrix") or {}
        if off:
            tk.Label(parent, text="Offensive: " + ", ".join(
                "%s %g×" % (k.replace("TYPE_", ""), v) for k, v in off.items()),
                bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                wraplength=260, justify="left").pack(anchor="w")
        if deff:
            tk.Label(parent, text="Defensive: " + ", ".join(
                "%s %g×" % (k.replace("TYPE_", ""), v) for k, v in deff.items()),
                bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                wraplength=260, justify="left").pack(anchor="w", pady=(4, 0))
