# PokeForge — Type calculator view (port of calculator-view.tsx)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List

from ...constants import (CANONICAL_TYPE_CHART, EFFECTIVENESS_OPTIONS, POKEMON_TYPES,
                          TYPE_COLOR, TYPE_NAME)
from ..theme import BG, BORDER, DANGER, FG, MUTED, SUCCESS, SURFACE, SURFACE_2, WARNING
from ..widgets import PageHeader, TypeBadge


class CalculatorView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.attack_type = tk.StringVar(value="TYPE_FIRE")
        self.defend_types: List[str] = ["TYPE_GRASS"]

        PageHeader(
            self, "Type Calculator",
            "Calculate type effectiveness for any attack vs defense combination. "
            "Includes your custom types.",
            actions=[ttk.Button(self, text="Reset", command=self._reset)],
        ).pack(fill="x", padx=24, pady=(20, 8))

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=24)
        top.grid_columnconfigure(0, weight=1)
        top.grid_columnconfigure(1, weight=1)
        top.grid_columnconfigure(2, weight=1)

        # attacker card
        atk_card = tk.Frame(top, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        atk_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(atk_card, text="Atk Attacking Type", bg=SURFACE, fg=DANGER,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(atk_card, text="Choose the move's elemental type", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        self.atk_combo = ttk.Combobox(atk_card, textvariable=self.attack_type,
                                      state="readonly", width=22)
        self.atk_combo.pack(anchor="w", padx=12, pady=(4, 10))
        self.atk_combo.bind("<<ComboboxSelected>>", lambda e: self._recalc())

        # defender card
        def_card = tk.Frame(top, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        def_card.grid(row=0, column=1, sticky="nsew", padx=8)
        tk.Label(def_card, text="Shield Defending Type(s)", bg=SURFACE, fg="#3b82f6",
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(def_card, text="Click to select 1-2 types (dual-type combo)", bg=SURFACE,
                 fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        self.chips_frame = tk.Frame(def_card, bg=SURFACE)
        self.chips_frame.pack(anchor="w", padx=12, pady=(4, 10))

        # result card
        self.result_card = tk.Frame(top, bg=SURFACE, highlightthickness=1,
                                    highlightbackground=BORDER)
        self.result_card.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        tk.Label(self.result_card, text="Zap Result", bg=SURFACE, fg=WARNING,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(self.result_card, text="Combined effectiveness", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        self.result_box = tk.Frame(self.result_card, bg=SURFACE_2, highlightthickness=2)
        self.result_box.pack(fill="x", padx=12, pady=(6, 12))
        self.result_line = tk.Frame(self.result_box, bg=SURFACE_2)
        self.result_line.pack(pady=(10, 0))
        self.combo_label = tk.Label(self.result_box, text="", bg=SURFACE_2, fg=MUTED,
                                    font=("DejaVu Sans", 8))
        self.combo_label.pack(pady=(0, 10))
        self.mult_label = tk.Label(self.result_box, text="", bg=SURFACE_2, fg=FG,
                                   font=("DejaVu Sans", 22, "bold"))
        self.mult_label.pack(pady=(0, 2))
        self.desc_label = tk.Label(self.result_box, text="", bg=SURFACE_2, fg=MUTED,
                                   font=("DejaVu Sans", 9, "bold"))
        self.desc_label.pack(pady=(0, 12))

        # full grid
        grid_card = tk.Frame(self, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        grid_card.pack(fill="both", expand=True, padx=24, pady=(10, 20))
        tk.Label(grid_card, text="Effectiveness vs All Defending Types", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(grid_card, text="How the selected attack performs against every type.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        self.grid_frame = tk.Frame(grid_card, bg=SURFACE)
        self.grid_frame.pack(fill="both", expand=True, padx=12, pady=(8, 12))

        self._build_chips()
        self._recalc()

    # ------------------------------------------------------------------

    def all_types(self):
        custom = self.app.db.list_entities("types", self.app.current_project_id) \
            if self.app.current_project_id else []
        builtin = [{"constant": t["constant"], "name": t["name"], "color": t["color"]}
                   for t in POKEMON_TYPES]
        extra = [{"constant": t["constant_name"], "name": t["name"],
                  "color": t.get("color_hex") or "#8B5CF6"} for t in custom]
        return builtin + extra

    def full_chart(self):
        chart = {k: dict(v) for k, v in CANONICAL_TYPE_CHART.items()}
        if self.app.current_project_id:
            for t in self.app.db.list_entities("types", self.app.current_project_id):
                chart[t["constant_name"]] = dict(t.get("offensive_matrix") or {})
                for atk, mult in (t.get("defensive_matrix") or {}).items():
                    chart.setdefault(atk, {})[t["constant_name"]] = mult
        return chart

    def _reset(self):
        self.attack_type.set("TYPE_FIRE")
        self.defend_types = ["TYPE_GRASS"]
        self._build_chips()
        self._recalc()

    def _build_chips(self):
        for w in self.chips_frame.winfo_children():
            w.destroy()
        row = tk.Frame(self.chips_frame, bg=SURFACE)
        row.pack(anchor="w")
        count = 0
        for t in self.all_types():
            if count and count % 4 == 0:
                row = tk.Frame(self.chips_frame, bg=SURFACE)
                row.pack(anchor="w")
            selected = t["constant"] in self.defend_types
            bg = t["color"] if selected else SURFACE_2
            fg = "#ffffff" if selected else FG
            btn = tk.Label(row, text=t["name"], bg=bg, fg=fg, padx=8, pady=3,
                           font=("DejaVu Sans", 8, "bold"), cursor="hand2",
                           highlightthickness=1,
                           highlightbackground=BORDER)
            btn.pack(side="left", padx=(0, 4), pady=2)
            btn.bind("<Button-1>", lambda e, c=t["constant"]: self._toggle_defend(c))
            count += 1

    def _toggle_defend(self, constant: str):
        if constant in self.defend_types:
            self.defend_types.remove(constant)
        else:
            if len(self.defend_types) >= 2:
                self.defend_types.pop(0)
            self.defend_types.append(constant)
        self._build_chips()
        self._recalc()

    def _mult_color(self, m: float) -> str:
        if m == 0:
            return "#334155"
        if m >= 4:
            return SUCCESS
        if m >= 2:
            return "#065f46"
        if m >= 1:
            return SURFACE_2
        if m > 0:
            return "#7f1d1d"
        return "#334155"

    def _recalc(self):
        # result panel
        for w in self.result_line.winfo_children():
            w.destroy()
        chart = self.full_chart()
        atk = self.attack_type.get()
        TypeBadge(self.result_line, atk).pack(side="left")
        tk.Label(self.result_line, text="->", bg=SURFACE_2, fg=MUTED,
                 font=("DejaVu Sans", 14, "bold")).pack(side="left", padx=6)
        for d in self.defend_types:
            TypeBadge(self.result_line, d).pack(side="left", padx=(0, 4))

        mult = 1.0
        for d in self.defend_types:
            m = chart.get(atk, {}).get(d)
            if m is not None:
                mult *= m
        label = {0: "0×", 0.25: "1/4×", 0.5: "1/2×", 1: "1×"}.get(mult, "%g×" % mult)
        color = self._mult_color(mult)
        self.result_box.configure(highlightbackground=color)
        self.mult_label.configure(text=label, fg=FG if mult == 1 else color)
        desc = ("No effect" if mult == 0 else
                "Devastating!" if mult >= 4 else
                "Super effective" if mult >= 2 else
                "Normal damage" if mult >= 1 else
                "Not very effective" if mult >= 0.5 else
                "Barely scratches" if mult > 0 else "No effect")
        self.desc_label.configure(text=desc)

        # grid
        for w in self.grid_frame.winfo_children():
            w.destroy()
        results = []
        for t in self.all_types():
            m = 1.0
            for d in self.defend_types:
                if d == t["constant"]:
                    v = chart.get(atk, {}).get(t["constant"])
                    if v is not None:
                        m *= v
            results.append((t, m))
        results.sort(key=lambda x: -x[1])
        row = tk.Frame(self.grid_frame, bg=SURFACE)
        row.pack(anchor="w")
        for i, (t, m) in enumerate(results):
            if i and i % 8 == 0:
                row = tk.Frame(self.grid_frame, bg=SURFACE)
                row.pack(anchor="w")
            cell = tk.Frame(row, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
            cell.pack(side="left", padx=3, pady=3)
            bar = tk.Frame(cell, bg=t["color"], height=6, width=74)
            bar.pack(fill="x", padx=4, pady=(4, 0))
            tk.Label(cell, text=t["name"], bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 8, "bold")).pack()
            m_label = {0: "0×", 0.25: "1/4×", 0.5: "1/2×", 1: "1×"}.get(m, "%g×" % m)
            tk.Label(cell, text=m_label, bg=SURFACE,
                     fg=self._mult_color(m) if m != 1 else MUTED,
                     font=("DejaVu Sans", 9, "bold")).pack(pady=(0, 4))
