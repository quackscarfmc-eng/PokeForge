# PokeForge — Dashboard view (port of dashboard.tsx)

from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List

from ..theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2,
                     WARNING)
from ..widgets import PageHeader, PokeballIcon, stat_pill

CARDS = [
    {"id": "species", "label": "Pokémon", "color": "#EE8130"},
    {"id": "moves", "label": "Moves", "color": "#C22E28"},
    {"id": "types", "label": "Types", "color": "#6F35FC"},
    {"id": "abilities", "label": "Abilities", "color": "#F7D02C"},
    {"id": "items", "label": "Items", "color": "#7AC74C"},
    {"id": "statuses", "label": "Status", "color": "#A33EA1"},
    {"id": "encounters", "label": "Encounters", "color": "#3B82F6"},
    {"id": "trainers", "label": "Trainers", "color": "#EC4899"},
]

STEPS = [
    ("1", "Create", "Design your Pokémon, move, type, etc. with a structured form."),
    ("2", "Validate", "Run validation to catch errors (bad IDs, unknown types)."),
    ("3", "Dry-Run", "Generate a change plan: which files change & risk level."),
    ("4", "Apply", "Auto-backup, then patch your expansion checkout."),
    ("5", "Build", "Smart-build the ROM (real make): issues are auto-fixed "
               "until a playable .gba is produced."),
]


class DonutChart(tk.Canvas):
    def __init__(self, parent, width=280, height=200, **kw):
        super().__init__(parent, width=width, height=height, bg=SURFACE,
                         highlightthickness=0, **kw)
        self.w = width
        self.h = height

    def set_data(self, data: List[Dict[str, Any]]):
        self.delete("all")
        total = sum(d["value"] for d in data)
        cx, cy = self.w / 2 - 30, self.h / 2
        r_out, r_in = 78, 44
        if total == 0:
            self.create_text(cx, cy, text="No content", fill=MUTED,
                             font=("DejaVu Sans", 9))
            return
        start = 90.0
        for d in data:
            frac = d["value"] / total
            extent = -frac * 360
            self.create_arc(cx - r_out, cy - r_out, cx + r_out, cy + r_out,
                            start=start, extent=extent, style="pieslice",
                            fill=d["color"], outline=SURFACE, width=2)
            start += extent
        self.create_oval(cx - r_in, cy - r_in, cx + r_in, cy + r_in,
                         fill=SURFACE, outline=SURFACE)
        self.create_text(cx, cy - 8, text=str(total), fill=FG,
                         font=("DejaVu Sans", 16, "bold"))
        self.create_text(cx, cy + 10, text="items", fill=MUTED,
                         font=("DejaVu Sans", 8))
        # legend
        lx = self.w - 92
        ly = 18
        for d in data[:8]:
            self.create_rectangle(lx, ly, lx + 10, ly + 10, fill=d["color"],
                                  outline="")
            self.create_text(lx + 15, ly + 5, anchor="w", text="%s (%d)" % (d["name"], d["value"]),
                             fill=MUTED, font=("DejaVu Sans", 8))
            ly += 18


class BarChart(tk.Canvas):
    def __init__(self, parent, width=380, height=200, **kw):
        super().__init__(parent, width=width, height=height, bg=SURFACE,
                         highlightthickness=0, **kw)
        self.w = width
        self.h = height

    def set_data(self, data: List[Dict[str, Any]]):
        self.delete("all")
        if not data:
            return
        max_v = max(max(d["value"] for d in data), 1)
        n = len(data)
        gap = 14
        bar_w = (self.w - 24 - gap * (n - 1)) / n
        x = 12
        baseline = self.h - 26
        for d in data:
            h = (d["value"] / max_v) * (baseline - 16)
            self.create_rectangle(x, baseline - h, x + bar_w, baseline,
                                  fill=d["color"], outline="", width=0)
            label = d["name"]
            if len(label) > 6:
                label = label[:5] + "."
            self.create_text(x + bar_w / 2, baseline + 8, text=label,
                             fill=MUTED, font=("DejaVu Sans", 7))
            if d["value"]:
                self.create_text(x + bar_w / 2, baseline - h - 8,
                                 text=str(d["value"]), fill=FG,
                                 font=("DejaVu Sans", 7, "bold"))
            x += bar_w + gap


