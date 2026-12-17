# PokeForge — main application shell (Tkinter)
# Sidebar + topbar + view router + command palette, mirroring the web app's
# src/app/page.tsx, sidebar.tsx, topbar.tsx and command-palette.tsx.

from __future__ import annotations

import os

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Any, Callable, Dict, List, Optional

from ..db import Database
from ..seed import seed_demo_project
from . import theme
from .theme import (BG, BORDER, FG, MUTED, PRIMARY, SUCCESS, DANGER, WARNING, SIDEBAR,
                    SURFACE, SURFACE_2)
from .widgets import PokeballIcon, Toast

# View ids (mirror of the web app's ViewId)
VIEW_DASHBOARD = "dashboard"
VIEW_SPECIES = "species"
VIEW_MOVES = "moves"
VIEW_TYPES = "types"
VIEW_ABILITIES = "abilities"
VIEW_ITEMS = "items"
VIEW_STATUSES = "statuses"
VIEW_ENCOUNTERS = "encounters"
VIEW_TRAINERS = "trainers"
VIEW_EVOLUTIONS = "evolutions"
VIEW_COMPARER = "comparer"
VIEW_CALCULATOR = "calculator"
VIEW_SAFETY = "safety"
VIEW_FILES = "files"
VIEW_SPRITES = "sprites"
VIEW_CONFIG = "config"
VIEW_MECHANICS = "mechanics"
VIEW_DEPS = "deps"
VIEW_COMPARE = "compare"
VIEW_GUIDE = "guide"
VIEW_EXPORT = "export"
VIEW_SETTINGS = "settings"
VIEW_RECOVERY = "recovery"
VIEW_SETUP = "setup"
VIEW_COMPAT = "compat"


