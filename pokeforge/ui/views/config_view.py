# PokeForge — Config Center (roadmap F2.1)
#
# Searchable view over the expansion's include/config/*.h options:
#   * full-text filter across option names + descriptions,
#   * per-option value editor with the upstream default shown,
#   * curated presets (QoL pack, modern battle pack, classic feel),
#   * changes land as marker-wrapped #undef/#define override blocks in the
#     headers (reversible, survive rebuilds), with a rebuild prompt.

from __future__ import annotations

import os
import tkinter as tk
import tkinter.messagebox as tk_messagebox
from tkinter import ttk
from typing import Any, Dict, List

from ...services import config_center
from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE,
                     SURFACE_2, WARNING)
from ..widgets import PageHeader


class ConfigView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        project = app.project or {}
        self.base_path = project.get("base_path") or ""

        PageHeader(
            self, "Config Center",
            "The expansion's engine configuration (include/config/*.h) as "
            "searchable toggles - overrides are marker-wrapped and roll back "
            "cleanly. Rebuild after changing values.",
            actions=[
                ttk.Button(self, text="Re-index options", command=self.on_reindex),
                ttk.Button(self, text="Remove all overrides", command=self.on_clear),
                ttk.Button(self, text="Apply overrides", style="Primary.TButton",
                           command=self.on_apply),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        if not self.base_path:
            self._no_base_card()
            return

        # presets row
        presets = tk.Frame(self, bg=BG)
        presets.pack(fill="x", padx=24, pady=(0, 6))
        tk.Label(presets, text="Presets:", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(side="left")
        for name, preset in config_center.PRESETS.items():
            ttk.Button(presets, text=name,
                       command=lambda n=name: self.on_preset(n)).pack(
                side="left", padx=(6, 0))

        # search
        search = tk.Frame(self, bg=BG)
        search.pack(fill="x", padx=24, pady=(0, 6))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._render_rows())
        ttk.Entry(search, textvariable=self.search_var, width=44).pack(side="left")
        self.count_label = tk.Label(search, text="", bg=BG, fg=MUTED,
                                    font=("DejaVu Sans", 8))
        self.count_label.pack(side="left", padx=(8, 0))

        # table
        table_card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER)
        table_card.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        cols = ("header", "name", "value", "default")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.tree.heading("header", text="Config header")
        self.tree.heading("name", text="Option")
        self.tree.heading("value", text="PokeForge value")
        self.tree.heading("default", text="Upstream default")
        self.tree.column("header", width=210, anchor="w")
        self.tree.column("name", width=280, anchor="w")
        self.tree.column("value", width=130, anchor="w")
        self.tree.column("default", width=130, anchor="w")
        ysb = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        ysb.pack(side="right", fill="y", pady=6)
        self.tree.tag_configure("changed", foreground=WARNING)
        self.tree.tag_configure("conditional", foreground="#94a3b8")
        self.tree.tag_configure("unsupported", foreground="#64748b")
        self.tree.bind("<Double-Button-1>", self._on_edit)

        self._refresh_data()

    # ------------------------------------------------------------------ data

    def _no_base_card(self):
        card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        tk.Label(card, text="No expansion checkout bound", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w", padx=16,
                                                        pady=(16, 4))
        tk.Label(card, text="Bind a pokeemerald-expansion checkout in Settings "
                            "to edit its engine configuration.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9),
                 wraplength=560, justify="left").pack(anchor="w", padx=16,
                                                      pady=(0, 16))

    def _refresh_data(self):
        if not self.base_path:
            return
        if not self.app.db.list_config_options(self.app.current_project_id):
            config_center.refresh_options(self.app.db, self.app.current_project_id,
                                          self.base_path)
        self.options = self.app.db.list_config_options(self.app.current_project_id)
        self.values = {v["name"]: v["value"]
                       for v in self.app.db.list_config_values(self.app.current_project_id)}
        self._render_rows()

    def _render_rows(self):
        if not hasattr(self, "tree"):
            return
        for iid in self.tree.get_children(""):
            self.tree.delete(iid)
        q = self.search_var.get().strip().lower()
        shown = 0
        for o in self.options:
            name = o["name"]
            if q and q not in name.lower() and q not in (o.get("description") or "").lower():
                continue
            changed = name in self.values
            tags = []
            if o.get("unsupported"):
                tags.append("unsupported")
                display_name = "%s  (unsupported: %s)" % (
                    name, o.get("unsupported_reason") or "not editable here")
            elif o.get("is_conditional"):
                tags.append("conditional")
                display_name = "%s  [%s]" % (name, o.get("condition") or "#if")
            else:
                display_name = name
            if changed:
                tags.append("changed")
            self.tree.insert("", "end", iid=str(o["id"]), tags=tuple(tags), values=(
                o["header"].replace("include/config/", "").replace(".h", ""),
                display_name,
                self.values.get(name, ""),
                o.get("default_value") or ""))
            shown += 1
        n_changed = len(self.values)
        n_unsup = sum(1 for o in self.options if o.get("unsupported"))
        n_cond = sum(1 for o in self.options if o.get("is_conditional")
                     and not o.get("unsupported"))
        self.count_label.configure(
            text=("%d options shown - %d with a PokeForge override - "
                   "%d conditional, %d unsupported (reported, never guessed)"
                   % (shown, n_changed, n_cond, n_unsup)))

    # ------------------------------------------------------------------ actions

    def _on_edit(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        option = next((o for o in self.options if str(o["id"]) == sel[0]), None)
        if not option:
            return
        if option.get("unsupported"):
            from tkinter import messagebox as mb
            mb.showinfo(
                "Unsupported construct",
                "%s cannot be edited safely by the Config Center:\n\n%s\n\n"
                "The parser deliberately does not guess these constructs "
                "(PF-017). Edit the header directly, then Refresh."
                % (option["name"], option.get("unsupported_reason") or ""),
                parent=self)
            return
        win = tk.Toplevel(self)
        win.title("Edit %s" % option["name"])
        win.configure(bg=SURFACE)
        win.transient(self)
        win.grab_set()
        wrap = tk.Frame(win, bg=SURFACE, padx=14, pady=12)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text=option["name"], bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w")
        tk.Label(wrap, text=option.get("description") or "No description in the header.",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8), wraplength=520,
                 justify="left").pack(anchor="w", pady=(2, 6))
        tk.Label(wrap, text="Upstream default: %s" % option.get("default_value"),
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9)).pack(anchor="w")
        var = tk.StringVar(value=self.values.get(option["name"],
                                                option.get("default_value") or ""))
        entry = ttk.Entry(wrap, textvariable=var, width=28)
        entry.pack(anchor="w", pady=8)
        ttk.Checkbutton(
            wrap, text="Use the upstream default (remove the override)",
            variable=tk.BooleanVar(value=False),
            command=lambda: var.set(option.get("default_value") or "")).pack(anchor="w")

        def save():
            value = var.get().strip()
            if not value:
                # remove this option's override, re-apply the rest
                if option["name"] in self.values:
                    del self.values[option["name"]]
                config_center.clear_values(self.app.db, self.app.current_project_id,
                                           self.base_path,
                                           headers=[option["header"]])
                header_of = {o["name"]: o["header"] for o in self.options}
                rest = [{"header": header_of.get(n, option["header"]),
                         "name": n, "value": v}
                        for n, v in self.values.items()]
                if rest:
                    result = config_center.apply_values(self.app.db,
                                                        self.app.current_project_id,
                                                        self.base_path, rest)
                    if not result.get("ok"):
                        self.app.toast("Config apply failed: %s"
                                       % result.get("error", ""), "error")
                        win.destroy()
                        return
            else:
                result = config_center.apply_values(
                    self.app.db, self.app.current_project_id, self.base_path,
                    [{"header": option["header"], "name": option["name"],
                      "value": value}])
                if not result.get("ok"):
                    self.app.toast("Config apply failed: %s"
                                   % result.get("error", ""), "error")
                    win.destroy()
                    return
                self.values[option["name"]] = value
            self._render_rows()
            win.destroy()
            self._prompt_rebuild()

        row = tk.Frame(wrap, bg=SURFACE)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Save", style="Primary.TButton",
                   command=save).pack(side="right")
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="right",
                                                                 padx=(0, 6))

    def _prompt_rebuild(self):
        if tk_messagebox.askyesno(
                "Rebuild needed",
                "Config overrides are written to the checkout headers. "
                "They take effect at the next build.\n\nRun the smart build "
                "now?", parent=self):
            self.app.show_view("safety", run_smart=True)

    def on_apply(self):
        result = config_center.apply_values(self.app.db,
                                            self.app.current_project_id,
                                            self.base_path)
        if not result.get("ok"):
            self.app.toast("Config apply failed: %s"
                           % result.get("error", ""), "error")
            return
        self.app.toast("Applied %d override(s) to %d header(s) (transactional)"
                       % (result.get("values", 0), len(result.get("files", []))),
                       "success")
        self._refresh_data()
        self._prompt_rebuild()

    def on_clear(self):
        if not tk_messagebox.askyesno(
                "Remove overrides",
                "Remove every config override for this project? The headers "
                "return to their upstream values.", parent=self):
            return
        result = config_center.clear_values(self.app.db,
                                             self.app.current_project_id,
                                             self.base_path)
        if not result.get("ok"):
            self.app.toast("Remove failed: %s" % result.get("error", ""),
                           "error")
            return
        self.app.toast("Removed overrides from %d header(s)"
                       % len(result.get("files", [])), "success")
        self._refresh_data()

    def on_preset(self, name):
        result = config_center.apply_preset(self.app.db,
                                            self.app.current_project_id,
                                            self.base_path, name)
        if result.get("ok"):
            self.app.toast("Preset '%s' applied" % name, "success")
            self._refresh_data()
            self._prompt_rebuild()
        else:
            self.app.toast("Preset failed: %s" % result.get("reason"), "error")

    def on_reindex(self):
        counts = config_center.refresh_options(self.app.db,
                                               self.app.current_project_id,
                                               self.base_path)
        self.app.toast("Indexed %d option(s) across %d header(s)"
                       % (sum(counts.values()), len(counts)), "success")
        self._refresh_data()
