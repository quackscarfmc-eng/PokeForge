# PokeForge — Trainers view (port of trainers-view.tsx + trainer party editor)

from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List, Optional

from ...constants import AI_FLAGS, AI_PRESETS, NATURES, POKEBALLS, TRAINER_CLASSES
from ...services import apply_engine
from ..theme import BG, FG, MUTED, PRIMARY, SURFACE, SURFACE_2, BORDER
from ..widgets import CodePreview, EditorDialog, Form, PlanViewer, PokeballIcon
from .entity import EntityView


def _attach_flag_tooltip(widget, text: str):
    """Hover tooltip describing what an AI flag does (F2.6)."""
    tip = {"win": None}

    def show(_ev):
        if tip["win"] is not None:
            return
        x = widget.winfo_rootx() + 10
        y = widget.winfo_rooty() + widget.winfo_height() + 2
        win = tk.Toplevel(widget)
        win.overrideredirect(True)
        win.geometry("+%d+%d" % (x, y))
        tk.Label(win, text=text, bg="#241d2e", fg=FG, font=("DejaVu Sans", 8),
                 padx=6, pady=3, wraplength=380, justify="left").pack()
        tip["win"] = win

    def hide(_ev):
        if tip["win"] is not None:
            try:
                tip["win"].destroy()
            except Exception:
                pass
            tip["win"] = None

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)


class PartyMemberDialog(tk.Toplevel):
    def __init__(self, parent, initial: Optional[Dict[str, Any]], species_options: List[str]):
        super().__init__(parent)
        self.title("Party member")
        self.configure(bg=SURFACE)
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.result = None
        i = initial or {}

        f = Form(self, columns=2)
        f.pack(fill="both", expand=True, padx=16, pady=14)
        self.vars = {
            "species_constant": tk.StringVar(value=i.get("species_constant") or species_options[0]),
            "level": tk.IntVar(value=int(i.get("level") or 50)),
            "iv": tk.IntVar(value=int(i.get("iv") or 0)),
            "ability_constant": tk.StringVar(value=i.get("ability_constant") or ""),
            "held_item_constant": tk.StringVar(value=i.get("held_item_constant") or ""),
            "gender": tk.StringVar(value=i.get("gender") or ""),
            "nature_constant": tk.StringVar(value=i.get("nature_constant") or "NATURE_HARDY"),
            "is_shiny": tk.BooleanVar(value=bool(i.get("is_shiny"))),
            "ball_constant": tk.StringVar(value=i.get("ball_constant") or ""),
        }
        f.add_combo("Species", self.vars["species_constant"], species_options)
        f.add_spin("Level", self.vars["level"], 1, 100)
        f.add_spin("IVs (0-31)", self.vars["iv"], 0, 31)
        f.add_combo("Nature", self.vars["nature_constant"], NATURES)
        f.add_entry("Ability (optional)", self.vars["ability_constant"], mono=True)
        f.add_entry("Held item (optional)", self.vars["held_item_constant"], mono=True)
        f.add_combo("Gender", self.vars["gender"], ["", "M", "F", "U"])
        f.add_combo("Ball", self.vars["ball_constant"], [""] + POKEBALLS)
        f.add_check("Shiny", self.vars["is_shiny"])

        tk.Label(self, text="Moves (up to 4, one per line)", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w", padx=16)
        self.moves_text = tk.Text(self, height=4, width=46, bg=SURFACE_2, fg=FG,
                                  insertbackground=FG, relief="flat", highlightthickness=1,
                                  highlightbackground=BORDER, font=("DejaVu Sans", 9))
        self.moves_text.pack(anchor="w", padx=16, fill="x")
        for m in (i.get("moves") or []):
            self.moves_text.insert("end", m + "\n")

        btns = tk.Frame(self, bg=SURFACE)
        btns.pack(fill="x", padx=16, pady=(10, 14))
        ttk.Button(btns, text="Save", style="Primary.TButton",
                   command=self._ok).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=(0, 8))

    def _ok(self):
        moves = [ln.strip() for ln in self.moves_text.get("1.0", "end").splitlines()
                 if ln.strip()]
        self.result = {
            "species_constant": self.vars["species_constant"].get(),
            "level": int(self.vars["level"].get()),
            "iv": int(self.vars["iv"].get()),
            "ability_constant": self.vars["ability_constant"].get() or None,
            "held_item_constant": self.vars["held_item_constant"].get() or None,
            "gender": self.vars["gender"].get() or None,
            "nature_constant": self.vars["nature_constant"].get(),
            "is_shiny": self.vars["is_shiny"].get(),
            "moves": moves[:4],
            "ball_constant": self.vars["ball_constant"].get() or None,
            "form_id": None,
        }
        self.destroy()


