# PokeForge — generic entity list view framework
# Shared master-detail scaffold used by species/moves/types/abilities/items/
# statuses/encounters/trainers views.

from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk, filedialog
from typing import Any, Callable, Dict, List, Optional, Tuple

from ... import codegen
from ...db import camel_to_row, row_to_camel
from ...services import apply_engine
from ...services.apply_engine import PlanBlocked
from .. import theme
from ..theme import BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2, WARNING
from ..widgets import (CodePreview, ConfirmDialog, EditorDialog, Form, PageHeader,
                       PlanViewer, SearchEntry, Toast, TypeBadge, empty_state, stat_pill)


class EntityView(tk.Frame):
    """Master-detail CRUD view for one entity type.

    Subclasses configure:
      entity: str                     db entity key
      title/description: str
      columns: [(key, heading, width)]  row values for the list
      row_values(row) -> list         map decoded row to column values
      make_editor(parent, row, on_save) -> EditorDialog
      detail(parent, row)             right-hand preview card (override)
      extra_actions(parent) -> [widgets]
    """

    entity = ""
    title = ""
    description = ""
    columns: List[Tuple[str, str, int]] = []

    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.rows: List[Dict[str, Any]] = []
        self.filtered: List[Dict[str, Any]] = []
        self.selected_id: Optional[str] = None
        self.search_text = ""

        actions: List[tk.Widget] = [
            ttk.Button(self, text="+ New", style="Primary.TButton", command=self.on_new),
            ttk.Button(self, text="Import JSON...", command=self.on_import),
        ]
        actions += self.extra_actions() or []
        self.header = PageHeader(self, self.title, self.description, actions=actions)
        self.header.pack(fill="x", padx=24, pady=(20, 8))

        toolbar = tk.Frame(self, bg=BG)
        toolbar.pack(fill="x", padx=24)
        self.search = SearchEntry(toolbar, self._on_search)
        self.search.pack(side="left")
        tk.Label(toolbar, text="", bg=BG).pack(side="left", padx=4)

        split = tk.Frame(self, bg=BG)
        split.pack(fill="both", expand=True, padx=24, pady=(10, 16))
        split.grid_columnconfigure(0, weight=3)
        split.grid_columnconfigure(1, weight=2)
        split.grid_rowconfigure(0, weight=1)

        # master list
        list_card = theme.card(split)
        list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        list_card.grid_rowconfigure(0, weight=1)
        list_card.grid_columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(list_card, columns=[c[0] for c in self.columns],
                                 show="headings", selectmode="browse")
        for key, heading, width in self.columns:
            self.tree.heading(key, text=heading)
            self.tree.column(key, width=width, anchor="w")
        ysb = ttk.Scrollbar(list_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        ysb.grid(row=0, column=1, sticky="ns", pady=6)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-Button-1>", lambda e: self.on_edit())

        # detail pane
        self.detail_card = theme.card(split)
        self.detail_card.grid(row=0, column=1, sticky="nsew")
        self.detail_card.grid_rowconfigure(0, weight=1)
        self.detail_card.grid_columnconfigure(0, weight=1)
        self.detail_frame = tk.Frame(self.detail_card, bg=SURFACE)
        self.detail_frame.grid(row=0, column=0, sticky="nsew")

        # action bar
        action_bar = tk.Frame(self, bg=BG)
        action_bar.pack(fill="x", padx=24, pady=(0, 18))
        ttk.Button(action_bar, text="Edit", command=self.on_edit).pack(side="left")
        ttk.Button(action_bar, text="Duplicate", command=self.on_duplicate).pack(side="left", padx=(6, 0))
        ttk.Button(action_bar, text="Dry-run plan...", command=self.on_plan).pack(side="left", padx=(6, 0))
        ttk.Button(action_bar, text="View code", command=self.on_view_code).pack(side="left", padx=(6, 0))
        ttk.Button(action_bar, text="Delete", style="Danger.TButton",
                   command=self.on_delete).pack(side="right")

        self.refresh()

    # ------------------------------------------------------------------

    def extra_actions(self) -> List[tk.Widget]:
        return []

    def project_id(self) -> str:
        return self.app.current_project_id

    def refresh(self):
        self.rows = self.app.db.list_entities(self.entity, self.project_id())
        self._apply_filter()
        self.app._refresh_topbar()

    def _apply_filter(self):
        q = self.search_text.strip().lower()
        if q:
            self.filtered = [
                r for r in self.rows
                if q in json.dumps(r, default=str).lower()
            ]
        else:
            self.filtered = self.rows
        self._repopulate()

    def _on_search(self, text: str):
        self.search_text = text
        self._apply_filter()

    def _repopulate(self):
        self.tree.delete(*self.tree.get_children())
        for r in self.filtered:
            try:
                values = self.row_values(r)
            except Exception:
                values = ["?"] * len(self.columns)
            self.tree.insert("", "end", iid=r["id"], values=values)
        if self.selected_id in [r["id"] for r in self.filtered]:
            self.tree.selection_set(self.selected_id)
            self.tree.see(self.selected_id)
        else:
            self.selected_id = None
            self._render_detail(None)

    def row_values(self, row: Dict[str, Any]) -> List[str]:
        return [str(row.get(c[0], "")) for c in self.columns]

    # ------------------------------------------------------------------

    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if sel:
            self.selected_id = sel[0]
        self._render_detail(self.selected_row())

    def selected_row(self) -> Optional[Dict[str, Any]]:
        if not self.selected_id:
            return None
        for r in self.rows:
            if r["id"] == self.selected_id:
                return r
        return None

    def _render_detail(self, row: Optional[Dict[str, Any]]):
        for w in self.detail_frame.winfo_children():
            w.destroy()
        if row is None:
            tk.Label(self.detail_frame,
                     text="Select an item to preview",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9)).pack(expand=True)
            return
        wrap = tk.Frame(self.detail_frame, bg=SURFACE)
        wrap.pack(fill="both", expand=True, padx=14, pady=12)
        self.detail(wrap, row)

    def detail(self, parent: tk.Frame, row: Dict[str, Any]) -> None:
        constant = row.get("constant_name", "")
        name = row.get("name") or row.get("species_name") or row.get("trainer_name") or constant
        tk.Label(parent, text=name, bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        tk.Label(parent, text=constant, bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans Mono", 8)).pack(anchor="w", pady=(0, 8))
        desc = row.get("description")
        if desc:
            tk.Label(parent, text=desc, bg=SURFACE, fg=MUTED, wraplength=300,
                     justify="left", font=("DejaVu Sans", 9)).pack(anchor="w")

    # ------------------------------------------------------------------
    # CRUD actions
    # ------------------------------------------------------------------

    def default_data(self) -> Dict[str, Any]:
        return {}

    def on_new(self):
        data = self.default_data()
        self.open_editor(None, data)

    def on_edit(self):
        row = self.selected_row()
        if not row:
            self.app.toast("Select an item first", "warning")
            return
        self.open_editor(row, None)

    def open_editor(self, row: Optional[Dict[str, Any]], data: Optional[Dict[str, Any]]):
        dlg = self.make_editor(self, row, data)
        self.app.wait_window(dlg)
        if dlg.result is not None:
            self.refresh()

    def make_editor(self, parent, row, data) -> EditorDialog:
        raise NotImplementedError

    def editor_to_row(self, data: Dict[str, Any], existing: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """camelCase editor data -> snake_case row for db.create/update."""
        row = camel_to_row(self.entity, data)
        if self.entity == "species":
            row["learnset_moves"] = [
                {"level": m["level"], "move_constant": m["moveConstant"]}
                for m in data.get("learnsetMoves") or []
            ]
            row["evolutions"] = [
                {"method": e["method"], "param": e["param"], "target_species": e["targetSpecies"]}
                for e in data.get("evolutions") or []
            ]
        return row

    def save_entity(self, row_id: Optional[str], data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        db = self.app.db
        try:
            row = self.editor_to_row(data, None)
            if row_id:
                return db.update_entity(self.entity, row_id, row)
            # new entity: assign next id if not provided
            row = self._assign_ids(row)
            return db.create_entity(self.entity, self.project_id(), row)
        except Exception as e:
            self.app.toast("Save failed: %s" % e, "error")
            return None

    def _assign_ids(self, row: Dict[str, Any]) -> Dict[str, Any]:
        num_field = {
            "species": "species_id", "moves": "move_id", "types": "type_id",
            "abilities": "ability_id", "items": "item_id", "statuses": "status_id",
        }.get(self.entity)
        if num_field and not row.get(num_field):
            row[num_field] = self.app.db.next_id_for(self.entity, self.project_id())
        return row

    def on_duplicate(self):
        row = self.selected_row()
        if not row:
            self.app.toast("Select an item first", "warning")
            return
        db = self.app.db
        data = dict(row)
        data.pop("id", None)
        if "constant_name" in data:
            data["constant_name"] = data["constant_name"] + "_COPY"
        if "species_name" in data:
            data["species_name"] = data["species_name"] + " Copy"
        elif "name" in data:
            data["name"] = data["name"] + " Copy"
        data = self._assign_ids(data)
        if self.entity == "species":
            data["evolutions"] = []
        try:
            new_row = db.create_entity(self.entity, self.project_id(), data)
            if self.entity in ("species", "moves", "types", "abilities", "items", "statuses"):
                id_field = {"species": "species_id", "moves": "move_id", "types": "type_id",
                            "abilities": "ability_id", "items": "item_id",
                            "statuses": "status_id"}[self.entity]
                db.bump_next_id(self.entity, self.project_id(), new_row[id_field])
            self.app.toast("Duplicated", "success")
            self.refresh()
            self.selected_id = new_row["id"]
            self._repopulate()
        except Exception as e:
            self.app.toast("Duplicate failed: %s" % e, "error")

    def on_delete(self):
        row = self.selected_row()
        if not row:
            self.app.toast("Select an item first", "warning")
            return
        constant = row.get("constant_name") or row.get("trainer_name") or row.get("map_label") or ""
        ConfirmDialog(
            self, "Delete %s?" % constant,
            "This removes %s from the project database. Files already patched in your "
            "checkout are untouched (use a delete plan to remove them)." % constant,
            confirm_label="Delete", destructive=True,
            on_confirm=lambda: self._do_delete(row),
        )

    def _do_delete(self, row: Dict[str, Any]):
        try:
            if self.entity == "species":
                referrers = self.app.db.evolution_referrers(row["constant_name"])
                if referrers:
                    names = ", ".join(r["source_constant"] for r in referrers[:5])
                    self.app.toast(
                        "Cannot delete: %s evolve(s) into %s" % (names, row["constant_name"]),
                        "error")
                    return
            self.app.db.delete_entity(self.entity, row["id"])
            self.app.toast("Deleted %s" % row.get("constant_name", ""), "success")
            self.selected_id = None
            self.refresh()
        except Exception as e:
            self.app.toast("Delete failed: %s" % e, "error")

    # ------------------------------------------------------------------
    # Plan (dry-run) + code preview
    # ------------------------------------------------------------------

    def _camel_for_plan(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return row_to_camel(self.entity, row)

    def on_plan(self):
        row = self.selected_row()
        if not row:
            self.app.toast("Select an item first", "warning")
            return
        data = self._camel_for_plan(row)
        try:
            plan, plan_id = apply_engine.build_plan(
                self.app.db, self.project_id(), "edit", self.entity, entity_id=row["id"], data=data)
        except Exception as e:
            self.app.toast("Plan failed: %s" % e, "error")
            return

        def do_apply():
            try:
                result = apply_engine.apply_plan(self.app.db, plan_id, patch_files=True)
                n = len(result["files"])
                msg = "Plan applied — %d file(s) patched, backup created" % n
                if result["warnings"]:
                    msg += "\n" + "\n".join(result["warnings"][:3])
                self.app.toast(msg, "success" if not result["warnings"] else "warning")
                self.app._refresh_topbar()
            except PlanBlocked as e:
                self.app.toast(str(e), "error")
            except Exception as e:
                self.app.toast("Apply failed: %s" % e, "error")

        PlanViewer(self, plan, on_apply=do_apply)

    def generate_code_for(self, row: Dict[str, Any]) -> str:
        data = row_to_camel(self.entity, row)
        if self.entity == "species":
            return codegen.generate_species_code(
                data, row.get("learnset_moves") or [], row.get("evolutions") or [])
        if self.entity == "moves":
            return codegen.generate_move_code(data)
        if self.entity == "types":
            known = [t["constant_name"] for t in self.app.db.list_entities("types", self.project_id())]
            from ...constants import POKEMON_TYPES
            known += [t["constant"] for t in POKEMON_TYPES]
            return codegen.generate_type_code(data, known)
        if self.entity == "abilities":
            return codegen.generate_ability_code(data)
        if self.entity == "items":
            return codegen.generate_item_code(data)
        if self.entity == "statuses":
            return codegen.generate_status_code(data)
        return ""

    def on_view_code(self):
        row = self.selected_row()
        if not row:
            self.app.toast("Select an item first", "warning")
            return
        win = tk.Toplevel(self)
        win.title("Generated code — %s" % (row.get("constant_name") or ""))
        win.configure(bg=BG)
        win.geometry("820x600")
        win.transient(self.app)
        preview = CodePreview(win, self.generate_code_for(row), height=28)
        preview.pack(fill="both", expand=True, padx=12, pady=12)

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def on_import(self):
        path = filedialog.askopenfilename(
            parent=self, title="Import JSON",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception as e:
            self.app.toast("Could not read file: %s" % e, "error")
            return
        records = payload
        if isinstance(payload, dict):
            records = payload.get("data") or payload.get(self.entity) or []
        if not isinstance(records, list):
            self.app.toast("No records found in file", "error")
            return
        from ...services import exporter
        counters = {"imported": 0, "skipped": 0}
        if self.entity == "species":
            counters["imported"], counters["skipped"] = exporter._import_species_records(
                self.app.db, self.project_id(), records)
        elif self.entity == "moves":
            counters["imported"], counters["skipped"] = exporter._import_move_records(
                self.app.db, self.project_id(), records)
        elif self.entity in ("types", "abilities", "items", "statuses"):
            counters["imported"], counters["skipped"] = exporter._import_simple_records(
                self.app.db, self.project_id(), self.entity, records)
        elif self.entity == "encounters":
            counters["imported"], counters["skipped"] = exporter._import_encounter_records(
                self.app.db, self.project_id(), records)
        elif self.entity == "trainers":
            counters["imported"], counters["skipped"] = exporter._import_trainer_records(
                self.app.db, self.project_id(), records)
        self.app.toast("Imported %d, skipped %d" % (counters["imported"], counters["skipped"]),
                       "success" if counters["imported"] else "warning")
        self.refresh()


# ---------------------------------------------------------------------------
# Small generic editor dialog used by the simple entity types
# ---------------------------------------------------------------------------


class SimpleEditor(EditorDialog):
    """Declarative editor: fields is a list of dicts:
    {key, label, kind: entry|spin|combo|check|text, values?, from?, to?, default?}
    Data shape is camelCase (same as codegen)."""

    def __init__(self, parent, title: str, fields: List[Dict[str, Any]],
                 initial: Dict[str, Any], on_save: Callable[[Dict[str, Any]], None],
                 extra_widget: Optional[Callable[[tk.Frame], None]] = None):
        self.fields = fields
        self.initial = initial
        super().__init__(parent, title, on_save=on_save)
        self.form = Form(self.body, columns=2)
        self.form.pack(fill="x")
        self.vars: Dict[str, Any] = {}
        self.text_widgets: Dict[str, tk.Text] = {}
        for f in fields:
            key = f["key"]
            default = initial.get(key, f.get("default"))
            kind = f.get("kind", "entry")
            if kind in ("entry",):
                var = tk.StringVar(value=default if default is not None else "")
            elif kind == "spin":
                var = tk.IntVar(value=int(default if default is not None else f.get("from", 0)))
            elif kind == "check":
                var = tk.BooleanVar(value=bool(default))
            else:
                var = tk.StringVar(value=default if default is not None else (f["values"][0] if f.get("values") else ""))
            self.vars[key] = (var, kind)
            label = f["label"]
            if kind == "entry":
                self.form.add_entry(label, var, mono=f.get("mono", False), width=f.get("width", 24))
            elif kind == "spin":
                self.form.add_spin(label, var, from_=f.get("from", 0), to=f.get("to", 255))
            elif kind == "check":
                self.form.add_check(label, var)
            elif kind == "combo":
                self.form.add_combo(label, var, f.get("values", []),
                                    descriptions=f.get("descriptions"))
            elif kind == "text":
                holder = {"widget": None}
                def make(cell, key=key, default=default):
                    t = tk.Text(cell, height=f.get("height", 3), width=58, bg=SURFACE_2,
                                fg=FG, insertbackground=FG, relief="flat",
                                highlightthickness=1, highlightbackground=BORDER,
                                font=("DejaVu Sans", 9), wrap="word")
                    if default:
                        t.insert("1.0", str(default))
                    self.text_widgets[key] = t
                    return t
                self.form.add_widget(label, make)
        if extra_widget:
            box = theme.card(self.body)
            box.pack(fill="x", pady=(10, 0))
            inner = tk.Frame(box, bg=SURFACE)
            inner.pack(fill="x", padx=10, pady=8)
            extra_widget(inner)

    def collect(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, (var, kind) in self.vars.items():
            out[key] = var.get()
        for key, t in self.text_widgets.items():
            out[key] = t.get("1.0", "end").strip()
        return out
