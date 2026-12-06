# PokeForge — shared Tk widgets

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, List, Optional

from . import theme
from .theme import (BG, BORDER, FG, MUTED, PRIMARY, PRIMARY_FG, SURFACE, SURFACE_2,
                    SUCCESS, DANGER, WARNING, MONO_FAMILY)
from ..constants import TYPE_COLOR, TYPE_NAME


# ---------------------------------------------------------------------------
# Pokeball icon (canvas drawing)
# ---------------------------------------------------------------------------


class PokeballIcon(tk.Canvas):
    def __init__(self, parent, size: int = 32, **kwargs):
        super().__init__(parent, width=size, height=size, bg=parent["bg"],
                         highlightthickness=0, **kwargs)
        s = size
        r = s / 2 - 1
        cx = cy = s / 2
        band = s * 0.09
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#f4f4f5", outline="#18181b", width=1)
        self.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=180,
                        fill=PRIMARY, outline="#18181b", width=1)
        self.create_rectangle(cx - r, cy - band, cx + r, cy + band, fill="#18181b", outline="")
        inner = s * 0.16
        self.create_oval(cx - inner, cy - inner, cx + inner, cy + inner,
                         fill="#f4f4f5", outline="#18181b", width=1)
        inner2 = s * 0.085
        self.create_oval(cx - inner2, cy - inner2, cx + inner2, cy + inner2,
                         fill="#f4f4f5", outline="#18181b", width=1)


# ---------------------------------------------------------------------------
# Toast notifications
# ---------------------------------------------------------------------------


class Toast:
    """Lightweight toast popup anchored bottom-right of the main window."""

    def __init__(self, root: tk.Misc, message: str, kind: str = "info", duration: int = 2600):
        colors = {"info": SURFACE_2, "success": SUCCESS, "error": DANGER,
                  "warning": WARNING}
        color = colors[kind]
        fg = "#ffffff" if kind != "info" else FG
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        frame = tk.Frame(self.win, bg=color, highlightthickness=1,
                         highlightbackground=BORDER)
        frame.pack(fill="both", expand=True)
        prefix = {"success": "+ ", "error": "x ", "warning": "(!) ", "info": ""}[kind]
        tk.Label(frame, text=prefix + message, bg=color, fg=fg, padx=14, pady=9,
                 font=("DejaVu Sans", 9, "bold")).pack()
        self._place()
        self.win.deiconify()
        self.win.after(duration, self.destroy)
        try:
            root.bell()
        except Exception:
            pass

    def _place(self):
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        h = self.win.winfo_reqheight()
        rx = self.root.winfo_rootx() + self.root.winfo_width() - w - 24
        ry = self.root.winfo_rooty() + self.root.winfo_height() - h - 40
        self.win.geometry("+%d+%d" % (max(rx, 0), max(ry, 0)))

    def destroy(self):
        try:
            self.win.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Type badge
# ---------------------------------------------------------------------------


class TypeBadge(tk.Label):
    def __init__(self, parent, constant: str, small: bool = False, **kwargs):
        color = TYPE_COLOR(constant)
        font_size = 8 if small else 9
        super().__init__(parent, text=TYPE_NAME(constant), bg=color, fg="#ffffff",
                         padx=8 if not small else 6, pady=1,
                         font=("DejaVu Sans", font_size, "bold"), **kwargs)


# ---------------------------------------------------------------------------
# Empty state
# ---------------------------------------------------------------------------


def empty_state(parent, title: str, description: str, icon_size: int = 48) -> tk.Frame:
    wrap = tk.Frame(parent, bg=BG)
    inner = tk.Frame(wrap, bg=BG)
    inner.pack(expand=True, pady=40)
    PokeballIcon(inner, icon_size).pack()
    tk.Label(inner, text=title, bg=BG, fg=FG, font=("DejaVu Sans", 13, "bold")).pack(pady=(12, 4))
    tk.Label(inner, text=description, bg=BG, fg=MUTED, font=("DejaVu Sans", 9),
             wraplength=420, justify="center").pack()
    return wrap


