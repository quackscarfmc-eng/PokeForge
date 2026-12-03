# PokeForge — Pokémon comparer view (port of comparer-view.tsx)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List, Optional

from ...constants import STAT_META, builtin_ability_name
from ..theme import BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2
from ..widgets import PageHeader, StatRadar, TypeBadge, empty_state

STAT_ROWS = [
    ("base_hp", "HP", "baseHP"),
    ("base_attack", "Attack", "baseAttack"),
    ("base_defense", "Defense", "baseDefense"),
    ("base_sp_attack", "Sp. Atk", "baseSpAttack"),
    ("base_sp_defense", "Sp. Def", "baseSpDefense"),
    ("base_speed", "Speed", "baseSpeed"),
]


class ComparerView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.species: List[Dict[str, Any]] = []
        self.left_id = tk.StringVar()
        self.right_id = tk.StringVar()

        PageHeader(self, "Pokémon Comparer",
                   "Compare two custom Pokémon side-by-side: stats, types, abilities and "
                   "learnsets. Perfect for balancing.").pack(fill="x", padx=24, pady=(20, 8))

        self.selector_card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                                      highlightbackground=BORDER)
        self.selector_card.pack(fill="x", padx=24, pady=(4, 10))
        pad = {"padx": 12, "pady": 10}
        tk.Label(self.selector_card, text="<< Left", bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans", 9, "bold")).grid(row=0, column=0, **pad)
        tk.Label(self.selector_card, text="Right >>", bg=SURFACE, fg="#3b82f6",
                 font=("DejaVu Sans", 9, "bold")).grid(row=0, column=2, **pad)
        self.combo_left = ttk.Combobox(self.selector_card, textvariable=self.left_id,
                                       state="readonly", width=32)
        self.combo_left.grid(row=0, column=1, **pad)
        self.combo_right = ttk.Combobox(self.selector_card, textvariable=self.right_id,
                                        state="readonly", width=32)
        self.combo_right.grid(row=0, column=3, **pad)
        swap = ttk.Button(self.selector_card, text="<-> Swap", command=self._swap)
        swap.grid(row=0, column=4, **pad)
        self.combo_left.bind("<<ComboboxSelected>>", lambda e: self.refresh_detail())
        self.combo_right.bind("<<ComboboxSelected>>", lambda e: self.refresh_detail())

        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        self.body.grid_columnconfigure(0, weight=3)
        self.body.grid_columnconfigure(1, weight=2)
        self.body.grid_rowconfigure(0, weight=1)

        # stats table
        table_card = tk.Frame(self.body, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER)
        table_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.stats_table = ttk.Treeview(table_card, columns=("stat", "left", "diff", "right"),
                                        show="headings", height=9)
        for col, w, anchor in [("stat", 90, "w"), ("left", 90, "e"), ("diff", 90, "center"),
                               ("right", 90, "e")]:
            self.stats_table.heading(col, text=col.capitalize())
            self.stats_table.column(col, width=w, anchor=anchor)
        self.stats_table.pack(fill="both", expand=True, padx=8, pady=8)

        # radar + info
        right_card = tk.Frame(self.body, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER)
        right_card.grid(row=0, column=1, sticky="nsew")
        self.radar = StatRadar(right_card, width=230, height=230)
        self.radar.pack(pady=(14, 4))
        self.info_frame = tk.Frame(right_card, bg=SURFACE)
        self.info_frame.pack(fill="both", expand=True, padx=12, pady=8)

        self.refresh()

    def project_id(self):
        return self.app.current_project_id

    def refresh(self):
        self.species = self.app.db.list_entities("species", self.project_id())
        names = ["%s (#%d)" % (s["species_name"], s["species_id"]) for s in self.species]
        self.combo_left.configure(values=names)
        self.combo_right.configure(values=names)
        if len(self.species) >= 1:
            self.combo_left.set(names[0])
        if len(self.species) >= 2:
            self.combo_right.set(names[1])
        elif len(self.species) == 1:
            self.combo_right.set(names[0])
        self.refresh_detail()

    def _swap(self):
        a, b = self.combo_left.get(), self.combo_right.get()
        self.combo_left.set(b)
        self.combo_right.set(a)
        self.refresh_detail()

    def _pick(self, combo_value) -> Optional[Dict[str, Any]]:
        for s in self.species:
            if "%s (#%d)" % (s["species_name"], s["species_id"]) == combo_value:
                return s
        return None

    def refresh_detail(self):
        for i in self.stats_table.get_children():
            self.stats_table.delete(i)
        for w in self.info_frame.winfo_children():
            w.destroy()

        left = self._pick(self.combo_left.get())
        right = self._pick(self.combo_right.get())

        if not left and not right:
            empty_state(self.info_frame, "Need at least 2 Pokémon",
                        "Create at least 2 custom Pokémon to compare them side by side."
                        ).pack(fill="both", expand=True)
            self.radar.set_series(None, None)
            return

        bst_l = bst_r = 0
        for snake, label, _camel in STAT_ROWS:
            vl = left[snake] if left else 0
            vr = right[snake] if right else 0
            diff = vl - vr
            bst_l += vl
            bst_r += vr
            if diff > 0:
                diff_s = "<< +%d" % diff
                tag = ("leftwin",)
            elif diff < 0:
                diff_s = "%d >>" % diff
                tag = ("rightwin",)
            else:
                diff_s = "="
                tag = ("tie",)
            self.stats_table.insert("", "end", values=(label, vl, diff_s, vr), tags=tag)
        self.stats_table.tag_configure("leftwin", foreground=SUCCESS)
        self.stats_table.tag_configure("rightwin", foreground="#60a5fa")
        self.stats_table.tag_configure("tie", foreground=MUTED)
        self.stats_table.insert("", "end", values=("BST", bst_l, "", bst_r),
                                tags=("bst",))
        self.stats_table.tag_configure("bst", foreground=PRIMARY)

        self.radar.set_series(left, right)

        # info panel
        for title, s, color in [("A", left, PRIMARY), ("B", right, "#3b82f6")]:
            if not s:
                continue
            box = tk.Frame(self.info_frame, bg=SURFACE)
            box.pack(fill="x", pady=4)
            tk.Label(box, text="[%s] %s" % (title, s["species_name"]), bg=SURFACE,
                     fg=color, font=("DejaVu Sans", 11, "bold")).pack(anchor="w")
            badges = tk.Frame(box, bg=SURFACE)
            badges.pack(anchor="w", pady=2)
            for t in (s.get("types") or []):
                TypeBadge(badges, t, small=True).pack(side="left", padx=(0, 4))
            abil = ", ".join(builtin_ability_name(a) for a in (s.get("abilities") or [])
                             if a != "ABILITY_NONE")
            tk.Label(box, text="Abilities: %s" % (abil or "—"), bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            ls = s.get("learnset_moves") or []
            tk.Label(box, text="Learnset: %d moves (first: %s)" % (
                len(ls), (ls[0]["move_constant"].replace("MOVE_", "") + " @ Lv%d"
                          % ls[0]["level"]) if ls else "—"),
                bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")
            evo = s.get("evolutions") or []
            if evo:
                tk.Label(box, text="Evolves: %s" % ", ".join(
                    "%s (%s)" % (e["target_species"].replace("SPECIES_", ""), e["method"])
                    for e in evo), bg=SURFACE, fg=MUTED,
                    font=("DejaVu Sans", 8)).pack(anchor="w")
