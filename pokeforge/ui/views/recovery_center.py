# PokeForge — Crash Recovery Centre (§11 must-have feature)
#
# The dashboard for everything the reliability layer found:
#   * unresolved transactions (crashed applies) + one-click recovery
#   * automatic recoveries awaiting acknowledgement (the report stays
#     visible until the user confirms it)
#   * quarantined transactions with the three-way recovery choice
#     (preserve current / restore original / reapply intended)
#   * external engine-source drift (files changed outside PokeForge)
#   * the full transaction journal history
#
# Nothing here is automatic: the user sees exactly what was recovered, from
# which transaction, and confirms it.

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Dict, List, Optional

from ...services import tx_recovery
from ..theme import BG, BORDER, DANGER, FG, MUTED, SUCCESS, SURFACE, SURFACE_2, WARNING
from ..widgets import PageHeader, empty_state, stat_pill


class RecoveryCenterView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        PageHeader(
            self, "Recovery Centre",
            "Every interrupted operation, resolved automatically where that "
            "is provably safe — and shown here until you acknowledge it. "
            "Nothing is ever deleted while it is unresolved.",
            actions=[
                ttk.Button(self, text="Scan & recover",
                           style="Primary.TButton",
                           command=self.on_scan),
                ttk.Button(self, text="Refresh", command=self.reload),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self.reload()

    def on_show(self):
        self.reload()

    # -- data ---------------------------------------------------------------

    def _pending(self) -> List[Dict[str, Any]]:
        pid = self.app.current_project_id
        if not pid:
            return []
        return tx_recovery.pending_recoveries(self.app.db, pid)

    # -- rendering ------------------------------------------------------------

    def reload(self):
        for w in self.body.winfo_children():
            w.destroy()
        if not self.app.current_project_id:
            empty_state(self.body, "No project selected", "")
            return
        project = self.app.project or {}
        pending = self._pending()

        stats = tk.Frame(self.body, bg=BG)
        stats.pack(fill="x", pady=(0, 10))
        quarantined = [p for p in pending if p.get("kind") == "quarantined"]
        needs_ack = [p for p in pending if p.get("kind") == "needs-ack"]
        unresolved = [p for p in pending if p.get("kind") == "unresolved"]
        stat_pill(stats, "unresolved", len(unresolved), "#F59E0B").pack(side="left", padx=(0, 6))
        stat_pill(stats, "needs acknowledgement", len(needs_ack), "#3B82F6").pack(side="left", padx=6)
        stat_pill(stats, "quarantined", len(quarantined), "#EF4444").pack(side="left", padx=6)

        self._drift_panel(project)
        self._pending_list(pending)
        self._history_panel()

    def _drift_panel(self, project: Dict[str, Any]):
        base_path = project.get("base_path")
        if not base_path:
            return
        from ...services import engine_lock
        drift = engine_lock.check_drift(self.app.db, project)
        if drift.get("ok") and not drift.get("changed"):
            return
        box = tk.Frame(self.body, bg=SURFACE_2, highlightthickness=1,
                       highlightbackground=DANGER)
        box.pack(fill="x", pady=(0, 10))
        tk.Label(box, text="Engine source changed outside PokeForge",
                 bg=SURFACE_2, fg=DANGER, font=("DejaVu Sans", 10, "bold")
                 ).pack(anchor="w", padx=12, pady=(10, 2))
        tk.Label(box, text="%s" % ", ".join(drift.get("changed") or []),
                 bg=SURFACE_2, fg=FG, wraplength=900, justify="left"
                 ).pack(anchor="w", padx=12, pady=(0, 10))
        tk.Label(box, text="Patches still verify every target hash before "
                           "they apply, so nothing is overwritten blindly. "
                           "Re-pin the engine after an intentional update "
                           "(Settings → engine migration).",
                 bg=SURFACE_2, fg=MUTED, wraplength=900, justify="left"
                 ).pack(anchor="w", padx=12, pady=(0, 10))

    def _pending_list(self, pending: List[Dict[str, Any]]):
        if not pending:
            tk.Label(self.body, text="All clear — no interrupted operations.",
                     bg=BG, fg=SUCCESS,
                     font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=6)
            return
        columns = ("transaction", "state", "kind", "label", "recovery notes")
        tree = ttk.Treeview(self.body, columns=columns, show="headings",
                            height=min(8, len(pending)))
        for col, text, width in (
                ("transaction", "Transaction", 150),
                ("state", "State", 110),
                ("kind", "Status", 150),
                ("label", "What it was doing", 260),
                ("recovery notes", "Recovery notes", 320)):
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor="w")
        for row in pending:
            tree.insert("", "end", iid=row["id"], values=(
                row["id"], row["state"], row.get("kind", ""),
                row.get("label", ""), row.get("recovery_notes") or ""))
            if row.get("kind") == "quarantined":
                tree.item(row["id"], tags=("quarantined",))
        tree.tag_configure("quarantined", background="#3a1d24")
        tree.pack(fill="x")
        tree.bind("<Double-1>", lambda e: self._on_select(tree))

        actions = tk.Frame(self.body, bg=BG)
        actions.pack(fill="x", pady=6)
        ttk.Button(actions, text="Acknowledge resolved",
                   command=lambda: self._ack(tree)).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Resolve conflicts...",
                   style="Primary.TButton",
                   command=lambda: self._resolve(tree)).pack(side="left")
        tk.Label(actions, text="double-click a row for details",
                 bg=BG, fg=MUTED).pack(side="left", padx=8)

    def _history_panel(self):
        pid = self.app.current_project_id
        rows = self.app.db.list_transactions(pid, limit=25)
        tk.Label(self.body, text="Transaction journal (latest 25)",
                 bg=BG, fg=FG, font=("DejaVu Sans", 10, "bold")
                 ).pack(anchor="w", pady=(12, 4))
        if not rows:
            tk.Label(self.body, text="No transactions recorded yet.",
                     bg=BG, fg=MUTED).pack(anchor="w")
            return
        columns = ("id", "state", "label", "files", "error")
        tree = ttk.Treeview(self.body, columns=columns, show="headings",
                            height=6)
        for col, text, width in (
                ("id", "Transaction", 150), ("state", "State", 110),
                ("label", "What it was doing", 300),
                ("files", "Files", 70), ("error", "Error", 320)):
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor="w")
        for row in rows:
            tree.insert("", "end", values=(
                row["id"], row["state"], row.get("label", ""),
                len(row.get("files") or []), (row.get("error") or "")[:120]))
        tree.pack(fill="both", expand=True)

    # -- actions ---------------------------------------------------------------

    def on_scan(self):
        project = self.app.project
        if not project or not project.get("base_path"):
            messagebox.showinfo("Recovery", "This project has no checkout.")
            return
        report = tx_recovery.recover_project(self.app.db, project)
        lines = report.summary_lines()
        if not lines:
            messagebox.showinfo(
                "Recovery", "No unresolved transactions. Everything is "
                "consistent.")
        else:
            messagebox.showinfo("Recovery report", "\n".join(lines))
        self.reload()

    def _selected(self, tree) -> Optional[Dict[str, Any]]:
        sel = tree.selection()
        if not sel:
            messagebox.showinfo("Recovery", "Select a transaction first.")
            return None
        return next((p for p in self._pending() if p["id"] == sel[0]), None)

    def _ack(self, tree):
        row = self._selected(tree)
        if not row:
            return
        tx_recovery.acknowledge(self.app.db, row["id"])
        self.reload()

    def _on_select(self, tree):
        row = self._selected(tree)
        if not row:
            return
        messagebox.showinfo(
            row["id"],
            "State: %s\nLabel: %s\n%s"
            % (row["state"], row.get("label", ""),
               row.get("recovery_notes") or ""))

    def _resolve(self, tree):
        row = self._selected(tree)
        if not row:
            return
        if row["state"] != "QUARANTINED":
            messagebox.showinfo(
                "Resolve conflicts",
                "Only quarantined transactions need manual resolution; this "
                "one is %s." % row["state"])
            return
        project = self.app.project or {}
        base_path = project.get("base_path")
        if not base_path:
            messagebox.showerror("Resolve conflicts",
                                 "The project has no checkout bound.")
            return
        from ...services import tx_journal
        tx_dir = tx_journal.tx_dir_for(base_path, row["id"])
        try:
            manifest = tx_journal.load_manifest(tx_dir)
        except tx_journal.JournalError as e:
            messagebox.showerror("Resolve conflicts",
                                 "The journal is unreadable: %s\n\nThe "
                                 "directory is preserved for manual repair "
                                 "at\n%s" % (e, tx_dir))
            return
        notes = (row.get("recovery_notes") or "")
        conflicts = [c for c in _conflict_paths(notes)]
        if not conflicts:
            conflicts = [op["path"] for op in manifest.get("operations", [])]

        dialog = tk.Toplevel(self)
        dialog.title("Resolve conflicts — %s" % row["id"])
        dialog.geometry("640x360")
        dialog.configure(bg=SURFACE)
        tk.Label(dialog, bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold"),
                 text="Three-way recovery").pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(dialog, bg=SURFACE, fg=MUTED, wraplength=600, justify="left",
                 text="For each file below, choose what the checkout should "
                      "contain. Files matching neither the recorded before "
                      "nor after hash were never overwritten automatically."
                 ).pack(anchor="w", padx=16)
        choices: Dict[str, tk.StringVar] = {}
        for path in conflicts:
            line = tk.Frame(dialog, bg=SURFACE)
            line.pack(fill="x", padx=16, pady=4)
            tk.Label(line, text=path, bg=SURFACE, fg=FG,
                     width=48, anchor="w").pack(side="left")
            var = tk.StringVar(value="restore-before")
            choices[path] = var
            ttk.Combobox(line, textvariable=var, state="readonly", width=18,
                         values=("keep-current", "restore-before",
                                 "reapply-after")).pack(side="left", padx=6)

        def apply_choices():
            results = []
            for path, var in choices.items():
                try:
                    out = tx_recovery.resolve_conflict(
                        self.app.db, base_path, tx_dir, path, var.get())
                    results.append("%s -> %s" % (path, out.get("action")))
                except Exception as e:  # noqa: BLE001 - surfaced to the user
                    results.append("%s -> ERROR %s" % (path, e))
            messagebox.showinfo("Conflict resolution", "\n".join(results))
            dialog.destroy()
            self.reload()

        bar = tk.Frame(dialog, bg=SURFACE)
        bar.pack(fill="x", pady=12)
        ttk.Button(bar, text="Apply", style="Primary.TButton",
                   command=apply_choices).pack(side="right", padx=16)
        ttk.Button(bar, text="Cancel",
                   command=dialog.destroy).pack(side="right")


def _conflict_paths(notes: str) -> List[str]:
    """Extract 'conflicts: a, b' paths from recovery notes."""
    if "conflicts:" not in notes:
        return []
    tail = notes.split("conflicts:", 1)[1]
    return [p.strip() for p in tail.split(",") if p.strip()]