# ---------------------------------------------------------------------------
# Page header
# ---------------------------------------------------------------------------


class PageHeader(tk.Frame):
    def __init__(self, parent, title: str, description: str = "",
                 actions: Optional[List[tk.Widget]] = None):
        super().__init__(parent, bg=BG)
        # pack the actions FIRST (classic pack rule: edges before the
        # expanding centre) so wide action rows stay top-right instead of
        # squeezing the title block
        if actions:
            bar = tk.Frame(self, bg=BG)
            bar.pack(side="right", fill="y")
            for a in actions:
                # the action widgets are usually parented to the VIEW, not to
                # this header - pack them INTO the header's bar explicitly
                a.pack(in_=bar, side="left", padx=(6, 0), pady=(4, 0))
                # and raise them above the header frame (later-created frames
                # otherwise stack on top and occlude the buttons)
                a.lift()
        left = tk.Frame(self, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=BG, fg=FG, font=("DejaVu Sans", 18, "bold")).pack(anchor="w")
        if description:
            tk.Label(left, text=description, bg=BG, fg=MUTED,
                     font=("DejaVu Sans", 9), wraplength=640, justify="left").pack(anchor="w", pady=(2, 0))


# ---------------------------------------------------------------------------
# Stat pill
# ---------------------------------------------------------------------------


def stat_pill(parent, label: str, value: Any, color: Optional[str] = None) -> tk.Frame:
    f = tk.Frame(parent, bg=SURFACE_2, highlightthickness=1, highlightbackground=BORDER)
    tk.Label(f, text=str(value), bg=SURFACE_2, fg=color or FG,
             font=("DejaVu Sans", 12, "bold")).pack(padx=12, pady=(6, 0))
    tk.Label(f, text=label, bg=SURFACE_2, fg=MUTED, font=("DejaVu Sans", 8)).pack(padx=12, pady=(0, 5))
    return f


# ---------------------------------------------------------------------------
# Form helpers
# ---------------------------------------------------------------------------


