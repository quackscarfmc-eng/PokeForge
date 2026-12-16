# Quickstart — your first custom Pokémon, from zero to a playable ROM

This guide takes you from a fresh PokeForge install to a ROM containing your
own Pokémon, move, and battle behaviour — safely, step by step.

## 1. What you need

- **Python 3.10+** with Tkinter
  (Debian/Ubuntu: `sudo apt install python3-tk`; Windows: included with the
  python.org installer; macOS: `brew install python-tk`).
- **Git** (to clone the expansion).
- **devkitPro / devkitARM** — only needed to *compile* ROMs. Install it from
  <https://devkitpro.org> and either set `DEVKITPRO`/`DEVKITARM` or point
  Settings → *Toolchain (devkitPro)* at it. The **Toolchain Doctor** in
  Build & Safety prints an OS-specific checklist when it is missing.
- **An emulator** (mGBA or VBA-M) to play the ROM. Autodetected from PATH,
  or set per project in Settings.

Run the app from source:

```bash
python3 main.py
```

## 2. Create a project

**New project → Clone pokeemerald-expansion** picks the latest master (or a
release tag) and syncs the ID counters from the checkout's real headers.
You can also **attach an existing checkout** or start **blank** for editing
without patching files yet.

## 3. Create content

- **Pokémon view** — base stats, typing, abilities, learnset, evolutions,
  graphics references. Hit *Save*, then *Plan* to preview every file the
  change will touch, then *Apply*.
- **Moves / Types / Abilities / Items / Statuses** — structured editors with
  validation.
- **Mechanics Lab** — author a custom *move effect* visually: add steps
  (deal damage → 30% chance → inflict sleep), preview the generated battle
  script, then Apply. The same lab models ability triggers, status tick
  behaviour, item on-use flows and custom battle conditions.
- **Sprite Studio** — import real PNG art per slot (front/back/icon/
  footprint/overworld); it is quantised, registered in the graphics headers
  and repoints the species entry — transactionally, so a rejected import
  changes nothing.
- **Config Center** — thousands of engine options with descriptions;
  unsupported constructs (expressions, function-like macros) are *reported*,
  never guessed.

## 4. Build and play

**Build & Safety → Smart build** runs a real `make`, auto-fixes safe issues,
and stops with precise diagnostics when it cannot proceed honestly. The
exact ROM the build produced is recorded as a *build artifact* — **Play ROM**
launches that artifact, never a guess.

```bash
python3 scripts/rom_smoke.py <project-id> --json   # structural ROM smoke test
```

## 5. If anything goes wrong

Every modification goes through the **transaction manager**: before/after
hashes are journaled per file, and any failure rolls the checkout back
byte-identically. **Backups** are complete, versioned snapshots — restore
them from Build & Safety, and preview exactly what a restore will do first.

See [safety.md](safety.md) for the full safety model,
[compatibility.md](compatibility.md) for supported expansion revisions, and
[troubleshooting.md](troubleshooting.md) for common fixes.
