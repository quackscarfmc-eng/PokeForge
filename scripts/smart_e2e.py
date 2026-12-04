#!/usr/bin/env python3
"""Real end-to-end test of the smart builder (resumable, sandbox-safe).

The sandbox reaps background processes between tool calls and a full
pokeemerald rebuild takes ~8 min on 2 cores, so the e2e is split into
phases that each fit in one call:

  phase warm : reset the checkout, re-apply the pristine demo patches,
               inject real breakages, then `make -k` to warm the whole
               object tree (the "user had a broken build for a while"
               scenario)
  phase run  : run the smart builder - it must diagnose the real gcc
               errors, fix them through the apply engine, and relink
               the ROM

Injected breakages (all things the OLD build check would only flag):
  1. a trainer party references a species constant that exists nowhere
     -> real gcc: "trainers.party:NNN: error: 'SPECIES_GONE' undeclared"
  2. Stelluxe's ability is ABILITY_MYSTERY (exists nowhere)
     -> real gcc: "custom_pokeforge.h:NN:C: error: 'ABILITY_MYSTERY'
        undeclared here"

Usage:
  python3 scripts/smart_e2e.py warm
  python3 scripts/smart_e2e.py run
"""

import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pokeforge.db import Database                      # noqa: E402
from pokeforge.services import apply_engine            # noqa: E402
from pokeforge.services import smart_builder           # noqa: E402

WS = "/home/z/my-project/workspace/AxoloteDemoHack"
PRISTINE_DB = os.path.join(WS, "demo.db")
E2E_DB = os.path.join(WS, "e2e.db")
BASE = os.path.join(WS, "base")
LOG = os.path.join(WS, "smart_e2e.log")
RESULT = os.path.join(WS, "smart_e2e_result.json")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def make_env():
    env = dict(os.environ)
    dkp = "/home/z/dkroot/opt/devkitpro"
    env["DEVKITPRO"] = dkp
    env["DEVKITARM"] = os.path.join(dkp, "devkitARM")
    env["PATH"] = (os.path.join(dkp, "devkitARM", "bin") + os.pathsep
                   + os.path.join(dkp, "tools", "bin") + os.pathsep
                   + env.get("PATH", ""))
    return env


def phase_warm():
    if os.path.exists(LOG):
        os.remove(LOG)
    # 1. reset the checkout to upstream, keep build/ artifacts
    log("phase warm: git-resetting the checkout...")
    subprocess.run(["git", "checkout", "-- ."], cwd=BASE, check=False)
    subprocess.run(["git", "clean", "-fd"], cwd=BASE, check=False,
                   capture_output=True)
    # 2. fresh db copy + idempotent resync of the pristine demo patches
    shutil.copyfile(PRISTINE_DB, E2E_DB)
    db = Database(E2E_DB)
    project = db.list_projects()[0]
    pid = project["id"]
    log("phase warm: re-applying pristine demo patches (%s)" % project["name"])
    r = apply_engine.resync_all_files(db, pid)
    log("phase warm: resync touched %d file(s)" % len(r["files"]))

    # 3. inject breakage 1: trainer references a nonexistent species
    trainers = db.list_entities("trainers", pid)
    log("phase warm: breakage 1: trainer party species -> SPECIES_GONE")
    for t in trainers:
        party = t.get("party") or []
        for m in party:
            m["species_constant"] = "SPECIES_GONE"
        db.update_entity("trainers", t["id"], {"party": party})
    apply_engine.reapply_entity(db, pid, "trainers", "ALL", "update")

    # 4. inject breakage 2: nonexistent ability on Stelluxe
    stelluxe = db.find_by_constant("species", "SPECIES_STELLUXE", pid)
    log("phase warm: breakage 2: Stelluxe ability -> ABILITY_MYSTERY")
    db.update_entity("species", stelluxe["id"], {"abilities": ["ABILITY_MYSTERY"]})
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_STELLUXE", "update")
    db.close()

    # 5. warm the whole object tree with a keep-going build
    log("phase warm: make -k -j2 (warms objects; errors expected)...")
    t0 = time.time()
    proc = subprocess.run(["make", "-k", "-j2"], cwd=BASE, env=make_env(),
                          capture_output=True, text=True)
    log("phase warm: make -k exited %d after %.1f s"
        % (proc.returncode, time.time() - t0))
    errs = [l for l in (proc.stderr or "").splitlines() if ": error:" in l]
    for e in errs[:6]:
        log("  gcc: %s" % e)
    log("phase warm: done (%d gcc error line(s))" % len(errs))


