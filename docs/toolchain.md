# Toolchain guide

The smart build compiles a **real** ROM with a real toolchain. This guide
gets that toolchain installed and detected.

## What the build needs

| tool | why | check |
| --- | --- | --- |
| devkitARM (devkitPro) | `arm-none-eabi-gcc` + GBA libraries | Toolchain Doctor (Build & Safety) |
| GNU make | drives the expansion build | `make --version` |
| git | cloning, revision manifests | `git --version` |

## Installing devkitPro

- **Linux**: follow <https://devkitpro.org/wiki/Getting_Started>, then
  `export DEVKITPRO=/opt/devkitpro; export DEVKITARM=/opt/devkitpro/devkitARM`.
- **macOS**: `brew install --cask devkitpro` or the official installer.
- **Windows**: the devkitPro installer, then ensure `DEVKITPRO` is set
  (the installer does it for you).

You can also set **POKEFORGE_DEVKITPRO** (highest priority) or browse to
the install in **Settings → Toolchain (devkitPro)** and press *Test* — the
doctor invokes the real compiler with `--version` and reports the result.

## Detection tiers

The Toolchain Doctor looks in this order and tells you which tier matched:

1. `POKEFORGE_DEVKITPRO` env override
2. the per-project toolchain path from Settings
3. `DEVKITPRO`/`DEVKITARM` environment variables
4. standard roots (`/opt/devkitpro`, `/Applications/devkitpro/`, ...)
5. PATH derivation
6. a bounded filesystem scan around the app (finds a devkitARM anywhere)

## Common problems

**`devkitARM not found`** — the doctor prints a per-distro install
checklist; follow it, then press *Re-detect*.

**Submodules missing** — PokeForge runs `git submodule update --init --recursive`
for you when the preflight finds uninitialized submodules.

**`ROM does not fit`** — you exceeded the 32 MB GBA region; remove content
or set up a ROM expansion. PokeForge will not delete content for you.

**Incremental build says up-to-date but I changed something** — the
manifest hashes *every* input class (database content, config, assets,
generated sources, expansion revision, toolchain). If it still claims
up-to-date, run **Rebuild (clean)**; the *why* is shown by
`incremental.why_not_up_to_date()` in the build details.