class Form(tk.Frame):
    """Two-column form grid inside a card."""

    def __init__(self, parent, columns: int = 2):
        super().__init__(parent, bg=SURFACE)
        self.columns = columns
        self._row = 0
        self._col = 0

    def _next_cell(self):
        r, c = self._row, self._col
        self._col += 1
        if self._col >= self.columns:
            self._col = 0
            self._row += 1
        return r, c

    def add_entry(self, label: str, value: tk.StringVar, width: int = 24,
                  mono: bool = False) -> ttk.Entry:
        cell = tk.Frame(self, bg=SURFACE)
        r, c = self._next_cell()
        cell.grid(row=r, column=c, sticky="ew", padx=10, pady=6)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        e = ttk.Entry(cell, textvariable=value, width=width,
                      font=(MONO_FAMILY[0], 9) if mono else ("DejaVu Sans", 9))
        e.pack(anchor="w", fill="x")
        return e

    def add_text(self, label: str, value: tk.StringVar, height: int = 3) -> tk.Text:
        # spans full row
        self._col = 0
        cell = tk.Frame(self, bg=SURFACE)
        cell.grid(row=self._row, column=0, columnspan=self.columns, sticky="ew", padx=10, pady=6)
        self._row += 1
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        t = tk.Text(cell, height=height, width=60, bg=SURFACE_2, fg=FG,
                    insertbackground=FG, relief="flat", highlightthickness=1,
                    highlightbackground=BORDER, font=("DejaVu Sans", 9), wrap="word")
        t.pack(anchor="w", fill="x")
        t.insert("1.0", value.get())
        return t

    def add_spin(self, label: str, value: tk.IntVar, from_: int = 0, to: int = 255,
                 width: int = 10) -> ttk.Spinbox:
        cell = tk.Frame(self, bg=SURFACE)
        r, c = self._next_cell()
        cell.grid(row=r, column=c, sticky="ew", padx=10, pady=6)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        s = ttk.Spinbox(cell, textvariable=value, from_=from_, to=to, width=width)
        s.pack(anchor="w")
        return s

    def add_combo(self, label: str, value: tk.StringVar, values: List[str],
                  width: int = 24, descriptions: Optional[Dict[str, str]] = None) -> ttk.Combobox:
        """Combobox field. When `descriptions` maps constant -> description,
        a hint label under the box shows the selected constant's description
        (F1.4 effect catalog picker)."""
        cell = tk.Frame(self, bg=SURFACE)
        r, c = self._next_cell()
        cell.grid(row=r, column=c, sticky="ew", padx=10, pady=6)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        cb = ttk.Combobox(cell, textvariable=value, values=values, width=width,
                          state="readonly")
        cb.pack(anchor="w", fill="x")
        if descriptions:
            hint = tk.Label(cell, text="", bg=SURFACE, fg=MUTED,
                            font=("DejaVu Sans", 8), wraplength=380,
                            justify="left", anchor="w")

            def refresh_hint(*_args):
                desc = descriptions.get(value.get(), "")
                hint.configure(text=desc[:220])

            value.trace_add("write", refresh_hint)
            refresh_hint()
            hint.pack(anchor="w", fill="x")
        return cb

    def add_check(self, label: str, value: tk.BooleanVar) -> ttk.Checkbutton:
        cell = tk.Frame(self, bg=SURFACE)
        r, c = self._next_cell()
        cell.grid(row=r, column=c, sticky="w", padx=10, pady=6)
        cb = ttk.Checkbutton(cell, text=label, variable=value, style="Card.TCheckbutton")
        cb.pack(anchor="w")
        return cb

    def add_widget(self, label: str, widget_factory: Callable[[tk.Frame], tk.Widget]):
        cell = tk.Frame(self, bg=SURFACE)
        r, c = self._next_cell()
        cell.grid(row=r, column=c, sticky="ew", padx=10, pady=6)
        tk.Label(cell, text=label, bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        w = widget_factory(cell)
        w.pack(anchor="w", fill="x")
        return w


# ---------------------------------------------------------------------------
# Confirm dialog
# ---------------------------------------------------------------------------


class ConfirmDialog(tk.Toplevel):
    def __init__(self, parent, title: str, description: str,
                 confirm_label: str = "Confirm", destructive: bool = False,
                 on_confirm: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        frame = tk.Frame(self, bg=SURFACE, padx=22, pady=18)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=title, bg=SURFACE, fg=DANGER if destructive else FG,
                 font=("DejaVu Sans", 12, "bold")).pack(anchor="w")
        tk.Label(frame, text=description, bg=SURFACE, fg=MUTED, wraplength=380,
                 justify="left", font=("DejaVu Sans", 9)).pack(anchor="w", pady=(8, 16))
        btns = tk.Frame(frame, bg=SURFACE)
        btns.pack(fill="x")
        style_name = "Danger.TButton" if destructive else "Primary.TButton"
        ttk.Button(btns, text=confirm_label, style=style_name,
                   command=lambda: self._confirm(on_confirm)).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry("+%d+%d" % (
            parent.winfo_rootx() + 200, parent.winfo_rooty() + 200))

    def _confirm(self, cb):
        self.destroy()
        if cb:
            cb()


# ---------------------------------------------------------------------------
# Modal editor dialog base
# ---------------------------------------------------------------------------


class EditorDialog(tk.Toplevel):
    """Base for entity editor dialogs: scrollable body + Save/Cancel footer."""

    def __init__(self, parent, title: str, on_save: Optional[Callable[[Dict[str, Any]], None]] = None,
                 save_label: str = "Save"):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG)
        self.transient(parent)
        self.grab_set()
        self.on_save = on_save
        self.result: Optional[Dict[str, Any]] = None

        container = tk.Frame(self, bg=BG)
        container.pack(fill="both", expand=True, padx=14, pady=10)
        header = tk.Frame(container, bg=BG)
        header.pack(fill="x")
        tk.Label(header, text=title, bg=BG, fg=FG,
                 font=("DejaVu Sans", 14, "bold")).pack(side="left")

        body_wrap = tk.Frame(container, bg=BG)
        body_wrap.pack(fill="both", expand=True, pady=(8, 10))
        self.body = self._make_scrollable(body_wrap)

        footer = tk.Frame(container, bg=BG)
        footer.pack(fill="x")
        ttk.Button(footer, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(footer, text=save_label, style="Primary.TButton",
                   command=self._save).pack(side="right", padx=(0, 8))

        self.bind("<Escape>", lambda e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _make_scrollable(self, parent) -> tk.Frame:
        canvas = tk.Canvas(parent, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _resize(e):
            canvas.itemconfigure("inner", width=canvas.winfo_width())
        canvas.bind("<Configure>", _resize)

        def _wheel(e):
            if canvas.winfo_height() < inner.winfo_reqheight():
                canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _wheel, add="+")
        self.bind("<Destroy>", lambda e: canvas.unbind_all("<MouseWheel>"), add="+")
        return inner

    def _save(self):
        try:
            data = self.collect()
        except Exception as e:
            Toast(self, "Invalid input: %s" % e, "error")
            return
        self.result = data
        if self.on_save:
            self.on_save(data)
        self.destroy()

    def collect(self) -> Dict[str, Any]:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Plan viewer dialog
# ---------------------------------------------------------------------------


class PlanViewer(tk.Toplevel):
    """Shows a dry-run change plan: steps, warnings, errors, generated code."""

    def __init__(self, parent, plan, on_apply: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.title("Dry-Run Plan — %s %s" % (plan.mode, plan.entity_constant))
        self.configure(bg=BG)
        self.transient(parent)
        self.grab_set()
        self.geometry("900x680")
        self.on_apply = on_apply

        container = tk.Frame(self, bg=BG)
        container.pack(fill="both", expand=True, padx=12, pady=10)

        # summary
        summary = theme.card(container)
        summary.pack(fill="x")
        txt = tk.Frame(summary, bg=SURFACE)
        txt.pack(fill="x", padx=14, pady=10)
        tk.Label(txt, text="%s %s  ·  %s" % (plan.mode.upper(), plan.entity_type.upper(),
                                             plan.entity_constant),
                 bg=SURFACE, fg=FG, font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        blocked = plan.is_blocked
        badge_text = "BLOCKED — fix errors before applying" if blocked else "Validated — ready to apply"
        tk.Label(txt, text=badge_text, bg=SURFACE,
                 fg=DANGER if blocked else SUCCESS,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w", pady=(2, 6))

        nb = ttk.Notebook(container)
        nb.pack(fill="both", expand=True, pady=(10, 0))

        # steps tab
        steps_frame = tk.Frame(nb, bg=BG)
        nb.add(steps_frame, text="Steps (%d)" % len(plan.steps))
        steps_cols = ("file", "action", "risk", "reason")
        tree = ttk.Treeview(steps_frame, columns=steps_cols, show="headings", selectmode="browse")
        for col, w, anchor in [("file", 320, "w"), ("action", 90, "w"),
                               ("risk", 60, "center"), ("reason", 260, "w")]:
            tree.heading(col, text=col.capitalize())
            tree.column(col, width=w, anchor=anchor)
        tree.pack(fill="both", expand=True, padx=8, pady=8)
        for i, s in enumerate(plan.steps):
            tree.insert("", "end", iid=str(i), values=(s.target_file, s.action, s.risk_level, s.reason))
            tree.tag_configure("risk-%d" % i,
                               foreground=RISK_FG.get(s.risk_level, FG))
        for i, s in enumerate(plan.steps):
            tree.item(str(i), tags=("risk-%d" % i,))

        # warnings/errors tab
        issues = tk.Frame(nb, bg=BG)
        nb.add(issues, text="Issues (%d)" % (len(plan.errors) + len(plan.warnings)))
        for sev, color, items in [("ERROR", DANGER, plan.errors), ("WARNING", WARNING, plan.warnings)]:
            for msg in items:
                row = tk.Frame(issues, bg=BG)
                row.pack(fill="x", padx=10, pady=2, anchor="w")
                tk.Label(row, text=sev, bg=color, fg="#fff", font=("DejaVu Sans", 8, "bold"),
                         padx=6).pack(side="left")
                tk.Label(row, text=msg, bg=BG, fg=FG, font=("DejaVu Sans", 9),
                         wraplength=760, justify="left").pack(side="left", fill="x", padx=8)
        if not plan.errors and not plan.warnings:
            tk.Label(issues, text="No issues found.", bg=BG, fg=SUCCESS,
                     font=("DejaVu Sans", 10)).pack(padx=12, pady=12, anchor="w")

        # code tab
        code_frame = tk.Frame(nb, bg=BG)
        nb.add(code_frame, text="Generated code")
        code = tk.Text(code_frame, bg="#101318", fg="#d8dee9", insertbackground=FG,
                       font=(MONO_FAMILY[0], 9), relief="flat", wrap="none")
        ysb = ttk.Scrollbar(code_frame, orient="vertical", command=code.yview)
        code.configure(yscrollcommand=ysb.set)
        code.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        code.insert("1.0", plan.generated_code or "(none)")
        code.configure(state="disabled")

        # footer
        footer = tk.Frame(container, bg=BG)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Button(footer, text="Copy generated code",
                   command=lambda: self._copy(plan.generated_code or "")).pack(side="left")
        if on_apply and not blocked:
            ttk.Button(footer, text="Apply (backup + patch files)", style="Primary.TButton",
                       command=self._apply).pack(side="right")
        ttk.Button(footer, text="Close", command=self.destroy).pack(side="right", padx=(0, 8))

    def _copy(self, text: str):
        self.clipboard_clear()
        self.clipboard_append(text)
        Toast(self, "Copied to clipboard", "success")

    def _apply(self):
        cb = self.on_apply
        self.destroy()
        if cb:
            cb()


RISK_FG = {"low": SUCCESS, "medium": WARNING, "high": DANGER}


# ---------------------------------------------------------------------------
# Code preview with copy/download
# ---------------------------------------------------------------------------


class CodePreview(tk.Frame):
    def __init__(self, parent, text: str = "", height: int = 18):
        super().__init__(parent, bg=BG)
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x")
        self.info = tk.Label(bar, text="", bg=BG, fg=MUTED, font=("DejaVu Sans", 8))
        self.info.pack(side="left")
        ttk.Button(bar, text="Copy", width=8,
                   command=self._copy).pack(side="right")
        self.text_widget = tk.Text(self, bg="#101318", fg="#d8dee9",
                                   insertbackground=FG, font=(MONO_FAMILY[0], 9),
                                   relief="flat", wrap="none", height=height)
        ysb = ttk.Scrollbar(self, orient="vertical", command=self.text_widget.yview)
        self.text_widget.configure(yscrollcommand=ysb.set)
        self.text_widget.pack(side="left", fill="both", expand=True, pady=(4, 0))
        ysb.pack(side="right", fill="y", pady=(4, 0))
        self.set_text(text)

    def set_text(self, text: str):
        self.text_widget.configure(state="normal")
        self.text_widget.delete("1.0", "end")
        self.text_widget.insert("1.0", text)
        self.text_widget.configure(state="disabled")
        lines = text.count("\n") + 1 if text else 0
        self.info.configure(text="%d lines" % lines)

    def _copy(self):
        content = self.text_widget.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(content)
        Toast(self, "Copied to clipboard", "success")


# ---------------------------------------------------------------------------
# Stat radar (canvas hexagon chart for the comparer)
# ---------------------------------------------------------------------------


class StatRadar(tk.Canvas):
    """Radar chart of the 6 base stats, two series (a vs b)."""

    LABELS = ["HP", "Atk", "Def", "SpA", "SpD", "Spe"]
    KEYS = ["base_hp", "base_attack", "base_defense", "base_sp_attack", "base_sp_defense", "base_speed"]

    def __init__(self, parent, width: int = 240, height: int = 240,
                 color_a: str = PRIMARY, color_b: str = "#3b82f6", **kwargs):
        super().__init__(parent, width=width, height=height, bg=BG,
                         highlightthickness=0, **kwargs)
        self.width_px = width
        self.height_px = height
        self.color_a = color_a
        self.color_b = color_b
        self._draw(None, None)

    def _points(self, values: List[float]):
        import math
        cx, cy = self.width_px / 2, self.height_px / 2 + 6
        r = min(self.width_px, self.height_px) / 2 - 34
        pts = []
        for i, v in enumerate(values):
            angle = -math.pi / 2 + 2 * math.pi * i / 6
            rr = r * max(0.02, min(1.0, v / 255.0))
            pts.append((cx + rr * math.cos(angle), cy + rr * math.sin(angle)))
        return pts, (cx, cy, r)

    def _draw(self, a: Optional[Dict[str, int]], b: Optional[Dict[str, int]]):
        self.delete("all")
        import math
        dummy = [0] * 6
        _, (cx, cy, r) = self._points([255] * 6)
        # grid rings + spokes
        for frac in (0.25, 0.5, 0.75, 1.0):
            pts = []
            for i in range(6):
                angle = -math.pi / 2 + 2 * math.pi * i / 6
                pts += [cx + r * frac * math.cos(angle), cy + r * frac * math.sin(angle)]
            self.create_polygon(pts, outline=BORDER, fill="", width=1)
        for i, label in enumerate(self.LABELS):
            angle = -math.pi / 2 + 2 * math.pi * i / 6
            lx = cx + (r + 18) * math.cos(angle)
            ly = cy + (r + 18) * math.sin(angle)
            self.create_line(cx, cy, cx + r * math.cos(angle), cy + r * math.sin(angle),
                             fill=BORDER)
            self.create_text(lx, ly, text=label, fill=MUTED, font=("DejaVu Sans", 8, "bold"))
        if a:
            vals = [a.get(k, 0) for k in self.KEYS]
            pts, _ = self._points(vals)
            flat = [c for p in pts for c in p]
            self.create_polygon(flat, fill=self._alpha(self.color_a, 0.25),
                                outline=self.color_a, width=2)
        if b:
            vals = [b.get(k, 0) for k in self.KEYS]
            pts, _ = self._points(vals)
            flat = [c for p in pts for c in p]
            self.create_polygon(flat, fill=self._alpha(self.color_b, 0.25),
                                outline=self.color_b, width=2)

    @staticmethod
    def _alpha(hex_color: str, alpha: float) -> str:
        # Tk has no alpha; blend toward the background instead
        bg = BG.lstrip("#")
        fg = hex_color.lstrip("#")
        r = int(bg[0:2], 16) + int((int(fg[0:2], 16) - int(bg[0:2], 16)) * alpha)
        g = int(bg[2:4], 16) + int((int(fg[2:4], 16) - int(bg[2:4], 16)) * alpha)
        b = int(bg[4:6], 16) + int((int(fg[4:6], 16) - int(bg[4:6], 16)) * alpha)
        return "#%02x%02x%02x" % (r, g, b)

    def set_series(self, a: Optional[Dict[str, int]], b: Optional[Dict[str, int]]):
        self._draw(a, b)


# ---------------------------------------------------------------------------
# Search entry
# ---------------------------------------------------------------------------


class SearchEntry(ttk.Frame):
    def __init__(self, parent, on_change: Callable[[str], None], placeholder: str = "Search..."):
        super().__init__(parent)
        self.var = tk.StringVar()
        self.var.trace_add("write", lambda *_: on_change(self.var.get()))
        entry = ttk.Entry(self, textvariable=self.var, width=30)
        entry.pack(side="left")
        self._placeholder = placeholder
