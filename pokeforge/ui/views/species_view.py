# PokeForge — Species view (port of species-view.tsx + species-editor.tsx)

from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as tk_messagebox
from tkinter import ttk
from typing import Any, Dict, List, Optional

from ...constants import (BACK_ANIM_IDS, BODY_COLORS, BUILTIN_ABILITIES, CRY_IDS,
                          EGG_GROUPS, EVO_METHODS, FRONT_ANIM_IDS, GENDER_RATIOS,
                          GROWTH_RATES, POKEMON_TYPES, SPECIES_FLAGS, STAT_META)
from ..theme import BG, BORDER, FG, MUTED, PRIMARY, SURFACE, SURFACE_2, SUCCESS, DANGER
from ..widgets import EditorDialog, Form, TypeBadge
from .entity import EntityView

STAT_KEYS = ["baseHP", "baseAttack", "baseDefense", "baseSpAttack", "baseSpDefense", "baseSpeed"]
EV_KEYS = ["evYieldHP", "evYieldAttack", "evYieldDefense", "evYieldSpeed",
           "evYieldSpAttack", "evYieldSpDefense"]


class SpeciesEditor(EditorDialog):
    def __init__(self, parent, initial: Dict[str, Any], on_save,
                 known_types: List[str], known_abilities: List[str], known_moves: List[str]):
        self.initial = initial
        self.known_types = known_types
        self.known_abilities = known_abilities
        self.known_moves = known_moves
        super().__init__(parent, "Pokémon editor — %s" % initial.get("speciesName", "New"),
                         on_save=on_save)
        self.geometry("760x720")

        nb = ttk.Notebook(self.body)
        nb.pack(fill="both", expand=True)
        self.vars: Dict[str, Any] = {}
        self.texts: Dict[str, tk.Text] = {}

        self._tab_identity(nb)
        self._tab_stats(nb)
        self._tab_types_abilities(nb)
        self._tab_breeding(nb)
        self._tab_graphics(nb)
        self._tab_learnset(nb)
        self._tab_evolutions(nb)
        self._tab_forms(nb)

    # ------------------------------------------------------------------ tabs

    def _find_app(self):
        """Walk up the widget tree to the PokeForgeApp (the editor is a
        Toplevel and does not hold an app reference itself)."""
        app = getattr(self, "_cached_app", None)
        if app is not None:
            return app
        widget = getattr(self, "master", None)
        seen = 0
        while widget is not None and seen < 12:
            if hasattr(widget, "current_project_id") and hasattr(widget, "db"):
                self._cached_app = widget
                return widget
            if hasattr(widget, "app") and hasattr(widget.app, "db"):
                self._cached_app = widget.app
                return widget.app
            widget = getattr(widget, "master", None)
            seen += 1
        return None

    def _tab_identity(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Identity")
        form = Form(tab, columns=2)
        form.pack(fill="x", padx=12, pady=12)
        i = self.initial
        self.vars["constantName"] = tk.StringVar(value=i.get("constantName", "SPECIES_MYMON"))
        self.vars["speciesName"] = tk.StringVar(value=i.get("speciesName", "Mymon"))
        self.vars["speciesId"] = tk.IntVar(value=int(i.get("speciesId") or 1524))
        self.vars["nationalDexNum"] = tk.StringVar(
            value="" if i.get("nationalDexNum") in (None, "") else str(i["nationalDexNum"]))
        self.vars["hoennDexNum"] = tk.StringVar(
            value="" if i.get("hoennDexNum") in (None, "") else str(i["hoennDexNum"]))
        self.vars["categoryName"] = tk.StringVar(value=i.get("categoryName") or "")
        form.add_entry("Constant (SPECIES_*)", self.vars["constantName"], mono=True)
        form.add_entry("Display name", self.vars["speciesName"])
        form.add_spin("Species ID", self.vars["speciesId"], 0, 65535)
        form.add_entry("National Dex #", self.vars["nationalDexNum"])
        form.add_entry("Category", self.vars["categoryName"])
        form.add_entry("Hoenn Dex #", self.vars["hoennDexNum"])
        var_desc = tk.StringVar(value=i.get("description") or "")
        self.texts["description"] = form.add_text("Pokédex description", var_desc, height=4)

    def _tab_stats(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Stats & EVs")
        form = Form(tab, columns=3)
        form.pack(fill="x", padx=12, pady=12)
        i = self.initial
        tk.Label(tab, text="Base stats (1-255)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(8, 0))
        stat_form = Form(tab, columns=3)
        stat_form.pack(fill="x", padx=12, pady=8)
        for meta in STAT_META:
            key = meta["key"]
            self.vars[key] = tk.IntVar(value=int(i.get(key, 50)))
            stat_form.add_spin(meta["label"], self.vars[key], 1, 255)
        tk.Label(tab, text="EV yields (total <= 3 typically)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12)
        ev_form = Form(tab, columns=3)
        ev_form.pack(fill="x", padx=12, pady=8)
        for meta in STAT_META:
            key = "evYield" + meta["key"].replace("base", "")
            self.vars[key] = tk.IntVar(value=int(i.get(key, 0)))
            ev_form.add_spin(meta["label"], self.vars[key], 0, 3)
        self._bst_label = tk.Label(tab, text="", bg=SURFACE, fg=PRIMARY,
                                   font=("DejaVu Sans", 12, "bold"))
        self._bst_label.pack(anchor="w", padx=12, pady=(4, 12))
        for key in STAT_KEYS:
            self.vars[key].trace_add("write", lambda *_: self._update_bst())
        self._update_bst()

    def _tab_types_abilities(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Types & Abilities")
        i = self.initial
        pad = {"padx": 14, "pady": 10}

        tk.Label(tab, text="Types (max 2)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", **pad)
        self.type_vars = []
        defaults = list(i.get("types") or ["TYPE_NORMAL"])
        while len(defaults) < 2:
            defaults.append("TYPE_NONE")
        types_grid = tk.Frame(tab, bg=SURFACE)
        types_grid.pack(anchor="w", padx=14)
        for idx in range(2):
            var = tk.StringVar(value=defaults[idx])
            self.type_vars.append(var)
            cell = tk.Frame(types_grid, bg=SURFACE)
            cell.grid(row=0, column=idx, padx=(0, 12))
            TypeBadge(cell, defaults[idx]).pack(anchor="w", pady=(0, 2))
            cb = ttk.Combobox(cell, textvariable=var, values=self.known_types,
                              state="readonly", width=22)
            cb.pack()
            cb.bind("<<ComboboxSelected>>", lambda e, c=cell, v=var: self._refresh_badge(c, v))

        tk.Label(tab, text="Abilities (1-3, use ABILITY_NONE to pad)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", **pad)
        self.ability_vars = []
        defaults = list(i.get("abilities") or ["ABILITY_NONE"])
        while len(defaults) < 3:
            defaults.append("ABILITY_NONE")
        ab_grid = tk.Frame(tab, bg=SURFACE)
        ab_grid.pack(anchor="w", padx=14)
        for idx in range(3):
            var = tk.StringVar(value=defaults[idx])
            self.ability_vars.append(var)
            ttk.Combobox(ab_grid, textvariable=var, values=self.known_abilities,
                         state="readonly", width=30).grid(row=0, column=idx, padx=(0, 12))

        tk.Label(tab, text="Flags", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", **pad)
        flags = list(i.get("flags") or [])
        self.flag_vars = []
        grid = tk.Frame(tab, bg=SURFACE)
        grid.pack(anchor="w", padx=14, pady=(0, 8))
        for n, flag in enumerate(SPECIES_FLAGS):
            var = tk.BooleanVar(value=flag["constant"] in flags)
            self.flag_vars.append((var, flag["constant"]))
            ttk.Checkbutton(grid, text=flag["name"], variable=var,
                            style="Card.TCheckbutton").grid(
                row=n // 3, column=n % 3, sticky="w", padx=(0, 16), pady=2)

    def _tab_breeding(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Breeding")
        i = self.initial
        form = Form(tab, columns=2)
        form.pack(fill="x", padx=12, pady=12)
        self.vars["genderRatio"] = tk.StringVar(
            value=str(i.get("genderRatio", 127)))
        self.vars["eggCycles"] = tk.IntVar(value=int(i.get("eggCycles", 20)))
        self.vars["friendship"] = tk.IntVar(value=int(i.get("friendship", 70)))
        self.vars["growthRate"] = tk.StringVar(value=i.get("growthRate", GROWTH_RATES[0]))
        self.vars["catchRate"] = tk.IntVar(value=int(i.get("catchRate", 45)))
        self.vars["expYield"] = tk.IntVar(value=int(i.get("expYield", 100)))
        self.vars["height"] = tk.IntVar(value=int(i.get("height", 10)))
        self.vars["weight"] = tk.IntVar(value=int(i.get("weight", 250)))
        self.vars["bodyColor"] = tk.StringVar(value=i.get("bodyColor", BODY_COLORS[0]))

        gender_values = [str(g["constant"]) for g in GENDER_RATIOS]
        form.add_combo("Gender ratio (raw)", self.vars["genderRatio"], gender_values)
        form.add_combo("Growth rate", self.vars["growthRate"], GROWTH_RATES)
        form.add_spin("Catch rate", self.vars["catchRate"], 0, 255)
        form.add_spin("EXP yield", self.vars["expYield"], 0, 255)
        form.add_spin("Egg cycles", self.vars["eggCycles"], 0, 255)
        form.add_spin("Base friendship", self.vars["friendship"], 0, 255)
        form.add_spin("Height (dm)", self.vars["height"], 0, 999)
        form.add_spin("Weight (hg)", self.vars["weight"], 0, 99999)
        form.add_combo("Body color", self.vars["bodyColor"], BODY_COLORS)

        tk.Label(tab, text="Egg groups (max 2)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=14, pady=(6, 2))
        self.egg_vars = []
        defaults = list(i.get("eggGroups") or ["EGG_GROUP_NONE"])
        while len(defaults) < 2:
            defaults.append("EGG_GROUP_NONE")
        grid = tk.Frame(tab, bg=SURFACE)
        grid.pack(anchor="w", padx=14, pady=(0, 10))
        for idx in range(2):
            var = tk.StringVar(value=defaults[idx])
            self.egg_vars.append(var)
            ttk.Combobox(grid, textvariable=var, values=EGG_GROUPS, state="readonly",
                         width=28).grid(row=0, column=idx, padx=(0, 12))

    def _tab_graphics(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Graphics & Cry")
        i = self.initial
        form = Form(tab, columns=2)
        form.pack(fill="x", padx=12, pady=12)
        for key, label in [
            ("frontPicSymbol", "Front pic symbol"),
            ("backPicSymbol", "Back pic symbol"),
            ("paletteSymbol", "Palette symbol"),
            ("shinyPaletteSymbol", "Shiny palette symbol"),
            ("iconSymbol", "Icon symbol"),
            ("footprintSymbol", "Footprint symbol"),
        ]:
            self.vars[key] = tk.StringVar(value=i.get(key) or "")
            form.add_entry(label, self.vars[key], mono=True)
        self.vars["frontAnimId"] = tk.StringVar(value=i.get("frontAnimId", FRONT_ANIM_IDS[0]))
        self.vars["backAnimId"] = tk.StringVar(value=i.get("backAnimId", BACK_ANIM_IDS[7]))
        self.vars["cryId"] = tk.StringVar(value=i.get("cryId", "CRY_BULBASAUR"))
        self.vars["frontPicWidth"] = tk.IntVar(value=int(i.get("frontPicWidth", 64)))
        self.vars["frontPicHeight"] = tk.IntVar(value=int(i.get("frontPicHeight", 64)))
        self.vars["backPicWidth"] = tk.IntVar(value=int(i.get("backPicWidth", 64)))
        self.vars["backPicHeight"] = tk.IntVar(value=int(i.get("backPicHeight", 64)))
        self.vars["noFlip"] = tk.BooleanVar(value=bool(i.get("noFlip")))
        form.add_combo("Front animation", self.vars["frontAnimId"], FRONT_ANIM_IDS)
        form.add_combo("Back animation", self.vars["backAnimId"], BACK_ANIM_IDS)
        # F1.6 cry reference helper: picker lists the checkout's real cries
        cry_values = list(CRY_IDS)
        app = self._find_app()
        base = None
        if app is not None:
            try:
                base = (app.project or {}).get("base_path")
            except Exception:
                base = None
        cry_warning = ""
        if base:
            try:
                from ...services import cries as cries_svc
                known = cries_svc.list_cries(base)
                for c in known:
                    if c not in cry_values:
                        cry_values.append(c)
                if self.vars["cryId"].get() and known \
                        and self.vars["cryId"].get() not in known:
                    cry_warning = ("Warning: %s is not defined by this checkout "
                                   "- the build would fail. Pick a listed cry."
                                   % self.vars["cryId"].get())
            except Exception:
                pass
        form.add_combo("Cry", self.vars["cryId"], cry_values)

        def _cry_hint(cell):
            text = cry_warning or ("Validated against this checkout's cries.h"
                                   if base else
                                   "Bind a checkout to validate against its cries.h")
            lbl = tk.Label(cell, text=text,
                           bg=SURFACE, fg="#e6a23c" if cry_warning else MUTED,
                           font=("DejaVu Sans", 8), wraplength=380,
                           justify="left", anchor="w")
            return lbl

        form.add_widget("", _cry_hint)
        form.add_spin("Front pic width", self.vars["frontPicWidth"], 8, 256)
        form.add_spin("Front pic height", self.vars["frontPicHeight"], 8, 256)
        form.add_spin("Back pic width", self.vars["backPicWidth"], 8, 256)
        form.add_spin("Back pic height", self.vars["backPicHeight"], 8, 256)
        form.add_check("No flip", self.vars["noFlip"])

    def _tab_learnset(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Learnset")
        self.learnset: List[Dict[str, Any]] = [
            {"level": m["level"], "moveConstant": m["moveConstant"]}
            for m in (self.initial.get("learnsetMoves") or [])
        ]
        bar = tk.Frame(tab, bg=SURFACE)
        bar.pack(fill="x", padx=12, pady=(12, 4))
        ttk.Button(bar, text="+ Add move", style="Primary.TButton",
                   command=self._add_learnmove).pack(side="left")
        ttk.Button(bar, text="Remove selected", command=self._remove_learnmove).pack(side="left",
                                                                                     padx=(6, 0))
        cols = ("level", "move")
        self.learn_tree = ttk.Treeview(tab, columns=cols, show="headings", height=12)
        self.learn_tree.heading("level", text="Level")
        self.learn_tree.heading("move", text="Move")
        self.learn_tree.column("level", width=70, anchor="w")
        self.learn_tree.column("move", width=320, anchor="w")
        self.learn_tree.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        self._refresh_learnset()

    def _tab_evolutions(self, nb):
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Evolutions")
        self.evolutions: List[Dict[str, Any]] = [
            {"method": e["method"], "param": e["param"], "targetSpecies": e["targetSpecies"]}
            for e in (self.initial.get("evolutions") or [])
        ]
        bar = tk.Frame(tab, bg=SURFACE)
        bar.pack(fill="x", padx=12, pady=(12, 4))
        ttk.Button(bar, text="+ Add evolution", style="Primary.TButton",
                   command=self._add_evolution).pack(side="left")
        ttk.Button(bar, text="Remove selected", command=self._remove_evolution).pack(
            side="left", padx=(6, 0))
        cols = ("method", "param", "target")
        self.evo_tree = ttk.Treeview(tab, columns=cols, show="headings", height=8)
        self.evo_tree.heading("method", text="Method")
        self.evo_tree.heading("param", text="Parameter")
        self.evo_tree.heading("target", text="Evolves into")
        self.evo_tree.column("method", width=200, anchor="w")
        self.evo_tree.column("param", width=120, anchor="w")
        self.evo_tree.column("target", width=220, anchor="w")
        self.evo_tree.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        self._refresh_evolutions()

    def _tab_forms(self, nb):
        """F1.3 form system: Mega / regional forms for this species."""
        from ...services import forms as forms_svc
        self._forms_svc = forms_svc
        tab = tk.Frame(nb, bg=SURFACE)
        nb.add(tab, text="Forms")
        self._form_constant = self.initial.get("constantName") or ""
        app = self._find_app()
        self._forms_base_path = ""
        if app is not None:
            try:
                self._forms_base_path = (app.project or {}).get("base_path") or ""
            except Exception:
                self._forms_base_path = ""
        head = tk.Frame(tab, bg=SURFACE)
        head.pack(fill="x", padx=12, pady=(12, 4))
        tk.Label(head, text="Forms of %s" % (self._form_constant or "(save first)"),
                 bg=SURFACE, fg=FG, font=("DejaVu Sans", 10, "bold")).pack(anchor="w")
        tk.Label(head, text="A form is a real species entry plus marker-wrapped "
                            "entries in form_species_tables.h / form_change_tables.h "
                            "- Mega forms trigger through the chosen hold item.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 wraplength=640, justify="left").pack(anchor="w")

        bar = tk.Frame(tab, bg=SURFACE)
        bar.pack(fill="x", padx=12, pady=(6, 4))
        ttk.Button(bar, text="+ Mega Evolution form", style="Primary.TButton",
                   command=self._add_mega_form).pack(side="left")
        ttk.Button(bar, text="+ Regional variant",
                   command=self._add_regional_form).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Transformation...",
                   command=self._edit_transformation).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Remove selected",
                   command=self._remove_form).pack(side="left", padx=(6, 0))

        self.forms_tree = ttk.Treeview(tab, columns=("constant", "template", "item"),
                                       show="headings", height=8)
        self.forms_tree.heading("constant", text="Form constant")
        self.forms_tree.heading("template", text="Template")
        self.forms_tree.heading("item", text="Trigger item")
        self.forms_tree.column("constant", width=280, anchor="w")
        self.forms_tree.column("template", width=140, anchor="w")
        self.forms_tree.column("item", width=220, anchor="w")
        self.forms_tree.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        self._refresh_forms()

    def _refresh_forms(self):
        if not hasattr(self, "forms_tree"):
            return
        for iid in self.forms_tree.get_children(""):
            self.forms_tree.delete(iid)
        app = self._find_app()
        pid = app.current_project_id if app is not None else None
        if not pid or not self._form_constant:
            return
        for f in app.db.list_forms(pid, self._form_constant):
            self.forms_tree.insert("", "end", iid=f["id"], values=(
                f["constant"], f.get("template") or "", f.get("trigger_item") or ""))

    def _edit_transformation(self):
        """PF-024: advanced transformation editor for the selected form —
        reversion conditions, temporary transformations, HP restore."""
        app = self._find_app()
        sel = self.forms_tree.selection()
        if app is None or not sel:
            tk_messagebox.showinfo(
                "Select a form",
                "Select a form in the table first, then press Transformation...",
                parent=self)
            return
        form = app.db.get_form(sel[0])
        if not form:
            return
        model = form.get("transformation") or {"reversion": "revert_on_switch_out"}
        win = tk.Toplevel(self)
        win.title("Transformation - %s" % form["constant"])
        win.configure(bg=SURFACE)
        win.transient(self)
        win.grab_set()
        wrap = tk.Frame(win, bg=SURFACE, padx=14, pady=12)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="Advanced transformation model (PF-024)", bg=SURFACE,
                 fg=FG, font=("DejaVu Sans", 11, "bold")).pack(anchor="w")
        tk.Label(wrap, text="Reversion condition: what turns the form back into "
                            "its base species.", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w", pady=(2, 6))
        v_rev = tk.StringVar(value=model.get("reversion", "revert_on_switch_out"))
        revs = list(self._forms_svc.TRANSFORMATION_REVERSION)
        ttk.Combobox(wrap, textvariable=v_rev, values=revs, state="readonly",
                     width=32).pack(anchor="w", pady=(0, 6))
        v_turns = tk.StringVar(value=str(model.get("duration_turns", 3)))
        ttk.Label(wrap, text="Duration (turns) — revert_after_turns only",
                  bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")
        ttk.Entry(wrap, textvariable=v_turns, width=8).pack(anchor="w")
        v_weather = tk.StringVar(value=model.get("weather", ""))
        ttk.Label(wrap, text="Weather constant (WEATHER_*) — revert_if_weather only",
                  bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")
        ttk.Entry(wrap, textvariable=v_weather, width=24).pack(anchor="w")
        v_temp = tk.BooleanVar(value=bool(model.get("temporary")))
        ttk.Checkbutton(wrap, text="Temporary transformation (reverts automatically)",
                        variable=v_temp).pack(anchor="w", pady=(6, 0))
        v_hp = tk.BooleanVar(value=model.get("revert_stats_restore", True))
        ttk.Checkbutton(wrap, text="Restore HP when reverting (vanilla behaviour)",
                        variable=v_hp).pack(anchor="w")

        def save():
            try:
                updated = self._forms_svc.set_form_transformation(
                    app.db, app.current_project_id, form["id"], {
                        "reversion": v_rev.get(),
                        "duration_turns": int(v_turns.get() or 0),
                        "weather": v_weather.get().strip(),
                        "temporary": bool(v_temp.get()),
                        "revert_stats_restore": bool(v_hp.get()),
                    })
            except ValueError as e:
                tk_messagebox.showerror("Transformation rejected", str(e),
                                        parent=win)
                return
            win.destroy()
            tk_messagebox.showinfo(
                "Transformation saved",
                self._forms_svc.transformation_notes(updated), parent=self)

        rowf = tk.Frame(wrap, bg=SURFACE)
        rowf.pack(fill="x", pady=(10, 0))
        ttk.Button(rowf, text="Save", style="Primary.TButton",
                   command=save).pack(side="right")
        ttk.Button(rowf, text="Cancel", command=win.destroy).pack(
            side="right", padx=(0, 6))

    def _form_dialog(self, template):
        app = self._find_app()
        if app is None or not app.current_project_id or not self._form_constant:
            tk_messagebox.showinfo(
                "Save first", "Save this species before adding forms to it.",
                parent=self)
            return
        from ...services import forms as forms_svc
        base_row = app.db.find_by_constant(
            "species", self._form_constant, app.current_project_id)
        win = tk.Toplevel(self)
        win.title("New form - %s" % self._form_constant)
        win.configure(bg=SURFACE)
        win.transient(self)
        win.grab_set()
        wrap = tk.Frame(win, bg=SURFACE, padx=14, pady=12)
        wrap.pack(fill="both", expand=True)
        f = Form(wrap, columns=2)
        f.pack(fill="x")
        suggested = forms_svc.default_form_constant(
            self._form_constant, template,
            len(app.db.list_forms(app.current_project_id,
                                  self._form_constant)))
        v_constant = tk.StringVar(value=suggested)
        v_name = tk.StringVar(value=(base_row or {}).get("species_name") or "Form")
        v_item = tk.StringVar(value="")
        f.add_entry("Form constant (SPECIES_*)", v_constant, mono=True)
        f.add_entry("Form display name", v_name)
        item_options = [""] + [
            r["constant_name"] for r in app.db.list_entities(
                "items", app.current_project_id)]
        f.add_combo("Trigger item (mega stone)", v_item, item_options)
        stats: Dict[str, tk.IntVar] = {}
        for key, label in (("base_hp", "HP"), ("base_attack", "Attack"),
                           ("base_defense", "Defense"), ("base_speed", "Speed"),
                           ("base_sp_attack", "Sp. Attack"),
                           ("base_sp_defense", "Sp. Defense")):
            stats[key] = tk.IntVar(value=int((base_row or {}).get(key) or 50))
            f.add_spin(label, stats[key], 1, 255)

        status = tk.Label(wrap, text="", bg=SURFACE, fg=MUTED,
                          font=("DejaVu Sans", 8))
        status.pack(anchor="w")

        def save():
            app = self._find_app()
            if app is None:
                status.configure(text="App not reachable", fg=DANGER)
                return
            try:
                form = forms_svc.add_form(
                    app.db, app.current_project_id,
                    self._form_constant,
                    {"constant": v_constant.get().strip(),
                     "species_name": v_name.get().strip(),
                     "base_hp": stats["base_hp"].get(),
                     "base_attack": stats["base_attack"].get(),
                     "base_defense": stats["base_defense"].get(),
                     "base_speed": stats["base_speed"].get(),
                     "base_sp_attack": stats["base_sp_attack"].get(),
                     "base_sp_defense": stats["base_sp_defense"].get()},
                    template=template, trigger_item=v_item.get().strip())
            except Exception as e:
                status.configure(text=str(e), fg=DANGER)
                return
            if hasattr(app, "toast"):
                app.toast("Form %s added - engine tables updated" % form["constant"],
                          "success")
            self._refresh_forms()
            win.destroy()

        row = tk.Frame(wrap, bg=SURFACE)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Create form", style="Primary.TButton",
                   command=save).pack(side="right")
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="right",
                                                                 padx=(0, 6))

    def _add_mega_form(self):
        self._form_dialog("mega")

    def _add_regional_form(self):
        self._form_dialog("regional")

    def _remove_form(self):
        app = self._find_app()
        if app is None or not app.current_project_id:
            return
        sel = self.forms_tree.selection()
        if not sel:
            return
        from ...services import forms as forms_svc
        forms_svc.delete_form(app.db, app.current_project_id, sel[0],
                              base_path=self._forms_base_path)
        self.app_toast(app, "Form removed - engine tables updated")
        self._refresh_forms()

    def app_toast(self, app, message):
        if hasattr(app, "toast"):
            app.toast(message, "success")

    # -------------------------------------------------------------- helpers

    def _refresh_badge(self, cell: tk.Frame, var: tk.StringVar):
        for w in cell.winfo_children():
            if isinstance(w, TypeBadge):
                w.destroy()
        TypeBadge(cell, var.get()).pack(anchor="w", pady=(0, 2))

    def _update_bst(self):
        try:
            total = sum(self.vars[k].get() for k in STAT_KEYS)
        except (tk.TclError, ValueError):
            total = 0
        self._bst_label.configure(text="Base Stat Total: %d" % total)

    def _add_learnmove(self):
        dlg = _LearnMoveDialog(self, self.known_moves)
        self.wait_window(dlg)
        if dlg.result:
            self.learnset.append(dlg.result)
            self.learnset.sort(key=lambda m: m["level"])
            self._refresh_learnset()

    def _remove_learnmove(self):
        sel = self.learn_tree.selection()
        if sel:
            del self.learnset[int(sel[0])]
            self._refresh_learnset()

    def _refresh_learnset(self):
        self.learn_tree.delete(*self.learn_tree.get_children())
        for idx, m in enumerate(self.learnset):
            self.learn_tree.insert("", "end", iid=str(idx),
                                   values=(m["level"], m["moveConstant"]))

    def _add_evolution(self):
        dlg = _EvolutionDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self.evolutions.append(dlg.result)
            self._refresh_evolutions()

    def _remove_evolution(self):
        sel = self.evo_tree.selection()
        if sel:
            del self.evolutions[int(sel[0])]
            self._refresh_evolutions()

    def _refresh_evolutions(self):
        self.evo_tree.delete(*self.evo_tree.get_children())
        for idx, e in enumerate(self.evolutions):
            self.evo_tree.insert("", "end", iid=str(idx),
                                 values=(e["method"], e["param"], e["targetSpecies"]))

    # ------------------------------------------------------------------ save

    def collect(self) -> Dict[str, Any]:
        def opt_int(key):
            v = self.vars[key].get().strip() if hasattr(self.vars[key], "get") else ""
            return int(v) if v not in ("", None) else None

        out: Dict[str, Any] = {}
        for key, var in self.vars.items():
            try:
                out[key] = var.get()
            except (tk.TclError, ValueError):
                out[key] = 0
        for key, t in self.texts.items():
            out[key] = t.get("1.0", "end").strip()
        # optional dex numbers
        for key in ("nationalDexNum", "hoennDexNum"):
            v = self.vars[key].get()
            out[key] = int(v) if str(v).strip().isdigit() else None
        out["types"] = [v.get() for v in self.type_vars if v.get() != "TYPE_NONE"]
        if not out["types"]:
            out["types"] = ["TYPE_NORMAL"]
        out["abilities"] = [v.get() for v in self.ability_vars]
        out["eggGroups"] = [v.get() for v in self.egg_vars]
        out["flags"] = [c for v, c in self.flag_vars if v.get()]
        out["genderRatio"] = int(self.vars["genderRatio"].get())
        out["learnsetMoves"] = self.learnset
        out["evolutions"] = self.evolutions
        out["noFlip"] = bool(self.vars["noFlip"].get())
        return out


class _LearnMoveDialog(tk.Toplevel):
    def __init__(self, parent, known_moves: List[str]):
        super().__init__(parent)
        self.title("Add learnset move")
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result = None
        f = tk.Frame(self, bg=SURFACE, padx=16, pady=14)
        f.pack()
        self.var_level = tk.IntVar(value=1)
        self.var_move = tk.StringVar(value=known_moves[0] if known_moves else "MOVE_TACKLE")
        tk.Label(f, text="Level", bg=SURFACE, fg=FG).grid(row=0, column=0, sticky="w")
        ttk.Spinbox(f, textvariable=self.var_level, from_=1, to=100, width=8).grid(
            row=0, column=1, padx=(6, 16))
        tk.Label(f, text="Move", bg=SURFACE, fg=FG).grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(f, textvariable=self.var_move, values=known_moves, width=32,
                     state="readonly").grid(row=1, column=1, padx=6, pady=(8, 0))
        btns = tk.Frame(f, bg=SURFACE)
        btns.grid(row=2, column=0, columnspan=2, pady=(14, 0))
        ttk.Button(btns, text="Add", style="Primary.TButton",
                   command=self._ok).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=(0, 8))

    def _ok(self):
        self.result = {"level": int(self.var_level.get()), "moveConstant": self.var_move.get()}
        self.destroy()


class _EvolutionDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Add evolution")
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result = None
        f = tk.Frame(self, bg=SURFACE, padx=16, pady=14)
        f.pack()
        self.var_method = tk.StringVar(value=EVO_METHODS[1]["constant"])
        self.var_param = tk.StringVar(value="16")
        self.var_target = tk.StringVar(value="SPECIES_STELLUXE")
        tk.Label(f, text="Method", bg=SURFACE, fg=FG).grid(row=0, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.var_method, width=28,
                     values=[m["constant"] for m in EVO_METHODS],
                     state="readonly").grid(row=0, column=1, padx=6, pady=2)
        tk.Label(f, text="Parameter (level / item / ...)", bg=SURFACE, fg=FG).grid(
            row=1, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.var_param, width=24).grid(row=1, column=1, padx=6, pady=2)
        tk.Label(f, text="Target species", bg=SURFACE, fg=FG).grid(row=2, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.var_target, width=24).grid(row=2, column=1, padx=6, pady=2)
        btns = tk.Frame(f, bg=SURFACE)
        btns.grid(row=3, column=0, columnspan=2, pady=(14, 0))
        ttk.Button(btns, text="Add", style="Primary.TButton",
                   command=self._ok).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=(0, 8))

    def _ok(self):
        self.result = {
            "method": self.var_method.get(),
            "param": self.var_param.get(),
            "targetSpecies": self.var_target.get(),
        }
        self.destroy()


class SpeciesView(EntityView):
    entity = "species"
    title = "Pokémon"
    description = ("Design custom Pokémon: stats, types, abilities, learnsets, evolutions and "
                   "graphics references. Generates the full species_info.h entry + graphics "
                   "macros for pokeemerald-expansion.")
    columns = [
        ("species_id", "ID", 60),
        ("species_name", "Name", 140),
        ("constant_name", "Constant", 220),
        ("bst", "BST", 60),
        ("types_str", "Types", 170),
    ]

    def known_types(self):
        return ([t["constant"] for t in POKEMON_TYPES] +
                [t["constant_name"] for t in
                 self.app.db.list_entities("types", self.project_id())] + ["TYPE_NONE"])

    def known_abilities(self):
        return ([a["constant"] for a in BUILTIN_ABILITIES] +
                [a["constant_name"] for a in
                 self.app.db.list_entities("abilities", self.project_id())])

    def known_moves(self):
        return ["MOVE_TACKLE", "MOVE_EMBER", "MOVE_CONFUSION", "MOVE_PSYCHIC",
                "MOVE_SCRATCH", "MOVE_GROWL", "MOVE_BITE", "MOVE_FLAMETHROWER",
                "MOVE_LIGHT_SCREEN", "MOVE_CALM_MIND", "MOVE_RECOVER",
                "MOVE_FUTURE_SIGHT", "MOVE_PSYBEAM"] + [
            m["constant_name"] for m in
            self.app.db.list_entities("moves", self.project_id())
        ]

    def default_data(self):
        return {
            "constantName": "SPECIES_MYMON",
            "speciesId": self.app.db.next_id_for("species", self.project_id()),
            "speciesName": "Mymon",
            "nationalDexNum": None, "hoennDexNum": None,
            "categoryName": "", "description": "",
            "baseHP": 50, "baseAttack": 50, "baseDefense": 50,
            "baseSpeed": 50, "baseSpAttack": 50, "baseSpDefense": 50,
            "evYieldHP": 0, "evYieldAttack": 0, "evYieldDefense": 0,
            "evYieldSpeed": 0, "evYieldSpAttack": 0, "evYieldSpDefense": 0,
            "types": ["TYPE_NORMAL"],
            "catchRate": 45, "expYield": 100, "genderRatio": 127,
            "eggCycles": 20, "friendship": 70, "growthRate": GROWTH_RATES[0],
            "eggGroups": ["EGG_GROUP_FIELD"],
            "abilities": ["ABILITY_NONE"],
            "bodyColor": BODY_COLORS[0], "noFlip": False, "height": 10, "weight": 250,
            "frontAnimId": "ANIM_V_JOLT", "backAnimId": "BACK_ANIM_CONCAVE_ARC_SMALL",
            "cryId": "CRY_BULBASAUR", "flags": [],
            "learnsetMoves": [], "evolutions": [],
        }

    def _camel(self, row):
        if not row:
            return self.default_data()
        return {
            "constantName": row["constant_name"], "speciesId": row["species_id"],
            "speciesName": row["species_name"],
            "nationalDexNum": row.get("national_dex_num"),
            "hoennDexNum": row.get("hoenn_dex_num"),
            "categoryName": row.get("category_name"),
            "description": row.get("description") or "",
            "baseHP": row["base_hp"], "baseAttack": row["base_attack"],
            "baseDefense": row["base_defense"], "baseSpeed": row["base_speed"],
            "baseSpAttack": row["base_sp_attack"], "baseSpDefense": row["base_sp_defense"],
            "evYieldHP": row["ev_yield_hp"], "evYieldAttack": row["ev_yield_attack"],
            "evYieldDefense": row["ev_yield_defense"], "evYieldSpeed": row["ev_yield_speed"],
            "evYieldSpAttack": row["ev_yield_sp_attack"],
            "evYieldSpDefense": row["ev_yield_sp_defense"],
            "types": row.get("types") or [],
            "catchRate": row["catch_rate"], "expYield": row["exp_yield"],
            "genderRatio": row["gender_ratio"], "eggCycles": row["egg_cycles"],
            "friendship": row["friendship"], "growthRate": row["growth_rate"],
            "eggGroups": row.get("egg_groups") or [],
            "abilities": row.get("abilities") or [],
            "bodyColor": row["body_color"], "noFlip": bool(row["no_flip"]),
            "height": row["height"], "weight": row["weight"],
            "frontPicSymbol": row.get("front_pic_symbol"),
            "backPicSymbol": row.get("back_pic_symbol"),
            "iconSymbol": row.get("icon_symbol"),
            "footprintSymbol": row.get("footprint_symbol"),
            "paletteSymbol": row.get("palette_symbol"),
            "shinyPaletteSymbol": row.get("shiny_palette_symbol"),
            "frontAnimId": row["front_anim_id"], "backAnimId": row["back_anim_id"],
            "frontPicWidth": row["front_pic_width"], "frontPicHeight": row["front_pic_height"],
            "backPicWidth": row["back_pic_width"], "backPicHeight": row["back_pic_height"],
            "cryId": row["cry_id"], "flags": row.get("flags") or [],
            "learnsetMoves": row.get("learnset_moves") or [],
            "evolutions": row.get("evolutions") or [],
        }

    def row_values(self, row):
        bst = (row["base_hp"] + row["base_attack"] + row["base_defense"] +
               row["base_speed"] + row["base_sp_attack"] + row["base_sp_defense"])
        types = "/".join(t.replace("TYPE_", "") for t in (row.get("types") or []))
        return [row["species_id"], row["species_name"], row["constant_name"], bst, types]

    def make_editor(self, parent, row, data):
        initial = self._camel(row) if row else data
        return SpeciesEditor(
            parent, initial,
            on_save=lambda d: self.save_entity(row["id"] if row else None, d),
            known_types=self.known_types(),
            known_abilities=self.known_abilities(),
            known_moves=self.known_moves(),
        )

    def detail(self, parent, row):
        # header
        head = tk.Frame(parent, bg=SURFACE)
        head.pack(fill="x")
        tk.Label(head, text=row["species_name"], bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 14, "bold")).pack(side="left")
        tk.Label(head, text="#%d" % row["species_id"], bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 11)).pack(side="left", padx=(8, 0))
        tk.Label(parent, text=row["constant_name"], bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans Mono", 8)).pack(anchor="w")

        badges = tk.Frame(parent, bg=SURFACE)
        badges.pack(anchor="w", pady=(6, 0))
        for t in (row.get("types") or []):
            TypeBadge(badges, t).pack(side="left", padx=(0, 4))

        # stats with bars
        stats_card = tk.Frame(parent, bg=SURFACE)
        stats_card.pack(fill="x", pady=(10, 0))
        meta_by_key = {m["key"]: m for m in STAT_META}
        for snake, camel in [("base_hp", "baseHP"), ("base_attack", "baseAttack"),
                             ("base_defense", "baseDefense"), ("base_sp_attack", "baseSpAttack"),
                             ("base_sp_defense", "baseSpDefense"), ("base_speed", "baseSpeed")]:
            v = row[snake]
            meta = meta_by_key[camel]
            line = tk.Frame(stats_card, bg=SURFACE)
            line.pack(fill="x", pady=1)
            tk.Label(line, text="%-7s" % meta["label"], bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8, "bold"), width=8).pack(side="left")
            bar_bg = tk.Frame(line, bg=SURFACE_2, height=10)
            bar_bg.pack(side="left", fill="x", expand=True, padx=(4, 8))
            frac = max(0.02, min(1.0, v / 255.0))
            bar = tk.Frame(bar_bg, bg=meta["color"], height=10)
            bar.place(relwidth=frac, relheight=1.0)
            tk.Label(line, text=str(v), bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 8)).pack(side="left")
        bst = sum(row[k] for k in ("base_hp", "base_attack", "base_defense",
                                   "base_speed", "base_sp_attack", "base_sp_defense"))
        tk.Label(parent, text="BST %d" % bst, bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", pady=(8, 4))

        abilities = row.get("abilities") or []
        if abilities:
            names = []
            for a in abilities:
                if a == "ABILITY_NONE":
                    continue
                names.append(a.replace("ABILITY_", "").replace("_", " ").title())
            if names:
                tk.Label(parent, text="Abilities: " + ", ".join(names), bg=SURFACE,
                         fg=MUTED, font=("DejaVu Sans", 8),
                         wraplength=260, justify="left").pack(anchor="w")
        learnset = row.get("learnset_moves") or []
        if learnset:
            preview = ", ".join("%d: %s" % (m["level"], m["move_constant"].replace("MOVE_", ""))
                                for m in learnset[:8])
            more = " ..." if len(learnset) > 8 else ""
            tk.Label(parent, text="Learnset: " + preview + more, bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8), wraplength=260,
                     justify="left").pack(anchor="w", pady=(6, 0))
        desc = row.get("description")
        if desc:
            tk.Label(parent, text=desc, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                     wraplength=260, justify="left").pack(anchor="w", pady=(8, 0))
