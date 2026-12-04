# PokeForge — Tk/ttk dark theme ("PokéForge red" like the web app)

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Palette (dark, matching the web app's shadcn dark theme + red primary)
BG = "#0f1115"          # window background
SURFACE = "#171a21"     # cards
SURFACE_2 = "#1d212b"   # hover / inputs
SIDEBAR = "#12141a"
BORDER = "#2a3040"
FG = "#e6e9ef"
MUTED = "#8b93a7"
PRIMARY = "#ef4444"     # PokéForge red
PRIMARY_HOVER = "#dc2626"
PRIMARY_FG = "#ffffff"
ACCENT = "#f59e0b"
SUCCESS = "#10b981"
WARNING = "#f59e0b"
DANGER = "#ef4444"
INFO = "#3b82f6"

RISK_COLORS = {"low": SUCCESS, "medium": WARNING, "high": DANGER}

MONO_FAMILY = ("DejaVu Sans Mono", "Liberation Mono", "Courier New", "monospace")
SANS_FAMILY = ("DejaVu Sans", "Noto Sans", "Liberation Sans", "TkDefaultFont")


def _resolve_family(candidates) -> Optional[str]:
    """Return the first installed font family from candidates."""
    try:
        import tkinter.font as tkfont
        families = set(tkfont.families())
    except Exception:
        return None
    for name in candidates:
        if name in families:
            return name
    return None


def force_named_fonts(root: tk.Tk) -> None:
    """Point Tk's named fonts at well-known families. Some system defaults
    (e.g. Nimbus Sans L) mis-render Unicode punctuation like U+2026, so we
    prefer DejaVu which covers every glyph used in the UI."""
    import tkinter.font as tkfont
    sans = _resolve_family(["DejaVu Sans", "Noto Sans", "Liberation Sans", "FreeSans"])
    mono = _resolve_family(["DejaVu Sans Mono", "Noto Sans Mono", "Liberation Mono",
                            "FreeMono"])
    try:
        if sans:
            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont",
                         "TkTooltipFont", "TkCaptionFont", "TkSmallCaptionFont",
                         "TkIconFont"):
                try:
                    tkfont.nametofont(name).configure(family=sans)
                except tk.TclError:
                    pass
        if mono:
            try:
                tkfont.nametofont("TkFixedFont").configure(family=mono)
            except tk.TclError:
                pass
    except tk.TclError:
        pass


