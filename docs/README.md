# PokeForge documentation

| doc | what it covers |
| --- | --- |
| [quickstart.md](quickstart.md) | zero to a playable ROM with your own content |
| [safety.md](safety.md) | the transaction manager, snapshots, repair policy — the full safety contract |
| [compatibility.md](compatibility.md) | supported expansion profiles, structural detection, the pinned test matrix |
| [toolchain.md](toolchain.md) | devkitPro install + tiered detection + build problems |
| [troubleshooting.md](troubleshooting.md) | symptom → honest fix, for every subsystem |
| [plugins.md](plugins.md) | writing, loading and quarantining plugins |
| [release.md](release.md) | one version number, three platforms, one tag |

## The two-minute orientation

1. **Everything that writes to your checkout is a transaction.** Read
   [safety.md](safety.md) — it is short and you can verify every claim in
   the journal.
2. **The Mechanics Lab is where new gameplay lives.** Moves, abilities,
   statuses, items and battle conditions become flows you can see and edit.
3. **Builds are honest.** "Up to date" means *provably* unchanged; the
   launcher uses the exact recorded artifact; failures stop with actionable
   diagnostics and never destroy your data.

## Test & CI structure

```bash
python3 scripts/check.py          # the exact gate CI runs (15 suites)
python3 tests/test_gui_smoke.py    # GUI walk under Xvfb (all 22 views)
python3 scripts/rom_smoke.py       # structural ROM artifact smoke test
```

`.github/workflows/`:

- `ci.yml` — tests (py3.10–3.13) + packaging + repository hygiene
- `e2e-real-build.yml` — weekly/manual real ROM build on a pinned expansion
- `release.yml` — Linux/Windows/macOS artifacts from a version tag
