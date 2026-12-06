# PokeForge — Wild encounters view (port of encounters-view.tsx)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict

from ...constants import ENCOUNTER_METHODS, WILD_MAP_BASE_LABELS
from ...services import apply_engine
from ...services import map_index as map_index_svc
from ..theme import BG, FG, MUTED, PRIMARY, SURFACE
from ..widgets import EditorDialog, Form, PlanViewer
from .entity import EntityView, SimpleEditor


class EncountersView(EntityView):
    entity = "encounters"
    title = "Wild Encounters"
    description = ("Wild Pokémon encounter tables (grass / water / rock smash / fishing). "
                   "Generates and merges src/data/wild_encounters.json.")
    columns = [
        ("map_label", "Map", 200),
        ("location", "Location", 150),
        ("method", "Method", 110),
        ("species_constant", "Species", 200),
        ("levels", "Levels", 100),
        ("encounter_rate", "Rate", 60),
    ]

    def species_options(self):
        return (["SPECIES_POOCHYENA", "SPECIES_ZIGZAGOON", "SPECIES_WURMPLE",
                 "SPECIES_TAILLOW", "SPECIES_MAGIKARP", "SPECIES_TENTACOOL",
                 "SPECIES_WINGULL", "SPECIES_MARILL"] +
                [s["constant_name"] for s in
                 self.app.db.list_entities("species", self.project_id())])

    def default_data(self):
        return {
            "map_label": "MAP_ROUTE101",
            "location": "Route 101",
            "method": "grass",
            "species_constant": self.species_options()[0],
            "min_level": 2, "max_level": 5, "encounter_rate": 20,
            "held_item_constant": None, "form_id": None,
        }

    def row_values(self, row):
        return [
            row["map_label"], row["location"], row["method"], row["species_constant"],
            "%d-%d" % (row["min_level"], row["max_level"]), row["encounter_rate"],
        ]

    def map_options(self):
        """F2.2 map-aware encounters: real map labels parsed from the
        checkout's data/maps, searchable via the combobox."""
        options = []
        base = (self.app.project or {}).get("base_path")
        if base:
            try:
                if not self.app.db.list_maps(self.project_id()):
                    map_index_svc.refresh_index(self.app.db, self.project_id(), base)
                options = [m["map_label"] for m in self.app.db.list_maps(self.project_id())]
            except Exception:
                options = []
        if not options:
            options = sorted(WILD_MAP_BASE_LABELS.keys())
        return options

    def make_editor(self, parent, row, data):
        initial = dict(data or row or {})
        map_values = self.map_options()
        current_map = initial.get("map_label")
        if current_map and current_map not in map_values:
            map_values = [current_map] + map_values  # keep unknown value visible
        fields = [
            {"key": "map_label", "label": "Map (from data/maps)", "kind": "combo",
             "values": map_values},
            {"key": "location", "label": "Location name", "kind": "entry"},
            {"key": "method", "label": "Method", "kind": "combo", "values": ENCOUNTER_METHODS},
            {"key": "species_constant", "label": "Species", "kind": "combo",
             "values": self.species_options()},
            {"key": "min_level", "label": "Min level", "kind": "spin", "from": 1, "to": 100},
            {"key": "max_level", "label": "Max level", "kind": "spin", "from": 1, "to": 100},
            {"key": "encounter_rate", "label": "Encounter rate (%)", "kind": "spin",
             "from": 0, "to": 100},
            {"key": "held_item_constant", "label": "Held item (optional)", "kind": "entry",
             "mono": True},
            {"key": "form_id", "label": "Form ID (optional)", "kind": "entry"},
        ]

        def save(d):
            row_id = row["id"] if row else None
            clean = dict(d)
            if str(clean.get("form_id", "")).strip() == "":
                clean["form_id"] = None
            if str(clean.get("held_item_constant", "")).strip() == "":
                clean["held_item_constant"] = None
            self.save_entity(row_id, clean)

        return SimpleEditor(parent, "Encounter editor", fields, initial, on_save=save)

    def editor_to_row(self, data, existing):
        return dict(data)  # encounters already snake_case

    def detail(self, parent, row):
        tk.Label(parent, text="%s — %s" % (row["location"], row["method"].replace("_", " ").title()),
                 bg=SURFACE, fg=FG, font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        tk.Label(parent, text=row["map_label"], bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans Mono", 8)).pack(anchor="w", pady=(0, 8))
        lines = [
            "Species:  %s" % row["species_constant"],
            "Levels:   %d-%d" % (row["min_level"], row["max_level"]),
            "Rate:     %d%%" % row["encounter_rate"],
        ]
        if row.get("held_item_constant"):
            lines.append("Held:     %s" % row["held_item_constant"])
        if row.get("form_id") is not None:
            lines.append("Form:     %s" % row["form_id"])
        tk.Label(parent, text="\n".join(lines), bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 9), justify="left").pack(anchor="w")

    def extra_actions(self):
        return [ttk.Button(self, text="Generate wild_encounters.json", command=self.on_generate)]

    def on_generate(self):
        from ... import codegen
        rows = self.app.db.list_entities("encounters", self.project_id())
        if not rows:
            self.app.toast("No encounters defined yet", "warning")
            return
        enc_camel = [
            {"mapLabel": e["map_label"], "location": e["location"], "method": e["method"],
             "speciesConstant": e["species_constant"], "minLevel": e["min_level"],
             "maxLevel": e["max_level"], "encounterRate": e["encounter_rate"],
             "heldItemConstant": e.get("held_item_constant"), "formId": e.get("form_id")}
            for e in rows
        ]
        win = tk.Toplevel(self)
        win.title("wild_encounters.json")
        win.configure(bg=BG)
        win.geometry("780x560")
        from ..widgets import CodePreview
        CodePreview(win, codegen.generate_encounters_code(enc_camel), height=26).pack(
            fill="both", expand=True, padx=12, pady=12)

    def on_plan(self):
        # encounters plan applies the whole table via a JSON merge
        from ... import codegen
        if not self.rows:
            self.app.toast("No encounters defined yet", "warning")
            return
        try:
            plan = codegen.ChangePlan(
                mode="edit",
                entity_type="encounters",
                entity_constant="wild_encounters",
                steps=[codegen.ChangeStep(
                    "src/data/wild_encounters.json", "replace",
                    "Merge %d encounters into wild_encounters.json" % len(self.rows),
                    "medium", [])],
                warnings=[],
                errors=[],
                generated_code=codegen.generate_encounters_code([
                    {"mapLabel": e["map_label"], "location": e["location"],
                     "method": e["method"], "speciesConstant": e["species_constant"],
                     "minLevel": e["min_level"], "maxLevel": e["max_level"],
                     "encounterRate": e["encounter_rate"],
                     "heldItemConstant": e.get("held_item_constant"),
                     "formId": e.get("form_id")}
                    for e in self.rows
                ]),
                is_blocked=False,
            )
            plan_id = self.app.db.save_plan(self.project_id(), plan)

            def do_apply():
                try:
                    result = apply_engine.apply_plan(self.app.db, plan_id, patch_files=True)
                    n = len(result["files"])
                    self.app.toast("Encounters applied — %d file(s) patched" % n, "success")
                except Exception as e:
                    self.app.toast("Apply failed: %s" % e, "error")

            PlanViewer(self, plan, on_apply=do_apply)
        except Exception as e:
            self.app.toast("Plan failed: %s" % e, "error")
