# PokéForge Desktop

[Quickstart](docs/quickstart.md) · [Safety model](docs/safety.md) · [Compatibility](docs/compatibility.md) · [Changelog](CHANGELOG.md)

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

## The safety core (v1.3 — reliability rework)

Every finding of the December 2026 repository analysis is implemented:

| analysis finding | what ships now |
| --- | --- |
| Non-transactional patching | A **central transaction manager** (PF-001..003): preflight → stage → validate → atomic `os.replace` → atomic DB commit, with rollback restoring the checkout byte-identically. Failure injection at every phase is part of the test suite (PF-010). |
| Backup created after modification | The recovery-point backup — now a **versioned, hash-verified snapshot manifest covering every project-owned table** (PF-004) — is written *before* the first byte changes (PF-003), with restore preview + validated restoration. |
| Config Center bypass | Config Center writes go through the same transaction API — one transaction per multi-header update; a **#if-aware parser** indexes conditional options and reports unsupported constructs instead of guessing them (PF-007/017). |
| Destructive repairs | The `git checkout --` restore is **gone**. Repairs are classified safe / confirm / lossy; the default policy is **diagnostics-first** — lossy repairs are only ever recommendations with instructions (PF-005/006). |
| Incomplete fingerprints | The **build manifest** hashes every input class: expansion revision + submodules, database *content*, config values, graphics assets, generated sources, generator version, toolchain version, build options (PF-008). |
| Brittle anchors | A **structural compatibility framework** detects every anchor before patching; missing anchors are fatal `IncompatibleExpansion` reports, never silent appends (PF-009/011/012). |
| ROM selection by mtime | Successful builds record the **exact artifact** (path + sha1 + header validation); the emulator launches that artifact (PF-028). |

## Visual battle-mechanics authoring (PF-020..025)

The **Mechanics Lab** turns battle behaviour into data you can see:

- **Move effects** — structured flows (deal damage → chance gate → inflict
  status → stat change → weather/terrain → recoil → multi-hit → switch out)
  that generate pret-style battle scripts, with branch support, validation
  of unsupported combinations and a live source preview.
- **Abilities** — event triggers (switch-in, damage taken, move used,
  end-of-turn, faint, weather/terrain change), each with its own flow.
- **Statuses** — duration, tick timing, damage-over-time, restrictions.
- **Items** — use contexts, consumption rules, on-use flows.
- **Battle conditions** — custom field conditions with end-of-turn ticks.
- **Advanced escape hatch** — every generated file documents its C hook
  points; a `custom_c_hook` op marks where engine code is needed.

## Project-to-project workflow (PF-029..031)

- **Dependency Explorer** — the full reference graph; dangling references
  and orphaned entities are surfaced *before* you delete or rename.
- **Compare & Migrate** — per-table project diff + dry-run + audited
  migration with id remapping and conflict handling.
- **Complete bundles** — export/import now carries forms, config values,
  mechanics graphs and graphics asset records.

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
  checkout, an auto-fix loop that repairs what the build flags, and the
  resulting `.gba` published next to the checkout. No checkout or toolchain
  means an honest stop with guidance — never a simulated build.
- **devkitPro discovery that actually finds your toolchain** — env
  overrides (`POKEFORGE_DEVKITPRO` / `DEVKITPRO`), the *Toolchain*
  setting in Settings, standard roots, PATH derivation and a bounded
  filesystem scan around the app; a devkitARM installed anywhere is
  found, and Settings → *Toolchain (devkitPro)* lets you browse to it,
  re-detect and test it.
- **Error-log system** — a rotating application log
  (`~/.local/share/pokeforge/logs/pokeforge.log`), one **full untruncated
  log per smart build** (`logs/builds/<timestamp>-smart-build.log`, the
  DB only keeps the tail), uncaught exceptions from every thread and Tk
  callback captured with tracebacks, an in-app log viewer, *Copy
  diagnostics* / *Open full build log* / *Export log* buttons, and every
  stopped build points at its log file.
- **Ctrl+K command palette**, toasts, dark PokéForge-red theme.

## Roadmap features (P0-P4)

(Original v1.2 roadmap plus the December 2026 analysis work — see [CHANGELOG.md](CHANGELOG.md) for the v1.3 reliability + mechanics rework.)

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

The SQLite schema is at **v5** and every migration is additive. v3 added
`build_events`, `effects_cache`, `forms`, `graphics_assets`,
`config_options`, `project_config_values`, `map_index`, `entity_journal`,
plus `projects.emulator_path` / `last_build_*` and `species.icon_pal_index`;
v4 added the transaction journal, build artifacts and mechanics tables; v5
added crash-recovery columns (`transactions.resolved`,
`recovered_state`, …), the PF-101 engine pin (`projects.engine_lock_json`)
and the PF-105 plan hash guard (`change_plans.before_hashes_json`). Old
databases migrate in place on first launch. `scripts/check.py` fails the
build if `APP_VERSION`, the pyproject version, the schema version or any
generated compatibility document ever drifts out of sync.

