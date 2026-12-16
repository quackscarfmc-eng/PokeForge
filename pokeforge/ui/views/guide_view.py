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
        "validate -> plan -> BACK UP -> transactional patch -> build ->",
        "(roll back on failure). Every file modification runs through the central",
        "TRANSACTION MANAGER: staged, validated, swapped in atomically — a",
        "crash or a failed check leaves the checkout byte-identical, and the",
        "journal (Build & Safety -> Journal tab) records every step taken.",
        "Patches are wrapped in '// >>> PokeForge: ...' marker blocks, so applies",
        "are idempotent and every file restore can strip them again. Backups are",
        "versioned snapshots of the ENTIRE project — hash-verified, with a",
        "preview before restoring and validation after it.",
    ]),
    ("The smart build", [
        "Build & Safety > 'Build ROM (smart build)' runs a REAL make against the",
        "pokeemerald-expansion checkout bound to the project - it never simulates.",
        "The loop is: preflight sanity -> data repair -> make -> diagnose ->",
        "auto-fix -> make, until a playable .gba is produced and published next",
        "to the checkout. Repairs are classified: safe fixes apply automatically,",
        "confirm-class and lossy repairs are REPORTED as recommendations with",
        "instructions (Settings -> Repair policy escalates them deliberately).",
        "A successful build records the EXACT ROM artifact — 'Play ROM' launches",
        "that artifact, never a newest-file guess. 'Up to date' means every",
        "input class (data, config, art, sources, revision, toolchain) is",
        "provably unchanged; 'Rebuild (clean)' forces a full compile.",
    ]),
    ("Visual battle behaviour - the Mechanics Lab", [
        "The Mechanics Lab turns custom battle behaviour into data you edit",
        "visually: pick a move, ability, status, item or battle condition and",
        "compose its flow from the operation library (deal damage, chance gates,",
        "inflict status, stat changes, weather/terrain, recoil, multi-hit,",
        "switch out). The lab validates the graph before anything is written,",
        "previews the generated battle script, and applies it through the same",
        "transaction manager. Advanced users keep a C escape hatch: every",
        "generated file documents its engine hook points.",
    ]),
    ("Toolchain (one-time setup)", [
        "A real ROM build needs devkitPro's devkitARM (arm-none-eabi-gcc).",
        "PokeForge detects your operating system and offers to install every",
        "missing tool automatically (Setup & dependencies window - also in",
        "Settings -> Toolchain). If you prefer manual setup: set DEVKITPRO",
        "and DEVKITARM, or point Settings -> Toolchain at the folder that",
        "contains devkitARM/, then build again. The Toolchain Doctor verifies",
        "the compiler for real and prints a per-distro checklist when it is",
        "missing.",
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
