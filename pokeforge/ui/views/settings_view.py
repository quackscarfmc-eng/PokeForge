# PokeForge — Project settings view (port of settings-view.tsx) + app info

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk, filedialog
from typing import Any, Dict

from ...db import APP_VERSION, default_db_path
from ...services import projects as project_mgr
from ..theme import BG, BORDER, DANGER, FG, MUTED, PRIMARY, SURFACE
from ..widgets import ConfirmDialog, Form, PageHeader


class SettingsView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        project = app.project
        self.dirty = False

        PageHeader(self, "Project settings",
                   "Edit project metadata and manage the project."
                   if project else
                   "No project selected — create or open one from the Projects screen."
                   ).pack(fill="x", padx=24, pady=(20, 8))

        if not project:
            ttk.Button(self, text="Open project picker", style="Primary.TButton",
                       command=lambda: app.show_view("project_picker")).pack(pady=8,
                                                                             anchor="w",
                                                                             padx=24)
            self._app_info_card()
            return

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=24)
        wrap.grid_columnconfigure(0, weight=1)

        # general
        general = tk.Frame(wrap, bg=SURFACE, highlightthickness=1,
                           highlightbackground=BORDER)
        general.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        tk.Label(general, text="General", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(general, text="Project name, description, expansion version and the "
                               "local checkout that gets patched.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=14,
                                                                      pady=(0, 6))
        form = Form(general, columns=2)
        form.pack(fill="x", padx=14, pady=(0, 6))
        self.vars: Dict[str, Any] = {
            "name": tk.StringVar(value=project["name"]),
            "description": project.get("description") or "",
            "expansion_version": tk.StringVar(value=project.get("expansion_version") or ""),
            "base_path": tk.StringVar(value=project.get("base_path") or ""),
            "next_species_id": tk.IntVar(value=project["next_species_id"]),
            "next_move_id": tk.IntVar(value=project["next_move_id"]),
            "next_type_id": tk.IntVar(value=project["next_type_id"]),
            "next_ability_id": tk.IntVar(value=project["next_ability_id"]),
            "next_item_id": tk.IntVar(value=project["next_item_id"]),
            "next_status_id": tk.IntVar(value=project["next_status_id"]),
        }
        form.add_entry("Name", self.vars["name"])
        form.add_combo("Expansion version", self.vars["expansion_version"], [])
        self.desc_text = form.add_text("Description",
                                       tk.StringVar(value=self.vars["description"]), height=2)

        path_row = tk.Frame(general, bg=SURFACE)
        path_row.pack(fill="x", padx=14, pady=(2, 6))
        tk.Label(path_row, text="Expansion checkout path (patched on Apply)",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        entry_row = tk.Frame(path_row, bg=SURFACE)
        entry_row.pack(fill="x")
        ttk.Entry(entry_row, textvariable=self.vars["base_path"], width=64).pack(
            side="left", fill="x", expand=True)
        ttk.Button(entry_row, text="Browse...", command=self._browse_path).pack(
            side="left", padx=(6, 0))
        ttk.Button(entry_row, text="Detect version", command=self._detect_version).pack(
            side="left", padx=(6, 0))
        ttk.Button(entry_row, text="Sync IDs", command=self._sync_ids).pack(
            side="left", padx=(6, 0))
        self.path_status = tk.Label(general, text="", bg=SURFACE, fg=MUTED,
                                    font=("DejaVu Sans", 8))
        self.path_status.pack(anchor="w", padx=14)
        self._check_path()

        # F3.1 emulator launcher
        emu_row = tk.Frame(general, bg=SURFACE)
        emu_row.pack(fill="x", padx=14, pady=(4, 6))
        tk.Label(emu_row, text="GBA emulator (for 'Play ROM' - autodetected when empty)",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.vars["emulator_path"] = tk.StringVar(value=project.get("emulator_path") or "")
        emu_entry_row = tk.Frame(emu_row, bg=SURFACE)
        emu_entry_row.pack(fill="x")
        ttk.Entry(emu_entry_row, textvariable=self.vars["emulator_path"],
                  width=64).pack(side="left", fill="x", expand=True)

        def _browse_emulator():
            picked = filedialog.askopenfilename(
                parent=self, title="Choose your GBA emulator executable")
            if picked:
                self.vars["emulator_path"].set(picked)
        ttk.Button(emu_entry_row, text="Browse...", command=_browse_emulator).pack(
            side="left", padx=(6, 0))

        def _autodetect_emulator():
            from ...services import emulator as emulator_svc
            found = emulator_svc.autodetect()
            if found:
                self.vars["emulator_path"].set(found)
                self.app.toast("Detected %s" % found, "success")
            else:
                self.app.toast("No mGBA / VBA-M on PATH", "warning")
        ttk.Button(emu_entry_row, text="Autodetect", command=_autodetect_emulator).pack(
            side="left", padx=(6, 0))

        # starter-area distribution
        dist = tk.Frame(general, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        dist.pack(fill="x", padx=14, pady=(6, 4), ipady=2)
        self.dist_var = tk.BooleanVar(value=bool(project.get("starter_area_distribution", 1)))
        dist_row = tk.Frame(dist, bg=SURFACE)
        dist_row.pack(fill="x", padx=10, pady=8)
        cb = ttk.Checkbutton(dist_row, text="Starter-area distribution",
                             variable=self.dist_var)
        cb.pack(side="left")
        tk.Label(dist_row,
                 text="Every custom species is added to the Route 101/102/103 wild "
                      "encounters and (up to 3) to the starter bag, so new content "
                      "is playable right outside Littleroot Town.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8), wraplength=520,
                 justify="left").pack(side="left", padx=(10, 0))

        save_row = tk.Frame(general, bg=SURFACE)
        save_row.pack(anchor="e", padx=14, pady=(4, 12))
        ttk.Button(save_row, text="Save settings", style="Primary.TButton",
                   command=self.on_save).pack()

        # next IDs
        ids = tk.Frame(wrap, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        ids.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        tk.Label(ids, text="Next IDs", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(ids, text="Auto-incremented when creating new entities. Adjust to align "
                           "with an existing project.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=14)
        idform = Form(ids, columns=3)
        idform.pack(fill="x", padx=14, pady=(4, 12))
        for key, label in [
            ("next_species_id", "Species"), ("next_move_id", "Move"),
            ("next_type_id", "Type"), ("next_ability_id", "Ability"),
            ("next_item_id", "Item"), ("next_status_id", "Status"),
        ]:
            idform.add_spin(label, self.vars[key], 0, 65535)

        # danger zone
        danger = tk.Frame(wrap, bg="#1c1214", highlightthickness=1,
                          highlightbackground="#5f2222")
        danger.grid(row=2, column=0, sticky="nsew")
        tk.Label(danger, text="(!) Danger zone", bg="#1c1214", fg=DANGER,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(danger, text="Permanently delete this project and all its custom "
                              "content. Backups are also removed.",
                 bg="#1c1214", fg=MUTED, font=("DejaVu Sans", 8)).pack(
            anchor="w", padx=14, pady=(0, 8))
        ttk.Button(danger, text="Delete project", style="Danger.TButton",
                   command=self.on_delete).pack(anchor="w", padx=14, pady=(0, 12))

        self._app_info_card()

    # ------------------------------------------------------------------

    def _browse_path(self):
        d = filedialog.askdirectory(parent=self, title="Choose pokeemerald-expansion checkout")
        if d:
            self.vars["base_path"].set(d)
            self._check_path()

    def _check_path(self):
        path = self.vars["base_path"].get().strip()
        if not path:
            self.path_status.configure(text="No checkout — Apply records changes in the "
                                            "database only.", fg=MUTED)
        elif project_mgr.is_expansion_checkout(path):
            self.path_status.configure(text="OK Valid pokeemerald-expansion checkout — "
                                            "Apply will patch files directly.", fg="#10b981")
        else:
            self.path_status.configure(text="X Not a pokeemerald-expansion checkout "
                                            "(missing Makefile / src tree).", fg=DANGER)

    def _detect_version(self):
        path = self.vars["base_path"].get().strip()
        if not path:
            self.app.toast("Set a checkout path first", "warning")
            return
        version = project_mgr.detect_expansion_version(path)
        if version:
            self.vars["expansion_version"].set(version)
            self.app.toast("Detected expansion version: %s" % version, "success")
        else:
            self.app.toast("Could not detect version (git tags unavailable)", "warning")

    def _sync_ids(self):
        """Read the checkout's constant headers and align next-id counters."""
        path = self.vars["base_path"].get().strip()
        if not path:
            self.app.toast("Set a checkout path first", "warning")
            return
        ids = project_mgr.detect_next_ids(path)
        if not ids:
            self.app.toast("Could not parse IDs from the checkout", "warning")
            return
        for key, value in ids.items():
            if key in self.vars:
                self.vars[key].set(value)
        self.app.toast("Synced %d next-ID counter(s) from checkout" % len(ids), "success")

    def on_save(self):
        try:
            fields = {
                "name": self.vars["name"].get().strip(),
                "description": self.desc_text.get("1.0", "end").strip() or None,
                "expansion_version": self.vars["expansion_version"].get().strip() or None,
                "base_path": self.vars["base_path"].get().strip() or None,
                "next_species_id": int(self.vars["next_species_id"].get()),
                "next_move_id": int(self.vars["next_move_id"].get()),
                "next_type_id": int(self.vars["next_type_id"].get()),
                "next_ability_id": int(self.vars["next_ability_id"].get()),
                "next_item_id": int(self.vars["next_item_id"].get()),
                "next_status_id": int(self.vars["next_status_id"].get()),
                "starter_area_distribution": 1 if self.dist_var.get() else 0,
                "emulator_path": self.vars["emulator_path"].get().strip() or None,
            }
            self.app.db.update_project(self.app.current_project_id, fields)
            self.app.toast("Project updated", "success")
            self.app._refresh_topbar()
        except Exception as e:
            self.app.toast("Update failed: %s" % e, "error")

    def on_delete(self):
        project = self.app.project
        if not project:
            return
        ConfirmDialog(
            self, "Delete project?",
            'This permanently deletes "%s" and ALL its custom content. This cannot be '
            "undone." % project["name"],
            confirm_label="Delete forever", destructive=True,
            on_confirm=self._do_delete,
        )

    def _do_delete(self):
        self.app.db.delete_project(self.app.current_project_id)
        self.app.current_project_id = None
        self.app.toast("Project deleted", "success")
        self.app.show_view("project_picker")

    def _app_info_card(self):
        card = tk.Frame(self, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="x", padx=24, pady=(10, 20))
        tk.Label(card, text="About", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        info = ("PokéForge Desktop %s — native Python/Tkinter port of "
                "quackscarfmc-eng/PokeForge for pokeemerald-expansion.\n"
                "Database: %s" % (APP_VERSION, default_db_path()))
        tk.Label(card, text=info, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 justify="left", wraplength=700).pack(anchor="w", padx=14, pady=(0, 12))
