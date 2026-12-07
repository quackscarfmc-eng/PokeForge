# PokeForge — Guide view (roadmap F4.6)
#
# Built-in user guide: the safety loop, the smart build, sprites, forms,
# config, and the demo project walkthrough - so a new user can go from
# create -> edit -> build -> play without external documentation.

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..theme import BG, BORDER, FG, MUTED, PRIMARY, SURFACE, SURFACE_2

SECTIONS = [
    ("The safety loop", [
        "Every change you make in an editor goes through the same pipeline:",
        "validate -> plan -> back up -> patch -> build -> (roll back on failure).",
        "Patches are wrapped in '// >>> PokeForge: ...' marker blocks, so applies",
        "are idempotent (re-applying updates instead of duplicating) and every",
        "file restore test can strip them again. A manual backup snapshot is one",
        "click away in Build & Safety, and restoring reverts patched files.",
    ]),
    ("The smart build", [
        "Build & Safety > 'Build ROM (smart build)' runs a REAL make against the",
        "pokeemerald-expansion checkout bound to the project - it never simulates.",
        "The loop is: preflight sanity -> data repair -> make -> diagnose ->",
        "auto-fix -> make, until a playable .gba is produced and published next",
        "to the checkout. Every build streams into a live progress window with a",
        "cancel button; the finished log stays readable in the build's Journal tab",
        "and can be exported. If nothing changed since the last successful build,",
        "the compile is skipped ('up to date'); use 'Rebuild (clean)' to force it.",
        "Clicking a compiler error in the build details opens the exact file:line.",
    ]),
    ("Toolchain (one-time setup)", [
        "A real ROM build needs devkitPro's devkitARM (arm-none-eabi-gcc).",
        "PokeForge detects your operating system and offers to install every",
        "missing tool automatically (Setup & dependencies window - also in",
        "Settings -> Toolchain). If you prefer manual setup: set DEVKITPRO",
        "and DEVKITARM, or point Settings -> Toolchain at the folder that",
        "contains devkitARM/, then build again.",
    ]),
    ("Sprites and forms", [
        "The Sprite Studio imports real art for custom species: front/back",
        "sprites, the 32x32 icon, the 16x16 footprint and the overworld sheet.",
        "Images are quantised to a 16-colour GBA palette (index 0 = transparent),",
        "written to graphics/pokemon/<mon>/ and registered in the engine headers.",
        "The species entry is repointed automatically, so the art appears in",
        "battle, the party menu and the starter town after the next build.",
        "The species editor's Forms tab adds Mega Evolution / regional variants:",
        "each form is a real species entry wired into form_species_tables.h and",
        "form_change_tables.h; a Mega form triggers in battle via its stone item.",
    ]),
    ("Effects, cries and maps", [
        "The move editor's Effect field and the item editor's Hold effect field",
        "read the checkout's real effect catalogs (battle_move_effects.h and",
        "hold_effects.h) with descriptions. The cry picker lists every CRY_",
        "constant the checkout defines and warns on unknown ones. The encounter",
        "editor validates map labels against data/maps and can relocate rows",
        "that exceed a table's 12 slots.",
    ]),
    ("Config Center", [
        "The Config Center exposes include/config/*.h (battle behavior, QoL,",
        "overworld, save...) as searchable toggles with the upstream default",
        "shown. Presets apply curated packs; overrides are marker-wrapped",
        "#undef/#define blocks that survive rebuilds and roll back cleanly.",
    ]),
    ("The Axolote Demo Hack", [
        "The shipped demo project comes with a real expansion checkout, custom",
        "content, starter-town injection and a prebuilt ROM. Browse every file",
        "in Project Files, open the folder in your OS file manager, rebuild it",
        "with the smart build, and play it with the 'Play ROM' button (mGBA /",
        "VBA-M are detected automatically).",
    ]),
]


class GuideView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=24, pady=(20, 8))
        tk.Label(header, text="Guide", bg=BG, fg=FG,
                 font=("DejaVu Sans", 17, "bold")).pack(anchor="w")
        tk.Label(header, text="How PokeForge works: the safety loop, the smart "
                              "build, assets, config and the demo project.",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 9)).pack(anchor="w")

        canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        ysb = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind("<Configure>", lambda e: canvas.configure(
            scrollregion=canvas.bbox("all")))
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=ysb.set)
        canvas.pack(side="left", fill="both", expand=True, padx=(24, 0))
        ysb.pack(side="right", fill="y")

        def on_configure(e):
            canvas.itemconfigure(win, width=e.width - 10)
        canvas.bind("<Configure>", on_configure)

        for i, (title, lines) in enumerate(SECTIONS):
            card = tk.Frame(inner, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
            card.pack(fill="x", padx=8, pady=8)
            tk.Label(card, text=title, bg=SURFACE, fg=PRIMARY,
                     font=("DejaVu Sans", 12, "bold")).pack(anchor="w", padx=14,
                                                            pady=(10, 4))
            for line in lines:
                tk.Label(card, text=line, bg=SURFACE, fg=FG,
                         font=("DejaVu Sans", 9), anchor="w").pack(
                    anchor="w", padx=14, pady=1)
            tk.Frame(card, bg=SURFACE, height=6).pack()

        tk.Label(inner, text="PokéForge Desktop - the safety-loop studio for "
                             "pokeemerald-expansion custom content.",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(pady=10)