class PokeForgeApp(tk.Tk):
    def __init__(self, db: Optional[Database] = None):
        super().__init__()
        self.db = db or Database()
        self.title("PokéForge — pokeemerald-expansion editor")
        self.geometry("1280x800")
        self.minsize(1024, 640)
        theme.apply_theme(self)

        # error-log system: uncaught exceptions inside Tk callbacks land in
        # the rotating app log with a full traceback (and a visible toast),
        # instead of silently killing the callback
        self._tk_error_count = 0

        self.current_project_id: Optional[str] = self.db.get_setting("current_project_id")
        if self.current_project_id and not self.db.get_project(self.current_project_id):
            self.current_project_id = None
        self.current_view_id = VIEW_DASHBOARD
        self.view_factories: Dict[str, Callable[[tk.Frame, "PokeForgeApp"], tk.Frame]] = {}
        self._register_views()

        self._build_layout()
        self.bind("<Control-k>", lambda e: self.open_command_palette())
        self.bind("<Control-p>", lambda e: self.open_command_palette())

        if not self.db.list_projects():
            self.after(300, self._suggest_seed)

        # toolchain setup prompt: when the machine cannot compile ROMs yet,
        # offer the OS-aware installer once per session (background detect,
        # never blocks startup; "Don't ask again" persists)
        self.after(900, self._prompt_toolchain_setup)

        # Phase 0: a project restored from the last session re-acquires the
        # single-writer lock and runs the crash-recovery scan
        if self.current_project_id:
            self.after(400, self._acquire_session_lock)
            self.after(650, self._startup_recovery)

        # release the project lock on window close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.show_view(self.current_view_id)

    def _on_close(self):
        """Window close: release the single-writer session lock, then quit."""
        try:
            self._release_session_lock()
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------------
    # Error-log system: Tk callback exceptions -> rotating app log
    # ------------------------------------------------------------------

    def report_callback_exception(self, exc, val, tb):
        """Called by Tkinter when an event handler raises. Log it with the
        full traceback, keep the app alive and surface a toast with the
        log location so the user can attach it to a bug report."""
        from ..services import applog
        applog.log_exception("Tk callback", val)
        self._tk_error_count += 1
        try:
            self.toast("Unexpected error (%s) — logged to %s"
                       % (type(val).__name__, applog.default_log_path()), "error")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _register_views(self):
        from .views.dashboard import DashboardView
        from .views.species_view import SpeciesView
        from .views.moves_view import MovesView
        from .views.types_view import TypesView
        from .views.abilities_view import AbilitiesView
        from .views.items_view import ItemsView
        from .views.statuses_view import StatusesView
        from .views.encounters_view import EncountersView
        from .views.trainers_view import TrainersView
        from .views.evolutions_view import EvolutionsView
        from .views.comparer_view import ComparerView
        from .views.calculator_view import CalculatorView
        from .views.safety_view import SafetyView
        from .views.files_view import FilesView
        from .views.sprites_view import SpriteStudioView
        from .views.config_view import ConfigView
        from .views.mechanics_view import MechanicsView
        from .views.deps_view import DepsView
        from .views.compare_view import CompareView
        from .views.guide_view import GuideView
        from .views.export_view import ExportView
        from .views.settings_view import SettingsView
        from .views.recovery_center import RecoveryCenterView
        from .views.setup_center import SetupCenterView
        from .views.compat_view import CompatView
        from .project_picker import ProjectPickerView

        self.view_classes = {
            VIEW_DASHBOARD: DashboardView,
            VIEW_SPECIES: SpeciesView,
            VIEW_MOVES: MovesView,
            VIEW_TYPES: TypesView,
            VIEW_ABILITIES: AbilitiesView,
            VIEW_ITEMS: ItemsView,
            VIEW_STATUSES: StatusesView,
            VIEW_ENCOUNTERS: EncountersView,
            VIEW_TRAINERS: TrainersView,
            VIEW_EVOLUTIONS: EvolutionsView,
            VIEW_COMPARER: ComparerView,
            VIEW_CALCULATOR: CalculatorView,
            VIEW_SAFETY: SafetyView,
            VIEW_FILES: FilesView,
            VIEW_SPRITES: SpriteStudioView,
            VIEW_CONFIG: ConfigView,
            VIEW_MECHANICS: MechanicsView,
            VIEW_DEPS: DepsView,
            VIEW_COMPARE: CompareView,
            VIEW_GUIDE: GuideView,
            VIEW_EXPORT: ExportView,
            VIEW_SETTINGS: SettingsView,
            VIEW_RECOVERY: RecoveryCenterView,
            VIEW_SETUP: SetupCenterView,
            VIEW_COMPAT: CompatView,
            "project_picker": ProjectPickerView,
        }

        # (id, label, group) — same structure as sidebar.tsx NAV
        self.nav_items: List[Dict[str, str]] = [
            {"id": VIEW_DASHBOARD, "label": "Dashboard", "group": "Overview"},
            {"id": VIEW_RECOVERY, "label": "Recovery Centre", "group": "Overview"},
            {"id": VIEW_SETUP, "label": "Setup", "group": "Overview"},
            {"id": VIEW_COMPAT, "label": "Compatibility", "group": "Overview"},
            {"id": VIEW_SPECIES, "label": "Pokémon", "group": "Content"},
            {"id": VIEW_MOVES, "label": "Moves", "group": "Content"},
            {"id": VIEW_TYPES, "label": "Types", "group": "Content"},
            {"id": VIEW_ABILITIES, "label": "Abilities", "group": "Content"},
            {"id": VIEW_ITEMS, "label": "Items", "group": "Content"},
            {"id": VIEW_STATUSES, "label": "Status", "group": "Content"},
            {"id": VIEW_ENCOUNTERS, "label": "Encounters", "group": "Content"},
            {"id": VIEW_TRAINERS, "label": "Trainers", "group": "Content"},
            {"id": VIEW_EVOLUTIONS, "label": "Evolution Chains", "group": "Tools"},
            {"id": VIEW_COMPARER, "label": "Comparer", "group": "Tools"},
            {"id": VIEW_CALCULATOR, "label": "Type Calculator", "group": "Tools"},
            {"id": VIEW_SAFETY, "label": "Build & Safety", "group": "Tools"},
            {"id": VIEW_FILES, "label": "Project Files", "group": "Tools"},
            {"id": VIEW_SPRITES, "label": "Sprite Studio", "group": "Content"},
            {"id": VIEW_MECHANICS, "label": "Mechanics Lab", "group": "Content"},
            {"id": VIEW_CONFIG, "label": "Config Center", "group": "Tools"},
            {"id": VIEW_DEPS, "label": "Dependencies", "group": "Tools"},
            {"id": VIEW_COMPARE, "label": "Compare & Migrate", "group": "Tools"},
            {"id": VIEW_GUIDE, "label": "Guide", "group": "Overview"},
            {"id": VIEW_EXPORT, "label": "Export", "group": "Tools"},
            {"id": VIEW_SETTINGS, "label": "Settings", "group": "Tools"},
        ]

    def _build_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_sidebar()
        right = tk.Frame(self, bg=BG)
        right.grid(row=0, column=1, rowspan=2, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        self._build_topbar(right)
        self.content = tk.Frame(right, bg=BG)
        self.content.grid(row=1, column=0, sticky="nsew")
        self._build_statusbar()

    def _build_sidebar(self):
        sidebar = tk.Frame(self, bg=SIDEBAR, width=230)
        sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.pack_propagate(False)
        self.grid_rowconfigure(0, weight=0)
        # force fixed width using a paned-like trick
        sidebar.grid_columnconfigure(0, weight=1)

        head = tk.Frame(sidebar, bg=SIDEBAR)
        head.pack(fill="x", padx=14, pady=(14, 10))
        PokeballIcon(head, 34).pack(side="left", padx=(0, 10))
        titles = tk.Frame(head, bg=SIDEBAR)
        titles.pack(side="left")
        tk.Label(titles, text="PokéForge", bg=SIDEBAR, fg=FG,
                 font=("DejaVu Sans", 15, "bold")).pack(anchor="w")
        tk.Label(titles, text="EXPANSION EDITOR", bg=SIDEBAR, fg=MUTED,
                 font=("DejaVu Sans", 7, "bold")).pack(anchor="w")

        nav = tk.Frame(sidebar, bg=SIDEBAR)
        nav.pack(fill="both", expand=True, padx=6)
        self._nav_buttons: Dict[str, ttk.Button] = {}
        groups: List[str] = []
        for item in self.nav_items:
            if item["group"] not in groups:
                groups.append(item["group"])
        for g in groups:
            tk.Label(nav, text=g.upper(), bg=SIDEBAR, fg="#5c6378",
                     font=("DejaVu Sans", 8, "bold")).pack(anchor="w", padx=10,
                                                           pady=(10, 2))
            for item in [i for i in self.nav_items if i["group"] == g]:
                btn = ttk.Button(
                    nav, text="  " + item["label"],
                    style="SidebarNav.TButton",
                    command=lambda vid=item["id"]: self.show_view(vid),
                )
                btn.pack(fill="x", pady=1)
                self._nav_buttons[item["id"]] = btn

        foot = tk.Frame(sidebar, bg=SIDEBAR)
        foot.pack(fill="x", side="bottom", padx=14, pady=10)
        tk.Label(foot, text="pokeemerald-expansion", bg=SIDEBAR, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w")
        tk.Label(foot, text="v1.7+ compatible", bg=SIDEBAR, fg="#5c6378",
                 font=("DejaVu Sans", 8)).pack(anchor="w")

    def _build_topbar(self, parent):
        bar = tk.Frame(parent, bg=BG, height=52, highlightthickness=1,
                       highlightbackground=BORDER)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(2, weight=1)

        left = tk.Frame(bar, bg=BG)
        left.grid(row=0, column=0, sticky="w", padx=14, pady=8)
        tk.Label(left, text="Project:", bg=BG, fg=MUTED, font=("DejaVu Sans", 9)).pack(side="left")
        self.project_var = tk.StringVar()
        self.project_combo = ttk.Combobox(left, textvariable=self.project_var,
                                          state="readonly", width=26)
        self.project_combo.pack(side="left", padx=(6, 0))
        self.project_combo.bind("<<ComboboxSelected>>", self._on_project_selected)

        ttk.Button(left, text="New project...", style="Primary.TButton",
                   command=self.new_project_dialog).pack(side="left", padx=(10, 0))
        ttk.Button(left, text="Manage", command=lambda: self.manage_projects()).pack(
            side="left", padx=(6, 0))

        middle = tk.Frame(bar, bg=BG)
        middle.grid(row=0, column=1, sticky="w", padx=16)
        self.safety_badge = tk.Label(middle, text="", font=("DejaVu Sans", 8, "bold"),
                                     padx=10, pady=2)
        self.safety_badge.pack()
        self.build_badge = tk.Label(middle, text="", font=("DejaVu Sans", 8, "bold"),
                                    padx=10, pady=2)
        self.build_badge.pack(pady=(3, 0))

        right = tk.Frame(bar, bg=BG)
        right.grid(row=0, column=3, sticky="e", padx=14)
        ttk.Button(right, text=" Command palette (Ctrl+K)",
                   command=self.open_command_palette).pack()

    def _build_statusbar(self):
        bar = tk.Frame(self, bg=SURFACE, height=26, highlightthickness=1,
                       highlightbackground=BORDER)
        bar.grid(row=2, column=1, sticky="ew")
        self.status_label = tk.Label(bar, text="Ready", bg=SURFACE, fg=MUTED,
                                     font=("DejaVu Sans", 8))
        self.status_label.pack(side="left", padx=12)
        tk.Label(bar, text="PokéForge Desktop · Python/Tkinter",
                 bg=SURFACE, fg="#5c6378", font=("DejaVu Sans", 8)).pack(side="right", padx=12)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def show_view(self, view_id: str, run_smart: bool = False):
        if not self.current_project_id and view_id not in (VIEW_SETTINGS, "project_picker"):
            view_id = "project_picker"
        self.current_view_id = view_id
        for vid, btn in self._nav_buttons.items():
            btn.configure(style="SidebarNavActive.TButton" if vid == view_id
                          else "SidebarNav.TButton")
        for w in self.content.winfo_children():
            w.destroy()
        cls = self.view_classes.get(view_id)
        if cls:
            view = cls(self.content, self)
            view.pack(fill="both", expand=True)
            if run_smart and hasattr(view, "on_smart_build"):
                self.after(150, view.on_smart_build)
            if hasattr(view, "on_show"):
                self.after(60, view.on_show)
        self._refresh_topbar()

    def reload_view(self):
        self.show_view(self.current_view_id)

    def navigate(self, view_id: str):
        self.show_view(view_id)

    # ------------------------------------------------------------------
    # F0.1 error-to-source jump
    # ------------------------------------------------------------------

    def reveal_file_line(self, rel_path: str, line: int = 0):
        """Open the Project Files viewer scrolled to a file (and line when
        given) - used by clickable build diagnostics and fixer file links."""
        self._reveal_target = (rel_path or "", int(line or 0))
        self.show_view(VIEW_FILES)

    # ------------------------------------------------------------------
    # Toolchain setup prompt (OS-aware installer)
    # ------------------------------------------------------------------

    def _prompt_toolchain_setup(self):
        """Detect in the background; prompt only when something is missing
        AND the user has not asked us to stop asking."""
        if self.db.get_setting("toolchain_setup_dismissed") == "1":
            return

        import threading as _threading
        box: Dict[str, Any] = {}

        def detect():
            try:
                from ..services import toolchain as doctor
                report = doctor.detect(db=self.db)
                doctor.save_report(self.db, report)
                box["report"] = report
            except Exception as e:
                from ..services import applog
                applog.log_exception("startup toolchain detect", e)

        def check():
            report = box.get("report")
            if not report or report.get("ready"):
                return
            if not self.winfo_exists():
                return
            from .toolchain_setup import ToolchainSetupPrompt
            ToolchainSetupPrompt(self, report)

        def poll():
            if "report" in box or not _detector.is_alive():
                check()
            elif self.winfo_exists():
                self.after(150, poll)

        _detector = _threading.Thread(target=detect, daemon=True,
                                      name="pf-startup-detect")
        _detector.start()
        self.after(150, poll)

    def open_toolchain_setup(self):
        """Open the Setup & dependencies window (installer)."""
        from .toolchain_setup import ToolchainSetupWindow
        ToolchainSetupWindow.open(self)

    # ------------------------------------------------------------------
    # Project management
    # ------------------------------------------------------------------

    @property
    def project(self) -> Optional[Dict[str, Any]]:
        if not self.current_project_id:
            return None
        return self.db.get_project(self.current_project_id)

    def set_project(self, project_id: Optional[str]):
        # Phase 0: release the previous project's single-writer session lock
        self._release_session_lock()
        self.current_project_id = project_id
        if project_id:
            self.db.set_setting("current_project_id", project_id)
            # Phase 0: hold the single-writer lock for the session + run the
            # startup crash-recovery scan for this checkout
            self._acquire_session_lock()
            self.after(200, self._startup_recovery)
        self.show_view(VIEW_DASHBOARD if project_id else "project_picker")

    def _acquire_session_lock(self):
        project = self.project
        base_path = (project or {}).get("base_path")
        if not base_path:
            return
        from ..services import project_lock
        try:
            project_lock.session_hold(base_path, purpose="gui-session")
        except project_lock.ProjectLockError as e:
            messagebox.showwarning(
                "Project is open elsewhere",
                "%s\n\nThis window continues WITHOUT write access: applies, "
                "restores and builds that patch files will be refused until "
                "the other instance closes." % e)

    def _release_session_lock(self):
        project = self.project
        base_path = (project or {}).get("base_path")
        if base_path:
            from ..services import project_lock
            try:
                project_lock.release_session(base_path)
            except Exception:
                pass

    def _startup_recovery(self):
        """Phase 0: resolve crashed transactions when a project opens, and
        show the recovery report when there is anything to see."""
        project = self.project
        if not project or not project.get("base_path"):
            return
        from ..services import tx_recovery
        try:
            report = tx_recovery.recover_project(self.app_db(), project)
        except Exception:
            return
        lines = report.summary_lines()
        if lines:
            try:
                self.toast("Recovery: %d finding(s) — see the Recovery Centre"
                           % len(lines), "warning")
            except Exception:
                pass
            messagebox.showinfo(
                "Recovery report",
                "PokeForge finished interrupted operations from the last "
                "session:\n\n%s\n\nEvery recovery stays listed in the "
                "Recovery Centre until you acknowledge it." % "\n".join(lines))

    def app_db(self):
        return self.db

    def _on_project_selected(self, _event=None):
        projects = self.db.list_projects()
        for p in projects:
            if p["name"] == self.project_var.get():
                self.set_project(p["id"])
                return

    def _refresh_topbar(self):
        projects = self.db.list_projects()
        self.project_combo.configure(values=[p["name"] for p in projects])
        project = self.project
        if project:
            self.project_var.set(project["name"])
        else:
            self.project_var.set("")
        # safety + build badges
        if project:
            counts = self.db.project_counts(project["id"])
            safe = counts.get("backups", 0) > 0
            self.safety_badge.configure(
                text="o %d backups" % counts.get("backups", 0),
                bg="#123f33" if safe else "#452311",
                fg=SUCCESS if safe else WARNING,
            )
            checks = self.db.list_build_checks(project["id"], limit=1)
            if checks:
                ok = checks[0]["ok"]
                self.build_badge.configure(
                    text="o build %s" % ("PASS" if ok else "FAIL"),
                    bg="#123f33" if ok else "#451a1a",
                    fg=SUCCESS if ok else DANGER,
                )
            else:
                self.build_badge.configure(text="o no build yet", bg=SURFACE_2, fg=MUTED)
        else:
            self.safety_badge.configure(text="", bg=BG)
            self.build_badge.configure(text="", bg=BG)

    def manage_projects(self):
        self.show_view("project_picker")

    def new_project_dialog(self):
        from .project_picker import NewProjectWizard
        NewProjectWizard(self, self)

    def _suggest_seed(self):
        from ..seed import find_demo_base
        demo_base = find_demo_base(self.db)
        base_note = ("\n\nThe shipped Axolote Demo Hack bundle was found and will "
                     "be bound as its pokeemerald-expansion base, with all demo "
                     "content patched in and ready to compile."
                     if demo_base else
                     "\n\nNo expansion checkout bundle found - the project will be "
                     "created without one (bind one later in Settings or when "
                     "running the smart build).")
        if messagebox.askyesno(
            "Welcome to PokéForge",
            "No projects yet.\n\nCreate the demo project \"Axolote Demo Hack\" "
            "(2 Pokémon, 1 move, 1 type, 1 ability, 1 item, 1 status, "
            "5 encounters, 2 trainers)?%s" % base_note,
            parent=self,
        ):
            p = seed_demo_project(self.db)
            self.set_project(p["id"])
            note = p.get("seed_note")
            self.app_toast_seed(note)
        else:
            self.show_view("project_picker")

    def app_toast_seed(self, note):
        self.toast("Demo project created%s"
                   % (": %s" % note if note else ""), "success")

    # ------------------------------------------------------------------
    # Toast / status
    # ------------------------------------------------------------------

    def toast(self, message: str, kind: str = "info"):
        Toast(self, message, kind)

    def set_status(self, text: str):
        self.status_label.configure(text=text)

    # ------------------------------------------------------------------
    # Command palette (Ctrl+K)
    # ------------------------------------------------------------------

    def open_command_palette(self):
        palette = tk.Toplevel(self)
        palette.title("Command palette")
        palette.overrideredirect(True)
        palette.configure(bg=SURFACE)
        palette.transient(self)
        palette.grab_set()
        w, h = 520, 380
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + 90
        palette.geometry("%dx%d+%d+%d" % (w, h, x, y))
        palette.resizable(False, False)

        entry_var = tk.StringVar()
        entry = ttk.Entry(palette, textvariable=entry_var, font=("DejaVu Sans", 12))
        entry.pack(fill="x", padx=14, pady=(14, 8))
        entry.focus_set()

        commands = self._palette_commands()
        listbox = tk.Listbox(palette, bg=SURFACE_2, fg=FG, selectbackground=PRIMARY,
                             selectforeground="#ffffff", relief="flat",
                             highlightthickness=0, font=("DejaVu Sans", 10),
                             activestyle="none")
        listbox.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        hint = tk.Label(palette, text="^v navigate · Enter run · Esc close",
                        bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8))
        hint.pack(pady=(0, 10))

        filtered: List[Dict[str, Any]] = []

        def refresh_list(*_):
            nonlocal filtered
            q = entry_var.get().lower().strip()
            filtered = [c for c in commands if q in c["label"].lower()]
            listbox.delete(0, "end")
            for c in filtered:
                listbox.insert("end", c["label"])

        def run_command(_event=None):
            sel = listbox.curselection()
            if not sel and filtered:
                sel = (0,)
            if sel:
                cmd = filtered[sel[0]]
                palette.destroy()
                cmd["handler"]()

        def move(_event=None):
            sel = listbox.curselection()
            if not sel:
                listbox.selection_set(0)
                return
            idx = sel[0]
            if _event.keysym == "Down":
                idx = min(idx + 1, len(filtered) - 1)
            elif _event.keysym == "Up":
                idx = max(idx - 1, 0)
            listbox.selection_clear(0, "end")
            listbox.selection_set(idx)
            listbox.see(idx)

        entry_var.trace_add("write", refresh_list)
        listbox.bind("<Double-Button-1>", run_command)
        listbox.bind("<Return>", run_command)
        entry.bind("<Return>", run_command)
        entry.bind("<Down>", move)
        entry.bind("<Up>", move)
        palette.bind("<Escape>", lambda e: palette.destroy())
        refresh_list()

    def _palette_commands(self) -> List[Dict[str, Any]]:
        cmds: List[Dict[str, Any]] = []
        for item in self.nav_items:
            cmds.append({
                "label": "Go to %s" % item["label"],
                "handler": (lambda vid=item["id"]: self.show_view(vid)),
            })
        cmds.append({"label": "New project...",
                     "handler": lambda: self.new_project_dialog()})
        cmds.append({"label": "Manage projects",
                     "handler": lambda: self.show_view("project_picker")})
        cmds.append({"label": "Setup toolchain & dependencies",
                     "handler": self.open_toolchain_setup})
        if self.current_project_id:
            cmds.append({"label": "Build ROM (smart build)",
                         "handler": lambda: self.show_view(VIEW_SAFETY, run_smart=True)})
            cmds.append({"label": "Browse project files",
                         "handler": lambda: self.show_view(VIEW_FILES)})
            cmds.append({"label": "Import sprites (Sprite Studio)",
                         "handler": lambda: self.show_view(VIEW_SPRITES)})
            cmds.append({"label": "Engine config (Config Center)",
                         "handler": lambda: self.show_view(VIEW_CONFIG)})
            cmds.append({"label": "Open the guide",
                         "handler": lambda: self.show_view(VIEW_GUIDE)})
            cmds.append({"label": "Play ROM",
                         "handler": self._quick_play})
            cmds.append({"label": "Rebuild demo bundle (one command)",
                         "handler": self._quick_demo_refresh})
            cmds.append({"label": "Create backup",
                         "handler": self._quick_backup})
            cmds.append({"label": "Seed demo project",
                         "handler": self._quick_seed})
        return cmds

    def _quick_play(self):
        from ..services import emulator as emulator_svc
        project = self.project
        if not project:
            return
        rom = emulator_svc.latest_rom(self.db, project["id"],
                                     project.get("base_path"))
        if not rom or not rom.get("path"):
            self.toast("No ROM yet - run the smart build first", "info")
            return
        if rom.get("source") == "mtime-guess":
            self.toast(rom.get("warning", "guessing ROM by date - build first"),
                       "warning")
        emulator_path = project.get("emulator_path") or emulator_svc.autodetect()
        if not emulator_path:
            self.toast("No GBA emulator found - set one in Settings", "warning")
            return
        result = emulator_svc.launch(emulator_path, rom["path"])
        if result.get("ok"):
            self.toast("Launched %s" % os.path.basename(rom["path"]), "success")
        else:
            self.toast("Could not launch: %s" % result.get("error"), "error")

    def _quick_demo_refresh(self):
        """F3.5: one command rebuilds the Axolote demo bundle (patches, ROM,
        db, patch file) through scripts/build_demo.py."""
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), "scripts", "build_demo.py")
        if not os.path.isfile(script):
            self.toast("Demo build script not found", "error")
            return
        import subprocess
        try:
            subprocess.Popen(["python3", script],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)
            self.toast("Demo rebuild started (patches + real make ROM)", "success")
        except OSError as e:
            self.toast("Could not start demo rebuild: %s" % e, "error")

    def _quick_backup(self):
        project = self.project
        if project:
            self.db.create_backup(project["id"], "Manual backup")
            self.toast("Backup created", "success")
            self._refresh_topbar()

    def _quick_seed(self):
        if messagebox.askyesno("Seed demo project",
                               "Create demo project \"Axolote Demo Hack\"?",
                               parent=self):
            p = seed_demo_project(self.db)
            self.set_project(p["id"])
            self.toast("Demo project created", "success")


def run() -> None:
    from ..services import applog
    applog.setup()
    applog.install_excepthooks()
    app = PokeForgeApp()
    app.mainloop()
