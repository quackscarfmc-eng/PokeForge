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
| **Safety Center** | Backups, restore, real `make` build checks, smart build (auto-fix), plan history |
| **Export Center** | C/JSON code bundles, data bundles, import from old web-app data |
| **Settings** | Project metadata, next-ID allocation, checkout detection, danger zone |

**Beyond the web app:**

- **Integrated project manager** — create projects by cloning the *latest*
  pokeemerald-expansion from GitHub (master or any release tag), by attaching an
  existing local checkout, or blank. Expansion version is auto-detected via git,
  and next-ID counters are synced from the checkout's real constant headers.
- **Real apply engine for the current expansion layout** — the web app only
  recorded intent; the desktop app actually patches your checkout:
  - species → enum entries between `SPECIES_CUSTOM_START/END`, a generated
    `species_info/custom_pokeforge.h` + `level_up_learnsets/custom_pokeforge.h`
    (registered via includes in `species_info.h` / `pokemon.c`)
  - moves/types/abilities/items → enum entries + `moves_info.h` /
    `types_info.h` (full effectiveness-matrix extension!) / `abilities.h` /
    `items.h` table entries
  - encounters → real `wild_encounters.json` merge (land/water/rock-smash/fishing)
  - trainers → `trainers.party` blocks (trainerproc syntax) **and** id
    registration in `include/constants/opponents.h`
  - every insertion is wrapped in PokeForge markers: idempotent + reversible,
    with file contents stored in the backup
- **Starter-area distribution** — every custom Pokémon is added to the
  Route 101/102/103 wild tables and (up to three) to the starter bag, so new
  content is playable the moment you start the ROM (toggle in Settings).
- **Real build checks** — runs `make -j$(nproc)` in your checkout (devkitARM
  auto-detected at `/opt/devkitpro` or `~/dkroot/opt/devkitpro`) and parses
  gcc errors; falls back to the simulated consistency check without one.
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
   inserted into the right files (current expansion master layout):
   - `include/constants/species.h` — enum entry between `SPECIES_CUSTOM_START/END`
   - `src/data/pokemon/species_info/custom_pokeforge.h` — generated
     `gSpeciesInfo[]` entries (+ `#include` registration)
   - `src/data/pokemon/level_up_learnsets/custom_pokeforge.h` — generated
     learnsets (+ include in `src/pokemon.c`)
   - `include/constants/{moves,abilities,items,pokemon}.h` — enum entries at
     each table's custom slot
   - `src/data/moves_info.h`, `types_info.h`, `abilities.h`, `items.h` —
     table entries (types: the whole effectiveness matrix is extended)
   - `src/data/wild_encounters.json`, `src/data/trainers.party`,
     `include/constants/opponents.h` — merged structurally
   - `src/starter_choose.c` — starter bag gets your first custom species
4. Run a **build check** (`make`) — or better, a **smart build**, which
   repairs what it flags (see below). If anything goes wrong you can still
   restore the backup — database content *and* patched files are reverted.

Custom species reuse an existing mon's sprites (Mudkip by default, or any
  template like Staryu/Charmander) until you drop real art into
  `graphics/pokemon/<mon>/` — so the base always compiles with zero new
  assets.

A full end-to-end example lives in `scripts/build_demo.py`: it seeds the
"Axolote Demo Hack" project, binds a real checkout, applies everything and
builds a playable `pokeemerald.gba`.

## Smart build — the build check that fixes what it flags

The plain build check reports problems and stops. The **smart build**
(Safety Center → *Smart build (auto-fix)*, or `Ctrl+K` → *Smart build*)
turns that into an active repair loop:

```
preflight (toolchain / submodules / patch-marker / JSON sanity)
   -> make -> parse diagnostics -> FIX -> make -> ... -> verify ROM
```

Every fix is derived from a diagnostic the build itself flagged, applied
through the same apply engine the editors use (marker-wrapped, idempotent,
reversible), and written to an audit trail shown in the check details
(*Auto-fixes* tab).

Fixers included today:

| Flagged issue | Automatic repair |
| --- | --- |
| devkitARM not found / `DEVKITARM` unset | locate the toolchain (standard paths, `PATH`); fall back to the simulated check with install guidance |
| missing git submodule (`tools/…`) | `git submodule update --init --recursive` |
| deleted/drifted generated file (`custom_pokeforge.h`) | regenerated from the project database |
| `redefinition/redeclaration of enumerator 'X'` | rename the colliding constant (e.g. → `X_PF`) and propagate every reference (evolutions, trainer parties, encounters) |
| `'X' undeclared` in PokeForge-generated files | re-validate + repair the owning entities (unknown abilities → `ABILITY_NONE`, stats clamped, dangling trainer/encounter species → safe fallback), then re-apply |
| `duplicate case value` | reassign duplicate numeric ids in the database |
| repeated identical errors, nothing fixable | `make clean` once, full rebuild |
| ROM overflow | honest stop with guidance (content is never deleted automatically) |
| simulated check: duplicate ids, unknown type refs, unapplied plan, missing expansion version | fixed at the database level |
| broken patch markers / invalid `wild_encounters.json` (preflight) | heal or strip the broken block, restore JSON from git, resync every patch from the database |

The loop stops after 8 iterations (configurable) or as soon as an iteration
makes no progress; the remaining errors are reported with guidance.

### Live build progress window

Both the plain build check and the smart build open a **live progress
window**: current phase, overall progress bar, elapsed time and a streaming
console (`make`/gcc output as it happens, errors in red, applied fixes in
green). **Cancel** terminates the whole make process tree mid-build and
records the partial run in the audit trail; **Copy log** puts the console
on the clipboard. The window never blocks the app - you can keep editing
while a ROM builds.

### Thread safety

Builds run on a worker thread so the UI stays responsive, while the SQLite
layer hands **every thread its own connection** (WAL mode, busy timeout).
A `Database` created on the UI thread can be used freely from build workers
- this fixed the `SQLite objects created in a thread can only be used in
that same thread` crash - and worker threads release their connection when
they finish.

Proven end to end against a real checkout:
`scripts/smart_e2e.py` injects real breakages (a trainer party referencing a
nonexistent species, an undeclared ability) into the Axolote Demo Hack and
watches the smart builder repair them with the real devkitARM toolchain and
relink a working 32 MB ROM in a single pass.

## Tests

```bash
python3 tests/test_logic.py           # 43 tests: codegen, db, apply engine, build check, import/export
python3 tests/test_smart_builder.py   # 15 tests: repair loop, streaming, cancellation, cross-thread DB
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
    smart_builder.py        diagnose -> fix -> rebuild loop (the smart builder)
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
