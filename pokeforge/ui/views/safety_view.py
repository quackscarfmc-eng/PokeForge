# PokeForge — Safety Center view (port of safety-view.tsx)
# Build checks (real make or simulated) + backups + plan history.

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict

from ...services import apply_engine, build_check as build_check_service
from ...services import projects as project_mgr
from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2,
                     WARNING)
from ..widgets import ConfirmDialog, PageHeader, stat_pill


class SafetyView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.checking = False
        PageHeader(
            self, "Safety Center",
            "Validate your content with build checks, and roll back with backups.",
            actions=[
                ttk.Button(self, text="+ Create backup", style="Primary.TButton",
                           command=self.on_backup),
                ttk.Button(self, text=">> Run build check", command=self.on_build_check),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        self.status_line = tk.Label(self, text="", bg=BG, fg=MUTED,
                                    font=("DejaVu Sans", 9))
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
        tk.Label(card, text="Build checks", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        project = self.app.project
        mode_note = "simulated (no checkout configured)"
        if project and project.get("base_path"):
            if project_mgr.is_expansion_checkout(project["base_path"]):
                mode_note = "real make in %s" % project["base_path"]
            else:
                mode_note = "simulated (checkout path invalid)"
        tk.Label(card, text="Mode: %s" % mode_note, bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w", padx=12, pady=(0, 6))
        self.checks_frame = tk.Frame(card, bg=SURFACE)
        self.checks_frame.pack(fill="both", expand=False, padx=12, pady=(0, 12))
        self._render_checks()

    def _render_checks(self):
        for w in self.checks_frame.winfo_children():
            w.destroy()
        checks = self.app.db.list_build_checks(self.app.current_project_id, limit=8)
        if not checks:
            tk.Label(self.checks_frame,
                     text="No build checks yet — run one to validate your content.",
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
            tk.Label(info, text="%s  ·  %s" % (
                c["created_at"][:19].replace("T", " "), c.get("triggered_by") or "manual"),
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

    def on_build_check(self):
        if self.checking or not self.app.current_project_id:
            return
        self.checking = True
        self.status_line.configure(
            text="Running build check... (a real make can take several minutes)",
            fg=WARNING)
        project = self.app.project

        def worker():
            try:
                result = build_check_service.run_build_check(
                    self.app.db, self.app.current_project_id,
                    prefer_make=True, triggered_by="manual")
                self.after(0, lambda: self._done_build_check(result))
            except Exception as e:
                self.after(0, lambda: self._fail_build_check(str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _done_build_check(self, result):
        self.checking = False
        ok = result["ok"]
        n_err = len(result["errors"])
        self.status_line.configure(
            text=("Build check passed (%s)" % result["mode"]) if ok
            else "Build failed with %d error(s) (%s)" % (n_err, result["mode"]),
            fg=SUCCESS if ok else DANGER)
        self.app.toast("Build check passed" if ok else "Build failed with %d error(s)" % n_err,
                       "success" if ok else "error")
        self._render_checks()
        self.app._refresh_topbar()

    def _fail_build_check(self, message: str):
        self.checking = False
        self.status_line.configure(text="Build check failed to run: %s" % message, fg=DANGER)
        self.app.toast("Build check failed to run", "error")

    def _show_check_details(self, check):
        win = tk.Toplevel(self)
        win.title("Build check %s" % check["created_at"][:19])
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
