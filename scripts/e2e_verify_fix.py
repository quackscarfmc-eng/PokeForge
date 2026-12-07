#!/usr/bin/env python3
"""End-to-end verification of the ROM-build fix + error-log system.

Reproduces the USER'S failure scenario and the repair loop against the
real pokeemerald-expansion checkout and the real devkitARM toolchain,
with NO DEVKITPRO/DEVKITARM env vars and NO toolchain on PATH:

  1. fresh app database + demo project bound to the real checkout
  2. inject two REAL compile breakages into the project data and patch
     them into the checkout (the old build check would just flag these):
       - a trainer party references SPECIES_GONE (exists nowhere)
       - Stelluxe's ability is ABILITY_MYSTERY (exists nowhere)
  3. run the smart build exactly like the UI does
  4. assert: toolchain found via the new tiered discovery, gcc errors
     diagnosed and auto-fixed, a fresh playable ROM linked + published,
     and the full per-build log written to disk

Usage: python3 scripts/e2e_verify_fix.py
"""
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# the user's machine: no toolchain env vars, nothing on PATH
for k in ("DEVKITPRO", "DEVKITARM", "POKEFORGE_DEVKITPRO"):
    os.environ.pop(k, None)

from pokeforge.db import Database                     # noqa: E402
from pokeforge.seed import seed_demo_project          # noqa: E402
from pokeforge.services import apply_engine           # noqa: E402
from pokeforge.services import smart_builder          # noqa: E402
from pokeforge.services import toolchain              # noqa: E402

WS = "/home/z/my-project/workspace/AxoloteDemoHack"
BASE = os.path.join(WS, "base")
OUT = os.path.join(WS, "e2e_fix_result.json")


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def main():
    db_path = os.path.join(WS, "e2e-fix.db")
    for p in (db_path, db_path + "-wal", db_path + "-shm"):
        if os.path.exists(p):
            os.remove(p)
    db = Database(db_path)

    log("step 1: fresh demo project bound to the real checkout")
    project = seed_demo_project(db)          # finds the bundle, binds base/
    pid = project["id"]
    assert project["base_path"] == BASE, project["base_path"]

    log("step 2: injecting two real compile breakages")
    for t in db.list_entities("trainers", pid):
        party = t.get("party") or []
        for m in party:
            m["species_constant"] = "SPECIES_GONE"
        db.update_entity("trainers", t["id"], {"party": party})
    apply_engine.reapply_entity(db, pid, "trainers", "ALL", "update")
    stelluxe = db.find_by_constant("species", "SPECIES_STELLUXE", pid)
    db.update_entity("species", stelluxe["id"], {"abilities": ["ABILITY_MYSTERY"]})
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_STELLUXE", "update")
    log("  breakage 1: trainer parties -> SPECIES_GONE")
    log("  breakage 2: Stelluxe ability -> ABILITY_MYSTERY")

    rom = os.path.join(BASE, "pokeemerald.gba")
    rom_before = os.path.getmtime(rom)

    events = {"fixes": [], "stages": 0, "lines": 0}

    def on_event(event, **data):
        if event == "fix":
            events["fixes"].append(data.get("fix") or {})
        elif event == "stage":
            events["stages"] += 1
        elif event == "make-output":
            events["lines"] += 1

    log("step 3: smart build (no env vars - discovery must self-locate)")
    t0 = time.time()
    result = smart_builder.run_smart_build(db, pid, jobs=2,
                                           make_timeout=480,
                                           on_event=on_event)
    took = time.time() - t0
    log("step 3: finished in %.1fs (%d streamed make lines)"
        % (took, events["lines"]))

    failures = []
    if not result["ok"]:
        failures.append("build not ok: %s" % result.get("stop_reason"))
    if result.get("mode") != "make":
        failures.append("mode=%s, expected real make" % result.get("mode"))
    relinked = result["rom"].get("found") and \
        os.path.getmtime(result["rom"]["path"]) > rom_before
    if not relinked:
        failures.append("ROM was not relinked")
    changed_fixes = [f for f in result["fixes"] if f.get("changed")]
    # the injected breakages are repaired either PROACTIVELY (preflight
    # data-repair pack catches them before the compiler sees them) or
    # REACTIVELY (undeclared-identifier fixer after a failed make)
    repair_text = " ".join((f.get("detail") or "") + " " + (f.get("title") or "")
                           for f in changed_fixes)
    if not changed_fixes:
        failures.append("no fixes were applied at all")
    elif not any(f["fixer"] in ("undeclared-identifier", "data-repair")
                 for f in changed_fixes):
        failures.append("expected a data repair, got: %s"
                        % [f["fixer"] for f in changed_fixes])
    elif ("SPECIES_GONE" not in repair_text and
          "party species" not in repair_text and
          "ABILITY_MYSTERY" not in repair_text and
          "unknown ability" not in repair_text):
        failures.append("repairs did not target the injected breakages: %r"
                        % repair_text[:200])
    log_file = result.get("log_file")
    if not log_file or not os.path.isfile(log_file):
        failures.append("no full build log on disk")
    else:
        with open(log_file) as f:
            log_text = f.read()
        if "SPECIES_GONE" not in log_text and "ABILITY_MYSTERY" not in log_text:
            failures.append("full log does not contain the injected errors")
        if len(log_text) < 2000:
            failures.append("full log suspiciously short (%d bytes)" % len(log_text))
    # the toolchain must have been discovered WITHOUT env vars
    src = toolchain.locate_source(db)
    if not src:
        failures.append("toolchain discovery reported no source")

    summary = {
        "ok": not failures,
        "build_ok": result["ok"],
        "mode": result.get("mode"),
        "iterations": result.get("iterations"),
        "duration_s": round(took, 1),
        "toolchain_source": src,
        "toolchain_root": toolchain.locate_devkitpro(db=db),
        "fixes": [{"fixer": f["fixer"], "title": f["title"],
                   "changed": f["changed"]} for f in result["fixes"]],
        "rom": {k: result["rom"].get(k) for k in
                ("found", "path", "size", "title", "code", "output_path")},
        "rom_relinked": relinked,
        "log_file": log_file,
        "log_bytes": os.path.getsize(log_file) if log_file and
                     os.path.isfile(log_file) else 0,
        "streamed_lines": events["lines"],
        "failures": failures,
    }
    with open(OUT, "w") as f:
        json.dump(summary, f, indent=2)

    for f in result["fixes"]:
        log("  - %s: %s%s" % (f["fixer"], f["title"],
                              "" if f.get("changed") else " (noted)"))
    log("toolchain: %s (via %s)" % (summary["toolchain_root"], src))
    log("full log: %s (%d bytes)" % (log_file, summary["log_bytes"]))
    if failures:
        for x in failures:
            log("FAILED: %s" % x)
        db.close()
        return 1
    log("ALL-OK: toolchain discovered, breakages auto-fixed, ROM relinked "
        "and published, full log written")
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
