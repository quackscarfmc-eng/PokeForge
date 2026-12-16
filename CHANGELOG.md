# Changelog

## 1.3.0 — reliability rework + visual mechanics (analysis implementation)

Implements every work package (PF-001..PF-038) of the December 2026
repository analysis.

### P0 — reliability and data protection
- **PF-001** central transaction manager: preflight → stage → validate →
  atomic replace → atomic DB commit, with the PREPARING/VALIDATING/
  COMMITTING/COMMITTED/ABORTED/ROLLING_BACK state machine journaled in the
  new `transactions` table.
- **PF-002** atomic file replacement (temp file on the same filesystem +
  fsync + `os.replace`); two-phase deletes.
- **PF-003** the recovery-point backup is created before the first byte of
  the checkout changes; file records attach after the commit.
- **PF-004** complete versioned snapshot manifests (format v2) covering
  every project-owned table incl. forms, mechanics, config values and
  graphics records — per-table hashes, tamper detection, restore preview,
  validated restoration.
- **PF-005** the destructive `git checkout --` repair is removed; broken
  checkout files are quarantined (copy preserved) and reported.
- **PF-006** repairs classified safe/confirm/lossy with a per-project
  policy (default diagnostics-first; lossy requires explicit approval).
- **PF-007** Config Center writes go through the transaction manager.
- **PF-008** build manifests hash every input class (expansion revision +
  submodules, DB content, config, assets, generated sources, generator
  version, toolchain, options); "up to date" requires all of them unchanged.
- **PF-009** unknown patch anchors raise `AnchorNotFound` instead of
  appending blindly.
- **PF-010** failure-injection tests at every transaction phase.

### P1 — compatibility and correctness
- **PF-011..013** expansion compatibility framework: structural detection
  across layout variants, versioned profiles, the pinned fixture matrix.
- **PF-014** structural validation of staged outputs (brace/marker balance,
  JSON well-formedness, placeholder detection) before any write.
- **PF-015** graphics import + complete transactional asset removal.
- **PF-016/026** forms and full-workflow integration tests on isolated
  pinned checkouts.
- **PF-017** #if-aware Config Center parser with unsupported-construct
  reporting (function-like macros, expression values, continuations).
- **PF-018** map index distinguishes parsed/malformed/missing/incomplete.
- **PF-019** conditionally compiled effects carry their guard;
  availability is computed against the project's config values.

### P2 — gameplay development
- **PF-020..025** the Mechanics Lab: visual move-effect flows, ability
  event triggers, status tick models, item use flows and custom battle
  conditions — validated graph models, battle-script generation, source
  preview, C escape hatch, transactional apply; advanced form
  transformation model (timed/conditional reversion) for forms.

### P3 — testing and workflow
- **PF-026..028** integration suites, a ROM smoke harness, and exact build
  artifact tracking (`build_artifacts`) used by the emulator launcher.
- **PF-029** dependency explorer (graph, dangling refs, orphans).
- **PF-030** project comparison + audited migration.
- **PF-031** export/import bundles now carry forms, config, mechanics and
  asset records.
- **PF-032** CI: tests on Python 3.10–3.13, packaging, hygiene, version
  consistency, plus a weekly real-build E2E on a pinned expansion.

### P4 — ecosystem and usability
- **PF-033..035** PoryMap / PoryScript / Hex Maniac Advance integrations
  (detected, honest, non-destructive).
- **PF-036** plugin architecture with quarantined failures and validation
  hooks wired into plan creation.
- **PF-037** cross-platform release pipeline (Linux/Windows/macOS) from a
  single version tag; one authoritative version number.
- **PF-038** docs/ quickstart, safety, compatibility, toolchain,
  troubleshooting, plugins, release guides + an in-app guide refresh.

### Hygiene
- Removed tracked `__pycache__` bytecode and the committed `.env`;
  comprehensive `.gitignore` + `.env.example`; schema v4 migrations are
  additive and run in place on old databases.
