# The PokeForge safety model

PokeForge writes to your expansion checkout. This document is the contract
for how it does that — and how you can verify every claim.

## The transaction manager (every modification, no exceptions)

Every write to the checkout — species/move/... applies, Config Center
overrides, sprite imports, form tables, mechanics scripts — goes through
one central transaction manager (`pokeforge/services/transactions.py`):

```
PREPARING     preflight: required files must exist; directory writable
   ↓ stage    all new file contents are staged in memory + temp files
   ↓          (temp files live on the SAME filesystem as their targets)
VALIDATING    structural validators run against the staged outputs
   ↓          BEFORE anything is written (brace balance, marker balance,
              JSON well-formedness — no placeholders)
COMMITTING    os.replace() swaps each staged file in atomically; a crash
   ↓          can never leave a truncated source file behind
   ↓ DB ops   deferred database operations run in ONE atomic commit
COMMITTED     the journal row records every file + before/after sha1
```

Any failure at any point triggers `ROLLING_BACK`: every already-swapped file
is restored from its before-snapshot, created files are deleted, and the
database transaction rolls back. The transaction ends `ABORTED` with the
original error recorded. You can watch the journal:

```
sqlite3 ~/.local/share/pokeforge/pokeforge.db \
  "select id,label,state,error,created_at from transactions order by created_at desc limit 10"
```

**Failure injection is part of the test suite** (`tests/test_transactions.py`):
failures are simulated before the first file swap, between swaps, after all
swaps, and during the database phase; every test asserts the checkout is
byte-identical afterwards.

## Snapshots and backups (PF-004)

Every backup is a **versioned manifest covering every project-owned table**:
species (with learnsets + evolutions), moves, types, abilities, items,
statuses, encounters, trainers (with parties), forms, graphics asset records,
config values and mechanics graphs — plus the per-table row counts and
SHA-1 content hashes.

- `verify_backup` recomputes every hash → tampering/corruption is detectable.
- `restore_preview` shows, per table, what a restore will change — before you
  run it.
- `restore_backup` validates the outcome (row counts must match exactly) and
  raises if the restore is incomplete.
- Restoring creates an automatic backup of the current state first, so a
  restore itself is undoable.

## Diagnostics-first repairs (PF-005/PF-006)

The smart builder classifies every repair:

| class | examples | default policy |
| --- | --- | --- |
| safe | duplicate-ID renumbering, stat clamping | applied automatically |
| confirm | constant renaming, empty-learnset guards, encounter relocation | reported, applied with the *auto* policy |
| lossy | dropping unknown references, party truncation | reported, applied only with explicit *all* approval |

The destructive `git checkout -- <file>` restore is **gone**. When
`wild_encounters.json` is broken the builder: keeps your file, preserves a
`.pokeforge-broken-<timestamp>` copy, explains the fix, and stops — never
destroys content that may exist nowhere else.

Change the policy per project in **Settings → Repair policy**.

## Compatibility before patching (PF-009/011/012)

Before any apply, the structural requirements of that feature are checked
against your checkout (files, enum anchors, table initializers, symbols —
detected across layout variants). A missing anchor is a **fatal
incompatibility with an actionable message** — never a silent append into
the wrong place. See [compatibility.md](compatibility.md).

## Build honesty (PF-008/028)

A build is only "up to date" when **every input** is provably unchanged:
expansion revision + submodules, database content (hashes, not timestamps),
config values, graphics assets, generated sources, generator version,
toolchain version, build options. Successful builds record the **exact ROM
artifact** (path, sha1, size, header validation); the emulator launches that
artifact. When no artifact exists, the launcher says so instead of guessing
by modification time.

## What PokeForge never does

- never writes an expansion file outside a transaction
- never deletes or truncates your data via automatic repair
- never guesses an insertion point it could not detect
- never claims a build succeeded when it stopped
- never marks a project "up to date" from a partial fingerprint
