# PokeForge — Moves view (port of moves-view.tsx + move-editor.tsx)

from __future__ import annotations

import json
from tkinter import ttk
from typing import Dict, List

from ...constants import MOVE_CATEGORIES, MOVE_EFFECTS, MOVE_FLAGS, MOVE_TARGETS, POKEMON_TYPES
from ...services import effects_catalog
from ..theme import FG, PRIMARY, SURFACE
from ..widgets import TypeBadge
from .entity import EntityView, SimpleEditor


class MovesView(EntityView):
    entity = "moves"
    title = "Moves"
    description = ("Custom battle moves. Generates the moves.h #define, the gBattleMoves[] "
                   "entry and a battle script skeleton for pokeemerald-expansion.")
    columns = [
        ("move_id", "ID", 60),
        ("constant_name", "Constant", 220),
        ("name", "Name", 150),
        ("type", "Type", 120),
        ("category", "Category", 130),
        ("power", "Pwr", 50),
        ("accuracy", "Acc", 50),
        ("pp", "PP", 50),
    ]

    def known_types(self):
        return [t["constant"] for t in POKEMON_TYPES] + [
            t["constant_name"] for t in self.app.db.list_entities("types", self.project_id())
        ]

    def default_data(self):
        return {
            "constantName": "MOVE_MY_MOVE",
            "moveId": self.app.db.next_id_for("moves", self.project_id()),
            "name": "My Move",
            "description": "",
            "effect": "EFFECT_HIT",
            "power": 40,
            "type": "TYPE_NORMAL",
            "category": "DAMAGE_CATEGORY_PHYSICAL",
            "target": "TARGET_SELECTED",
            "pp": 35,
            "accuracy": 100,
            "priority": 0,
            "critStage": 0,
            "flags": [],
            "battleScript": None,
        }

    def make_editor(self, parent, row, data):
        initial = data or self._camel(row)
        return SimpleEditor(parent, "Move editor", self._fields(), initial,
                            on_save=lambda d: self.save_entity(row["id"] if row else None, d))

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "moveId": row["move_id"],
            "name": row["name"], "description": row.get("description") or "",
            "effect": row["effect"], "power": row["power"], "type": row["type"],
            "category": row["category"], "target": row["target"], "pp": row["pp"],
            "accuracy": row["accuracy"], "priority": row["priority"],
            "critStage": row["crit_stage"], "flags": row.get("flags") or [],
            "battleScript": row.get("battle_script") or "",
        }

    def effect_catalog(self):
        """F1.4 effect catalog: merge the checkout-parsed catalog (descriptions
        included) with the static fallback list."""
        descriptions: Dict[str, str] = {}
        values: List[str] = [e["constant"] for e in MOVE_EFFECTS]
        for e in MOVE_EFFECTS:
            descriptions[e["constant"]] = e.get("name", "")
        project_id = self.project_id()
        base = (self.app.project or {}).get("base_path")
        if base:
            try:
                if not self.app.db.list_effects(project_id, "move_effect"):
                    effects_catalog.refresh_catalog(self.app.db, project_id, base)
                for r in self.app.db.list_effects(project_id, "move_effect"):
                    if r["constant"] not in descriptions:
                        values.append(r["constant"])
                    descriptions[r["constant"]] = r.get("description") or ""
            except Exception:
                pass
        return values, descriptions

    def _fields(self):
        effect_values, effect_descriptions = self.effect_catalog()
        return [
            {"key": "constantName", "label": "Constant (MOVE_*)", "kind": "entry", "mono": True},
            {"key": "name", "label": "Display name", "kind": "entry"},
            {"key": "moveId", "label": "Move ID", "kind": "spin", "from": 0, "to": 65535},
            {"key": "effect", "label": "Effect (catalog)", "kind": "combo",
             "values": effect_values, "descriptions": effect_descriptions},
            {"key": "type", "label": "Type", "kind": "combo", "values": self.known_types()},
            {"key": "category", "label": "Category", "kind": "combo",
             "values": [c["constant"] for c in MOVE_CATEGORIES]},
            {"key": "target", "label": "Target", "kind": "combo",
             "values": [t["constant"] for t in MOVE_TARGETS]},
            {"key": "power", "label": "Power", "kind": "spin", "from": 0, "to": 255},
            {"key": "pp", "label": "PP", "kind": "spin", "from": 1, "to": 99},
            {"key": "accuracy", "label": "Accuracy", "kind": "spin", "from": 0, "to": 100},
            {"key": "priority", "label": "Priority", "kind": "spin", "from": -7, "to": 5},
            {"key": "critStage", "label": "Crit stage", "kind": "spin", "from": 0, "to": 24},
            {"key": "description", "label": "Description", "kind": "text", "height": 3},
            {"key": "battleScript", "label": "Battle script label (optional)", "kind": "entry",
             "mono": True},
        ]

    def save_entity(self, row_id, data):
        # flags come from the extra widget below
        return super().save_entity(row_id, data)

    def make_editor_with_flags(self, parent, row, data):
        initial = self._camel(row) if row else data

        # state for flags is handled through a closure on the extra widget
        state = {"flags": list(initial.get("flags") or [])}

        def flags_widget(inner):
            import tkinter as tk
            from ..theme import SURFACE
            tk.Label(inner, text="Move flags", bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
            grid = tk.Frame(inner, bg=SURFACE)
            grid.pack(anchor="w")
            per_row = 3
            checks = []
            for i, flag in enumerate(MOVE_FLAGS):
                var = tk.BooleanVar(value=flag["constant"] in state["flags"])
                cb = ttk.Checkbutton(grid, text=flag["name"], variable=var,
                                     style="Card.TCheckbutton")
                cb.grid(row=i // per_row, column=i % per_row, sticky="w", padx=(0, 14))
                checks.append((var, flag["constant"]))

            def on_collect():
                state["flags"] = [c for v, c in checks if v.get()]
            state["hook"] = on_collect

        def on_save(d):
            if "hook" in state:
                state["hook"]()
            d["flags"] = state["flags"]
            self.save_entity(row["id"] if row else None, d)

        editor = SimpleEditor(parent, "Move editor", self._fields(), initial,
                              on_save=on_save, extra_widget=flags_widget)
        # patch collect to include flags
        original_collect = editor.collect

        def collect_with_flags():
            d = original_collect()
            if "hook" in state:
                state["hook"]()
            d["flags"] = state["flags"]
            return d

        editor.collect = collect_with_flags
        return editor

    def open_editor(self, row, data):
        dlg = self.make_editor_with_flags(self, row, data)
        self.app.wait_window(dlg)
        if dlg.result is not None:
            self.refresh()

    def detail(self, parent, row):
        super().detail(parent, row)
        badges = ttk.Frame(parent)
        badges.pack(anchor="w", pady=(8, 0))
        TypeBadge(badges, row["type"]).pack(side="left")
        for c in MOVE_CATEGORIES:
            if c["constant"] == row["category"]:
                from ..theme import SURFACE_2, FG as FGC
                import tkinter as tk
                tk.Label(badges, text=c["name"], bg=SURFACE_2, fg=FGC, padx=8,
                         font=("DejaVu Sans", 9, "bold")).pack(side="left", padx=(6, 0))
                break
        from ..theme import MUTED
        import tkinter as tk
        flags = row.get("flags") or []
        if flags:
            tk.Label(parent, text="Flags: " + ", ".join(f.replace("MOVE_FLAG_", "") for f in flags),
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                     wraplength=300, justify="left").pack(anchor="w", pady=(8, 0))
