# PokeForge — Project settings view (port of settings-view.tsx) + app info

from __future__ import annotations

import os
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog
from typing import Any, Dict

from ...db import APP_VERSION, default_db_path
from ...services import applog
from ...services import projects as project_mgr
from ...services import toolchain as toolchain_doc
from ..theme import BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, WARNING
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
            self._toolchain_card(self)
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

        # toolchain (works with or without a project)
        self._toolchain_card(wrap, row=2)

        # danger zone
        danger = tk.Frame(wrap, bg="#1c1214", highlightthickness=1,
                          highlightbackground="#5f2222")
        danger.grid(row=3, column=0, sticky="nsew")
        tk.Label(danger, text="(!) Danger zone", bg="#1c1214", fg=DANGER,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(danger, text="Permanently delete this project and all its custom "
                              "content. Backups are also removed.",
                 bg="#1c1214", fg=MUTED, font=("DejaVu Sans", 8)).pack(
            anchor="w", padx=14, pady=(0, 8))
        ttk.Button(danger, text="Delete project", style="Danger.TButton",
                   command=self.on_delete).pack(anchor="w", padx=14, pady=(0, 12))

        # PF-006 repair policy + PF-033..036 integrations
        self._repair_policy_card(wrap, row=4)
        self._integrations_card(wrap, row=5)

        self._app_info_card()

    # ------------------------------------------------------------------

    REPAIR_POLICIES = (
        ("report", "Report-only (default)",
         "Only SAFE repairs (id renumbering, range clamping) run "
         "automatically. Confirmation-class and lossy repairs are reported "
         "as recommendations with instructions — nothing is ever deleted "
         "or renamed without your approval."),
        ("auto", "Auto (safe + confirm)",
         "Adds confirmation-class repairs: constant renumbering, empty-learnset "
         "guards, encounter relocation. Still no data loss."),
        ("all", "All (includes lossy — explicit approval)",
         "Drops unknown references, truncates oversized parties. Only use "
         "this when you accept that user data can be deleted."),
    )

    def _repair_policy_card(self, parent, row: int):
        """PF-006: the smart builder's repair policy, per project."""
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.grid(row=row, column=0, sticky="nsew", pady=(0, 10))
        tk.Label(card, text="Repair policy (smart build)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14,
                                                        pady=(10, 2))
        tk.Label(card, text="Diagnostics-first is the default: destructive "
                            "repairs never happen automatically.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(
            anchor="w", padx=14)
        pid = self.app.current_project_id
        current = (self.app.db.get_setting("repair_policy:%s" % pid) or "report")
        if current not in (p[0] for p in self.REPAIR_POLICIES):
            current = "report"
        self.policy_var = tk.StringVar(value=next(
            lbl for key, lbl, _ in self.REPAIR_POLICIES if key == current))
        desc = tk.Label(card, text="", bg=SURFACE, fg=MUTED,
                        font=("DejaVu Sans", 8), wraplength=640, justify="left")
        desc.pack(anchor="w", padx=14, pady=(4, 0))

        def on_change(*_):
            key = next(k for k, lbl, _ in self.REPAIR_POLICIES
                       if lbl == self.policy_var.get())
            desc.configure(text=next(d for k, _l, d in self.REPAIR_POLICIES
                                    if k == key))
            self.app.db.set_setting("repair_policy:%s" % pid, key)
            self.app.toast("Repair policy: %s" % key, "info")

        ttk.Combobox(card, textvariable=self.policy_var, state="readonly",
                     values=[lbl for _, lbl, _ in self.REPAIR_POLICIES],
                     width=44).pack(anchor="w", padx=14, pady=(4, 2))
        self.policy_var.trace_add("write", on_change)
        # initial description (without toasting)
        key0 = next(k for k, lbl, _ in self.REPAIR_POLICIES
                   if lbl == self.policy_var.get())
        desc.configure(text=next(d for k, _l, d in self.REPAIR_POLICIES if k == key0))
        tk.Label(card, text="", bg=SURFACE).pack(pady=4)

    def _integrations_card(self, parent, row: int):
        """PF-033..036: external tools + plugins status."""
        from ...services import external_tools
        from ... import plugins
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.grid(row=row, column=0, sticky="nsew", pady=(0, 10))
        tk.Label(card, text="External tools & plugins", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14,
                                                        pady=(10, 2))
        pid = self.app.current_project_id
        project = self.app.project or {}
        status = external_tools.external_tools_status(self.app.db, pid,
                                                      project.get("base_path"))
        rows = [
            ("PoryMap", "found" if status["porymap"]["found"] else
             "not found — install from github.com/huderlem/porymap",
             "Open maps in PoryMap",
             lambda: self._run_integration(
                 lambda: external_tools.open_in_porymap(self.app.db, pid,
                                                        project.get("base_path")))),
            ("PoryScript", "found" if status["poryscript"]["found"] else
             "not found — %d .pory script(s) wait in data/scripts"
             % len(status["poryscript"]["scripts"]) if
             status["poryscript"]["scripts"] else "not found",
             "Compile .pory scripts",
             lambda: self._run_integration(
                 lambda: external_tools.compile_pory_scripts(
                     self.app.db, pid, project.get("base_path")))),
            ("Hex Maniac Advance",
             "found" if status["hma"]["found"] else "not found (Windows tool)",
             "Open ROM in HMA",
             lambda: self._run_integration(
                 lambda: external_tools.open_rom_in_hma(
                     self.app.db, pid, project.get("base_path")))),
        ]
        for name, note, action_label, cmd in rows:
            r = tk.Frame(card, bg=SURFACE)
            r.pack(fill="x", padx=14, pady=3)
            tk.Label(r, text="%s: %s" % (name, note), bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(side="left")
            ttk.Button(r, text=action_label, command=cmd).pack(side="right")
        info = plugins.manager().describe()
        plug = tk.Frame(card, bg=SURFACE)
        plug.pack(fill="x", padx=14, pady=(6, 10))
        if info["plugins"]:
            for p in info["plugins"]:
                tk.Label(plug, text="plugin: %s v%s by %s — hooks: %s" % (
                    p["name"], p["version"], p["author"],
                    ", ".join("%s(%d)" % kv for kv in p["hooks"].items()) or "none"),
                    bg=SURFACE, fg=FG, font=("DejaVu Sans", 8)).pack(anchor="w")
        else:
            tk.Label(plug, text="plugins: none loaded — drop .py files in "
                     "~/.local/share/pokeforge/plugins/ (see docs/plugins.md)",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w")
        for q in info["quarantined"]:
            tk.Label(plug, text="quarantined plugin: %s" % q["plugin"],
                     bg=SURFACE, fg=DANGER, font=("DejaVu Sans", 8)).pack(anchor="w")

    def _run_integration(self, fn):
        try:
            result = fn()
        except Exception as e:
            self.app.toast("integration failed: %s" % e, "error")
            return
        if result.get("ok"):
            self.app.toast(result.get("note") or "done", "success")
        else:
            from tkinter import messagebox as mb
            mb.showinfo("Integration unavailable",
                        result.get("guidance") or result.get("reason") or "failed",
                        parent=self)

    def _toolchain_card(self, parent, row: int = None):
        """devkitPro toolchain manager: detection status, custom path and a
        live test. This is the guaranteed way to point PokeForge at a
        devkitARM installed anywhere, so the smart build can produce a
        real ROM (env vars alone are not enough when the app is launched
        from a desktop launcher that does not source ~/.profile)."""
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        if row is not None and hasattr(parent, "grid"):
            card.grid(row=row, column=0, sticky="nsew", pady=(0, 10))
        else:
            card.pack(fill="x", padx=24, pady=(0, 10))
        tk.Label(card, text="Toolchain (devkitPro)", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(card, text="Needed by the smart build to compile a real ROM. "
                            "Auto-detected from DEVKITPRO, standard locations, PATH "
                            "and a filesystem scan; set a path below to override.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 wraplength=640, justify="left").pack(anchor="w", padx=14, pady=(0, 6))

        self.tc_status = tk.Label(card, text="", bg=SURFACE, fg=MUTED,
                                  font=("DejaVu Sans", 9, "bold"), wraplength=640,
                                  justify="left")
        self.tc_status.pack(anchor="w", padx=14, pady=(0, 6))

        row_frame = tk.Frame(card, bg=SURFACE)
        row_frame.pack(fill="x", padx=14, pady=(0, 4))
        tk.Label(row_frame, text="devkitPro folder (contains devkitARM/)", bg=SURFACE,
                 fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        entry_row = tk.Frame(row_frame, bg=SURFACE)
        entry_row.pack(fill="x")
        saved = (self.app.db.get_setting("toolchain_path") or "")
        self.tc_var = tk.StringVar(value=saved)
        ttk.Entry(entry_row, textvariable=self.tc_var, width=64).pack(
            side="left", fill="x", expand=True)
        ttk.Button(entry_row, text="Browse...",
                   command=self._browse_toolchain).pack(side="left", padx=(6, 0))
        ttk.Button(entry_row, text="Detect now",
                   command=self._detect_toolchain).pack(side="left", padx=(6, 0))
        ttk.Button(entry_row, text="Test",
                   command=self._test_toolchain).pack(side="left", padx=(6, 0))
        ttk.Button(entry_row, text="Install missing dependencies...",
                   command=self._open_installer).pack(side="left", padx=(6, 0))
        ttk.Button(row_frame, text="Clear custom path",
                   command=self._clear_toolchain).pack(anchor="e", pady=(4, 8))
        self._refresh_toolchain_status()

    def _refresh_toolchain_status(self):
        report = toolchain_doc.detect(db=self.app.db, refresh=True)
        toolchain_doc.save_report(self.app.db, report)
        if report.get("ready"):
            self.tc_status.configure(
                text="OK  %s" % toolchain_doc.report_summary(report), fg=SUCCESS)
        else:
            problems = "\n".join(" - %s" % p for p in report.get("problems") or [])
            self.tc_status.configure(
                text="Missing toolchain:\n%s\n(Install missing dependencies "
                     "detects your OS and installs everything automatically.)"
                     % problems, fg=DANGER)

    def _open_installer(self):
        """OS-aware installer: detects the operating system and offers to
        install make/git/python3/devkitARM with the correct commands."""
        from ..toolchain_setup import ToolchainSetupWindow
        ToolchainSetupWindow.open(self.app)

    def _browse_toolchain(self):
        picked = filedialog.askdirectory(
            parent=self, title="Choose your devkitPro folder "
                               "(it must contain devkitARM/) - e.g. /opt/devkitpro")
        if not picked:
            return
        if not toolchain_doc.set_toolchain_path(self.app.db, picked):
            self.app.toast("Not a devkitPro folder (no devkitARM/bin/"
                           "arm-none-eabi-gcc inside)", "error")
            return
        self.tc_var.set(os.path.abspath(picked))
        self.app.toast("Toolchain path saved", "success")
        self._refresh_toolchain_status()

    def _clear_toolchain(self):
        toolchain_doc.set_toolchain_path(self.app.db, None)
        self.tc_var.set("")
        self.app.toast("Custom toolchain path cleared - using auto-detection",
                       "info")
        self._refresh_toolchain_status()

    def _detect_toolchain(self):
        self._refresh_toolchain_status()
        report = toolchain_doc.load_report(self.app.db) or {}
        if report.get("ready"):
            self.app.toast("Found: %s" % toolchain_doc.report_summary(report),
                           "success")
        else:
            self.app.toast("devkitARM still not found - see the status above", "warning")

    def _test_toolchain(self):
        """Run arm-none-eabi-gcc --version from the discovered toolchain."""
        bin_dir = toolchain_doc.locate_devkitarm_bin(db=self.app.db, refresh=True)
        if not bin_dir:
            self.app.toast("No toolchain found to test", "error")
            return
        gcc = os.path.join(bin_dir, "arm-none-eabi-gcc")
        try:
            proc = subprocess.run([gcc, "--version"], capture_output=True,
                                  text=True, timeout=30)
            first = (proc.stdout or proc.stderr or "").splitlines()
            if proc.returncode == 0 and first:
                self.app.toast("Toolchain works: %s" % first[0][:70], "success")
            else:
                self.app.toast("arm-none-eabi-gcc failed (exit %d)" % proc.returncode,
                               "error")
        except (OSError, subprocess.TimeoutExpired) as e:
            self.app.toast("Could not run arm-none-eabi-gcc: %s" % e, "error")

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
            old_base = (self.app.project or {}).get("base_path")
            self.app.db.update_project(self.app.current_project_id, fields)
            # PF-101: changing the checkout in Settings re-pins the engine so
            # the project stays reproducible (manual next-ID edits above are
            # preserved — only the pin is refreshed, nothing is re-detected)
            new_base = fields["base_path"]
            if new_base and new_base != old_base:
                try:
                    from ...services import engine_lock
                    engine_lock.record_lock(self.app.db,
                                            self.app.current_project_id, new_base)
                except Exception:
                    pass  # pinning must never block saving Settings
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
                "Database: %s\nError log: %s (rotating; one full log per "
                "smart build in %s)"
                % (APP_VERSION, default_db_path(), applog.default_log_path(),
                   applog.builds_log_dir()))
        tk.Label(card, text=info, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 justify="left", wraplength=700).pack(anchor="w", padx=14, pady=(0, 6))
        btns = tk.Frame(card, bg=SURFACE)
        btns.pack(anchor="w", padx=14, pady=(0, 12))
        ttk.Button(btns, text="Open logs folder",
                   command=self._open_logs).pack(side="left")
        ttk.Button(btns, text="View app log...",
                   command=self._view_app_log).pack(side="left", padx=(6, 0))

    def _open_logs(self):
        if not applog.open_in_file_manager(applog.default_log_dir()):
            self.app.toast("Could not open the logs folder: %s"
                           % applog.default_log_dir(), "error")

    def _view_app_log(self):
        win = tk.Toplevel(self)
        win.title("PokeForge application log")
        win.configure(bg=BG)
        win.geometry("780x520")
        text = tk.Text(win, bg="#101318", fg="#d8dee9",
                       font=("DejaVu Sans Mono", 8), relief="flat", wrap="none")
        ysb = ttk.Scrollbar(win, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=ysb.set)
        text.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        text.insert("1.0", applog.read_recent_app_log() or "(log is empty)")
        text.configure(state="disabled")