class DashboardView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        project = app.project
        PageHeader(self, project["name"] if project else "Dashboard",
                   (project.get("description") if project else None) or
                   "Overview of your custom Pokémon content and project safety."
                   ).pack(fill="x", padx=24, pady=(20, 12))

        # hero stat cards
        hero = tk.Frame(self, bg=BG)
        hero.pack(fill="x", padx=24)
        for i in range(8):
            hero.grid_columnconfigure(i, weight=1, uniform="cards")
        counts = app.db.project_counts(app.current_project_id) if app.current_project_id else {}
        self.cards = []
        for i, c in enumerate(CARDS):
            card = tk.Frame(hero, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER, cursor="hand2")
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 8), pady=4)
            tk.Frame(card, bg=c["color"], height=3).pack(fill="x")
            body = tk.Frame(card, bg=SURFACE)
            body.pack(fill="both", expand=True, padx=10, pady=(6, 10))
            tk.Label(body, text=str(counts.get(c["id"], 0)), bg=SURFACE, fg=c["color"],
                     font=("DejaVu Sans", 20, "bold")).pack(anchor="w")
            tk.Label(body, text=c["label"], bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            for wgt in (card, body):
                wgt.bind("<Button-1>", lambda e, vid=c["id"]: app.navigate(vid))

        # safety + last build
        row2 = tk.Frame(self, bg=BG)
        row2.pack(fill="x", padx=24, pady=(10, 0))
        row2.grid_columnconfigure(1, weight=2)
        row2.grid_columnconfigure(0, weight=1, uniform="r2")
        row2.grid_columnconfigure(2, weight=1, uniform="r2")

        safety_card = tk.Frame(row2, bg=SURFACE, highlightthickness=1,
                               highlightbackground=BORDER)
        safety_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(safety_card, text="Shield Safety Score", bg=SURFACE, fg=SUCCESS,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        tk.Label(safety_card, text="Backups + smart builds + content", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        total_custom = sum(counts.get(c["id"], 0) for c in CARDS)
        score = min(100, 40 + counts.get("backups", 0) * 5 +
                    counts.get("buildChecks", 0) * 3 + (20 if total_custom > 0 else 0))
        top = tk.Frame(safety_card, bg=SURFACE)
        top.pack(anchor="w", padx=12, pady=(6, 0))
        tk.Label(top, text=str(score), bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 26, "bold")).pack(side="left")
        tk.Label(top, text=" / 100", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(side="left", pady=(10, 0))
        bar_bg = tk.Frame(safety_card, bg=SURFACE_2, height=8)
        bar_bg.pack(fill="x", padx=12, pady=(6, 0))
        fill_color = SUCCESS if score >= 70 else WARNING if score >= 40 else DANGER
        bar = tk.Frame(bar_bg, bg=fill_color, height=8)
        bar.place(relwidth=score / 100.0, relheight=1.0)
        pills = tk.Frame(safety_card, bg=SURFACE)
        pills.pack(anchor="w", padx=12, pady=8)
        stat_pill(pills, "Backups", counts.get("backups", 0)).pack(side="left", padx=(0, 6))
        stat_pill(pills, "Smart builds", counts.get("buildChecks", 0)).pack(side="left")
        ttk.Button(safety_card, text="Open Safety Center ->",
                   command=lambda: app.navigate("safety")).pack(anchor="w", padx=12, pady=(0, 12))

        build_card = tk.Frame(row2, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER)
        build_card.grid(row=0, column=1, columnspan=2, sticky="nsew")
        self._build_build_card(build_card)

        # charts
        charts_data = [
            {"name": c["label"], "value": counts.get(c["id"], 0), "color": c["color"]}
            for c in CARDS if counts.get(c["id"], 0) > 0
        ]
        if charts_data:
            row3 = tk.Frame(self, bg=BG)
            row3.pack(fill="x", padx=24, pady=(10, 0))
            row3.grid_columnconfigure(0, weight=1, uniform="c")
            row3.grid_columnconfigure(1, weight=1, uniform="c")
            pie_card = tk.Frame(row3, bg=SURFACE, highlightthickness=1,
                                highlightbackground=BORDER)
            pie_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            tk.Label(pie_card, text="Content Distribution", bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12,
                                                            pady=(10, 0))
            donut_holder = tk.Frame(pie_card, bg=SURFACE)
            donut_holder.pack(padx=12, pady=(4, 12), anchor="w")
            donut = DonutChart(donut_holder)
            donut.pack(anchor="w")
            donut.set_data(charts_data)
            bar_card = tk.Frame(row3, bg=SURFACE, highlightthickness=1,
                                highlightbackground=BORDER)
            bar_card.grid(row=0, column=1, sticky="nsew")
            tk.Label(bar_card, text="Content by Category", bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12,
                                                            pady=(10, 0))
            bh = tk.Frame(bar_card, bg=SURFACE)
            bh.pack(padx=12, pady=(4, 12), anchor="w")
            bars = BarChart(bh)
            bars.pack(anchor="w")
            bars.set_data(charts_data)

        # activity
        self._activity_card()

        # how it works
        how = tk.Frame(self, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        how.pack(fill="x", padx=24, pady=(10, 0))
        tk.Label(how, text="How PokeForge works", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=14, pady=(10, 0))
        tk.Label(how, text="The safe workflow: Validate -> Dry-Run -> Review -> Apply -> Build",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=14)
        grid = tk.Frame(how, bg=SURFACE)
        grid.pack(fill="x", padx=14, pady=(6, 14))
        for i in range(5):
            grid.grid_columnconfigure(i, weight=1, uniform="how")
        for i, (n, t, d) in enumerate(STEPS):
            cell = tk.Frame(grid, bg=SURFACE_2, highlightthickness=1,
                            highlightbackground=BORDER)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0, 8))
            num = tk.Label(cell, text=n, bg=PRIMARY, fg="#fff", width=2,
                           font=("DejaVu Sans", 9, "bold"), padx=2)
            num.pack(anchor="w", padx=8, pady=(8, 2))
            tk.Label(cell, text=t, bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 9, "bold")).pack(anchor="w", padx=8)
            tk.Label(cell, text=d, bg=SURFACE_2, fg=MUTED, wraplength=150,
                     justify="left", font=("DejaVu Sans", 7)).pack(anchor="w", padx=8,
                                                                   pady=(2, 8))

        tk.Frame(self, bg=BG, height=24).pack()

    def _build_build_card(self, card):
        for w in card.winfo_children():
            w.destroy()
        checks = self.app.db.list_build_checks(self.app.current_project_id, limit=1) \
            if self.app.current_project_id else []
        last = checks[0] if checks else None
        icon = "OK" if (last and last["ok"]) else "X" if last else "o"
        color = SUCCESS if (last and last["ok"]) else DANGER if last else MUTED
        tk.Label(card, text="%s Last smart build" % icon, bg=SURFACE, fg=color,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        tk.Label(card, text=(last["created_at"][:19].replace("T", " ") if last
                             else "No builds run yet"),
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=12)
        if last:
            pills = tk.Frame(card, bg=SURFACE)
            pills.pack(anchor="w", padx=12, pady=(6, 0))
            stat_pill(pills, "Status", "PASS" if last["ok"] else "FAIL",
                      color if last["ok"] else DANGER).pack(side="left", padx=(0, 6))
            stat_pill(pills, "Errors", len(last["errors"])).pack(side="left", padx=(0, 6))
            stat_pill(pills, "Warnings", len(last["warnings"])).pack(side="left", padx=(0, 6))
            stat_pill(pills, "Duration", "%dms" % last["duration_ms"]).pack(side="left")
            if last["errors"]:
                box = tk.Frame(card, bg="#2a1414", highlightthickness=1,
                               highlightbackground="#5f2222")
                box.pack(fill="x", padx=12, pady=(6, 0))
                for e in last["errors"][:5]:
                    tk.Label(box, text="%s: %s" % (e.get("file", "?"), e.get("message", "")),
                             bg="#2a1414", fg="#fca5a5", anchor="w", justify="left",
                             wraplength=520, font=("DejaVu Sans Mono", 7)).pack(
                        anchor="w", padx=6, pady=1)
            ttk.Button(card, text="View full report ->",
                       command=lambda: self.app.navigate("safety")).pack(
                anchor="w", padx=12, pady=(8, 12))
        else:
            wrap = tk.Frame(card, bg=SURFACE)
            wrap.pack(fill="both", expand=True, padx=12, pady=8)
            PokeballIcon(wrap, 36).pack(pady=(4, 4))
            tk.Label(wrap, text="Smart-build the project into a playable ROM - "
                                "a real make that auto-fixes what it can.",
                     bg=SURFACE, fg=MUTED,
                     wraplength=420, font=("DejaVu Sans", 9)).pack()
            ttk.Button(wrap, text="Build ROM (smart build)", style="Primary.TButton",
                       command=lambda: self.app.show_view("safety",
                                                          run_smart=True)).pack(pady=(8, 8))

    def _activity_card(self):
        if not self.app.current_project_id:
            return
        card = tk.Frame(self, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="x", padx=24, pady=(10, 0))
        head = tk.Frame(card, bg=SURFACE)
        head.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(head, text="Recent Activity", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(side="left")
        # F4.2 undo: revert the most recent journalled entity operation
        ttk.Button(head, text="Undo last change",
                   command=self.on_undo_last).pack(side="right")
        tk.Label(card, text="Latest backups, smart builds and entity changes",
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", padx=14)
        list_box = tk.Frame(card, bg=SURFACE)
        list_box.pack(fill="x", padx=14, pady=(4, 12))
        backups = self.app.db.list_backups(self.app.current_project_id, limit=5)
        checks = self.app.db.list_build_checks(self.app.current_project_id, limit=5)
        items = ([("backup", b["label"], b["created_at"],
                   (("%s %s" % (b.get("entity_type"), b.get("entity_constant"))).strip()
                    if b.get("entity_type") else "Manual snapshot")) for b in backups] +
                 [("build", "Build passed" if c["ok"] else "Build failed", c["created_at"],
                   "%d errors · %dms" % (len(c["errors"]), c["duration_ms"])) for c in checks] +
                 [("edit", j["summary"] or j["action"], j["created_at"],
                   "%s %s" % (j["action"], j.get("entity_constant") or j["entity"]))
                  for j in self.app.db.list_journal(self.app.current_project_id, limit=6)])
        items.sort(key=lambda x: x[2], reverse=True)
        items = items[:8]
        if not items:
            tk.Label(list_box, text="No activity yet. Run a smart build or create a backup.",
                     bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9)).pack(pady=10)
            return
        for kind, label, when, detail in items:
            row = tk.Frame(list_box, bg=SURFACE_2)
            row.pack(fill="x", pady=2)
            color = {"backup": "#3b82f6", "edit": "#8b5cf6"}.get(
                kind, SUCCESS if "passed" in label else DANGER)
            dot = tk.Label(row, text="o", bg=SURFACE_2, fg=color, font=("DejaVu Sans", 10))
            dot.pack(side="left", padx=(8, 6))
            text = tk.Frame(row, bg=SURFACE_2)
            text.pack(side="left", fill="x", expand=True, pady=4)
            tk.Label(text, text=label, bg=SURFACE_2, fg=FG,
                     font=("DejaVu Sans", 8, "bold"), anchor="w").pack(anchor="w")
            tk.Label(text, text=detail, bg=SURFACE_2, fg=MUTED,
                     font=("DejaVu Sans", 7)).pack(anchor="w")
            tk.Label(row, text=when[:16].replace("T", " "), bg=SURFACE_2, fg=MUTED,
                     font=("DejaVu Sans", 7)).pack(side="right", padx=10)

    def on_undo_last(self):
        """F4.2: revert the most recent journalled entity operation."""
        if not self.app.current_project_id:
            return
        summary = self.app.db.undo_last_journal(self.app.current_project_id)
        if not summary:
            self.app.toast("Nothing to undo", "info")
            return
        self.app.toast("%s" % summary, "success")
        self.app.reload_view()
