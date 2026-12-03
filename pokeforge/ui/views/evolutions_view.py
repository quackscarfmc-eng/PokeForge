# PokeForge — Evolution chains view (port of evolutions-view.tsx)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List

from ...constants import EVO_METHODS
from ..theme import BG, BORDER, FG, MUTED, PRIMARY, SURFACE
from ..widgets import PageHeader
from .species_view import _EvolutionDialog


class EvolutionsView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        PageHeader(
            self, "Evolution Chains",
            "Every evolution path defined across your custom Pokémon. Add or remove "
            "evolutions per species.",
            actions=[ttk.Button(self, text="+ Add evolution...", style="Primary.TButton",
                                command=self.on_add)],
        ).pack(fill="x", padx=24, pady=(20, 8))

        card = tk.Frame(self, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="both", expand=True, padx=24, pady=(8, 20))
        card.grid_rowconfigure(0, weight=1)
        card.grid_columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(card, show="tree headings",
                                 columns=("detail",), height=16)
        self.tree.heading("#0", text="Species")
        self.tree.heading("detail", text="Evolution")
        self.tree.column("#0", width=320, anchor="w")
        self.tree.column("detail", width=520, anchor="w")
        ysb = ttk.Scrollbar(card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        ysb.grid(row=0, column=1, sticky="ns", pady=6)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=24, pady=(0, 18))
        ttk.Button(bar, text="Remove selected", style="Danger.TButton",
                   command=self.on_remove).pack(side="left")

        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        species = self.app.db.list_entities("species", self.project_id())
        for s in species:
            evos = s.get("evolutions") or []
            label = "%s (#%d)" % (s["species_name"], s["species_id"])
            node = self.tree.insert("", "end", text=label,
                                    values=("%d evolution(s)" % len(evos),),
                                    open=True, tags=("species", s["id"]))
            for e in evos:
                method_name = next((m["name"] for m in EVO_METHODS
                                    if m["constant"] == e["method"]), e["method"])
                detail = "%s (%s = %s) -> %s" % (method_name, e["method"], e["param"],
                                                 e["target_species"])
                self.tree.insert(node, "end", text="-> " + e["target_species"],
                                 values=(detail,), tags=("evo", s["id"], e["method"],
                                                         e["param"], e["target_species"]))
        if not species:
            tk.Label(self, text="No custom Pokémon yet — create some in the Pokémon view.",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 10)).pack(expand=True)

    def project_id(self):
        return self.app.current_project_id

    def on_add(self):
        species = self.app.db.list_entities("species", self.project_id())
        if not species:
            self.app.toast("Create a Pokémon first", "warning")
            return
        dlg = _EvolutionDialog(self)
        # pre-fill target species with project species via combobox-like entry is fine
        self.app.wait_window(dlg)
        if not dlg.result:
            return
        # choose which species owns this evolution
        owner = _PickSpeciesDialog(self, species)
        self.app.wait_window(owner)
        if not owner.result:
            return
        s = next(x for x in species if x["id"] == owner.result)
        evos = list(s.get("evolutions") or [])
        evos.append(dlg.result)
        self.app.db.update_entity("species", s["id"], {
            "evolutions": evos,
        })
        # update_entity handles evolutions list replacement
        self.app.toast("Evolution added to %s" % s["species_name"], "success")
        self.refresh()

    def on_remove(self):
        sel = self.tree.selection()
        if not sel:
            self.app.toast("Select an evolution to remove", "warning")
            return
        item = self.tree.item(sel[0])
        tags = item["tags"]
        if not tags or tags[0] != "evo":
            self.app.toast("Select an evolution (not a species)", "warning")
            return
        species_id, method, param, target = tags[1], tags[2], tags[3], tags[4]
        s = self.app.db.get_entity("species", species_id)
        if not s:
            return
        evos = [e for e in (s.get("evolutions") or [])
                if not (e["method"] == method and e["param"] == param
                        and e["target_species"] == target)]
        self.app.db.update_entity("species", species_id, {"evolutions": evos})
        self.app.toast("Evolution removed", "success")
        self.refresh()


class _PickSpeciesDialog(tk.Toplevel):
    def __init__(self, parent, species):
        super().__init__(parent)
        self.title("Which Pokémon evolves?")
        self.configure(bg=SURFACE)
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.result = None
        f = tk.Frame(self, bg=SURFACE, padx=16, pady=14)
        f.pack()
        tk.Label(f, text="Attach this evolution to which Pokémon?", bg=SURFACE,
                 fg=FG, font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(0, 8))
        for s in species:
            ttk.Button(f, text="%s (#%d)" % (s["species_name"], s["species_id"]),
                       command=lambda sid=s["id"]: self._pick(sid)).pack(fill="x", pady=2)

    def _pick(self, sid):
        self.result = sid
        self.destroy()
