# PokéForge Desktop

A **native Python desktop application** — a full port of
[quackscarfmc-eng/PokeForge](https://github.com/quackscarfmc-eng/PokeForge)
(Next.js + Prisma web app) for creating custom Pokémon content in
[pokeemerald-expansion](https://github.com/rh-hideout/pokeemerald-expansion).

Everything runs locally: Tkinter GUI, SQLite storage, C/JSON code generation,
real file patching of your expansion checkout, and `make` build checks.
**Zero pip dependencies** — Python standard library only.

```
┌────────────┐   validate    ┌────────────┐   dry-run   ┌────────────┐
│  Create    │ ───────────▶  │  Validate  │ ──────────▶ │  Change    │
│ (editors)  │               │ (rules)    │             │  plan      │
└────────────┘               └────────────┘             └─────┬──────┘
                                                            │ apply
                        ┌────────────┐   rollback   ┌───────▼──────┐
                        │  Backups   │ ◀─────────── │  Patch files │
                        └────────────┘              │  + snapshot  │
                                                    └───────┬──────┘
                                                            │ make
                                                    ┌───────▼──────┐
                                                    │ Build check  │
                                                    └──────────────┘
```

## Features (full parity with the web app)

| View | What it does |
| --- | --- |
| **Dashboard** | Project overview, safety score, donut/bar charts, activity timeline |
| **Pokémon** | Full species editor: base stats, EVs, types, abilities, breeding, graphics refs, learnset, evolutions |
| **Moves / Types / Abilities / Items / Statuses** | Structured editors + validation for every entity type |
| **Encounters** | Wild encounter tables, generates/merges `wild_encounters.json` |
| **Trainers** | Full trainer editor with 6-slot parties (IVs, natures, held items, AI flags) |
| **Evolution Chains** | Browse and edit every evolution path |
| **Comparer** | Side-by-side stat comparison with radar chart |
| **Type Calculator** | Effectiveness vs any defense combo, includes custom types |
| **Safety Center** | Backups, restore, real `make` build checks, plan history |
| **Export Center** | C/JSON code bundles, data bundles, import from old web-app data |
| **Settings** | Project metadata, next-ID allocation, checkout detection, danger zone |

**Beyond the web app:**

- **Integrated project manager** — create projects by cloning the *latest*
  pokeemerald-expansion from GitHub (master or any release tag), by attaching an
  existing local checkout, or blank. Expansion version is auto-detected via git.
- **Real apply engine** — the web app only recorded intent; the desktop app
  actually patches your checkout. Every insertion is wrapped in
  `// >>> PokeForge: <CONSTANT) >>>` markers, so applies are idempotent and
  reversible, and file contents before each patch are stored in the backup.
- **Real build checks** — runs `make -j$(nproc)` in your checkout and parses
  gcc errors (falls back to the simulated consistency check without one).
- **Ctrl+K command palette**, toasts, dark PokéForge-red theme.

## Requirements

- Linux with Python **3.10+**
- `python3-tk` (Debian/Ubuntu: `sudo apt install python3-tk`)
- To build from source: `gcc`, `make` (`sudo apt install build-essential`)
- Optional for cloning/patching: `git`

## Run from source

```bash
cd PokeForge-desktop
python3 main.py
```

The database lives at `~/.local/share/pokeforge/pokeforge.db`
(override with the `POKEFORGE_DB` environment variable).

On first launch you can seed a demo project ("Axolote Demo Hack") with 2
Pokémon, a custom Cosmic type, ability, move, item, status, 5 encounters and
2 trainers.

## Build a Linux binary with Nuitka

```bash
pip install nuitka
./build-linux.sh                  # -> build/PokeForge-linux/pokeforge (onefile)
MODE=dist ./build-linux.sh        # -> build/PokeForge-linux.dist/pokeforge
```

The executable is fully self-contained (Python + Tkinter + the app compiled to
C). Users only need a normal Linux userland; no Python installation required.

## Data & compatibility

The desktop app uses a clean snake_case SQLite schema. Data from the original
web app can be imported via **Export Center -> Import**:

- **Legacy web-app database** (`db/custom.db`, Prisma schema) — all entities
  including learnsets, evolutions, encounters and trainer parties.
- **PokeForge data bundle** (JSON) — full project transfer between machines.
- **Raw record arrays** in the web API's `/api/import` shape.

## Applying changes to your pokeemerald-expansion checkout

1. Create your project from a clone or existing checkout (New project wizard).
2. Edit content, then press **Dry-run plan** — review steps, risks and issues.
3. Press **Apply** — a backup snapshot is taken, then the generated code is
   inserted into the right files:
   - `include/constants/species.h` — `#define` after the last species define
   - `src/data/pokemon/species_info.h` — struct entry before the closing `};`
   - `src/data/graphics/pokemon.h`, learnset files, asset folders, etc.
   - `wild_encounters.json` / `trainers.json` — merged structurally
4. Run a **build check** (`make`). If anything breaks, restore the backup —
   database content *and* patched files are reverted.

Graphics assets (PNGs/palettes) are never generated — drop them into
`graphics/pokemon/<mon>/` yourself (the folder is created for you).

## Tests

```bash
python3 tests/test_logic.py       # 32 tests: codegen, db, apply engine, build check, import/export
xvfb-run -a python3 tests/test_gui_smoke.py   # GUI walk of all 15 views + screenshots (needs Xvfb)
```

## Project layout

```
main.py                     entry point
pokeforge/
  constants.py              port of src/lib/poke-constants.ts
  codegen.py                port of src/lib/poke-codegen.ts (generators, validators, plans)
  db.py                     SQLite schema + repositories (new pythonic schema)
  seed.py                   demo data (port of scripts/seed.ts)
  services/
    projects.py             expansion cloning / version detection / checkouts
    apply_engine.py         validate -> plan -> backup -> patch -> restore
    build_check.py          real make + simulated consistency check
    exporter.py             code bundles, data bundles, legacy importers
  ui/
    app.py                  shell: sidebar, topbar, router, command palette
    theme.py                dark theme + portable font handling
    widgets.py              pokeball icon, toasts, badges, forms, plan viewer...
    project_picker.py       project manager + new-project wizard
    views/                  the 15 views
build-linux.sh              Nuitka build script
tests/                      logic + GUI smoke tests
```

## Credits

- Original web app: [quackscarfmc-eng/PokeForge](https://github.com/quackscarfmc-eng/PokeForge)
- Target engine: [rh-hideout/pokeemerald-expansion](https://github.com/rh-hideout/pokeemerald-expansion)
- This is a fan-made tool for Pokémon ROM hacking. Pokémon is a trademark of
  Nintendo / Creatures Inc. / GAME FREAK inc.
