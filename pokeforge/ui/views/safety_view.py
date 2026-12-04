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
from ...services import projects as project_mgr
from ...services import smart_builder as smart_builder_service
from ..build_progress import BuildProgressDialog
from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2,
                     WARNING)
from ..widgets import ConfirmDialog, PageHeader, stat_pill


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
                ttk.Button(self, text="Build ROM (smart build)", style="Primary.TButton",
                           command=self.on_smart_build),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        self.status_line = tk.Label(self, text="", bg=BG, fg=MUTED,
                                    font=("DejaVu Sans", 9), wraplength=900,
                                    justify="left")
        self.status_line.pack(anchor="w", padx=24)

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

        # right: backups
        right = tk.Frame(split, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(0, weight=1)
        self._backups_card(right)

    # ------------------------------------------------------------------ cards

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
        tk.Label(card, text="Snapshots of all custom content. Restoring also reverts "
                            "patched files when possible.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8),
                 wraplength=300, justify="left").pack(anchor="w", padx=12, pady=(0, 6))
        self.backups_frame = tk.Frame(card, bg=SURFACE)
        self.backups_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._render_backups()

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
            tk.Label(info, text=b["label"], bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            tk.Label(info, text="%s · %.1f KB" % (
                b["created_at"][:19].replace("T", " "), (b["size_bytes"] or 0) / 1024),
                bg=SURFACE_2, fg=MUTED, font=("DejaVu Sans", 7)).pack(anchor="w")
            ttk.Button(row, text="Restore", width=8,
                       command=lambda bid=b["id"]: self.on_restore(bid)).pack(
                side="right", padx=(4, 8), pady=6)
            ttk.Button(row, text="x", width=3,
                       command=lambda bid=b["id"]: self.on_delete_backup(bid)).pack(
                side="right", pady=6)

    # ------------------------------------------------------------------ actions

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
        version = project_mgr.detect_expansion_version(base)
        updates = {"base_path": os.path.abspath(base)}
        if version:
            updates["expansion_version"] = version
        updates.update(project_mgr.detect_next_ids(base) or {})
        self.app.db.update_project(self.app.current_project_id, updates)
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

    def on_smart_build(self):
        """Smart build: preflight -> REAL make -> diagnose -> fix -> rebuild
        until a playable ROM is produced. Streams everything into the live
        progress window."""
        if self.checking or not self.app.current_project_id:
            return
        if not self._ensure_base_bound():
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

        dlg = BuildProgressDialog(
            self, title="Smart build - PokeForge",
            subtitle="Project: %s - real make + auto-fix loop" % project.get("name", ""),
            on_cancel=cancel_event.set, on_complete=complete)
        dlg.log_line("Smart build: pre-flight checks, then a REAL make with the "
                     "auto-fix loop (detect -> fix -> rebuild -> ROM)", "note")
        self.status_line.configure(
            text="Smart build running - see the live progress window "
                 "(a real make can take several minutes)", fg=WARNING)

        def run():
            return smart_builder_service.run_smart_build(
                self.app.db, self.app.current_project_id,
                on_event=dlg.emit, cancel=cancel_event)

        self._spawn_build_worker(dlg, run, complete)

    def _done_smart_build(self, result):
        ok = result["ok"]
        n_fixes = len([f for f in result["fixes"] if f.get("changed")])
        n_err = len(result["errors"])
        if result.get("cancelled"):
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
            self.status_line.configure(text=text, fg=DANGER)
            self.app.toast("Smart build could not produce a ROM", "error")
        self._render_checks()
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
                tk.Label(row, text="%s  %s" % (loc, msg), bg=BG, fg=FG,
                         wraplength=700, justify="left",
                         font=("DejaVu Sans", 9)).pack(side="left", fill="x", padx=8)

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
                    tk.Label(card, text="files: %s" % ", ".join(fix["files"]),
                             bg=SURFACE, fg=PRIMARY,
                             font=("DejaVu Sans", 8), wraplength=680,
                             justify="left").pack(anchor="w", padx=10, pady=(0, 4))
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

    def on_backup(self):
        if not self.app.current_project_id:
            return
        b = self.app.db.create_backup(self.app.current_project_id, "Manual backup")
        self.app.toast("Backup created (%.1f KB)" % ((b["size_bytes"] or 0) / 1024),
                       "success")
        self._render_backups()
        self.app._refresh_topbar()

    def on_restore(self, backup_id):
        ConfirmDialog(
            self, "Restore backup?",
            "Restoring replaces ALL current custom content with the snapshot. "
            "An auto-backup of the current state is created first, and patched "
            "files are reverted when possible.",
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
