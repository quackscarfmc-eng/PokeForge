# PokeForge — Compatibility view (PF-102, §5.4)
#
# The feature-level capability matrix for the CURRENT checkout, generated
# from the same machine-readable manifests that gate every apply: four
# explicit states per feature with the exact missing-anchor explanation.
# A green overall profile never implies every editor can apply.

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List

from ...compat import matrix_for_checkout
from ..theme import BG, DANGER, FG, MUTED, SUCCESS, SURFACE_2, WARNING
from ..widgets import PageHeader, empty_state

_STATE_COLORS = {"supported": SUCCESS, "read_only": WARNING,
                 "unsupported": DANGER, "unknown": MUTED}
_STATE_LABELS = {"supported": "supported — write enabled",
                 "read_only": "read-only — inspect, never patch",
                 "unsupported": "unsupported — refuses with the reason",
                 "unknown": "unknown — not validated, never guessed"}


class CompatView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        PageHeader(
            self, "Compatibility",
            "What PokeForge can do with THIS engine revision, feature by "
            "feature — verified structurally (files, anchors, symbols) "
            "before any patch. The matrix and docs/compatibility.md are "
            "generated from the same manifests.",
            actions=[ttk.Button(self, text="Re-detect", command=self.reload)],
        ).pack(fill="x", padx=24, pady=(20, 8))
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self.reload()

    def on_show(self):
        self.reload()

    def reload(self):
        for w in self.body.winfo_children():
            w.destroy()
        project = self.app.project or {}
        base_path = project.get("base_path")
        if not base_path:
            empty_state(self.body, "No checkout bound",
                        "Bind a pokeemerald-expansion checkout to see its "
                        "capability matrix.")
            return

        entries: List[Dict[str, Any]] = matrix_for_checkout(base_path)
        profile = entries[0].get("profile") if entries else None
        counts = {state: sum(1 for e in entries if e["state"] == state)
                  for state in _STATE_LABELS}
        header = tk.Label(
            self.body, bg=BG, fg=FG, font=("DejaVu Sans", 10, "bold"),
            text="Profile: %s" % (profile or "UNRECOGNISED layout — PokeForge "
                                              "refuses to guess"))
        header.pack(anchor="w")

        columns = ("feature", "state", "explanation")
        tree = ttk.Treeview(self.body, columns=columns, show="headings",
                            height=16)
        tree.heading("feature", text="Feature")
        tree.heading("state", text="State")
        tree.heading("explanation", text="Why (missing anchors, notes)")
        tree.column("feature", width=180, anchor="w")
        tree.column("state", width=290, anchor="w")
        tree.column("explanation", width=520, anchor="w")
        for entry in entries:
            label = _STATE_LABELS.get(entry["state"], entry["state"])
            tree.insert("", "end", iid=entry["feature"],
                        values=(entry["feature"], label, entry["explanation"]),
                        tags=(entry["state"],))
        for state, color in _STATE_COLORS.items():
            tree.tag_configure(state, foreground=color)
        tree.pack(fill="both", expand=True, pady=(8, 6))

        legend = tk.Frame(self.body, bg=BG)
        legend.pack(fill="x")
        for state, count in counts.items():
            if not count:
                continue
            tk.Label(legend, text="%s: %d" % (state, count), bg=BG,
                     fg=_STATE_COLORS.get(state, FG),
                     font=("DejaVu Sans", 9, "bold")).pack(side="left", padx=6)
        tk.Label(self.body, bg=BG, fg=MUTED, wraplength=940, justify="left",
                 text="Apply and build gates enforce these exact states — "
                      "a feature that is not 'supported' is refused with "
                      "the missing anchor, never patched blindly. Add a "
                      "compatibility profile or migrate the checkout to "
                      "unlock more."
                 ).pack(anchor="w", pady=(8, 0))
