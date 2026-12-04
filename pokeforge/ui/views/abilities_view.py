# PokeForge — Abilities view (port of abilities-view.tsx + ability-editor.tsx)

from __future__ import annotations

from ...constants import BUILTIN_ABILITIES
from ..theme import MUTED, SURFACE
from .entity import EntityView, SimpleEditor


class AbilitiesView(EntityView):
    entity = "abilities"
    title = "Abilities"
    description = ("Custom abilities. Generates the abilities.h #define plus the name and "
                   "description text entry; battle hooks need manual C code.")
    columns = [
        ("ability_id", "ID", 60),
        ("constant_name", "Constant", 240),
        ("name", "Name", 160),
    ]

    def default_data(self):
        return {
            "constantName": "ABILITY_MYABILITY",
            "abilityId": self.app.db.next_id_for("abilities", self.project_id()),
            "name": "My Ability",
            "description": "",
            "battleScript": None,
        }

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "abilityId": row["ability_id"],
            "name": row["name"], "description": row.get("description") or "",
            "battleScript": row.get("battle_script") or "",
        }

    def _fields(self):
        return [
            {"key": "constantName", "label": "Constant (ABILITY_*)", "kind": "entry", "mono": True},
            {"key": "name", "label": "Display name", "kind": "entry"},
            {"key": "abilityId", "label": "Ability ID", "kind": "spin", "from": 0, "to": 65535},
            {"key": "battleScript", "label": "Battle script label (optional)", "kind": "entry",
             "mono": True},
            {"key": "description", "label": "Description", "kind": "text", "height": 3},
        ]

    def make_editor(self, parent, row, data):
        initial = self._camel(row) if row else data
        return SimpleEditor(parent, "Ability editor", self._fields(), initial,
                            on_save=lambda d: self.save_entity(row["id"] if row else None, d))

    def detail(self, parent, row):
        super().detail(parent, row)
        import tkinter as tk
        script = row.get("battle_script")
        if script:
            tk.Label(parent, text="Script: %s" % script, bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(anchor="w", pady=(8, 0))
