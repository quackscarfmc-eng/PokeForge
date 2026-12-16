# PokeForge — Project Compare & Migrate view (PF-030)
#
# Side-by-side comparison of two projects (which constants differ, which
# exist only on one side), a dry-run migration plan and its audited
# execution.

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Dict, List

from ...services import project_tools
from ..theme import BG, FG, MUTED
from ..widgets import CodePreview, PageHeader


class CompareView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app

        PageHeader(
            self, "Compare & Migrate",
            "Diff two projects table by table, then migrate content from "
            "one to the other with id remapping, conflict handling and a "
            "dry-run preview. The destination checkout is never touched — "
            "apply migrated content with the normal plan flow.",
            actions=[
                ttk.Button(self, text="Compare", style="Primary.TButton",
                           command=self.on_compare),
                ttk.Button(self, text="Dry-run migration...",
                           command=self.on_dry_run),
                ttk.Button(self, text="Migrate now...",
                           command=self.on_migrate),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        pick = tk.Frame(self, bg=BG)
        pick.pack(fill="x", padx=24)
        projects = self.app.db.list_projects()
        names = [p["name"] for p in projects]
        tk.Label(pick, text="A (source):", bg=BG, fg=MUTED).pack(side="left")
        self.a_var = tk.StringVar(value=names[0] if names else "")
        ttk.Combobox(pick, textvariable=self.a_var, values=names,
                     state="readonly", width=24).pack(side="left", padx=(4, 14))
        tk.Label(pick, text="B (destination):", bg=BG, fg=MUTED).pack(side="left")
        self.b_var = tk.StringVar(value=names[1] if len(names) > 1 else
                                  (names[0] if names else ""))
        ttk.Combobox(pick, textvariable=self.b_var, values=names,
                     state="readonly", width=24).pack(side="left", padx=4)
        tk.Label(pick, text="conflict:", bg=BG, fg=MUTED).pack(side="left",
                                                               padx=(14, 0))
        self.conflict_var = tk.StringVar(value="skip")
        ttk.Combobox(pick, textvariable=self.conflict_var, state="readonly",
                     values=("skip", "rename"), width=8).pack(side="left",
                                                               padx=4)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=(10, 16))
        self.report = CodePreview(body, height=28)
        self.report.pack(fill="both", expand=True)
        self.report.set_text("// pick two projects and press Compare")

    def on_show(self):
        pass

    def _ids(self):
        by_name = {p["name"]: p["id"] for p in self.app.db.list_projects()}
        return by_name.get(self.a_var.get()), by_name.get(self.b_var.get())

    def on_compare(self):
        a, b = self._ids()
        if not a or not b or a == b:
            self.report.set_text("// pick two DIFFERENT projects")
            return
        rep = project_tools.compare_projects(self.app.db, a, b)
        self.report.set_text("\n".join(
            project_tools.compare_summary_lines(rep)))
        self.app.toast("Comparison ready", "success")

    def on_dry_run(self):
        a, b = self._ids()
        if not a or not b or a == b:
            self.report.set_text("// pick two DIFFERENT projects")
            return
        plan = project_tools.migration_report(self.app.db, a, b,
                                              on_conflict=self.conflict_var.get())
        lines = ["DRY RUN — nothing is copied.",
                 "  copy: %(copy)d   renamed: %(copy-renamed)d   skipped: %(skip)d"
                 % plan["counts"], ""]
        for e in plan["plan"]:
            lines.append("  %-10s %-9s %s%s" % (
                e["kind"], e["action"], e["constant"],
                (" -> " + e["new_constant"]) if e.get("new_constant") else ""))
        self.report.set_text("\n".join(lines))

    def on_migrate(self):
        a, b = self._ids()
        if not a or not b or a == b:
            self.report.set_text("// pick two DIFFERENT projects")
            return
        plan = project_tools.migration_report(self.app.db, a, b,
                                              on_conflict=self.conflict_var.get())
        n_copy = plan["counts"]["copy"] + plan["counts"]["copy-renamed"]
        n_skip = plan["counts"]["skip"]
        if not messagebox.askyesno(
                "Migrate",
                "Copy %d entities from A to B (%d skipped on conflict)?\n\n"
                "Nothing is deleted; the destination checkout is NOT "
                "modified — apply the migrated content with the normal "
                "plan flow." % (n_copy, n_skip), parent=self):
            return
        result = project_tools.migrate_entities(
            self.app.db, a, b, on_conflict=self.conflict_var.get())
        self.app.toast("Migrated %d, skipped %d"
                       % (result["counts"].get("copied", 0),
                          result["counts"].get("skipped", 0)), "success")
        self.on_compare()
