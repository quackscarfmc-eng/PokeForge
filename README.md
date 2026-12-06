# PokéForge Desktop

A **native Python desktop application** — a full port of
[quackscarfmc-eng/PokeForge](https://github.com/quackscarfmc-eng/PokeForge)
(Next.js + Prisma web app) for creating custom Pokémon content in
[pokeemerald-expansion](https://github.com/rh-hideout/pokeemerald-expansion).

Everything runs locally: Tkinter GUI, SQLite storage, C/JSON code generation,
real file patching of your expansion checkout, and smart builds that compile
a real ROM with `make`. **Zero pip dependencies** — Python standard library
only.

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
                                                    │ Smart build  │
                                                    │ fix ⇄ make ⇒ │
                                                    │   ROM (.gba) │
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
| **Build & Safety** | Smart build (real `make` + auto-fix loop → playable ROM), backups, restore, plan history |
| **Project Files** | Browse the whole expansion checkout in-app; PokeForge-patched files marked; open in OS file manager |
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
- **Smart builds that produce ROMs** — a REAL `make -j$(nproc)` in your
  checkout (devkitARM auto-detected at `/opt/devkitpro` or `~/dkroot/opt/devkitpro`),
  an auto-fix loop that repairs what the build flags, and the resulting
  `.gba` published next to the checkout. No checkout or toolchain means an
  honest stop with guidance — never a simulated build.
- **Ctrl+K command palette**, toasts, dark PokéForge-red theme.

## Roadmap features (P0-P4, v1.2)

Implemented from the capability audit & feature roadmap:

| Phase | Feature | Where |
| --- | --- | --- |
| P0 | **Error-to-source jump** — click any gcc diagnostic (or fixer file link) and Project Files opens at `file:line` with the region highlighted | Build & Safety → Details → Issues |
| P0 | **Toolchain doctor** — detects DEVKITPRO/DEVKITARM, gcc/make versions, prints a guided per-distro install checklist, caches the report | Build & Safety status line + smart-build preflight |
| P0 | **Incremental build control** — fingerprint of patched files + DB change counter; unchanged projects skip the compile (`up to date`); explicit *Rebuild (clean)*; per-project build durations | Smart build + Build & Safety |
| P0 | **Fixer pack #1** — pre-build data repair: duplicate constant renumbering, duplicate-ID reassignment, out-of-range stats/PP/levels, empty-learnset guard, party size > 6 truncation, encounter-slot overflow (>12) relocation/drop, unknown-map relocation — every fix audited | Smart build preflight |
| P0 | **Build journal** — every build event persisted to `build_events`, viewable in the build details' *Journal* tab, exportable to a `.log` file | Build & Safety → Details |
| P1 | **Sprite import pipeline** — pure-stdlib PNG codec (decode/encode indexed PNG), transparency-aware 16-colour median-cut quantiser, JASC-PAL writer; art lands in `graphics/pokemon/<mon>/` and is registered via marker blocks in `src/data/graphics/pokemon.h` (INCGFX macros) + `gMonIconPalettes` in `src/graphics.c`; the species entry is repointed with real dimensions | `services/graphics.py` |
| P1 | **Sprite Studio** — per-slot import (front/back/icon/footprint/overworld) with hard constraints, live preview, palette strip, engine-registered badges, precise rejection reasons | Sprite Studio view |
| P1 | **Form system** — Mega Evolution / regional variants: each form is a real species entity; marker-wrapped tables land in `form_species_tables.h` + `form_change_tables.h`; the base entry gains `.formSpeciesIdTable` / `.formChangeTable`; Mega triggers via the chosen hold item | Pokémon editor → Forms tab |
| P1 | **Effect catalog** — `battle_move_effects.h` (280 effects) + `hold_effects.h` parsed into `effects_cache`; searchable pickers with descriptions in the move & item editors | Moves / Items editors |
| P1 | **Cry reference helper** — `cries.h` parsed; the species cry picker lists every real `CRY_*` and warns on unknown ones | Pokémon editor → Identity |
| P2 | **Config Center** — all 27 `include/config/*.h` headers (2 000+ options) indexed with descriptions; searchable table, per-option editor, curated presets (QoL / modern battle / classic feel); overrides are marker-wrapped `#undef`/`#define` blocks that roll back cleanly | Config Center view |
| P2 | **Map-aware encounters** — `data/maps/*/map.json` parsed into `map_index` (939 maps); encounter editor picks real labels and validates unknown ones | Encounters editor |
| P2 | **Trainer AI preset picker** — per-flag descriptions + curated presets (Rookie → Champion) replace raw flag knowledge | Trainers editor |
| P3 | **Emulator launcher** — mGBA/VBA-M autodetect, per-project emulator path in Settings, one-click *Play ROM* (top bar + Build & Safety + palette) | Everywhere |
| P3 | **Demo refresh pipeline** — one command rebuilds the Axolote demo (patches + real-make ROM) | `scripts/build_demo.py`, palette command |
| P4 | **Entity journal + undo** — every create/update/delete journalled; *Undo last change* on the dashboard reverts (create→delete, update→previous values, delete→restore) | Dashboard activity card |
| P4 | **Diff viewer** — unified diff of any checkout file vs git HEAD with marker-aware highlighting | Project Files → Diff |
| P4 | **Project templates** — Starter pack / Battle tower pack skeletons in the new-project wizard | New project wizard |
| P4 | **In-app guide** — the safety loop, smart build, sprites, config and demo walkthrough | Guide view |

New schema (v3, additive): `build_events`, `effects_cache`, `forms`,
`graphics_assets`, `config_options`, `project_config_values`, `map_index`,
`entity_journal`, plus `projects.emulator_path` / `last_build_*` and
`species.icon_pal_index`. Old databases migrate in place on first launch.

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
4. Press **Build ROM (smart build)** — a real make that auto-repairs what
   it flags and produces the `.gba` (see below). If anything goes wrong you
   can still restore the backup — database content *and* patched files are
   reverted.

Custom species reuse an existing mon's sprites (Mudkip by default, or any
  template like Staryu/Charmander) until you drop real art into
  `graphics/pokemon/<mon>/` — so the base always compiles with zero new
  assets.

A full end-to-end example lives in `scripts/build_demo.py`: it seeds the
"Axolote Demo Hack" project, binds a real checkout, applies everything and
builds a playable `Axolote Demo Hack.gba` through the smart builder.

## The smart build — building means fixing

There is no separate "build check" anymore: **every build is a smart
build** (Build & Safety → *Build ROM (smart build)*, or `Ctrl+K` →
*Build ROM (smart build)*). It is an active repair loop that always runs
a REAL `make` and ends with a playable ROM:

```
preflight (checkout / toolchain / submodules / patch markers / JSON sanity)
   -> make -> parse diagnostics -> FIX -> make -> ... -> verify ROM
```

Every fix is derived from a diagnostic the build itself flagged, applied
through the same apply engine the editors use (marker-wrapped, idempotent,
reversible), and written to an audit trail shown in the check details
(*Auto-fixes* tab).

Fixers included today:

| Flagged issue | Automatic repair |
| --- | --- |
| devkitARM not found / `DEVKITARM` unset | hard stop with devkitPro install guidance — a real ROM cannot be compiled, and the smart build NEVER falls back to a simulation |
| no expansion checkout bound | hard stop with guidance (bind in Settings / New project / pick the demo folder); the UI offers to bind one on the spot |
| missing git submodule (`tools/…`) | `git submodule update --init --recursive` |
| deleted/drifted generated file (`custom_pokeforge.h`) | regenerated from the project database |
| `redefinition/redeclaration of enumerator 'X'` | rename the colliding constant (e.g. → `X_PF`) and propagate every reference (evolutions, trainer parties, encounters) |
| `'X' undeclared` in PokeForge-generated files | re-validate + repair the owning entities (unknown abilities → `ABILITY_NONE`, stats clamped, dangling trainer/encounter species → safe fallback), then re-apply |
| `duplicate case value` | reassign duplicate numeric ids in the database |
| repeated identical errors, nothing fixable | `make clean` once, full rebuild |
| ROM overflow | honest stop with guidance (content is never deleted automatically) |
| broken patch markers / invalid `wild_encounters.json` (preflight) | heal or strip the broken block, restore JSON from git, resync every patch from the database |
| a fixer crashes | quarantined: recorded as a NOTED fix, the build continues (a fixer bug can never kill the run) |

The loop stops after 8 iterations (configurable) or as soon as an iteration
makes no progress; the remaining errors are reported with guidance. On
success the linked `.gba` is **published next to the checkout** (e.g.
`AxoloteDemoHack/Axolote Demo Hack.gba`) so the project folder always
contains the playable game.

### Live build progress window

Every smart build opens a **live progress window**: current phase, overall
progress bar, elapsed time and a streaming console (`make`/gcc output as it
happens, errors in red, applied fixes in green). **Cancel** terminates the
whole make process tree mid-build and records the partial run in the audit
trail; **Copy log** puts the console on the clipboard. The window never
blocks the app - you can keep editing while a ROM builds.

### Thread safety

Builds run on a worker thread so the UI stays responsive, while the SQLite
layer hands **every thread its own connection** (WAL mode, busy timeout).
A `Database` created on the UI thread can be used freely from build workers
- this fixed the `SQLite objects created in a thread can only be used in
that same thread` crash - and worker threads release their connection when
they finish.

Proven end to end against a real checkout:
`scripts/e2e_inject.py` injects real breakages (a trainer party referencing a
nonexistent species, an undeclared ability) into the Axolote Demo Hack and
watches the smart builder repair them with the real devkitARM toolchain and
relink a working 32 MB ROM in a single pass.

## Project Files — the checkout in your file explorer

The **Project Files** view browses the project's actual expansion checkout:

* a lazy directory tree (huge folders like `build/` load on demand),
* every file carrying a PokeForge patch is marked green (marker blocks
  are highlighted in the preview),
* text preview for source/JSON files, quick file-name search,
* **Open in file manager** reveals the folder with the OS file explorer,
  **Reveal** jumps to the selected file's folder.

The demo project ships as exactly that: a real folder
(`AxoloteDemoHack/`) containing the full pokeemerald-expansion checkout
with every demo patch applied, plus the built `Axolote Demo Hack.gba` —
browsable in its entirety, buildable with `make`, revertible with git.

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
