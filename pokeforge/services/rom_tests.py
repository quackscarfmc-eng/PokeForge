# PokeForge — named ROM test scenarios (§11 high value + §12 acceptance)
#
# A test scenario proves generated content is REALLY in the built ROM —
# not merely that the file size looks plausible. Checks run against the
# actual artifact bytes:
#
#   header      the ROM header fields (title / code / complement checksum)
#   string      a generated name must be present verbatim in the ROM
#               (pokeemerald stores species/move names as plain text, so a
#               custom species that made it into the link is findable)
#   size        ROM size sanity bounds
#   emulator    launch the configured emulator on the ROM for a few seconds
#               (boot-to-title smoke; optional — only when an emulator is
#               configured; never fabricated)
#
# Scenarios are data: JSON definitions the UI, `pokeforge test-rom` and the
# release pipeline share. `build_default_scenarios(db, project_id)` derives
# them from the project's own content.

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

from . import rom_validate

SCENARIO_SCHEMA = 1


def build_default_scenarios(db, project_id: str) -> List[Dict[str, Any]]:
    """Derive the standard test scenarios from a project's own content."""
    scenarios: List[Dict[str, Any]] = [
        {
            "schema": SCENARIO_SCHEMA,
            "id": "boot-to-title",
            "name": "Boot to title",
            "description": "The ROM boots: valid GBA header, Nintendo logo, "
                           "entry point and header checksum (a link that "
                           "completes at all passes this).",
            "checks": [{"kind": "header", "require": "valid"},
                       {"kind": "size", "min": 1024 * 1024,
                        "max": 32 * 1024 * 1024}],
        },
    ]
    species = db.list_entities("species", project_id)
    if species:
        scenarios.append({
            "schema": SCENARIO_SCHEMA,
            "id": "species-in-rom",
            "name": "Generated species present",
            "description": "Every custom species name is embedded in the ROM "
                           "string tables — proves the generated data "
                           "reached the link.",
            "checks": [{"kind": "string", "value": s["species_name"]}
                       for s in species[:16]],
        })
    moves = db.list_entities("moves", project_id)
    if moves:
        scenarios.append({
            "schema": SCENARIO_SCHEMA,
            "id": "moves-in-rom",
            "name": "Generated moves present",
            "description": "Custom move names are embedded in the ROM.",
            "checks": [{"kind": "string", "value": m["name"]}
                       for m in moves[:16]],
        })
    trainers = db.list_entities("trainers", project_id)
    if trainers:
        scenarios.append({
            "schema": SCENARIO_SCHEMA,
            "id": "trainers-in-rom",
            "name": "Generated trainers present",
            "description": "Custom trainer names are embedded in the ROM.",
            "checks": [{"kind": "string", "value": t["trainer_name"]}
                       for t in trainers[:16]],
        })
    return scenarios


def run_scenario(scenario: Dict[str, Any], rom_path: str,
                 emulator_path: Optional[str] = None,
                 emulator_seconds: float = 8.0,
                 cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Run one scenario against a ROM file. Returns
    {scenario, ok, results: [{check, ok, detail}]}. A check that cannot run
    (e.g. the emulator smoke without an emulator) reports skipped=True —
    never a fabricated pass."""
    results: List[Dict[str, Any]] = []
    blob = None
    if os.path.isfile(rom_path):
        with open(rom_path, "rb") as f:
            blob = f.read()

    for check in scenario.get("checks", []):
        kind = check.get("kind")
        if kind == "header":
            report = rom_validate.validate_rom(rom_path)
            results.append({
                "check": "header", "ok": bool(report.get("ok")),
                "detail": "title=%s code=%s problems=%s"
                          % (report.get("title"), report.get("code"),
                             report.get("problems"))})
        elif kind == "size":
            size = len(blob) if blob is not None else 0
            ok = (check.get("min", 0) <= size <= check.get("max", 1 << 60))
            results.append({"check": "size", "ok": ok,
                            "detail": "%d bytes" % size})
        elif kind == "string":
            value = check.get("value") or ""
            found = blob is not None and value.encode("utf-8") in blob
            results.append({
                "check": "string %r" % value, "ok": found,
                "detail": ("found in ROM" if found else
                           "NOT present in the ROM — the generated content "
                           "did not reach the link")})
        elif kind == "emulator":
            if not (emulator_path and os.path.isfile(emulator_path)):
                results.append({
                    "check": "emulator", "ok": True, "skipped": True,
                    "detail": "no emulator configured — install one to run "
                              "the boot smoke test"})
                continue
            ok, detail = _emulator_smoke(emulator_path, rom_path,
                                         emulator_seconds, cancel)
            results.append({"check": "emulator", "ok": ok, "detail": detail})
        else:
            results.append({"check": str(kind), "ok": False,
                            "detail": "unknown check kind"})

    runnable = [r for r in results if not r.get("skipped")]
    all_skipped = not runnable
    return {"scenario": scenario.get("id") or scenario.get("name"),
            "name": scenario.get("name"),
            "ok": bool(runnable) and all(r["ok"] for r in runnable),
            "all_skipped": all_skipped,
            "results": results}


def run_all_scenarios(db, project_id: str, rom_path: Optional[str] = None,
                      emulator_path: Optional[str] = None,
                      cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Run every default scenario against the project's ROM (the latest
    recorded build artifact, or the file passed in)."""
    rom_path = rom_path or _latest_rom(db, project_id)
    scenarios = build_default_scenarios(db, project_id)
    runs = [run_scenario(s, rom_path or "", emulator_path, cancel=cancel)
            for s in scenarios]
    return {"rom": rom_path, "ok": bool(runs) and all(r["ok"] for r in runs),
            "scenarios": runs}


def _latest_rom(db, project_id: str) -> Optional[str]:
    artifact = db.latest_artifact(project_id)
    if artifact and artifact.get("rom_path") and \
            os.path.isfile(artifact["rom_path"]):
        return artifact["rom_path"]
    return None


def _emulator_smoke(emulator_path: str, rom_path: str, seconds: float,
                    cancel: Optional[threading.Event]) -> tuple:
    """Launch the emulator on the ROM for a few seconds: it must start and
    keep running (a black-screen crash exits immediately). This is a boot
    smoke test, not gameplay verification."""
    try:
        proc = subprocess.Popen([emulator_path, rom_path],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError as e:
        return False, "could not launch the emulator: %s" % e
    try:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if cancel and cancel.is_set():
                return False, "cancelled"
            if proc.poll() is not None:
                return False, ("emulator exited early with code %s — the ROM "
                               "likely failed to boot" % proc.returncode)
            time.sleep(0.2)
        return True, ("emulator ran %0.1fs without crashing (boot smoke)"
                      % seconds)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def scenario_summary(report: Dict[str, Any]) -> str:
    lines = []
    for run in report.get("scenarios", []):
        status = "PASS" if run["ok"] else "FAIL"
        lines.append("[%s] %s" % (status, run["name"]))
        for r in run["results"]:
            if r.get("skipped"):
                lines.append("   SKIP  %s (%s)" % (r["check"], r["detail"]))
            else:
                lines.append("   %s  %s: %s" % ("ok  " if r["ok"] else "FAIL",
                                                r["check"], r["detail"]))
    return "\n".join(lines)