def phase_run():
    db = Database(E2E_DB)
    project = db.list_projects()[0]
    pid = project["id"]
    rom = os.path.join(BASE, "pokeemerald.gba")
    rom_before = os.path.getmtime(rom)

    def on_event(event, **data):
        if event == "build-start":
            log("  iteration %d: make..." % data.get("iteration"))
        elif event == "build-done":
            log("  iteration %d: %s (%d errors, %.1fs)"
                % (data.get("iteration"),
                   "OK" if data.get("ok") else "FAILED",
                   data.get("errors") or 0,
                   (data.get("duration_ms") or 0) / 1000.0))
        elif event == "fix":
            f = data.get("fix") or {}
            log("  FIX [%s] %s%s" % (f.get("fixer"), f.get("title"),
                                     "" if f.get("changed") else " (not fixable)"))

    log("phase run: smart builder against the real checkout + real make...")
    t0 = time.time()
    result = smart_builder.run_smart_build(
        db, pid, prefer_make=True, jobs=2, make_timeout=520, on_event=on_event)
    log("phase run: smart build finished in %.1f s" % (time.time() - t0))

    relinked = result["rom"].get("found") and \
        os.path.getmtime(result["rom"]["path"]) > rom_before
    summary = {
        "ok": result["ok"],
        "mode": result["mode"],
        "iterations": result["iterations"],
        "stop_reason": result["stop_reason"],
        "fixes": [{"fixer": f["fixer"], "title": f["title"],
                   "changed": f["changed"], "files": f["files"],
                   "detail": f["detail"]} for f in result["fixes"]],
        "rom": result["rom"],
        "rom_relinked": relinked,
        "remaining_errors": result["errors"][:10],
    }
    with open(RESULT, "w") as f:
        json.dump(summary, f, indent=2)

    for f in result["fixes"]:
        log("  - %s: %s" % (f["fixer"], f["title"]))
    log("RESULT ok=%s iterations=%s relinked=%s"
        % (result["ok"], result["iterations"], relinked))
    if result["ok"] and relinked:
        log("ALL-OK: smart builder repaired the real checkout and relinked the ROM")
        db.close()
        return 0
    log("E2E-FAILED: %s" % result.get("stop_reason"))
    db.close()
    return 1


def _make_processes_alive():
    """Count live make/arm-none-eabi processes (for the cancel test)."""
    try:
        out = subprocess.run(["ps", "-eo", "comm"], capture_output=True,
                             text=True, timeout=10).stdout
    except OSError:
        return -1
    names = ("make", "arm-none-eabi-gcc", "arm-none-eabi-as",
             "arm-none-eabi-ld", "trainerproc")
    return sum(1 for l in out.splitlines() if l.strip() in names)


def phase_run_live():
    """The user's exact flow: Database on the 'UI' thread, smart build on a
    worker thread, events streaming out of a REAL make. Verifies the
    threading fix + live event stream against the real toolchain."""
    import threading as _threading

    db = Database(E2E_DB)
    project = db.list_projects()[0]
    pid = project["id"]
    rom = os.path.join(BASE, "pokeemerald.gba")
    rom_before = os.path.getmtime(rom)

    events = {"stage": 0, "make-output": 0, "first_output_at": None, "lines": []}
    started = time.time()

    def on_event(event, **data):
        if event == "make-output":
            events["make-output"] += 1
            if events["first_output_at"] is None:
                events["first_output_at"] = time.time() - started
            if len(events["lines"]) < 8:
                events["lines"].append(str(data.get("line", ""))[:110])
        elif event == "stage":
            events["stage"] += 1
            if len(events["lines"]) < 12:
                events["lines"].append("[stage %3.0f%%] %s"
                                       % (data.get("pct", 0), data.get("label", "")))

    log("phase run-live: worker-thread smart build (real make, streaming)...")
    outcome = {}
    worker_error = []

    def worker():
        try:
            outcome["result"] = smart_builder.run_smart_build(
                db, pid, prefer_make=True, jobs=2, make_timeout=520,
                on_event=on_event)
        except Exception as e:  # the bug this phase hunts
            worker_error.append("%s: %s" % (type(e).__name__, e))
        finally:
            db.close_thread_connection()

    t = _threading.Thread(target=worker)
    t0 = time.time()
    t.start()
    t.join(timeout=560)
    alive = t.is_alive()
    log("phase run-live: worker finished=%s in %.1f s"
        % (not alive, time.time() - t0))

    failures = []
    if alive:
        failures.append("worker never finished (deadlock?)")
    if worker_error:
        failures.append("worker raised: %s" % worker_error[0])
    result = outcome.get("result") or {}
    if not result:
        failures.append("no result")
    else:
        if not result["ok"]:
            failures.append("build not ok: %s" % result.get("stop_reason"))
        relinked = result.get("rom", {}).get("found") and \
            os.path.getmtime(result["rom"]["path"]) > rom_before
        if not relinked:
            failures.append("ROM was not relinked")
        if result.get("mode") != "make":
            failures.append("mode=%s, expected real make" % result.get("mode"))
        if events["make-output"] < 50:
            failures.append("only %d streamed make lines" % events["make-output"])
        if events["stage"] < 4:
            failures.append("only %d stage events" % events["stage"])
        log("phase run-live: streamed %d make line(s), first after %.1fs; "
            "%d stage event(s); %d fix(es); ROM %s"
            % (events["make-output"], events["first_output_at"] or -1,
               events["stage"],
               len([f for f in result.get("fixes", []) if f.get("changed")]),
               "relinked" if result.get("rom", {}).get("found") else "missing"))
        for line in events["lines"]:
            log("   | %s" % line)
        summary = {
            "ok": not failures,
            "mode": result.get("mode"),
            "iterations": result.get("iterations"),
            "fixes": [{"fixer": f["fixer"], "changed": f["changed"]}
                      for f in result.get("fixes", [])],
            "rom": result.get("rom"),
            "rom_relinked": relinked,
            "streamed_lines": events["make-output"],
            "stage_events": events["stage"],
            "failures": failures,
        }
        with open(RESULT.replace(".json", "_live.json"), "w") as f:
            json.dump(summary, f, indent=2)

    if failures:
        for x in failures:
            log("LIVE-FAILED: %s" % x)
        db.close()
        return 1
    log("ALL-OK: threaded smart build streamed a real make and relinked the ROM")
    db.close()
    return 0


