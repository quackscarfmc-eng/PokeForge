# Expansion compatibility

PokeForge targets **rh-hideout/pokeemerald-expansion** (the master family
as of December 2026, 1.7+). It never guesses a source layout: before any
apply it structurally verifies the anchors that feature needs.

## Supported profiles

| profile | layout | status |
| --- | --- | --- |
| `expansion-master-2026-12` | `SPECIES_CUSTOM_START/END` range, `species_info/gen_9_families.h`, `MOVES_COUNT_DYNAMAX`, `gBattleScriptsForMoveEffects` | fully supported; exercised by the pinned test fixtures |
| `expansion-legacy-1.6` | older enum/table layouts | **detected, not patched** — applies are rejected with a compatibility report instead of guessing |

## How detection works

Each feature declares its structural requirements
(`pokeforge/compat/profiles.py`): required files, enum anchors, array
initializer terminators, JSON structures, and symbol tables that may live in
one of several candidate files (detected, not assumed). `detect_report()`
runs every requirement against your checkout and produces an explainable
report:

```
profile: pokeemerald-expansion master (Dec 2026 family, 1.7+)
  ability                  supported
  config                   supported
  encounters              supported
  forms                    supported
  mechanics                NOT supported — missing: battle_scripts_effects_table
  ...
```

`ensure_supported()` raises `IncompatibleExpansion` with the full list of
what was looked for and where — before a single byte is staged.

## Strict anchors (PF-009)

Insertion helpers never fall back to appending when an anchor is missing:
`AnchorNotFound` propagates, the transaction aborts, and the compatibility
report tells you which requirement is stale. Only fully PokeForge-owned
trailing blocks (custom status defines, config override blocks) are
deliberate appends.

## The pinned test matrix (PF-013)

`tests/fixture_builder.py` builds miniature checkouts in two flavours:

- **master** — the complete supported layout; every feature must apply,
  build-check and restore cleanly;
- **legacy** — the same tree minus the custom-species anchors; every apply
  must be **rejected without modifying the checkout**.

Adding support for a new expansion revision means adding a profile with its
markers and (when needed) extending requirement lists — never weakening
detection.

## If your checkout is rejected

1. Read the report: it names every missing file/anchor with the pattern it
   looked for.
2. Common causes: an upstream rename (pin to a supported tag), a stripped
   checkout, or a different fork.
3. You can inspect what PokeForge would check:
   ```python
   from pokeforge.compat import detect_report
   r = detect_report("/path/to/checkout")
   print("\n".join(r.summary_lines()))
   ```
