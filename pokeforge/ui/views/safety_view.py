# PokeForge — Build & Safety view (port of safety-view.tsx)
# Smart builds (real make + auto-fix loop producing a ROM), backups and
# plan history. The old passive "build check" was replaced by the smart
# build: every build is real, every fixable problem is fixed.

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Any, Dict

from ...services import apply_engine
from ...services import applog
from ...services import emulator as emulator_svc
from ...services import projects as project_mgr
from ...services import smart_builder as smart_builder_service
from ...services import toolchain as toolchain_doc
from ...services import toolchain_install as installer
from ...services.toolchain_install import COMPONENT_LABELS
from ..build_progress import BuildProgressDialog
from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2,
                     WARNING)
from ..widgets import ConfirmDialog, PageHeader, stat_pill


def _bind_tooltip(widget, text: str):
    """Minimal hover tooltip for clickable diagnostics (F0.1 affordance)."""
    tip = {"win": None}

    def show(_ev):
        if tip["win"] is not None:
            return
        x = widget.winfo_rootx() + 12
        y = widget.winfo_rooty() + widget.winfo_height() + 2
        win = tk.Toplevel(widget)
        win.overrideredirect(True)
        win.geometry("+%d+%d" % (x, y))
        tk.Label(win, text=text, bg="#241d2e", fg=FG, font=("DejaVu Sans", 8),
                 padx=6, pady=3, justify="left").pack()
        tip["win"] = win

    def hide(_ev):
        if tip["win"] is not None:
            try:
                tip["win"].destroy()
            except Exception:
                pass
            tip["win"] = None

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)


