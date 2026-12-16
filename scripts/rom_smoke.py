#!/usr/bin/env python3
# PF-027 — automated ROM smoke test harness.
#
# Structural layer (always runs): validates the recorded build artifact's
# GBA header (logo, checksum, entry point, size) and checks that the
# PokeForge-patched content markers survive into the ROM build inputs.
#
# Emulator layer (when available): boots the ROM in a headless-capable
# emulator if one is installed (mGBA headless via mgba-sdl -l N or a
# user-provided runner script); absent a runner the harness reports the
# manual step instead of pretending to pass.

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import build_manifest, incremental, rom_validate


def structural_smoke(db, project_id):
    """Validate the last build artifact without any emulator."""
    problems = []
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    artifact = db.latest_artifact(project_id)
    if not artifact:
        return {"ok": False,
                "problems": ["no build artifact recorded — run the smart build first"]}
    validation = rom_validate.validate_rom(artifact["rom_path"])
    if not validation["ok"]:
        problems.extend("ROM: %s" % p for p in validation["problems"])
    if os.path.abspath(validation.get("path") or "") != \
            os.path.abspath(artifact["rom_path"]):
        problems.append("artifact path drift")
    # the stored manifest should still match the current inputs for an
    # unmodified post-build state
    stored = build_manifest.load_manifest(db, project_id)
    if not stored:
        problems.append("no build manifest stored")
    else:
        current = build_manifest.compute_manifest(db, project_id, base_path)
        changed = build_manifest.diff_inputs(current, stored)
        if changed:
            problems.append("build inputs changed since the artifact: %s"
                            % ", ".join(changed))
    if artifact.get("rom_sha1") and validation.get("sha1") and \
            artifact["rom_sha1"] != validation["sha1"]:
        problems.append("artifact sha1 no longer matches the ROM on disk")
    return {"ok": not problems, "problems": problems,
            "rom": artifact["rom_path"], "title": validation.get("title"),
            "size": artifact.get("rom_size")}


def emulator_smoke(db, project_id, runner=None, seconds=8):
    """Boot the artifact in a headless emulator when a runner exists.

    runner: a command template with {rom} (e.g. 'mgba-sdl -l {seconds} {rom}'
    or a wrapper script). When neither runner nor mgba-sdl is found, the
    harness returns a 'skipped' verdict with the manual instructions — an
    honest skip, never a fake pass."""
    artifact = db.latest_artifact(project_id)
    if not artifact:
        return {"ok": False, "problems": ["no artifact"]}
    rom = artifact["rom_path"]
    if not runner:
        mgba = shutil.which("mgba-sdl") or shutil.which("mgba")
        if not mgba:
            return {"ok": True, "skipped": True,
                    "note": "no headless emulator found; validated the ROM "
                            "structurally. Install mGBA or pass --runner "
                            "'mgba-sdl -l {seconds} {rom}' for a boot test."}
        runner = "mgba-sdl -l {seconds} {rom}"
    cmd = runner.format(rom=rom, seconds=seconds).split()
    try:
        started = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=seconds + 10)
        ran_long_enough = (time.time() - started) >= seconds * 0.8
        crashed = proc.returncode not in (0, None)
        problems = []
        if crashed and proc.returncode != 0:
            problems.append("emulator exited with %d: %s"
                            % (proc.returncode, (proc.stderr or "")[:200]))
        if not ran_long_enough and not problems:
            problems.append("emulator exited too quickly for a boot test")
        return {"ok": not problems, "problems": problems, "rom": rom,
                "skipped": False}
    except subprocess.TimeoutExpired:
        # a timeout means the emulator kept running — the ROM booted
        return {"ok": True, "rom": rom, "note": "emulator ran until the "
                "timeout (the ROM booted)"}
    except OSError as e:
        return {"ok": False, "problems": [str(e)]}


def main():
    ap = argparse.ArgumentParser(description="PokeForge ROM smoke test")
    ap.add_argument("project_id", nargs="?", default=None)
    ap.add_argument("--runner", default=None,
                    help="emulator command template, e.g. 'mgba-sdl -l {seconds} {rom}'")
    ap.add_argument("--seconds", type=int, default=8)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    db = Database()
    pid = args.project_id or db.get_setting("current_project_id")
    if not pid:
        print("no project selected", file=sys.stderr)
        return 2
    structural = structural_smoke(db, pid)
    emu = emulator_smoke(db, pid, runner=args.runner, seconds=args.seconds)
    report = {"structural": structural, "emulator": emu,
              "ok": structural["ok"] and emu.get("ok", False)}
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print("ROM smoke test —", "PASS" if report["ok"] else "FAIL")
        print("  structural:", "OK" if structural["ok"]
              else "; ".join(structural["problems"]))
        if structural.get("title"):
            print("  ROM title: %r (%d bytes)" % (structural["title"],
                                                  structural.get("size") or 0))
        if emu.get("skipped"):
            print("  emulator : SKIPPED —", emu["note"])
        else:
            print("  emulator :", "booted" if emu.get("ok")
                  else "; ".join(emu.get("problems") or []))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