## Requirements

- Linux with Python **3.10+**
- `python3-tk` (Debian/Ubuntu: `sudo apt install python3-tk`)
- To build from source: `gcc`, `make` (`sudo apt install build-essential`)
- Optional for cloning/patching: `git`

The ROM build toolchain itself (devkitARM, make, git, python3) does **not**
need to be installed by hand: on first launch (and before every smart build)
PokeForge detects what is missing and **prompts to install it automatically**
for the detected operating system - see "Toolchain setup & dependencies".

## Toolchain setup & dependencies (automatic)

PokeForge detects your OS (Linux distribution / macOS / Windows), the
package manager and every component a real ROM build needs (devkitARM,
GNU make, git, python3, host gcc). When something is missing it offers to
install everything with the correct commands for your system:

- **Debian/Ubuntu (apt)**: installs host tools, downloads the official
  `devkitpro-pacman` .deb from GitHub releases (or the documented
  `apt.devkitpro.org` installer script when GitHub is unreachable), then
  `dkp-pacman -S devkitARM gba-tools`.
- **Arch (pacman)**: enables the current official `[dkp-libs]` +
  `[dkp-linux]` repositories (cleaning up the outdated single-repo block
  older versions wrote, whose URL returns 404 today), imports the
  devkitPro signing key and installs the toolchain with the system pacman.
- **Fedora/RHEL/openSUSE/Alpine/Void**: installs host tools plus the
  `pacman` package, then uses the same devkitPro repository route.
- **Any other Linux**: downloads the official devkitARM component packages
  straight from the devkitPro repository databases and unpacks them into
  `~/opt/devkitpro` - no package manager needed.
- **Windows**: `winget` for git/python (with manual-installer fallbacks),
  then the official devkitPro installer (keep GBA Development selected).
- **macOS**: Homebrew/CLT for host tools, then the devkitPro pacman .pkg.

### Fallbacks for every requirement

Every step carries ordered fallback strategies, so a failing primary
mirror does not abort the install:

- pacman repository setup retries with a forced database refresh
  (`-Syy`), an alternate repository layout, and finally a best-effort
  configuration that lets the plan continue;
- the devkitARM step retries with explicit package names, with
  devkitPro's own `dkp-pacman` when installed, and at last with the
  mirror-independent direct download from `pkg.devkitpro.org`;
- host package installs retry without a database refresh (apt), from the
  local cache (dnf), or with a forced refresh (pacman);
- winget/brew/GitHub-download steps fall back to the documented official
  installer scripts and download pages.

The live console shows `RETRY` lines as each alternative is attempted and
marks steps finished via a fallback as `OK ... (via fallback ...)`. A step
only fails after every strategy failed, and the official manual guide is
shown at that point.

The installer streams every command into a live console, requests
administrator rights through the OS (sudo / pkexec; on a terminal-less
system it writes a ready-made `install-root-*.sh` script you can run
yourself), skips steps that are already satisfied, can be cancelled, and
keeps a full per-run log under `~/.local/share/pokeforge/logs/toolchain/`.
It is always available from Settings -> Toolchain -> "Install missing
dependencies...", the Ctrl+K command palette, and the prompt shown before
a smart build on a machine that cannot compile yet.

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
| devkitARM not found anywhere | hard stop with the per-distro install checklist AND the two ways to point PokeForge at an existing install (Settings → Toolchain, `POKEFORGE_DEVKITPRO`) — a real ROM cannot be compiled, and the smart build NEVER falls back to a simulation |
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

### Error logs: nothing is lost

The DB row of a build keeps only the last 20 KB of make output; the error-log
system keeps everything else:

* `~/.local/share/pokeforge/logs/pokeforge.log` — rotating app log
  (uncaught exceptions from any thread and any Tk callback, toolchain
  discoveries, build outcomes), viewable in-app from Settings → *View app
  log*.
* `~/.local/share/pokeforge/logs/builds/<timestamp>-smart-build.log` — the
  FULL make output and every builder event of that run, referenced by the
  build's check row (`log_file` column), linked from the check details
  (*Open full build log…*) and included in *Export log…*.
* The progress window and the Build & Safety status line print the full-log
  path whenever a build stops, and *Copy diagnostics* puts a complete
  summary (outcome, errors, fixes, log paths) on the clipboard for bug
  reports.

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

One gate for everything (`scripts/check.py` — exactly what CI runs):