class SafetyView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.checking = False
        PageHeader(
            self, "Build & Safety",
            "Smart build: a REAL make against your pokeemerald-expansion base, "
            "auto-fixing what it can, until a playable ROM is produced.",
            actions=[
                ttk.Button(self, text="+ Create backup", command=self.on_backup),
                ttk.Button(self, text="Play ROM", command=self.on_play_rom),
                ttk.Button(self, text="Rebuild (clean)", command=self.on_clean_build),
                ttk.Button(self, text="Build ROM (smart build)", style="Primary.TButton",
                           command=self.on_smart_build),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        self.status_line = tk.Label(self, text="", bg=BG, fg=MUTED,
                                    font=("DejaVu Sans", 9), wraplength=900,
                                    justify="left")
        self.status_line.pack(anchor="w", padx=24)
        self.env_line = tk.Label(self, text="", bg=BG, fg=MUTED,
                                 font=("DejaVu Sans", 8), wraplength=900,
                                 justify="left")
        self.env_line.pack(anchor="w", padx=24, pady=(2, 0))
        self._refresh_env_line()

        split = tk.Frame(self, bg=BG)
        split.pack(fill="both", expand=True, padx=24, pady=(8, 20))
        split.grid_columnconfigure(0, weight=3)
        split.grid_columnconfigure(1, weight=2)
        split.grid_rowconfigure(0, weight=1)

        # left: build checks + plans
        left = tk.Frame(split, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_rowconfigure(1, weight=1)
        self._build_checks_card(left)
        self._plans_card(left)

        # right: backups + transaction journal
        right = tk.Frame(split, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(0, weight=3)
        right.grid_rowconfigure(1, weight=2)
        self._backups_card(right)
        self._transactions_card(right)

    # ------------------------------------------------------------------ cards

    def _transactions_card(self, parent):
        """PF-001: the transaction journal — every checkout modification
        with its state machine and file hashes, auditable at a glance."""
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        head = tk.Frame(card, bg=SURFACE)
        head.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(head, text="Transaction journal", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(side="left")
        tk.Label(head, text="every checkout write, with its state machine",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 7)).pack(
            side="left", padx=(8, 0), pady=(4, 0))
        self.tx_frame = tk.Frame(card, bg=SURFACE)
        self.tx_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._render_transactions()

    def _render_transactions(self):
        if not hasattr(self, "tx_frame"):
            return
        for w in self.tx_frame.winfo_children():
            w.destroy()
        pid = self.app.current_project_id
        if not pid:
            return
        rows = self.app.db.list_transactions(pid, limit=12)
        if not rows:
            tk.Label(self.tx_frame, text="No transactions yet.", bg=SURFACE,
                     fg=MUTED, font=("DejaVu Sans", 8)).pack(pady=8, anchor="w")
            return
        state_color = {"COMMITTED": SUCCESS, "ABORTED": DANGER}
        for t in rows:
            color = state_color.get(t["state"], WARNING)
            n_files = len(t.get("files") or [])
            label = t["label"]
            if len(label) > 46:
                label = label[:43] + "..."
            row = tk.Frame(self.tx_frame, bg=SURFACE)
            row.pack(fill="x", pady=1)
            tk.Label(row, text="%s" % t["state"], bg=SURFACE, fg=color,
                     font=("DejaVu Sans", 7, "bold"), width=11,
                     anchor="w").pack(side="left")
            tk.Label(row, text="%s  (%d file%s)%s" % (
                label, n_files, "s" if n_files != 1 else "",
                "  " + (t.get("created_at") or "")[:19].replace("T", " ")),
                bg=SURFACE, fg=(MUTED if t["state"] != "ABORTED" else FG),
                font=("DejaVu Sans", 7), anchor="w").pack(
                    side="left", fill="x", expand=True)
            if t.get("error") and t["state"] == "ABORTED":
                _bind_tooltip(row, t["error"][:300])

    def _refresh_env_line(self):
        """Toolchain doctor (F0.2, tiered discovery) + incremental build
        status (F0.3). Re-probes so a toolchain installed while the app
        was running is picked up here too."""
        report = toolchain_doc.detect_and_store(self.app.db, refresh=True)
        tc = "Toolchain: %s" % toolchain_doc.report_summary(report)
        fg = SUCCESS if report.get("ready") else WARNING
        project = self.app.project or {}
        if project.get("last_build_at"):
            ok = project.get("last_build_ok")
            tc += "  |  Last build: %s (%s) in %ds" % (
                project["last_build_at"],
                "ok" if ok else "failed",
                (project.get("last_build_duration_ms") or 0) // 1000)
        self.env_line.configure(text=tc, fg=fg)

    def _build_checks_card(self, parent):
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.grid(row=0, column=0, sticky="nsew")
        tk.Label(card, text="Smart builds", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        project = self.app.project
        if project and project.get("base_path"):
            if project_mgr.is_expansion_checkout(project["base_path"]):
                mode_note = "real make in %s" % project["base_path"]
            else:
                mode_note = ("checkout path invalid (%s) — rebind it in Settings"
                             % project["base_path"])
        else:
            mode_note = "no checkout bound — bind one before building (Settings)"
        tk.Label(card, text="Base: %s" % mode_note, bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8), wraplength=560, justify="left").pack(
            anchor="w", padx=12, pady=(0, 6))
        self.checks_frame = tk.Frame(card, bg=SURFACE)
        self.checks_frame.pack(fill="both", expand=False, padx=12, pady=(0, 12))
        self._render_checks()

    def _render_checks(self):
        for w in self.checks_frame.winfo_children():
            w.destroy()
        checks = self.app.db.list_build_checks(self.app.current_project_id, limit=8)
        if not checks:
            tk.Label(self.checks_frame,
                     text="No builds yet — run the smart build to compile your "
                          "project into a playable ROM.",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9)).pack(pady=8,
                                                                          anchor="w")
            return
        for c in checks:
            row = tk.Frame(self.checks_frame, bg=SURFACE_2)
            row.pack(fill="x", pady=3)
            ok = c["ok"]
            badge = tk.Label(row, text="PASS" if ok else "FAIL",
                             bg="#123f33" if ok else "#451a1a",
                             fg=SUCCESS if ok else DANGER, padx=8,
                             font=("DejaVu Sans", 8, "bold"))
            badge.pack(side="left", padx=(8, 8), pady=6)
            info = tk.Frame(row, bg=SURFACE_2)
            info.pack(side="left", fill="x", expand=True, pady=4)
            n_fixes = len(c.get("fixes") or [])
            fix_note = "  ·  %d auto-fix" % n_fixes if n_fixes else ""
            mode_note = ""
            if c.get("triggered_by") == "smart-builder":
                mode_note = "  ·  smart"
            tk.Label(info, text="%s  ·  %s%s" % (
                c["created_at"][:19].replace("T", " "),
                c.get("triggered_by") or "manual", mode_note + fix_note),
                bg=SURFACE_2, fg=FG, font=("DejaVu Sans", 8)).pack(anchor="w")
            tk.Label(info, text="%d errors · %d warnings · %dms" % (
                len(c["errors"]), len(c["warnings"]), c["duration_ms"]),
                bg=SURFACE_2, fg=MUTED, font=("DejaVu Sans", 7)).pack(anchor="w")
            ttk.Button(row, text="Details", width=8,
                       command=lambda cc=c: self._show_check_details(cc)).pack(
                side="right", padx=8)

    def _plans_card(self, parent):
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        tk.Label(card, text="Change plan history", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        plans_frame = tk.Frame(card, bg=SURFACE)
        plans_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        plans = self.app.db.list_plans(self.app.current_project_id, limit=10)
        if not plans:
            tk.Label(plans_frame, text="No plans yet — use “Dry-run plan” in any editor.",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9)).pack(pady=8, anchor="w")
            return
        for p in plans:
            row = tk.Frame(plans_frame, bg=SURFACE_2)
            row.pack(fill="x", pady=3)
            status_colors = {"validated": PRIMARY, "applied": SUCCESS, "failed": DANGER,
                             "draft": MUTED}
            color = status_colors.get(p["status"], MUTED)
            tk.Label(row, text=p["status"].upper(), bg=color, fg="#fff", padx=8,
                     font=("DejaVu Sans", 8, "bold")).pack(side="left", padx=(8, 8), pady=6)
            info = tk.Frame(row, bg=SURFACE_2)
            info.pack(side="left", fill="x", expand=True, pady=4)
            tk.Label(info, text=p["summary"], bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            tk.Label(info, text=p["created_at"][:19].replace("T", " "), bg=SURFACE_2,
                     fg=MUTED, font=("DejaVu Sans", 7)).pack(anchor="w")

    def _backups_card(self, parent):
        card = tk.Frame(parent, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.grid(row=0, column=0, sticky="nsew")
        tk.Label(card, text="Backups", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(card, text="Complete, hash-verified snapshots of every project-"
                            "owned table. Restore is previewed and validated; "
                            "patched files revert when possible.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 wraplength=300, justify="left").pack(anchor="w", padx=12, pady=(0, 6))
        self.backups_frame = tk.Frame(card, bg=SURFACE)
        self.backups_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._render_backups()
        self._render_transactions()

    def _render_backups(self):
        for w in self.backups_frame.winfo_children():
            w.destroy()
        backups = self.app.db.list_backups(self.app.current_project_id, limit=30)
        if not backups:
            tk.Label(self.backups_frame, text="No backups yet.", bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 9)).pack(pady=8, anchor="w")
            return
        for b in backups:
            row = tk.Frame(self.backups_frame, bg=SURFACE_2)
            row.pack(fill="x", pady=3)
            info = tk.Frame(row, bg=SURFACE_2)
            info.pack(side="left", fill="x", expand=True, pady=4, padx=(8, 0))
            verify = self.app.db.verify_backup(b["id"])
            state = "verified" if verify.get("ok") else "CHECK FAILED"
            tk.Label(info, text=b["label"], bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            tk.Label(info, text="%s . %.1f KB . snapshot v%s . %s" % (
                b["created_at"][:19].replace("T", " "),
                (b["size_bytes"] or 0) / 1024,
                verify.get("format_version", 1) if isinstance(
                    verify.get("format_version"), int) else "-",
                state),
                bg=SURFACE_2, fg=(MUTED if verify.get("ok") else DANGER),
                font=("DejaVu Sans", 7)).pack(anchor="w")
            ttk.Button(row, text="Preview", width=8,
                       command=lambda bid=b["id"]: self.on_preview_backup(bid)).pack(
                           side="right", padx=(2, 2), pady=6)
            ttk.Button(row, text="Restore", width=8,
                       command=lambda bid=b["id"]: self.on_restore(bid)).pack(
                           side="right", padx=(2, 2), pady=6)
            ttk.Button(row, text="x", width=3,
                       command=lambda bid=b["id"]: self.on_delete_backup(bid)).pack(
                           side="right", pady=6)

    def on_preview_backup(self, backup_id):
        """PF-004: what a restore WOULD change, per table, before running it."""
        preview = self.app.db.restore_preview(backup_id)
        lines = ["Backup: %s" % preview.get("label", ""),
                 "Snapshot created: %s (format v%s)" % (
                     preview.get("created_at", "")[:19].replace("T", " "),
                     preview.get("format_version", "?")),
                 "",
                 "%-20s %8s -> %s" % ("table", "current", "after restore"),
                 "-" * 52]
        for table, info in preview.get("tables", {}).items():
            lines.append("%-20s %8d -> %d" % (table, info["current"],
                                             info["backup"]))
        lines += ["", "An auto-backup of the current state is created before "
                  "any restore runs."]
        messagebox.showinfo("Restore preview", "\n".join(lines), parent=self)



    def _ensure_base_bound(self) -> bool:
        """The smart build runs a REAL make, so the project must have a
        pokeemerald-expansion checkout bound. Offer to bind the demo
        bundle (or any checkout) when none is."""
        project = self.app.project or {}
        base = project.get("base_path")
        if base and project_mgr.is_expansion_checkout(base):
            return True
        answer = messagebox.askyesnocancel(
            "No expansion checkout bound",
            "The smart build compiles a REAL ROM with make, so the project "
            "needs a pokeemerald-expansion checkout as its base.\n\n"
            "Bind one now?\n"
            "(Yes: pick the extracted \"Axolote Demo Hack\" folder or any "
            "expansion checkout - No: open Settings to configure it there)",
            parent=self)
        if answer is None:
            return False
        if answer is False:
            self.app.show_view("settings")
            return False
        picked = filedialog.askdirectory(
            parent=self, title="Choose the Axolote Demo Hack folder (or any "
                               "pokeemerald-expansion checkout)")
        if not picked:
            return False
        base = picked
        if not project_mgr.is_expansion_checkout(base):
            base = os.path.join(picked, "base")
        if not project_mgr.is_expansion_checkout(base):
            messagebox.showerror(
                "Not a checkout",
                "That folder is not a pokeemerald-expansion checkout\n"
                "(missing Makefile / include / src tree):\n%s" % picked,
                parent=self)
            return False
        # the sanctioned bind path: validates, aligns next-ids and PINS the
        # engine revision (PF-101) — same guarantees as project creation
        try:
            project_mgr.bind_checkout(self.app.db,
                                      self.app.current_project_id, base)
        except ValueError as e:
            messagebox.showerror("Not a checkout", str(e), parent=self)
            return False
        self.app.db.set_setting("demo_base_path", os.path.abspath(base))
        # apply all project patches to the freshly bound base so the folder
        # really contains this project's custom content
        try:
            apply_engine.resync_all_files(self.app.db, self.app.current_project_id)
        except Exception:
            pass
        self.app.toast("Expansion checkout bound", "success")
        return True

    def _spawn_build_worker(self, dialog: BuildProgressDialog, run_callable,
                            on_complete):
        """Run a build service call on a worker thread, streaming events into
        the live progress dialog.

        Threading rules (the SQLite crash taught us to be strict here):
          * the worker NEVER touches Tkinter - events and the completion
            notice all go through the dialog's thread-safe queue;
          * the Database hands the worker its own SQLite connection
            (per-thread connections, WAL mode);
          * on_complete runs on the UI thread from the dialog poller."""
        db = self.app.db

        def worker():
            try:
                result = run_callable()
                dialog.emit("_complete", result=result)
            except Exception as e:
                dialog.emit("_complete", error=str(e))
            finally:
                # release this thread's SQLite connection promptly
                try:
                    db.close_thread_connection()
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True,
                         name="pokeforge-build").start()

    def on_smart_build(self, force_clean: bool = False):
        """Smart build: preflight -> REAL make -> diagnose -> fix -> rebuild
        until a playable ROM is produced. Streams everything into the live
        progress window. With force_clean the build tree is cleaned first
        ("Rebuild (clean)")."""
        if self.checking or not self.app.current_project_id:
            return
        if not self._ensure_base_bound():
            return
        # toolchain gate: the smart build never simulates, so a missing
        # devkitARM/make is a hard stop - offer the OS-aware installer
        # instead of failing inside the build loop
        if not self._prompt_toolchain():
            return
        self.checking = True
        project = self.app.project or {}
        cancel_event = threading.Event()

        def complete(data):
            self.checking = False
            result = data.get("result")
            if result is not None:
                self._done_smart_build(result)
            else:
                self._fail_build_build_view(str(data.get("error")))

        subtitle = "Project: %s - real make + auto-fix loop" % project.get("name", "")
        if force_clean:
            subtitle += " - clean rebuild"
        dlg = BuildProgressDialog(
            self, title="Smart build - PokeForge",
            subtitle=subtitle,
            on_cancel=cancel_event.set, on_complete=complete)
        if force_clean:
            dlg.log_line("Clean rebuild: make clean, pre-flight checks, then a REAL "
                         "make with the auto-fix loop", "note")
        else:
            dlg.log_line("Smart build: pre-flight checks, then a REAL make with the "
                         "auto-fix loop (detect -> fix -> rebuild -> ROM)", "note")
        self.status_line.configure(
            text="Smart build running - see the live progress window "
                 "(a real make can take several minutes)", fg=WARNING)

        def run():
            return smart_builder_service.run_smart_build(
                self.app.db, self.app.current_project_id,
                on_event=dlg.emit, cancel=cancel_event, force_clean=force_clean)

        self._spawn_build_worker(dlg, run, complete)

    def _prompt_toolchain(self) -> bool:
        """True when the build may start. When the toolchain doctor reports
        this machine as not ready, ask the user first: install now (opens
        the Setup & dependencies window) or try anyway."""
        try:
            report = toolchain_doc.detect(db=self.app.db)
        except Exception:
            return True  # doctor failure must not block builds
        if report.get("ready"):
            return True
        missing = report.get("missing") or []
        missing_text = ", ".join(COMPONENT_LABELS.get(m, m) for m in missing) \
            or "build tools"
        dlg = tk.Toplevel(self)
        dlg.title("Toolchain missing")
        dlg.configure(bg=SURFACE)
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        dlg.result = False
        frame = tk.Frame(dlg, bg=SURFACE, padx=22, pady=16)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="The ROM cannot compile yet", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 12, "bold")).pack(anchor="w")
        tk.Label(frame,
                 text="Detected system: %s\nMissing: %s\n\nThe smart build "
                      "always runs a real make, so it needs devkitARM + "
                      "make before it can start."
                      % (installer.os_description(), missing_text),
                 bg=SURFACE, fg=MUTED, wraplength=400, justify="left",
                 font=("DejaVu Sans", 9)).pack(anchor="w", pady=(8, 14))
        btns = tk.Frame(frame, bg=SURFACE)
        btns.pack(fill="x")

        def finish(value: bool):
            dlg.result = value
            dlg.destroy()

        def install_now():
            finish(False)
            self.app.open_toolchain_setup()

        ttk.Button(btns, text="Install now", style="Primary.TButton",
                   command=install_now).pack(side="left")
        ttk.Button(btns, text="Try anyway", command=lambda: finish(True)).pack(
            side="right")
        ttk.Button(btns, text="Cancel", command=lambda: finish(False)).pack(
            side="right", padx=(0, 8))
        dlg.bind("<Escape>", lambda e: finish(False))
        dlg.geometry("+%d+%d" % (self.winfo_rootx() + 220,
                                 self.winfo_rooty() + 180))
        self.wait_window(dlg)
        return bool(dlg.result)

    def on_clean_build(self):
        """F0.3: explicit Rebuild (clean) - make clean + full rebuild."""
        self.on_smart_build(force_clean=True)

    def on_play_rom(self):
        """PF-028: open the EXACT ROM the last successful build recorded
        (the build artifact), never a newest-.gba guess."""
        project = self.app.project or {}
        rom = emulator_svc.latest_rom(self.db, self.app.current_project_id,
                                       project.get("base_path"))
        if not rom or not rom.get("path"):
            messagebox.showinfo(
                "No ROM yet",
                "No .gba ROM was found for this project yet - run the smart "
                "build first, then Play ROM will launch it.", parent=self)
            return
        if rom.get("source") == "mtime-guess":
            if not messagebox.askyesno(
                    "Unverified ROM",
                    "%s\n\nLaunch it anyway?" % rom.get(
                        "warning", "This ROM is not a recorded build "
                        "artifact."), parent=self):
                return
        emulator_path = project.get("emulator_path") or emulator_svc.autodetect()
        if not emulator_path:
            picked = filedialog.askopenfilename(
                parent=self, title="Choose your GBA emulator (e.g. mGBA)")
            if not picked:
                messagebox.showinfo(
                    "No emulator",
                    "No GBA emulator was detected on PATH. Install mGBA or "
                    "VBA-M, or set the emulator path in Settings.", parent=self)
                return
            emulator_path = picked
            self.app.db.update_project(self.app.current_project_id,
                                       {"emulator_path": emulator_path})
        result = emulator_svc.launch(emulator_path, rom["path"])
        if result.get("ok"):
            self.app.toast("Launched %s" % os.path.basename(rom["path"]), "success")
        else:
            self.app.toast("Could not launch emulator: %s" % result.get("error"), "error")

    def _done_smart_build(self, result):
        ok = result["ok"]
        n_fixes = len([f for f in result["fixes"] if f.get("changed")])
        n_err = len(result["errors"])
        if result.get("up_to_date"):
            rom = result.get("rom") or {}
            text = "ROM is up to date - skipped the compile (nothing changed "
            if rom.get("found"):
                text += "- %s" % (rom.get("output_path") or rom["path"])
            text += ". Use Rebuild (clean) to force a full rebuild."
            self.status_line.configure(text=text, fg=SUCCESS)
            self.app.toast("ROM is up to date", "success")
        elif result.get("cancelled"):
            text = "Smart build cancelled after %d pass(es)" % result["iterations"]
            self.status_line.configure(text=text, fg=WARNING)
            self.app.toast("Smart build cancelled", "info")
        elif ok:
            text = "ROM built after %d pass(es), %d auto-fix(es) applied" % (
                result["iterations"], n_fixes)
            rom = result.get("rom") or {}
            if rom.get("found"):
                shown = rom.get("output_path") or rom["path"]
                text += " - %s (%.1f MB)" % (shown, rom["size"] / 1048576.0)
            self.status_line.configure(text=text, fg=SUCCESS)
            self.app.toast("ROM built - %d auto-fix(es)" % n_fixes, "success")
        else:
            text = "Smart build stopped: %s - %d error(s) remain" % (
                result.get("stop_reason") or "build failed", n_err)
            log_file = result.get("log_file")
            if log_file:
                text += "\nFull build log: %s" % log_file
            self.status_line.configure(text=text, fg=DANGER)
            self.app.toast("Smart build could not produce a ROM - see the "
                           "progress window and the build log", "error")
        self._render_checks()
        self._refresh_env_line()
        self.app._refresh_topbar()

    def _fail_build_build_view(self, message: str):
        """The worker crashed before producing a result (dialog already
        shows the error through its fail() path)."""
        self.status_line.configure(text="Smart build failed to run: %s" % message,
                                   fg=DANGER)
        self.app.toast("Smart build failed to run", "error")
        self._render_checks()

    def _show_check_details(self, check):
        win = tk.Toplevel(self)
        win.title("Smart build %s" % check["created_at"][:19])
        win.configure(bg=BG)
        win.geometry("860x600")
        wrap = tk.Frame(win, bg=BG, padx=12, pady=10)
        wrap.pack(fill="both", expand=True)
        pills = tk.Frame(wrap, bg=BG)
        pills.pack(fill="x")
        stat_pill(pills, "Status", "PASS" if check["ok"] else "FAIL",
                  SUCCESS if check["ok"] else DANGER).pack(side="left", padx=(0, 6))
        stat_pill(pills, "Errors", len(check["errors"])).pack(side="left", padx=(0, 6))
        stat_pill(pills, "Warnings", len(check["warnings"])).pack(side="left", padx=(0, 6))
        stat_pill(pills, "Duration", "%dms" % check["duration_ms"]).pack(side="left")

        nb = ttk.Notebook(wrap)
        nb.pack(fill="both", expand=True, pady=(10, 0))
        issues = tk.Frame(nb, bg=BG)
        nb.add(issues, text="Issues")
        for sev, color, items in [("ERROR", DANGER, check["errors"]),
                                  ("WARNING", WARNING, check["warnings"])]:
            for e in items:
                row = tk.Frame(issues, bg=BG)
                row.pack(fill="x", padx=10, pady=2, anchor="w")
                tk.Label(row, text=sev, bg=color, fg="#fff", font=("DejaVu Sans", 8, "bold"),
                         padx=6).pack(side="left")
                msg = e.get("message") if isinstance(e, dict) else str(e)
                loc = e.get("file", "") if isinstance(e, dict) else ""
                line = (e.get("line") or 0) if isinstance(e, dict) else 0
                lbl = tk.Label(row, text="%s  %s" % (loc, msg), bg=BG, fg=FG,
                               wraplength=700, justify="left",
                               font=("DejaVu Sans", 9))
                lbl.pack(side="left", fill="x", padx=8)
                if isinstance(e, dict) and e.get("file"):
                    # F0.1: click the diagnostic -> Project Files at file:line
                    lbl.configure(fg=PRIMARY, cursor="hand2")
                    tooltip = "Click to open %s%s in the file viewer" % (
                        e["file"], (":%d" % line) if line else "")
                    _bind_tooltip(lbl, tooltip)

                    def _jump(ev, rel=e["file"], ln=line):
                        self.app.reveal_file_line(rel, ln)
                        win.destroy()

                    lbl.bind("<Button-1>", _jump)
                    tk.Label(row, text="open >  ", bg=BG, fg=PRIMARY,
                             font=("DejaVu Sans", 8), cursor="hand2").pack(side="right")
                elif isinstance(e, dict):
                    lbl.configure(wraplength=700)

        fixes = check.get("fixes") or []
        fixes_frame = tk.Frame(nb, bg=BG)
        nb.add(fixes_frame, text="Auto-fixes (%d)" % len(fixes))
        if not fixes:
            tk.Label(fixes_frame,
                     text="No auto-fixes were needed in this build.",
                     bg=BG, fg=MUTED, font=("DejaVu Sans", 9)).pack(padx=12, pady=10,
                                                                    anchor="w")
        else:
            canvas = tk.Canvas(fixes_frame, bg=BG, highlightthickness=0)
            scroll = ttk.Scrollbar(fixes_frame, orient="vertical", command=canvas.yview)
            inner = tk.Frame(canvas, bg=BG)
            inner.bind("<Configure>", lambda e: canvas.configure(
                scrollregion=canvas.bbox("all")))
            canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=scroll.set)
            canvas.pack(side="left", fill="both", expand=True)
            scroll.pack(side="right", fill="y")
            for i, fix in enumerate(fixes, 1):
                card = tk.Frame(inner, bg=SURFACE,
                                highlightthickness=1, highlightbackground=BORDER)
                card.pack(fill="x", padx=10, pady=5, anchor="w")
                head = tk.Frame(card, bg=SURFACE)
                head.pack(fill="x", padx=10, pady=(8, 2))
                mark = "FIXED" if fix.get("changed") else "NOTED"
                tk.Label(head, text=mark,
                         bg="#123f33" if fix.get("changed") else "#3d3323",
                         fg=SUCCESS if fix.get("changed") else WARNING,
                         font=("DejaVu Sans", 8, "bold"), padx=6).pack(side="left")
                tk.Label(head, text="#%d  %s" % (i, fix.get("fixer", "")),
                         bg=SURFACE, fg=MUTED,
                         font=("DejaVu Sans", 8)).pack(side="left", padx=8)
                tk.Label(card, text=fix.get("title", ""), bg=SURFACE, fg=FG,
                         font=("DejaVu Sans", 10, "bold"), wraplength=680,
                         justify="left").pack(anchor="w", padx=10)
                if fix.get("detail"):
                    tk.Label(card, text=fix["detail"], bg=SURFACE, fg=MUTED,
                             font=("DejaVu Sans", 9), wraplength=680,
                             justify="left").pack(anchor="w", padx=10, pady=(2, 4))
                if fix.get("files"):
                    files_lbl = tk.Label(card, text="files: %s" % ", ".join(fix["files"]),
                                         bg=SURFACE, fg=PRIMARY,
                                         font=("DejaVu Sans", 8), wraplength=680,
                                         justify="left", cursor="hand2")
                    files_lbl.pack(anchor="w", padx=10, pady=(0, 4))
                    first_file = fix["files"][0]
                    _bind_tooltip(files_lbl, "Click to open %s in the file viewer" % first_file)

                    def _open_fix_file(ev, rel=first_file):
                        self.app.reveal_file_line(rel, 0)
                        win.destroy()

                    files_lbl.bind("<Button-1>", _open_fix_file)
                if fix.get("guidance"):
                    tk.Label(card, text="Hint: %s" % fix["guidance"], bg="#241d2e",
                             fg=FG, font=("DejaVu Sans", 9), wraplength=660,
                             justify="left").pack(anchor="w", fill="x", padx=10,
                                                  pady=(0, 8), ipady=4)
                if not fix.get("guidance"):
                    card.pack_propagate(True)

        out_frame = tk.Frame(nb, bg=BG)
        nb.add(out_frame, text="Output")
        text = tk.Text(out_frame, bg="#101318", fg="#d8dee9", font=("DejaVu Sans Mono", 8),
                       relief="flat", wrap="none")
        ysb = ttk.Scrollbar(out_frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=ysb.set)
        text.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        text.insert("1.0", check.get("stdout", "") + "\n\n" + check.get("stderr", ""))
        text.configure(state="disabled")

        # F0.5: persisted build journal viewer + export
        journal_frame = tk.Frame(nb, bg=BG)
        nb.add(journal_frame, text="Journal")
        events = []
        try:
            events = self.app.db.list_build_events(check["id"])
        except Exception:
            events = []
        jtext = tk.Text(journal_frame, bg="#101318", fg="#d8dee9",
                        font=("DejaVu Sans Mono", 8), relief="flat", wrap="none")
        jysb = ttk.Scrollbar(journal_frame, orient="vertical", command=jtext.yview)
        jtext.configure(yscrollcommand=jysb.set)
        jtext.pack(side="left", fill="both", expand=True)
        jysb.pack(side="right", fill="y")
        if events:
            for ev in events:
                jtext.insert("end", "%s  [%s]  %s\n" % (
                    ev.get("created_at", "")[11:19] or "--:--:--",
                    ev.get("stream", ""), ev.get("message", "")))
        else:
            jtext.insert("1.0", "No journal events persisted for this build "
                                "(older build or up-to-date skip).")
        jtext.configure(state="disabled")

        export_row = tk.Frame(wrap, bg=BG)
        export_row.pack(fill="x", pady=(8, 0))

        def _copy_diagnostics():
            """One-click diagnostics summary: outcome, errors and the full
            log paths, ready to paste into a bug report."""
            lines = ["PokeForge smart build %s" % check["created_at"],
                     "ok=%s errors=%d warnings=%d duration=%dms iterations=%s"
                     % (check["ok"], len(check["errors"]),
                        len(check["warnings"]), check["duration_ms"],
                        check.get("iterations"))]
            for e in check["errors"][:20]:
                if isinstance(e, dict):
                    lines.append("ERROR %s:%s: %s" % (e.get("file", ""),
                                                       e.get("line", ""),
                                                       e.get("message", "")))
                else:
                    lines.append("ERROR %s" % e)
            for f in check.get("fixes") or []:
                lines.append("FIX [%s] %s%s" % (
                    "applied" if f.get("changed") else "noted",
                    f.get("fixer", ""), f.get("title", "")))
            if check.get("log_file"):
                lines.append("full log: %s" % check["log_file"])
            lines.append("app log: %s" % applog.default_log_path())
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
            self.app.toast("Diagnostics copied to the clipboard", "success")

        ttk.Button(export_row, text="Copy diagnostics",
                   command=_copy_diagnostics).pack(side="left")
        if check.get("log_file") and os.path.isfile(check["log_file"]):
            def _open_full_log():
                if not applog.open_in_file_manager(check["log_file"]):
                    self.app.toast("Log file missing: %s" % check["log_file"],
                                   "error")
            ttk.Button(export_row, text="Open full build log...",
                       command=_open_full_log).pack(side="left", padx=(6, 0))
        if check.get("log_file"):
            tk.Label(export_row, text="full log: %s" % check["log_file"],
                     bg=BG, fg=MUTED, font=("DejaVu Sans", 8),
                     wraplength=560, justify="left").pack(side="left", padx=6)

        def _export_log():
            target = filedialog.asksaveasfilename(
                parent=win, title="Export build log",
                defaultextension=".log",
                initialfile="pokeforge-build-%s.log"
                            % check["created_at"][:19].replace(":", "")
                            .replace("T", "-"))
            if not target:
                return
            try:
                with open(target, "w", encoding="utf-8") as f:
                    f.write("PokeForge smart build %s\n" % check["created_at"])
                    f.write("ok=%s errors=%d warnings=%d duration=%dms\n\n"
                            % (check["ok"], len(check["errors"]),
                               len(check["warnings"]), check["duration_ms"]))
                    for ev in events:
                        f.write("%s [%s] %s\n" % (ev.get("created_at", ""),
                                                  ev.get("stream", ""),
                                                  ev.get("message", "")))
                    # prefer the FULL per-build log file (untruncated make
                    # output) when it still exists on disk
                    full = ""
                    if check.get("log_file") and os.path.isfile(check["log_file"]):
                        full = applog.read_log(check["log_file"],
                                               max_bytes=8 * 1024 * 1024)
                    if full:
                        f.write("\n--- full build log (%s) ---\n%s\n"
                                % (check["log_file"], full))
                    else:
                        f.write("\n--- stdout ---\n%s\n\n--- stderr ---\n%s\n"
                                % (check.get("stdout", ""), check.get("stderr", "")))
                self.app.toast("Build log exported", "success")
            except OSError as e:
                self.app.toast("Export failed: %s" % e, "error")

        ttk.Button(export_row, text="Export log...", command=_export_log).pack(
            side="right")
        tk.Label(export_row, text="%d journal event(s)" % len(events),
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(side="left", padx=6)

    def on_backup(self):
        if not self.app.current_project_id:
            return
        b = self.app.db.create_backup(self.app.current_project_id, "Manual backup")
        self.app.toast("Backup created (%.1f KB)" % ((b["size_bytes"] or 0) / 1024),
                       "success")
        self._render_backups()
        self.app._refresh_topbar()

    def on_restore(self, backup_id):
        preview = self.app.db.restore_preview(backup_id)
        n_tables = len(preview.get("tables", {}))
        ConfirmDialog(
            self, "Restore backup?",
            "Restoring replaces ALL current custom content with the snapshot "
            "(%d tables, format v%s).\n\nThe restore is VALIDATED afterwards "
            "(row counts must match exactly) and an auto-backup of the "
            "current state is created first, so it can be undone. Use the "
            "Preview button to see the per-table changes first."
            % (n_tables, preview.get("format_version", "?")),
            confirm_label="Restore", destructive=True,
            on_confirm=lambda: self._do_restore(backup_id),
        )

    def _do_restore(self, backup_id):
        try:
            label = self.app.db.restore_backup(backup_id)
            file_result = apply_engine.restore_backup_files(self.app.db, backup_id)
            reverted = file_result.get("reverted") or []
            msg = "Restored from “%s”" % label
            if reverted:
                msg += " — %d file(s) reverted" % len(reverted)
            self.app.toast(msg, "success")
        except Exception as e:
            self.app.toast("Restore failed: %s" % e, "error")
        self._render_backups()
        self.app.reload_view()

    def on_delete_backup(self, backup_id):
        self.app.db.delete_backup(backup_id)
        self.app.toast("Backup deleted", "success")
        self._render_backups()
        self.app._refresh_topbar()
