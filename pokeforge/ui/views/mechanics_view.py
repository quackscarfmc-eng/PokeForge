# PokeForge — Mechanics Lab view (PF-020..025 UI)
#
# The visual battle-mechanics editor: pick an entity, compose its flow from
# the controlled operation library (select target, deal damage, stat change,
# inflict status, weather/terrain, recoil, multi-hit, conditions, switch,
# custom script/C hook), validate, preview the generated battle script,
# and apply — transactionally, like every other modification.

from __future__ import annotations

import json
import os
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Dict, List, Optional

from ...services import mechanics
from ..theme import BG, BORDER, FG, MUTED, PRIMARY, SURFACE, SURFACE_2
from ..widgets import CodePreview, PageHeader, empty_state

KIND_TABS = [
    ("move_effect", "Move Effects (PF-020)"),
    ("ability", "Abilities (PF-021)"),
    ("status", "Statuses (PF-022)"),
    ("item", "Items (PF-023)"),
    ("condition", "Battle conditions (PF-025)"),
]


class MechanicsView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.kind = "move_effect"
        self.model: Dict[str, Any] = {"kind": "move_effect",
                                      "hit_graph": {"nodes": []}}
        self.current_constant = ""

        PageHeader(
            self, "Mechanics Lab",
            "Author custom battle behaviour visually: flows of controlled "
            "operations -> validated battle scripts -> your checkout, with a "
            "source preview and a C escape hatch for anything the model "
            "cannot express yet.",
            actions=[
                ttk.Button(self, text="Save model", style="Primary.TButton",
                           command=self.on_save),
                ttk.Button(self, text="Apply to checkout",
                           command=self.on_apply),
                ttk.Button(self, text="Preview source", command=self.refresh_preview),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        body.grid_columnconfigure(0, weight=3, uniform="m")
        body.grid_columnconfigure(1, weight=4, uniform="m")
        body.grid_rowconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=0)

        # left: kind + entity + flow editor
        left = tk.Frame(body, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._build_left(left)

        # right: validation + source preview
        right = tk.Frame(body, bg=SURFACE, highlightthickness=1,
                         highlightbackground=BORDER)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._build_right(right)

        self.note = tk.Label(self, text="", bg=BG, fg=MUTED,
                             font=("DejaVu Sans", 8), justify="left",
                             anchor="w")
        self.note.pack(fill="x", padx=28, pady=(0, 8))
        self._reload_entities()

    # ------------------------------------------------------------------
    def _build_left(self, parent):
        pad = {"padx": 12, "pady": 6}
        top = tk.Frame(parent, bg=SURFACE)
        top.pack(fill="x", **pad)
        tk.Label(top, text="Behaviour kind", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
        self.kind_var = tk.StringVar(value=KIND_TABS[0][1])
        combo = ttk.Combobox(top, textvariable=self.kind_var, state="readonly",
                             values=[label for _, label in KIND_TABS], width=34)
        combo.pack(fill="x", pady=(2, 6))
        combo.bind("<<ComboboxSelected>>", self._on_kind_changed)

        tk.Label(top, text="Entity constant", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
        self.entity_var = tk.StringVar()
        self.entity_combo = ttk.Combobox(top, textvariable=self.entity_var,
                                         state="readonly", width=34)
        self.entity_combo.pack(fill="x", pady=(2, 6))
        self.entity_combo.bind("<<ComboboxSelected>>", self._load_entity)

        # flow steps list
        mid = tk.Frame(parent, bg=SURFACE)
        mid.pack(fill="both", expand=True, **pad)
        tk.Label(mid, text="Flow steps", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
        self.steps_frame = tk.Frame(mid, bg=SURFACE_2, highlightthickness=1,
                                    highlightbackground=BORDER)
        self.steps_frame.pack(fill="both", expand=True, pady=(4, 4))
        btns = tk.Frame(parent, bg=SURFACE)
        btns.pack(fill="x", padx=12, pady=(0, 8))
        for label, cmd in (("Add step", self.on_add_step),
                           ("Remove last", self.on_remove_step),
                           ("Clear flow", self.on_clear_flow)):
            ttk.Button(btns, text=label, command=cmd).pack(side="left",
                                                           padx=(0, 6))

    def _build_right(self, parent):
        pad = {"padx": 12, "pady": 6}
        val = tk.Frame(parent, bg=SURFACE)
        val.pack(fill="x", **pad)
        tk.Label(val, text="Validation", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
        self.validation_label = tk.Label(val, text="—", bg=SURFACE, fg=FG,
                                         font=("DejaVu Sans", 8),
                                         justify="left", anchor="w", wraplength=480)
        self.validation_label.pack(fill="x", pady=(2, 6))
        prev = tk.Frame(parent, bg=SURFACE)
        prev.pack(fill="both", expand=True, **pad)
        tk.Label(prev, text="Generated battle script (preview)", bg=SURFACE,
                 fg=MUTED, font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
        self.preview = CodePreview(prev)
        self.preview.pack(fill="both", expand=True, pady=(4, 4))
        self.cnotes = tk.Label(prev, text="", bg=SURFACE, fg=MUTED,
                               font=("DejaVu Sans", 7), justify="left",
                               anchor="w", wraplength=500)
        self.cnotes.pack(fill="x", pady=(2, 4))

    # ------------------------------------------------------------------
    def _graph_key(self) -> str:
        return {"move_effect": "hit_graph", "ability": "__triggers__",
                "status": "tick_graph", "item": "graph",
                "condition": "tick_graph"}[self.kind]

    def _reload_entities(self):
        pid = self.app.current_project_id
        if not pid:
            return
        kind_entity = {"move_effect": "moves", "ability": "abilities",
                       "status": "statuses", "item": "items",
                       "condition": "moves"}[self.kind]
        rows = self.app.db.list_entities(kind_entity, pid)
        self.entity_combo["values"] = [r["constant_name"] for r in rows]
        self._refresh_steps()

    def _on_kind_changed(self, _e=None):
        idx = [label for _, label in KIND_TABS].index(self.kind_var.get())
        self.kind = KIND_TABS[idx][0]
        self.model = {"kind": self.kind}
        if self.kind == "ability":
            self.model = {"kind": "ability",
                         "triggers": [{"event": "on_switch_in",
                                       "graph": {"nodes": []}}]}
        elif self.kind in ("status", "condition"):
            key = self._graph_key()
            self.model = {"kind": self.kind, key: {"nodes": []}}
            if self.kind == "status":
                self.model["properties"] = {"duration_type": "turns",
                                             "duration_turns": 3,
                                             "dot_type": "no_dot",
                                             "tick_timing": "end_of_turn"}
            else:
                self.model["properties"] = {"duration_turns": 5}
        else:
            self.model = {"kind": self.kind, self._graph_key(): {"nodes": []}}
        self._reload_entities()

    def _load_entity(self, _e=None):
        pid = self.app.current_project_id
        constant = self.entity_var.get()
        self.current_constant = constant
        if not pid or not constant:
            return
        stored = self.app.db.find_mechanic(pid, self.kind, constant)
        if stored:
            self.model = stored["graph"]
        else:
            self._on_kind_changed()
        self._refresh_steps()

    # -- flow editing ----------------------------------------------------
    def _flow_nodes(self) -> List[Dict[str, Any]]:
        if self.kind == "ability":
            return self.model["triggers"][0].get("graph", {}).get("nodes", [])
        return self.model.get(self._graph_key(), {}).get("nodes", [])

    def _set_flow_nodes(self, nodes: List[Dict[str, Any]]) -> None:
        graph = {"nodes": nodes}
        if nodes:
            graph["nodes"][0]["entry"] = True
        if self.kind == "ability":
            self.model["triggers"][0]["graph"] = graph
        else:
            self.model[self._graph_key()] = graph

    def on_add_step(self):
        if not self.current_constant:
            messagebox.showinfo("Pick an entity first",
                                "Choose the move / ability / status / item "
                                "this behaviour belongs to.", parent=self)
            return
        ops = mechanics.op_catalog(self.kind)
        win = tk.Toplevel(self)
        win.title("Add a step")
        win.configure(bg=SURFACE)
        win.transient(self.winfo_toplevel())
        tk.Label(win, text="Operation", bg=SURFACE, fg=MUTED).pack(padx=12,
                                                                   pady=(10, 2))
        var = tk.StringVar(value=ops[0]["id"])
        desc = tk.Label(win, text=ops[0]["description"], bg=SURFACE, fg=FG,
                        wraplength=360, justify="left")
        desc.pack(padx=12, pady=(2, 8))
        listbox = tk.Listbox(win, bg=SURFACE_2, fg=FG, selectbackground=PRIMARY,
                             highlightthickness=0, width=42)
        for op in ops:
            listbox.insert("end", "%s — %s" % (op["id"], op["label"]))
        listbox.pack(padx=12, fill="both", expand=True)

        def on_select(_e=None):
            idx = listbox.curselection()
            if not idx:
                return
            var.set(ops[idx[0]]["id"])
            desc.configure(text=ops[idx[0]]["description"])

        def on_add():
            op = next(o for o in ops if o["id"] == var.get())
            node = {"id": "n%d" % (len(self._flow_nodes()) + 1), "op": op["id"],
                    "params": {}}
            for pname, pdef in op["params"].items():
                node["params"][pname] = pdef.get("default")
            nodes = self._flow_nodes()
            if nodes:
                nodes[-1]["next"] = node["id"]
            nodes.append(node)
            self._set_flow_nodes(nodes)
            self._refresh_steps()
            win.destroy()

        listbox.bind("<Double-Button-1>", lambda e: on_add())
        listbox.bind("<<ListboxSelect>>", on_select)
        ttk.Button(win, text="Add step", style="Primary.TButton",
                   command=on_add).pack(pady=(6, 12))
        win.update_idletasks()
        win.geometry("+%d+%d" % (self.winfo_rootx() + 200,
                                self.winfo_rooty() + 150))

    def on_remove_step(self):
        nodes = self._flow_nodes()
        if not nodes:
            return
        nodes = nodes[:-1]
        if nodes:
            nodes[-1].pop("next", None)
        self._set_flow_nodes(nodes)
        self._refresh_steps()

    def on_clear_flow(self):
        self._set_flow_nodes([])
        self._refresh_steps()

    # -- rendering -------------------------------------------------------
    def _refresh_steps(self):
        for w in self.steps_frame.winfo_children():
            w.destroy()
        nodes = self._flow_nodes()
        if not nodes:
            empty_state(self.steps_frame, "No steps yet",
                        "Add flow steps from the controlled operation "
                        "library. Unknown anchors, unsupported combinations "
                        "and invalid parameters are rejected before anything "
                        "reaches your checkout.")
            return
        for i, node in enumerate(nodes):
            row = tk.Frame(self.steps_frame, bg=SURFACE_2)
            row.pack(fill="x", padx=6, pady=3)
            num = tk.Label(row, text=str(i + 1), bg=SURFACE_2, fg=PRIMARY,
                           font=("DejaVu Sans", 10, "bold"), width=3)
            num.pack(side="left")
            op = mechanics.OPS.get(node.get("op"), {})
            txt = op.get("label", node.get("op", "?"))
            params = ", ".join("%s=%s" % (k, v) for k, v in
                               (node.get("params") or {}).items() if v not in
                               (None, ""))
            if params:
                txt += "  (%s)" % params
            tk.Label(row, text=txt, bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 9), anchor="w").pack(side="left",
                                                              fill="x",
                                                              expand=True)
            if node.get("entry"):
                tk.Label(row, text="entry", bg=PRIMARY, fg="#ffffff",
                         font=("DejaVu Sans", 6, "bold"), padx=4).pack(
                             side="right", padx=4)

    def refresh_preview(self):
        pid = self.app.current_project_id
        if not pid or not self.current_constant:
            self.preview.set_text("// pick an entity to preview its script")
            return
        try:
            text = mechanics.preview_script(self.app.db, pid, self.kind,
                                            self.current_constant, self.model)
        except Exception as e:
            text = "// preview failed: %s" % e
        self.preview.set_text(text)
        issues = mechanics.validate_model(self.model, self.kind)
        blocking = [i for i in issues if i.startswith("ERROR:")]
        color = "#ef4444" if blocking else ("#f59e0b" if issues else "#22c55e")
        state = ("%d blocking issue(s), %d warning(s)" % (len(blocking),
                 len(issues) - len(blocking))) if issues else "model is valid"
        self.validation_label.configure(
            text=state + (("\n" + "\n".join(issues[:5])) if issues else ""),
            fg=color)
        self.cnotes.configure(text=mechanics.c_hook_notes(
            {"kind": self.kind, "entity_constant": self.current_constant}))

    _preview_after = None

    def on_show(self):
        # called when the view becomes visible
        self._reload_entities()
        if self._preview_after:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(150, self.refresh_preview)

    # -- persistence -----------------------------------------------------
    def on_save(self):
        pid = self.app.current_project_id
        if not pid or not self.current_constant:
            messagebox.showinfo("Pick an entity first", parent=self)
            return
        try:
            row = mechanics.save_mechanic(self.app.db, pid, self.kind,
                                         self.current_constant, self.model)
        except mechanics.MechanicError as e:
            messagebox.showerror("Model rejected", str(e), parent=self)
            return
        self.app.toast("Saved %s model for %s" % (self.kind,
                                                  self.current_constant),
                       "success")
        self.refresh_preview()

    def on_apply(self):
        pid = self.app.current_project_id
        if not pid:
            return
        self.on_save()
        result = mechanics.apply_all_mechanics(self.app.db, pid)
        if result.get("ok"):
            files = ", ".join(f["path"] for f in result.get("files", []))
            self.app.toast("Mechanics applied (%s)" % (files or "no changes"),
                           "success")
        else:
            self.app.toast(result.get("error") or
                           "Apply failed — the checkout is unchanged", "error")