```bash
python3 scripts/check.py              # 15 suites: unit + integration + failure injection
xvfb-run -a python3 tests/test_gui_smoke.py   # GUI walk of all 22 views + screenshots
python3 scripts/rom_smoke.py           # structural ROM smoke test (PF-027)
```

The per-suite coverage:

```text
tests/test_logic.py                 43 tests: codegen, db, apply engine, build check, import/export
tests/test_smart_builder.py         15 tests: repair loop, streaming, cancellation, cross-thread DB
tests/test_transactions.py          12 tests: transaction manager + failure injection at EVERY phase (PF-010)
tests/test_snapshots.py               5 tests: complete snapshots, tamper detection, full restore round-trip (PF-004)
tests/test_compat.py                12 tests: structural detection, strict anchors, legacy rejection, pinned matrix (PF-009/013)
tests/test_build_manifest.py        15 tests: every input class invalidates; exact ROM artifacts (PF-008/028)
tests/test_repair_policy.py          7 tests: diagnostics-first repairs, quarantine, classifications (PF-005/006)
tests/test_mechanics.py            25 tests: op library, graph validation, script gen, transactional apply (PF-020..025)
tests/test_config_center.py          9 tests: transactional writes, #if-aware parser (PF-007/017)
tests/test_integration_workflow.py    2 tests: full create/apply/edit/idempotence/delete/restore on every content type (PF-026)
tests/test_workflow_tools.py        10 tests: deps, compare/migrate, bundles, plugins (PF-029/030/031/036)
tests/test_roadmap.py               33 tests: sprite pipeline, forms, map index, emulator, incremental...
tests/test_editors.py               11 tests: every editor dialog (Tk)
tests/test_gui_smoke.py              1 walk: boots the real app, screenshots every view
```

## Project layout

```
main.py                     entry point
pokeforge/
  constants.py              port of src/lib/poke-constants.ts
  codegen.py                port of src/lib/poke-codegen.ts (generators, validators, plans)
  db.py                     SQLite schema + repositories (new pythonic schema)
  seed.py                   demo data (port of scripts/seed.ts)
  compat/                    expansion compatibility framework (PF-011..013)
  plugins/                   plugin architecture (PF-036)
  services/
    transactions.py         THE central transaction manager (PF-001..003)
    atomic_io.py            atomic writes / two-phase deletes (PF-002)
    generated_checks.py     structural validation of staged outputs (PF-014)
    projects.py             expansion cloning / version detection / checkouts
    apply_engine.py         validate -> plan -> backup-first -> transactional patch
    smart_builder.py        diagnose -> fix -> rebuild loop (diagnostics-first)
    build_repair.py         classified repairs: safe / confirm / lossy (PF-006)
    build_manifest.py       every build input, hashed (PF-008)
    rom_validate.py         ROM artifact validation + exact selection (PF-027/028)
    config_center.py        transactional config editor, honest parser (PF-007/017)
    mechanics.py            visual battle-mechanics authoring (PF-020..025)
    graphics.py             transactional sprite pipeline + asset removal
    forms.py                form tables + transformation model (PF-024)
    map_index.py            map index with parsed/malformed/missing diagnostics (PF-018)
    effects_catalog.py      conditional effect availability (PF-019)
    deps.py                 dependency explorer (PF-029)
    project_tools.py        compare + migrate (PF-030)
    external_tools.py       PoryMap / PoryScript / HMA (PF-033..035)
    exporter.py             complete code + data bundles (PF-031)
  ui/
    app.py                  shell: sidebar, topbar, router, command palette
    theme.py                dark theme + portable font handling
    widgets.py              pokeball icon, toasts, badges, forms, plan viewer...
    project_picker.py       project manager + new-project wizard
    views/                  the 15 views
build-linux.sh              Nuitka build script (Linux)
build-windows.ps1           Nuitka build script (Windows)
build-macos.sh              Nuitka build script + .app bundle (macOS)
scripts/check.py            the one test gate (exactly what CI runs)
scripts/rom_smoke.py         ROM artifact + emulator smoke test
docs/                       quickstart, safety model, compatibility, plugins, releases
.github/workflows/          CI (tests + packaging + hygiene) and the release pipeline
tests/                      15 suites incl. failure injection + the pinned fixture matrix
```

## Credits

- Original web app: [quackscarfmc-eng/PokeForge](https://github.com/quackscarfmc-eng/PokeForge)
- Target engine: [rh-hideout/pokeemerald-expansion](https://github.com/rh-hideout/pokeemerald-expansion)
- This is a fan-made tool for Pokémon ROM hacking. Pokémon is a trademark of
  Nintendo / Creatures Inc. / GAME FREAK inc.
