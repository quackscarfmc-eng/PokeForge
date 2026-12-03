# PokeForge — Export Center view (port of export-view.tsx) + import tools

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Any, Dict, List

from ...services import exporter
from ..theme import BG, BORDER, FG, MUTED, PRIMARY, SURFACE
from ..widgets import CodePreview, PageHeader, empty_state, stat_pill

STATS = [
    ("species", "Pokémon", "#EE8130"),
    ("moves", "Moves", "#C22E28"),
    ("types", "Types", "#6F35FC"),
    ("abilities", "Abilities", "#F7D02C"),
    ("items", "Items", "#7AC74C"),
    ("statuses", "Status", "#A33EA1"),
    ("encounters", "Encounters", "#3B82F6"),
    ("trainers", "Trainers", "#EC4899"),
]


class ExportView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.bundle = exporter.export_code_bundle(app.db, app.current_project_id)

        PageHeader(
            self, "Export Center",
            "Generate the C-header snippets and JSON to paste into your "
            "pokeemerald-expansion project.",
            actions=[
                ttk.Button(self, text="Export Export code bundle...", style="Primary.TButton",
                           command=self.on_export_code),
                ttk.Button(self, text="Export Export data bundle (JSON)...",
                           command=self.on_export_data),
                ttk.Button(self, text="Import Import...", command=self.on_import),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        stats = self.bundle["stats"]
        if any(v > 0 for v in stats.values()):
            grid = tk.Frame(self, bg=BG)
            grid.pack(fill="x", padx=24)
            for i in range(8):
                grid.grid_columnconfigure(i, weight=1, uniform="s")
            for i, (key, label, color) in enumerate(STATS):
                stat_pill(grid, label, stats.get(key, 0), color).grid(
                    row=0, column=i, sticky="nsew", padx=(0, 6))

        files = self.bundle["files"]
        if not files:
            empty_state(
                self, "Nothing to export yet",
                "Create some custom Pokémon, moves, types, abilities, items or status "
                "conditions — then come back here to export the code.",
            ).pack(fill="both", expand=True, padx=24, pady=20)
            return

        split = tk.Frame(self, bg=BG)
        split.pack(fill="both", expand=True, padx=24, pady=(12, 20))
        split.grid_columnconfigure(0, weight=2)
        split.grid_columnconfigure(1, weight=3)
        split.grid_rowconfigure(0, weight=1)

        # file list
        list_card = tk.Frame(split, bg=SURFACE, highlightthickness=1,
                             highlightbackground=BORDER)
        list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        list_card.grid_rowconfigure(1, weight=1)
        list_card.grid_columnconfigure(0, weight=1)
        tk.Label(list_card, text="Files (%d)" % len(files), bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).grid(row=0, column=0, sticky="w",
                                                        padx=12, pady=(10, 4))
        listbox = tk.Listbox(list_card, bg=SURFACE, fg=FG, selectbackground=PRIMARY,
                             selectforeground="#ffffff", relief="flat",
                             highlightthickness=0, font=("DejaVu Sans Mono", 8),
                             activestyle="none")
        listbox.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        for f in files:
            listbox.insert("end", os.path.basename(f["path"]))
        listbox.selection_set(0)

        # preview
        preview_card = tk.Frame(split, bg=SURFACE, highlightthickness=1,
                                highlightbackground=BORDER)
        preview_card.grid(row=0, column=1, sticky="nsew")
        preview_card.grid_rowconfigure(1, weight=1)
        preview_card.grid_columnconfigure(0, weight=1)
        self.file_title = tk.Label(preview_card, text=files[0]["path"], bg=SURFACE,
                                   fg=FG, font=("DejaVu Sans Mono", 9, "bold"))
        self.file_title.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 0))
        preview = CodePreview(preview_card, files[0]["content"], height=24)
        preview.grid(row=1, column=0, sticky="nsew", padx=12, pady=(8, 12))

        def on_select(_event=None):
            sel = listbox.curselection()
            if sel:
                f = files[sel[0]]
                self.file_title.configure(text=f["path"])
                preview.set_text(f["content"])

        listbox.bind("<<ListboxSelect>>", on_select)

    # ------------------------------------------------------------------

    def on_export_code(self):
        default = os.path.join(os.path.expanduser("~"),
                               "pokeforge-export-%s" % (self.app.project or {}).get("name", "")
                               .replace(" ", "_").lower() or "project")
        d = filedialog.askdirectory(parent=self, title="Choose export folder",
                                    initialdir=os.path.expanduser("~"))
        if not d:
            return
        out = exporter.write_code_bundle(self.bundle, d)
        self.app.toast("Code bundle exported to %s" % out, "success")

    def on_export_data(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Save data bundle",
            defaultextension=".json",
            filetypes=[("PokeForge bundle", "*.json")],
            initialfile="pokeforge-data-bundle.json")
        if not path:
            return
        bundle = exporter.export_data_bundle(self.app.db, self.app.current_project_id)
        with open(path, "w", encoding="utf-8") as f:
            f.write(__import__("json").dumps(bundle, indent=2))
        self.app.toast("Data bundle saved", "success")

    def on_import(self):
        win = tk.Toplevel(self)
        win.title("Import data")
        win.configure(bg=SURFACE)
        win.transient(self.app)
        win.grab_set()
        win.resizable(False, False)
        f = tk.Frame(win, bg=SURFACE, padx=18, pady=16)
        f.pack()

        tk.Label(f, text="Import into “%s”" % (self.app.project or {}).get("name", ""),
                 bg=SURFACE, fg=FG, font=("DejaVu Sans", 12, "bold")).pack(anchor="w")
        tk.Label(f, text="Choose a source. Existing entities with the same constant "
                         "name are skipped.", bg=SURFACE, fg=MUTED,
                 wraplength=380, justify="left", font=("DejaVu Sans", 9)).pack(
            anchor="w", pady=(4, 12))

        def btn(text, cmd):
            ttk.Button(f, text=text, command=lambda: [win.destroy(), cmd()]).pack(
                fill="x", pady=3)

        btn("From PokeForge data bundle (JSON)...", self._import_bundle)
        btn("From legacy web app custom.db (Prisma SQLite)...", self._import_legacy)
        btn("From raw records JSON (web /api/import shape)...", self._import_raw)
        ttk.Button(f, text="Cancel", command=win.destroy).pack(fill="x", pady=(8, 0))

    def _import_bundle(self):
        path = filedialog.askopenfilename(
            parent=self, title="Choose data bundle",
            filetypes=[("JSON files", "*.json")])
        if not path:
            return
        try:
            bundle = exporter.load_bundle_file(path)
            replace = messagebox.askyesnocancel(
                "Replace content?",
                "Yes = replace ALL current content with the bundle (backup created), "
                "No = merge (existing constants skipped).", parent=self)
            if replace is None:
                return
            counters = exporter.import_data_bundle(
                self.app.db, self.app.current_project_id, bundle, replace=replace)
            self.app.toast("Imported %s" % ", ".join(
                "%s: %d/%d" % (k, v[0], v[0] + v[1]) for k, v in counters.items()),
                "success")
            self.app.reload_view()
        except Exception as e:
            self.app.toast("Import failed: %s" % e, "error")

    def _import_legacy(self):
        path = filedialog.askopenfilename(
            parent=self, title="Choose legacy custom.db",
            filetypes=[("SQLite DB", "*.db *.sqlite"), ("All files", "*.*")])
        if not path:
            return
        try:
            counters = exporter.import_from_legacy_db(
                self.app.db, self.app.current_project_id, path)
            self.app.toast("Imported from legacy DB: %s" % ", ".join(
                "%s: %d" % (k, v[0]) for k, v in counters.items()), "success")
            self.app.reload_view()
        except Exception as e:
            self.app.toast("Legacy import failed: %s" % e, "error")

    def _import_raw(self):
        path = filedialog.askopenfilename(
            parent=self, title="Choose records JSON",
            filetypes=[("JSON files", "*.json")])
        if not path:
            return
        import json
        try:
            with open(path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if isinstance(payload, dict) and "data" in payload and "entityType" in payload:
                payload = {payload["entityType"]: payload["data"]}
            counters = {}
            if "species" in payload:
                counters["species"] = exporter._import_species_records(
                    self.app.db, self.app.current_project_id, payload["species"])
            if "moves" in payload:
                counters["moves"] = exporter._import_move_records(
                    self.app.db, self.app.current_project_id, payload["moves"])
            for entity in ("types", "abilities", "items", "statuses"):
                if entity in payload:
                    counters[entity] = exporter._import_simple_records(
                        self.app.db, self.app.current_project_id, entity, payload[entity])
            self.app.toast("Imported: %s" % ", ".join(
                "%s: %d" % (k, v[0]) for k, v in counters.items()) or "nothing", "success")
            self.app.reload_view()
        except Exception as e:
            self.app.toast("Import failed: %s" % e, "error")
