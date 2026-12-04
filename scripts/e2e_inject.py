#!/usr/bin/env python3
"""Live e2e for the rewritten smart builder on the REAL checkout.

Injects two breakages a real gcc flags (dangling species constant in a
trainer party, nonexistent ability on a custom species), runs the smart
builder on a worker thread exactly like the UI does, and asserts the loop
diagnoses -> fixes -> rebuilds -> produces the ROM.

Leaves the tree in the FIXED state; run scripts/build_demo.py afterwards
to restore the canonical demo patches.

Usage: DEVKITPRO=... DEVKITARM=... python3 scripts/e2e_inject.py
"""

import json
import os
import shutil
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

WS = "/home/z/my-project/workspace/AxoloteDemoHack"
PRISTINE_DB = os.path.join(WS, "demo.db")
E2E_DB = os.path.join(WS, "e2e.db")
BASE = os.path.join(WS, "base")
RESULT = os.path.join(WS, "smart_e2e_result_live.json")


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def main():
    from pokeforge.db import Database
    from pokeforge.services import apply_engine, smart_builder

    shutil.copyfile(PRISTINE_DB, E2E_DB)
    db = Database(E2E_DB)
    pid = db.list_projects()[0]["id"]

    # -- breakage 1: every trainer party references a nonexistent species
    for t in db.list_entities("trainers", pid):
        party = t.get("party") or []
        for m in party:
            m["species_constant"] = "SPECIES_GONE"
        db.update_entity("trainers", t["id"], {"party": party})
    apply_engine.reapply_entity(db, pid, "trainers", "ALL", "update")
    log("breakage 1 injected: trainer parties -> SPECIES_GONE")

    # -- breakage 2: Stelluxe gains an ability that exists nowhere
    stelluxe = db.find_by_constant("species", "SPECIES_STELLUXE", pid)
    db.update_entity("species", stelluxe["id"],
                     {"abilities": ["ABILITY_MYSTERY"]})
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_STELLUXE", "update")
    log("breakage 2 injected: Stelluxe ability -> ABILITY_MYSTERY")

    rom = os.path.join(BASE, "pokeemerald.gba")
    rom_before = os.path.getmtime(rom)
    events = {"make-output": 0, "stage": 0, "fix": [], "lines": []}
    started = time.time()

    def on_event(event, **data):
        if event == "make-output":
            events["make-output"] += 1
        elif event == "stage":
            events["stage"] += 1
        elif event == "fix":
            events["fix"].append(data.get("fix") or {})
        elif event == "build-done" and len(events["lines"]) < 10:
            events["lines"].append("pass %s: ok=%s errors=%s"
                                   % (data.get("iteration"), data.get("ok"),
                                      data.get("errors")))

    outcome = {}
    worker_error = []

    def worker():
        try:
            outcome["result"] = smart_builder.run_smart_build(
                db, pid, jobs=2, make_timeout=500, on_event=on_event)
        except Exception as e:
            worker_error.append("%s: %s" % (type(e).__name__, e))
        finally:
            db.close_thread_connection()

    t = threading.Thread(target=worker)
    t.start()
    t.join(timeout=560)
    alive = t.is_alive()

    failures = []
    if alive:
        failures.append("worker never finished")
    if worker_error:
        failures.append("worker raised: %s" % worker_error[0])
    result = outcome.get("result") or {}
    if not result.get("ok"):
        failures.append("smart build did not pass: %s"
                        % result.get("stop_reason"))
    fixers = [f.get("fixer") for f in result.get("fixes") or []]
    if "undeclared-identifier" not in fixers:
        failures.append("undeclared-identifier fixer did not run (got %s)" % fixers)
    if result.get("mode") != "make":
        failures.append("mode must be make, got %r" % result.get("mode"))
    if not result.get("cancelled"):
        rom_after = os.path.getmtime(rom)
        if rom_after <= rom_before:
            failures.append("ROM was not relinked")
    if not (result.get("rom") or {}).get("found"):
        failures.append("no ROM found after the build")
    # trainer parties must have been repaired to a species that exists
    parties = [m["species_constant"]
               for t in db.list_entities("trainers", pid)
               for m in (t.get("party") or [])]
    if any(s == "SPECIES_GONE" for s in parties):
        failures.append("trainer parties still reference SPECIES_GONE")
    # Stelluxe's ability must no longer be ABILITY_MYSTERY
    st = db.find_by_constant("species", "SPECIES_STELLUXE", pid)
    if "ABILITY_MYSTERY" in (st.get("abilities") or []):
        failures.append("Stelluxe still has ABILITY_MYSTERY")

    summary = {
        "ok": not failures,
        "mode": result.get("mode"),
        "iterations": result.get("iterations"),
        "fixes": result.get("fixes"),
        "rom": result.get("rom"),
        "rom_relinked": os.path.getmtime(rom) > rom_before,
        "streamed_lines": events["make-output"],
        "stage_events": events["stage"],
        "duration_s": round(time.time() - started, 1),
        "failures": failures,
        "passes": events["lines"],
    }
    with open(RESULT, "w") as f:
        json.dump(summary, f, indent=1)
    db.close()
    log("RESULT: ok=%s iterations=%s fixes=%s relinked=%s"
        % (summary["ok"], summary["iterations"],
           [f.get("fixer") for f in summary["fixes"] or []],
           summary["rom_relinked"]))
    for fail in failures:
        log("FAILURE: %s" % fail)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