def phase_cancel():
    """Cancel a real make mid-build: the process tree must die, the builder
    must return promptly and record the partial run."""
    import glob
    import threading as _threading

    db = Database(E2E_DB)
    project = db.list_projects()[0]
    pid = project["id"]

    # force a long-enough build: touch sources so the make has real work
    touched = 0
    for path in sorted(glob.glob(os.path.join(BASE, "src", "**", "*.c"),
                                 recursive=True))[:60]:
        try:
            os.utime(path)
            touched += 1
        except OSError:
            pass
    log("phase cancel: touched %d source file(s) to force recompilation"
        % touched)

    cancel = _threading.Event()
    seen_output = _threading.Event()
    started = time.time()

    def on_event(event, **data):
        if event == "make-output" and not seen_output.is_set():
            seen_output.set()

    outcome = {}

    def worker():
        try:
            outcome["result"] = smart_builder.run_smart_build(
                db, pid, prefer_make=True, jobs=2, make_timeout=500,
                on_event=on_event, cancel=cancel)
        except Exception as e:
            outcome["error"] = "%s: %s" % (type(e).__name__, e)
        finally:
            db.close_thread_connection()

    t = _threading.Thread(target=worker)
    t.start()
    # wait until real make output is flowing, then cancel 8s in
    if not seen_output.wait(timeout=120):
        log("CANCEL-FAILED: no make output within 120s")
        cancel.set()
        t.join(timeout=30)
        db.close()
        return 1
    log("phase cancel: make is streaming, letting it run 8 more seconds...")
    time.sleep(8)
    alive_before = _make_processes_alive()
    log("phase cancel: %d compiler process(es) alive, cancelling..."
        % alive_before)
    t0 = time.time()
    cancel.set()
    t.join(timeout=60)
    took = time.time() - t0
    alive_after = _make_processes_alive()

    result = outcome.get("result") or {}
    failures = []
    if t.is_alive():
        failures.append("builder thread did not return after cancel")
    if outcome.get("error"):
        failures.append("worker raised: %s" % outcome["error"])
    if not result.get("cancelled"):
        failures.append("result.cancelled is False (%s)"
                        % result.get("stop_reason"))
    if took > 20:
        failures.append("cancel took %.1fs to return" % took)
    if alive_after > 0:
        failures.append("%d compiler process(es) survived the cancel"
                        % alive_after)
    checks = db.list_build_checks(pid, limit=1)
    if not checks or checks[0]["triggered_by"] != "smart-builder":
        failures.append("cancelled run was not recorded in the audit trail")

    log("phase cancel: builder returned in %.1fs, cancelled=%s, "
        "processes %d -> %d, audit=%s"
        % (took, result.get("cancelled"), alive_before, alive_after,
           "saved" if checks else "missing"))
    if failures:
        for x in failures:
            log("CANCEL-FAILED: %s" % x)
        db.close()
        return 1
    log("ALL-OK: real make cancelled cleanly, process tree killed, run audited")
    db.close()
    return 0


if __name__ == "__main__":
    phase = sys.argv[1] if len(sys.argv) > 1 else "run"
    if phase == "warm":
        phase_warm()
    elif phase == "run":
        sys.exit(phase_run())
    elif phase == "run-live":
        sys.exit(phase_run_live())
    elif phase == "cancel":
        sys.exit(phase_cancel())
    else:
        print("usage: smart_e2e.py [warm|run|run-live|cancel]")
        sys.exit(2)