def apply_theme(root: tk.Tk) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(bg=BG)
    force_named_fonts(root)

    style.configure(".", background=BG, foreground=FG, borderwidth=0,
                    fieldbackground=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=SURFACE)
    style.configure("Sidebar.TFrame", background=SIDEBAR)

    style.configure("TLabel", background=BG, foreground=FG)
    style.configure("Card.TLabel", background=SURFACE, foreground=FG)
    style.configure("Sidebar.TLabel", background=SIDEBAR, foreground=FG)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED)
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("SidebarMuted.TLabel", background=SIDEBAR, foreground=MUTED)
    style.configure("H1.TLabel", background=BG, foreground=FG, font=("DejaVu Sans", 20, "bold"))
    style.configure("H2.TLabel", background=BG, foreground=FG, font=("DejaVu Sans", 14, "bold"))
    style.configure("CardH2.TLabel", background=SURFACE, foreground=FG,
                    font=("DejaVu Sans", 12, "bold"))
    style.configure("SidebarBrand.TLabel", background=SIDEBAR, foreground=FG,
                    font=("DejaVu Sans", 15, "bold"))
    style.configure("Mono.TLabel", background=BG, foreground=FG, font=(MONO_FAMILY[0], 9))
    style.configure("CardMono.TLabel", background=SURFACE, foreground=FG, font=(MONO_FAMILY[0], 9))

    style.configure("TLabelframe", background=BG, foreground=FG, bordercolor=BORDER)
    style.configure("TLabelframe.Label", background=BG, foreground=FG,
                    font=("DejaVu Sans", 10, "bold"))

    style.configure("TButton", background=SURFACE_2, foreground=FG, borderwidth=0,
                    focusthickness=0, padding=(10, 5), font=("DejaVu Sans", 9))
    style.map("TButton",
              background=[("active", BORDER), ("disabled", SURFACE)],
              foreground=[("disabled", MUTED)])
    style.configure("Primary.TButton", background=PRIMARY, foreground=PRIMARY_FG,
                    padding=(12, 6), font=("DejaVu Sans", 9, "bold"))
    style.map("Primary.TButton",
              background=[("active", PRIMARY_HOVER), ("disabled", "#7f2a2a")],
              foreground=[("disabled", "#d8b0b0")])
    style.configure("Danger.TButton", background=DANGER, foreground="#ffffff",
                    padding=(12, 6), font=("DejaVu Sans", 9, "bold"))
    style.map("Danger.TButton", background=[("active", "#c02626")])
    style.configure("SidebarNav.TButton", background=SIDEBAR, foreground=FG,
                    padding=(12, 8), anchor="w", font=("DejaVu Sans", 10))
    style.map("SidebarNav.TButton",
              background=[("active", SURFACE_2), ("selected", PRIMARY)],
              foreground=[("selected", "#ffffff")])
    style.configure("SidebarNavActive.TButton", background=PRIMARY, foreground="#ffffff",
                    padding=(12, 8), anchor="w", font=("DejaVu Sans", 10, "bold"))
    style.map("SidebarNavActive.TButton", background=[("active", PRIMARY_HOVER)])

    style.configure("TEntry", fieldbackground=SURFACE_2, foreground=FG,
                    insertcolor=FG, bordercolor=BORDER, padding=5)
    style.map("TEntry", bordercolor=[("focus", PRIMARY)])
    style.configure("TSpinbox", fieldbackground=SURFACE_2, foreground=FG,
                     insertcolor=FG, bordercolor=BORDER, arrowcolor=FG, padding=3)
    style.map("TSpinbox", bordercolor=[("focus", PRIMARY)])
    style.configure("TCombobox", fieldbackground=SURFACE_2, foreground=FG,
                     background=SURFACE_2, bordercolor=BORDER, arrowcolor=FG, padding=4)
    style.map("TCombobox",
              fieldbackground=[("readonly", SURFACE_2)],
              foreground=[("readonly", FG)],
              bordercolor=[("focus", PRIMARY)])
    root.option_add("*TCombobox*Listbox.background", SURFACE_2)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", PRIMARY)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    style.configure("TCheckbutton", background=BG, foreground=FG, focuscolor=BG)
    style.map("TCheckbutton", background=[("active", BG)])
    style.configure("Card.TCheckbutton", background=SURFACE, foreground=FG, focuscolor=SURFACE)
    style.map("Card.TCheckbutton", background=[("active", SURFACE)])
    style.configure("TRadiobutton", background=BG, foreground=FG, focuscolor=BG)
    style.map("TRadiobutton", background=[("active", BG)])

    # Treeview (dark)
    style.configure("Treeview", background=SURFACE, foreground=FG,
                    fieldbackground=SURFACE, bordercolor=BORDER, rowheight=26,
                    font=("DejaVu Sans", 9))
    style.configure("Treeview.Heading", background=SURFACE_2, foreground=FG,
                    font=("DejaVu Sans", 9, "bold"), bordercolor=BORDER, relief="flat")
    style.map("Treeview",
              background=[("selected", PRIMARY)],
              foreground=[("selected", "#ffffff")])
    style.map("Treeview.Heading", background=[("active", BORDER)])

    # Notebook (tabs)
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=SURFACE, foreground=MUTED,
                    padding=(14, 7), font=("DejaVu Sans", 9))
    style.map("TNotebook.Tab",
              background=[("selected", PRIMARY)],
              foreground=[("selected", "#ffffff"), ("active", FG)])

    # Scrollbar
    style.configure("Vertical.TScrollbar", background=SURFACE_2, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED)
    style.map("Vertical.TScrollbar", background=[("active", BORDER)])
    style.configure("Horizontal.TScrollbar", background=SURFACE_2, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED)
    style.map("Horizontal.TScrollbar", background=[("active", BORDER)])

    # Progressbar
    style.configure("Horizontal.TProgressbar", background=PRIMARY, troughcolor=SURFACE_2,
                    bordercolor=SURFACE_2, lightcolor=PRIMARY, darkcolor=PRIMARY)
    # state variants for the live build progress window
    style.configure("Success.Horizontal.TProgressbar", background=SUCCESS,
                    troughcolor=SURFACE_2, bordercolor=SURFACE_2, lightcolor=SUCCESS,
                    darkcolor=SUCCESS)
    style.configure("Warning.Horizontal.TProgressbar", background=WARNING,
                    troughcolor=SURFACE_2, bordercolor=SURFACE_2, lightcolor=WARNING,
                    darkcolor=WARNING)

    # Separator
    style.configure("TSeparator", background=BORDER)

    # Text widget default colors (tk)
    root.option_add("*Text.background", SURFACE_2)
    root.option_add("*Text.foreground", FG)
    root.option_add("*Text.insertBackground", FG)
    root.option_add("*Text.selectBackground", PRIMARY)
    root.option_add("*Text.relief", "flat")
    return style


def card(parent: tk.Widget, **kwargs) -> tk.Frame:
    """A dark card surface with a subtle border."""
    f = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                 highlightbackground=BORDER, **kwargs)
    return f


def card_label(parent: tk.Widget, text: str, **kwargs) -> tk.Label:
    return tk.Label(parent, text=text, bg=SURFACE, fg=FG, **kwargs)


def card_muted(parent: tk.Widget, text: str, **kwargs) -> tk.Label:
    return tk.Label(parent, text=text, bg=SURFACE, fg=MUTED, **kwargs)


def muted(parent: tk.Widget, text: str, **kwargs) -> tk.Label:
    return tk.Label(parent, text=text, bg=BG, fg=MUTED, **kwargs)
