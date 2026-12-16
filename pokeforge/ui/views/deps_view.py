# PokeForge — Dependency Explorer view (PF-029)
#
# Shows what depends on what BEFORE the user deletes or renames anything:
# the full reference graph summary, dangling references (the #1 cause of
# build failures) and orphaned entities (safe-to-delete candidates).

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Dict, List

from ...services import deps
from ..theme import BG, BORDER, FG, MUTED, SURFACE, SURFACE_2, DANGER, SUCCESS
from ..widgets import PageHeader, empty_state, stat_pill


class DepsView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        PageHeader(
            self, "Dependency Explorer",
            "Every reference between your entities — dangling pointers and "
            "orphaned content are the two things that silently break builds "
            "and bloat projects.",
            actions=[
                ttk.Button(self, text="Refresh", style="Primary.TButton",
                           command=self.reload),
                ttk.Button(self, text="Delete orphans...",
                           command=self.on_delete_orphans),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self.reload()

    def on_show(self):
        self.reload()

    def reload(self):
        for w in self.body.winfo_children():
            w.destroy()
        pid = self.app.current_project_id
        if not pid:
            empty_state(self.body, "No project selected", "")
            return
        project = self.app.project or {}
        summary = deps.summary(self.app.db, pid, project.get("base_path"))

        stats = tk.Frame(self.body, bg=BG)
        stats.pack(fill="x")
        stat_pill(stats, "references", summary["edges"], "#3B82F6").pack(
            side="left", padx=(0, 6))
        stat_pill(stats, "dangling", len(summary["dangling"]), "#EF4444").pack(
            side="left", padx=6)
        stat_pill(stats, "orphans", len(summary["orphans"]), "#F59E0B").pack(
            side="left", padx=6)

        body = tk.Frame(self.body, bg=BG)
        body.pack(fill="both", expand=True, pady=(10, 0))
        body.grid_columnconfigure(0, weight=1, uniform="d")
        body.grid_columnconfigure(1, weight=1, uniform="d")
        body.grid_rowconfigure(0, weight=1)

        # dangling
        dframe = tk.Frame(body, bg=SURFACE, highlightthickness=1,
                          highlightbackground=BORDER)
        dframe.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(dframe, text="Dangling references", bg=SURFACE, fg=DANGER,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12,
                                                        pady=(10, 4))
        canvas = tk.Canvas(dframe, bg=SURFACE, highlightthickness=0)
        canvas.pack(fill="both", expand=True, padx=6, pady=(0, 10))
        inner = tk.Frame(canvas, bg=SURFACE)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(
            scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(
            win, width=e.width))
        rows = summary["dangling"]
        if not rows:
            tk.Label(inner, text="None — every reference resolves.",
                     bg=SURFACE, fg=SUCCESS, font=("DejaVu Sans", 9)).pack(
                         anchor="w", padx=8, pady=8)
        for r in rows:
            line = tk.Frame(inner, bg=SURFACE_2)
            line.pack(fill="x", padx=8, pady=2)
            tk.Label(line, text="%s\n  %s -> %s (%s)"
                     % (r["problem"], r["source"], r["target"], r["via"]),
                     bg=SURFACE_2, fg=FG, font=("DejaVu Sans", 8),
                     justify="left").pack(anchor="w")

        # orphans
        oframe = tk.Frame(body, bg=SURFACE, highlightthickness=1,
                          highlightbackground=BORDER)
        oframe.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        tk.Label(oframe, text="Orphaned entities (nothing references these)",
                 bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12,
                                                        pady=(10, 4))
        ocanvas = tk.Canvas(oframe, bg=SURFACE, highlightthickness=0)
        ocanvas.pack(fill="both", expand=True, padx=6, pady=(0, 10))
        oinner = tk.Frame(ocanvas, bg=SURFACE)
        owin = ocanvas.create_window((0, 0), window=oinner, anchor="nw")
        oinner.bind("<Configure>", lambda e: ocanvas.configure(
            scrollregion=ocanvas.bbox("all")))
        ocanvas.bind("<Configure>", lambda e: ocanvas.itemconfigure(
            owin, width=e.width))
        if not summary["orphans"]:
            tk.Label(oinner, text="None — everything is referenced.",
                     bg=SURFACE, fg=SUCCESS, font=("DejaVu Sans", 9)).pack(
                         anchor="w", padx=8, pady=8)
        for o in summary["orphans"]:
            tk.Label(oinner, text="%s  %s  (%s)"
                     % (o["kind"], o["constant"], o["name"]),
                     bg=SURFACE, fg=FG, font=("DejaVu Sans", 9)).pack(
                         anchor="w", padx=8, pady=1)

    def on_delete_orphans(self):
        pid = self.app.current_project_id
        if not pid:
            return
        orphans = deps.orphans(self.app.db, pid)
        if not orphans:
            self.app.toast("No orphaned entities", "info")
            return
        if not messagebox.askyesno(
                "Delete orphans",
                "Delete %d orphaned entities? Nothing references them, so "
                "nothing can break — but the rows are gone from the "
                "database (a pre-delete backup is created automatically)."
                % len(orphans), parent=self):
            return
        self.app.db.create_backup(pid, "Before deleting %d orphans" % len(orphans))
        n = 0
        for o in orphans:
            row = self.app.db.find_by_constant(o["kind"], o["constant"], pid)
            if row:
                self.app.db.delete_entity(o["kind"], row["id"])
                n += 1
        self.app.toast("Deleted %d orphan(s)" % n, "success")
        self.reload()
