# Troubleshooting

Symptoms, causes, and the honest fix.

## Applies

**"This pokeemerald-expansion checkout is not compatible with the X feature"**
Your checkout is missing the structural anchors for that feature (list in
the message). Pin to a supported revision (see docs/compatibility.md) —
PokeForge refuses to guess, which is exactly what you want. Nothing was
modified.

**Apply fails and the error mentions "rolled back"**
Good: the transaction worked. Read the cause line (missing file, failed
validation, injected failure). The checkout is byte-identical to before;
fix the cause and re-apply. Check the transaction journal (Build & Safety
→ Journal, or the `transactions` table) for the full state history.

**A required file was missing during apply**
The checkout changed under us (rare) or a compat requirement is stale for
your revision. Run the compatibility report
(`pokeforge.compat.detect_report`) and compare with
`docs/compatibility.md`.

## Builds

**Smart build stops with "wild_encounters.json is broken"**
The file is invalid JSON. PokeForge kept it and preserved a
`.pokeforge-broken-<timestamp>` copy next to it; fix the JSON (usually a
stray comma) and re-run. It will never git-restore over your edits.

**The build fixed things I did not approve**
It did not — safe repairs (id clamps, renumbering) run automatically;
everything else is reported as a recommendation. See the
`data-repair-recommendations` entry in the build details, and Settings →
Repair policy for the escalation levels.

**"ROM is up to date" but I expected a rebuild**
The manifest tracks every input class. The build details name what
changed; if you still disagree, use **Rebuild (clean)** — it forces
`make clean` + full rebuild and records a fresh artifact.

**Play ROM asks about an "unverified ROM"**
No build artifact is recorded for this project (for example, you copied a
ROM in by hand). Launching is allowed, but the honest path is a smart
build so the exact artifact gets tracked and validated.

## Data

**Restore failed with "Restore validation failed"**
The counts did not match after restoration — this raises loudly instead of
silently lying. The automatic pre-restore backup still exists; restore that
one, then open the journal to see which table mismatched.

**verify_backup reports tampering**
The snapshot's content hashes no longer match (a `snapshot_json` edited
outside the app, or corruption). Restore from an earlier backup; the
report names the affected table.

## Mechanics Lab

**"model failed validation — fix it in the Mechanics Lab"**
A stored graph became invalid (usually after hand-editing the JSON). The
Mechanics Lab shows the exact issues per node; fix and re-apply. Invalid
models are never written to the checkout.

**My generated script names a command the assembler rejects**
The generator emits pret-style battle-script commands and every file
carries a "verify with a smart build" header — the assembler is the final
judge. The smart build's diagnostic links jump straight to the line; fix
the flow (or use the *Call custom script* op with a script you wrote) and
re-apply.

## Tooling

**No GBA emulator found** — install mGBA/VBA-M on PATH or set the path in
Settings. **PoryMap/PoryScript/HMA rows say "not found"** — those are
optional external tools; the integration row in Settings prints the install
source and a per-tool action when present.

**A plugin disappeared** — check Settings → External tools & plugins: a
raising hook quarantines the plugin with its traceback instead of crashing
the app.