class TrainerEditor(EditorDialog):
    def __init__(self, parent, initial: Dict[str, Any], on_save, species_options):
        self.initial = initial
        self.species_options = species_options
        self.party: List[Dict[str, Any]] = [dict(p) for p in (initial.get("party") or [])]
        super().__init__(parent, "Trainer editor — %s" % initial.get("trainer_name", "New"),
                         on_save=on_save)
        self.geometry("720x640")

        form = Form(self.body, columns=2)
        form.pack(fill="x")
        self.vars = {
            "trainer_class": tk.StringVar(value=initial.get("trainer_class") or TRAINER_CLASSES[0]),
            "trainer_name": tk.StringVar(value=initial.get("trainer_name") or "Joey"),
            "rematch_num": tk.IntVar(value=int(initial.get("rematch_num") or 0)),
            "party_size": tk.IntVar(value=int(initial.get("party_size") or 1)),
            "double_battle": tk.BooleanVar(value=bool(initial.get("double_battle"))),
            "intro_text": initial.get("intro_text") or "",
            "defeat_text": initial.get("defeat_text") or "",
            "rematch_defeat_text": initial.get("rematch_defeat_text") or "",
            "ai_flags": list(initial.get("ai_flags") or ["AI_FLAG_CHECK_BAD_MOVE"]),
            "items": list(initial.get("items") or []),
        }
        form.add_combo("Trainer class", self.vars["trainer_class"], TRAINER_CLASSES)
        form.add_entry("Name", self.vars["trainer_name"])
        form.add_spin("Rematch #", self.vars["rematch_num"], 0, 10)
        form.add_spin("Party size", self.vars["party_size"], 1, 6)
        form.add_check("Double battle", self.vars["double_battle"])
        var_intro = tk.StringVar(value=self.vars["intro_text"])
        self.intro_text = form.add_text("Intro text", var_intro, height=2)
        var_defeat = tk.StringVar(value=self.vars["defeat_text"])
        self.defeat_text = form.add_text("Defeat text", var_defeat, height=2)
        var_rematch = tk.StringVar(value=self.vars["rematch_defeat_text"])
        self.rematch_text = form.add_text("Rematch defeat text", var_rematch, height=2)

        # AI flags (F2.6: validated presets + per-flag descriptions)
        tk.Label(self.body, text="AI flags", bg=BG, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(10, 2))
        preset_row = tk.Frame(self.body, bg=BG)
        preset_row.pack(anchor="w", pady=(0, 4))
        tk.Label(preset_row, text="Preset:", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(side="left")
        self.ai_preset_var = tk.StringVar()
        preset_combo = ttk.Combobox(
            preset_row, textvariable=self.ai_preset_var, state="readonly",
            width=18, values=[p["name"] for p in AI_PRESETS])
        preset_combo.pack(side="left", padx=(4, 8))

        def apply_preset(_event=None, combo=preset_combo):
            name = combo.get()
            for p in AI_PRESETS:
                if p["name"] != name:
                    continue
                for var, constant in self.ai_vars:
                    var.set(constant in p["flags"])
                return
        preset_combo.bind("<<ComboboxSelected>>", apply_preset)

        tk.Label(preset_row,
                 text="Hover a flag for what it does",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(side="left")
        self.ai_vars = []
        grid = tk.Frame(self.body, bg=BG)
        grid.pack(anchor="w")
        for n, flag in enumerate(AI_FLAGS):
            var = tk.BooleanVar(value=flag["constant"] in self.vars["ai_flags"])
            self.ai_vars.append((var, flag["constant"]))
            cb = ttk.Checkbutton(grid, text=flag["name"], variable=var)
            cb.grid(row=n // 3, column=n % 3, sticky="w", padx=(0, 16), pady=2)
            _attach_flag_tooltip(cb, flag["name"] + " - " + flag.get("description", ""))

        # items
        tk.Label(self.body, text="Items (one ITEM_* per line, max 4)", bg=BG, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(8, 2))
        self.items_text = tk.Text(self.body, height=3, width=52, bg=SURFACE_2, fg=FG,
                                  insertbackground=FG, relief="flat", highlightthickness=1,
                                  highlightbackground=BORDER, font=("DejaVu Sans", 9))
        self.items_text.pack(anchor="w")
        for it in self.vars["items"]:
            self.items_text.insert("end", it + "\n")

        # party
        party_card = tk.Frame(self.body, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER)
        party_card.pack(fill="both", expand=True, pady=(10, 0))
        bar = tk.Frame(party_card, bg=SURFACE)
        bar.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(bar, text="Party (%d/6)" % len(self.party), bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(side="left")
        ttk.Button(bar, text="+ Add Pokémon", style="Primary.TButton",
                   command=self._add_member).pack(side="right")
        ttk.Button(bar, text="Edit", command=self._edit_member).pack(side="right", padx=(0, 6))
        ttk.Button(bar, text="Remove", command=self._remove_member).pack(side="right", padx=(0, 6))
        cols = ("species", "level", "iv", "moves", "notes")
        self.party_tree = ttk.Treeview(party_card, columns=cols, show="headings", height=5)
        for col, w in [("species", 200), ("level", 50), ("iv", 40), ("moves", 210), ("notes", 110)]:
            self.party_tree.heading(col, text=col.capitalize())
            self.party_tree.column(col, width=w, anchor="w")
        self.party_tree.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self._refresh_party()

    def _refresh_party(self):
        self.party_tree.delete(*self.party_tree.get_children())
        for idx, p in enumerate(self.party):
            notes = []
            if p.get("is_shiny"):
                notes.append("shiny")
            if p.get("held_item_constant"):
                notes.append("item")
            self.party_tree.insert("", "end", iid=str(idx), values=(
                p["species_constant"], p["level"], p["iv"],
                ", ".join(m.replace("MOVE_", "") for m in (p.get("moves") or [])),
                " ".join(notes),
            ))

    def _add_member(self):
        if len(self.party) >= 6:
            return
        dlg = PartyMemberDialog(self, None, self.species_options)
        self.wait_window(dlg)
        if dlg.result:
            self.party.append(dlg.result)
            self._refresh_party()

    def _edit_member(self):
        sel = self.party_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        dlg = PartyMemberDialog(self, self.party[idx], self.species_options)
        self.wait_window(dlg)
        if dlg.result:
            self.party[idx] = dlg.result
            self._refresh_party()

    def _remove_member(self):
        sel = self.party_tree.selection()
        if sel:
            del self.party[int(sel[0])]
            self._refresh_party()

    def collect(self) -> Dict[str, Any]:
        ai_flags = [c for v, c in self.ai_vars if v.get()]
        items = [ln.strip() for ln in self.items_text.get("1.0", "end").splitlines()
                 if ln.strip()][:4]
        return {
            "trainer_class": self.vars["trainer_class"].get(),
            "trainer_name": self.vars["trainer_name"].get().strip(),
            "rematch_num": int(self.vars["rematch_num"].get()),
            "party_size": int(self.vars["party_size"].get()),
            "double_battle": self.vars["double_battle"].get(),
            "intro_text": self.intro_text.get("1.0", "end").strip(),
            "defeat_text": self.defeat_text.get("1.0", "end").strip(),
            "rematch_defeat_text": self.rematch_text.get("1.0", "end").strip(),
            "ai_flags": ai_flags or ["AI_FLAG_CHECK_BAD_MOVE"],
            "items": items,
            "party": self.party,
        }


class TrainersView(EntityView):
    entity = "trainers"
    title = "Trainers"
    description = ("Trainer definitions with full parties — AI flags, items, IVs, natures, "
                   "shininess. Generates and merges src/data/trainers.json.")
    columns = [
        ("trainer_class", "Class", 220),
        ("trainer_name", "Name", 140),
        ("party_count", "Party", 60),
        ("party_type", "Type", 80),
    ]

    def species_options(self):
        return (["SPECIES_POOCHYENA", "SPECIES_MIGHTYENA", "SPECIES_TORKOAL",
                 "SPECIES_MAGIKARP", "SPECIES_RALTS"] +
                [s["constant_name"] for s in
                 self.app.db.list_entities("species", self.project_id())])

    def row_values(self, row):
        return [
            row["trainer_class"], row["trainer_name"], len(row.get("party") or []),
            "Double" if row["double_battle"] else "Single",
        ]

    def default_data(self):
        return {
            "trainer_class": TRAINER_CLASSES[0], "trainer_name": "Joey",
            "intro_text": "", "defeat_text": "", "rematch_defeat_text": "",
            "rematch_num": 0, "party_size": 1,
            "ai_flags": ["AI_FLAG_CHECK_BAD_MOVE"], "double_battle": False,
            "items": [], "party": [],
        }

    def make_editor(self, parent, row, data):
        initial = dict(data or row or {})
        if row:
            initial = {
                "trainer_class": row["trainer_class"], "trainer_name": row["trainer_name"],
                "intro_text": row.get("intro_text"), "defeat_text": row.get("defeat_text"),
                "rematch_defeat_text": row.get("rematch_defeat_text"),
                "rematch_num": row["rematch_num"], "party_size": row["party_size"],
                "ai_flags": row.get("ai_flags") or [],
                "double_battle": bool(row["double_battle"]),
                "items": row.get("items") or [], "party": row.get("party") or [],
            }
        return TrainerEditor(parent, initial,
                             on_save=lambda d: self.save_entity(row["id"] if row else None, d),
                             species_options=self.species_options())

    def editor_to_row(self, data, existing):
        # camelCase -> snake columns (trainers share names mostly)
        row = {
            "trainer_class": data["trainer_class"],
            "trainer_name": data["trainer_name"],
            "intro_text": data.get("intro_text") or None,
            "defeat_text": data.get("defeat_text") or None,
            "rematch_defeat_text": data.get("rematch_defeat_text") or None,
            "rematch_num": int(data.get("rematch_num") or 0),
            "party_size": int(data.get("party_size") or max(1, len(data.get("party") or []))),
            "ai_flags": data.get("ai_flags") or ["AI_FLAG_CHECK_BAD_MOVE"],
            "double_battle": 1 if data.get("double_battle") else 0,
            "items": data.get("items") or [],
            "party": data.get("party") or [],
        }
        return row

    def detail(self, parent, row):
        tk.Label(parent, text=row["trainer_name"], bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 14, "bold")).pack(anchor="w")
        tk.Label(parent, text=row["trainer_class"], bg=SURFACE, fg=PRIMARY,
                 font=("DejaVu Sans Mono", 8)).pack(anchor="w", pady=(0, 6))
        for p in (row.get("party") or []):
            line = tk.Frame(parent, bg=SURFACE)
            line.pack(anchor="w", fill="x", pady=2)
            PokeballIcon(line, 14).pack(side="left", padx=(0, 6))
            txt = "%s Lv.%d" % (p["species_constant"].replace("SPECIES_", ""), p["level"])
            if p.get("is_shiny"):
                txt += " *"
            tk.Label(line, text=txt, bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 9)).pack(side="left")

    def extra_actions(self):
        return [ttk.Button(self, text="Generate trainers.json", command=self.on_generate)]

    def on_generate(self):
        from ... import codegen
        rows = self.app.db.list_entities("trainers", self.project_id())
        if not rows:
            self.app.toast("No trainers defined yet", "warning")
            return
        texts = []
        for t in rows:
            texts.append(codegen.generate_trainer_code({
                "trainerClass": t["trainer_class"], "trainerName": t["trainer_name"],
                "introText": t.get("intro_text"), "defeatText": t.get("defeat_text"),
                "rematchDefeatText": t.get("rematch_defeat_text"),
                "rematchNum": t["rematch_num"], "partySize": t["party_size"],
                "aiFlags": t.get("ai_flags") or [], "doubleBattle": bool(t["double_battle"]),
                "items": t.get("items") or [],
                "party": [
                    {"speciesConstant": p["species_constant"], "level": p["level"],
                     "iv": p["iv"], "abilityConstant": p.get("ability_constant"),
                     "heldItemConstant": p.get("held_item_constant"),
                     "gender": p.get("gender"), "natureConstant": p.get("nature_constant"),
                     "isShiny": bool(p.get("is_shiny")), "moves": p.get("moves") or [],
                     "ballConstant": p.get("ball_constant"), "formId": p.get("form_id")}
                    for p in (t.get("party") or [])
                ],
            }))
        win = tk.Toplevel(self)
        win.title("trainers.json")
        win.configure(bg=BG)
        win.geometry("800x600")
        CodePreview(win, "[\n" + ",\n".join(texts) + "\n]", height=28).pack(
            fill="both", expand=True, padx=12, pady=12)

    def on_plan(self):
        from ... import codegen
        rows = self.app.db.list_entities("trainers", self.project_id())
        if not rows:
            self.app.toast("No trainers defined yet", "warning")
            return
        try:
            plan = codegen.ChangePlan(
                mode="edit", entity_type="trainers", entity_constant="trainers",
                steps=[codegen.ChangeStep(
                    "src/data/trainers.json", "replace",
                    "Merge %d trainers into trainers.json" % len(rows), "medium", [])],
                warnings=[], errors=[], is_blocked=False,
                generated_code="[\n" + ",\n".join(
                    codegen.generate_trainer_code({
                        "trainerClass": t["trainer_class"], "trainerName": t["trainer_name"],
                        "introText": t.get("intro_text"), "defeatText": t.get("defeat_text"),
                        "rematchDefeatText": t.get("rematch_defeat_text"),
                        "rematchNum": t["rematch_num"], "partySize": t["party_size"],
                        "aiFlags": t.get("ai_flags") or [],
                        "doubleBattle": bool(t["double_battle"]),
                        "items": t.get("items") or [],
                        "party": [
                            {"speciesConstant": p["species_constant"], "level": p["level"],
                             "iv": p["iv"], "abilityConstant": p.get("ability_constant"),
                             "heldItemConstant": p.get("held_item_constant"),
                             "gender": p.get("gender"),
                             "natureConstant": p.get("nature_constant"),
                             "isShiny": bool(p.get("is_shiny")),
                             "moves": p.get("moves") or [],
                             "ballConstant": p.get("ball_constant"),
                             "formId": p.get("form_id")}
                            for p in (t.get("party") or [])
                        ],
                    }) for t in rows) + "\n]",
            )
            plan_id = self.app.db.save_plan(self.project_id(), plan)

            def do_apply():
                try:
                    result = apply_engine.apply_plan(self.app.db, plan_id, patch_files=True)
                    n = len(result["files"])
                    self.app.toast("Trainers applied — %d file(s) patched" % n, "success")
                except Exception as e:
                    self.app.toast("Apply failed: %s" % e, "error")

            PlanViewer(self, plan, on_apply=do_apply)
        except Exception as e:
            self.app.toast("Plan failed: %s" % e, "error")
