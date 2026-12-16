# PokeForge — Sprite Studio (roadmap F1.2)
#
# Per-slot import / preview / status for custom species graphics:
#   * slot cards for front / back / icon / footprint / overworld with the
#     hard constraints shown before importing,
#   * live PNG preview + palette strip (16-colour quantised import),
#   * per-slot badges: imported (DB) / on disk / declared in the engine /
#     missing, plus a transparency check,
#   * invalid input is rejected with the precise reason (dimension, colors,
#     transparency) before anything is written.

from __future__ import annotations

import os
import tkinter as tk
import tkinter.messagebox as tk_messagebox
from tkinter import ttk, filedialog
from typing import Any, Dict, List, Optional

from ...services import graphics as gfx_svc
from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE,
                     SURFACE_2, WARNING)
from ..widgets import PageHeader

_SLOT_ORDER = ("front", "back", "icon", "footprint", "overworld")


class SpriteStudioView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self._photos: List[Any] = []
        project = app.project or {}
        base = project.get("base_path") or ""

        PageHeader(
            self, "Sprite Studio",
            "Import real art for your custom species: quantised to a 16-colour "
            "GBA palette, written into graphics/pokemon/<mon>/, registered in "
            "the engine headers and repointed in the species entry.",
            actions=[
                ttk.Button(self, text="Refresh", command=self.on_refresh),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        if not base:
            self._no_base_card()
            return
        self.base_path = base

        picker = tk.Frame(self, bg=BG)
        picker.pack(fill="x", padx=24, pady=(0, 6))
        tk.Label(picker, text="Species:", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(side="left")
        self.species_var = tk.StringVar()
        species = [r["constant_name"]
                   for r in self.app.db.list_entities("species", app.current_project_id)]
        self.species_combo = ttk.Combobox(picker, textvariable=self.species_var,
                                          state="readonly", width=34,
                                          values=species)
        if species:
            self.species_combo.current(0)
        self.species_combo.pack(side="left", padx=(6, 8))
        self.species_combo.bind("<<ComboboxSelected>>", lambda e: self._render_slots())

        self.summary = tk.Label(picker, text="", bg=BG, fg=MUTED,
                                font=("DejaVu Sans", 8))
        self.summary.pack(side="left")

        self.grid_frame = tk.Frame(self, bg=BG)
        self.grid_frame.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        for col in range(3):
            self.grid_frame.grid_columnconfigure(col, weight=1)
        self._slot_cards: Dict[str, Dict[str, Any]] = {}
        self._render_slots()

    # ------------------------------------------------------------------ cards

    def _no_base_card(self):
        card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        tk.Label(card, text="No expansion checkout bound", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w", padx=16,
                                                        pady=(16, 4))
        tk.Label(card, text="Bind a pokeemerald-expansion checkout in Settings "
                            "to import sprites.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9),
                 wraplength=560, justify="left").pack(anchor="w", padx=16,
                                                      pady=(0, 16))

    def _species_constant(self) -> str:
        return self.species_var.get().strip()

    def _render_slots(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        self._slot_cards.clear()
        self._photos = []
        constant = self._species_constant()
        if not constant:
            tk.Label(self.grid_frame, text="This project has no custom species "
                                           "yet - create one in the Pokemon view.",
                     bg=BG, fg=MUTED, font=("DejaVu Sans", 10)).pack(pady=20)
            return
        try:
            status = gfx_svc.slot_status(self.app.db, self.app.current_project_id,
                                         self.base_path, constant)
        except Exception as e:
            tk.Label(self.grid_frame, text="Status check failed: %s" % e,
                     bg=BG, fg=DANGER, font=("DejaVu Sans", 9)).pack(pady=12)
            return
        imported = {a["slot"]: a for a in self.app.db.list_graphics_assets(
            self.app.current_project_id, "species", constant)}
        done = sum(1 for s in status.values() if s["exists"])
        self.summary.configure(text="%d/%d slots imported  -  %s"
                               % (done, len(status), constant))
        for i, slot in enumerate(_SLOT_ORDER):
            self._slot_card(slot, status.get(slot, {}), imported.get(slot), i)

    def _slot_card(self, slot: str, st: Dict[str, Any], asset: Optional[Dict[str, Any]],
                   index: int):
        spec = gfx_svc.SLOT_SPECS[slot]
        card = tk.Frame(self.grid_frame, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.grid(row=index // 3, column=index % 3, sticky="nsew", padx=5, pady=5)
        head = tk.Frame(card, bg=SURFACE)
        head.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(head, text=spec["label"].title(), bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(side="left")
        if st.get("declared"):
            badge, color = "engine-registered", SUCCESS
        elif st.get("exists"):
            badge, color = "on disk", WARNING
        else:
            badge, color = "missing", DANGER
        tk.Label(head, text=badge, bg=color, fg="#ffffff", padx=6,
                 font=("DejaVu Sans", 7, "bold")).pack(side="right")
        tk.Label(card, text=st.get("path") or "graphics/pokemon/<mon>/%s"
                 % spec["png"], bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 7), anchor="w").pack(fill="x", padx=10)

        # preview area
        pv = tk.Frame(card, bg="#101318", height=110)
        pv.pack(fill="x", padx=10, pady=(4, 2))
        pv.pack_propagate(False)
        if st.get("exists"):
            try:
                img = tk.PhotoImage(file=st["path"])
                self._photos.append(img)
                w, h = img.width(), img.height()
                if w < 48 and h < 48:
                    img = img.zoom(2, 2)
                    self._photos[-1] = img
                lbl = tk.Label(pv, image=img, bg="#101318")
                lbl.pack(expand=True)
            except Exception:
                tk.Label(pv, text="(preview unavailable)", bg="#101318",
                         fg=MUTED, font=("DejaVu Sans", 8)).pack(expand=True)
        else:
            tk.Label(pv, text="no art yet", bg="#101318", fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(expand=True)

        if asset and asset.get("palette"):
            strip = tk.Frame(card, bg=SURFACE)
            strip.pack(fill="x", padx=10, pady=(0, 2))
            for rgb in asset["palette"][:16]:
                px = tk.Frame(strip, bg="#%02x%02x%02x" % tuple(rgb[:3]),
                              width=14, height=12)
                px.pack(side="left", padx=0)
        tk.Label(card, text="%s  -  index 0 = transparent" % (
            "%dx%d exact" % spec["exact"] if "exact" in spec
            else "up to %dx%d, multiples of %d" % (spec["max"], spec["max"],
                                                   spec["mult"])),
            bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 7),
            anchor="w").pack(fill="x", padx=10)

        row = tk.Frame(card, bg=SURFACE)
        row.pack(fill="x", padx=10, pady=(2, 10))
        ttk.Button(row, text="Import PNG...",
                   command=lambda s=slot: self.on_import(s)).pack(side="left")
        # complete asset backup AND restoration: removal is transactional too
        if st.get("exists"):
            ttk.Button(row, text="Remove",
                       command=lambda s=slot: self.on_remove(s)).pack(
                           side="left", padx=(6, 0))

    # ------------------------------------------------------------------ actions

    def on_remove(self, slot: str):
        """Remove one imported slot — files, declarations, DB fields and the
        asset record all revert in ONE transaction (PF-015 restore side)."""
        constant = self._species_constant()
        if not constant or not self.base_path:
            return
        if not tk_messagebox.askyesno(
                "Remove imported art",
                "Remove the imported %s for %s?\n\nThe art files are deleted, the "
                "symbol declarations are stripped from the graphics headers and "
                "the species entry is regenerated — all in one transaction that "
                "can be inspected in the transaction journal."
                % (gfx_svc.SLOT_SPECS[slot]["label"], constant), parent=self):
            return
        try:
            result = gfx_svc.remove_species_slot(
                self.app.db, self.app.current_project_id, self.base_path,
                constant, slot)
        except Exception as e:
            tk_messagebox.showerror("Remove failed",
                                    "%s\n\nNothing was changed." % e,
                                    parent=self)
            return
        self.app.toast("Removed %s (transactional)"
                       % gfx_svc.SLOT_SPECS[slot]["label"], "success")
        self.on_refresh()

    def on_import(self, slot: str):
        constant = self._species_constant()
        if not constant:
            return
        spec = gfx_svc.SLOT_SPECS[slot]
        if "exact" in spec:
            hint = "%dx%d pixels" % spec["exact"]
        else:
            hint = "up to %dx%d, multiples of %d" % (spec["max"], spec["max"],
                                                     spec["mult"])
        picked = filedialog.askopenfilename(
            parent=self, title="Import %s for %s" % (spec["label"], constant),
            filetypes=[("PNG images", "*.png"), ("All files", "*.*")])
        if not picked:
            return
        try:
            with open(picked, "rb") as f:
                data = f.read()
            result = gfx_svc.import_species_sprite(
                self.app.db, self.app.current_project_id, self.base_path,
                constant, slot, data, source_path=picked)
        except gfx_svc.SpriteError as e:
            tk_messagebox.showerror("Import rejected",
                                    "%s\n\nConstraint: %s\nThe file was not "
                                    "written." % (e, hint), parent=self)
            return
        except Exception as e:
            tk_messagebox.showerror("Import failed", str(e), parent=self)
            return
        self.app.toast("Imported %s (%dx%d, %d colours)"
                       % (spec["label"], result["size"][0], result["size"][1],
                          result["colors"]), "success")
        self._render_slots()

    def on_refresh(self):
        self._render_slots()
        self.app.toast("Sprite Studio refreshed", "success")
