# PokeForge — build check service
# Runs a REAL `make` against the project's pokeemerald-expansion checkout when
# one is configured; falls back to the web app's simulated consistency check
# (duplicate IDs, dangling references) otherwise.

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any, Dict, List

from . import projects as project_mgr
from ..db import Database
GCC_ERROR_RE = re.compile(r"^([^\s:]+):(\d+):(\d+):\s*(error|warning|fatal error):\s*(.*)$", re.MULTILINE)


def _simulate(db: Database, project_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """Port of POST /api/build-check (simulated build) from the web app."""
    start = time.time()
    species = db.list_entities("species", project_id)
    moves = db.list_entities("moves", project_id)
    types = db.list_entities("types", project_id)
    abilities = db.list_entities("abilities", project_id)
    items = db.list_entities("items", project_id)
    statuses = db.list_entities("statuses", project_id)

    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []

    all_species_ids: Dict[int, str] = {}
    for s in species:
        if s["species_id"] in all_species_ids:
            errors.append({
                "file": "include/constants/species.h",
                "line": None,
                "message": "Duplicate species id %d (%s & %s)" % (
                    s["species_id"], s["constant_name"], all_species_ids[s["species_id"]]),
            })
        else:
            all_species_ids[s["species_id"]] = s["constant_name"]

    move_ids: Dict[int, str] = {}
    for m in moves:
        if m["move_id"] in move_ids:
            errors.append({
                "file": "include/constants/moves.h",
                "line": None,
                "message": "Duplicate move id %d (%s & %s)" % (
                    m["move_id"], m["constant_name"], move_ids[m["move_id"]]),
            })
        else:
            move_ids[m["move_id"]] = m["constant_name"]

    type_id_count: Dict[int, int] = {}
    for t in types:
        type_id_count[t["type_id"]] = type_id_count.get(t["type_id"], 0) + 1
    for tid, n in type_id_count.items():
        if n > 1:
            errors.append({
                "file": "include/constants/types.h",
                "line": None,
                "message": "Duplicate type id %d" % tid,
            })

    known_type_consts = {
        "TYPE_NORMAL", "TYPE_FIRE", "TYPE_WATER", "TYPE_GRASS", "TYPE_ELECTRIC", "TYPE_ICE",
        "TYPE_FIGHTING", "TYPE_POISON", "TYPE_GROUND", "TYPE_FLYING", "TYPE_PSYCHIC",
        "TYPE_BUG", "TYPE_ROCK", "TYPE_GHOST", "TYPE_DRAGON", "TYPE_DARK", "TYPE_STEEL",
        "TYPE_FAIRY", "TYPE_STELLAR", "TYPE_NONE",
    } | {t["constant_name"] for t in types}

    for s in species:
        for t in s["types"]:
            if t not in known_type_consts:
                errors.append({
                    "file": "src/data/pokemon/species_info.h",
                    "line": None,
                    "message": "%s references unknown type %s" % (s["constant_name"], t),
                })

    if not species and not moves and not types:
        warnings.append("Project has no custom content yet — build is trivially clean.")

    recent_plans = db.list_plans(project_id, limit=10)
    for p in recent_plans:
        if p["status"] == "validated" and not p["is_blocked"]:
            warnings.append('Last plan "%s" was validated but not marked applied.' % p["summary"])
            break

    if not project.get("expansion_version"):
        warnings.append("Expansion version not set — file paths may differ between versions.")

    ok = len(errors) == 0
    nproc = os.cpu_count() or 4
    stdout = (
        "make -j%d\n[simulated build check]\n%s"
        % (nproc, "Build succeeded" if ok else "Build failed with %d error(s)" % len(errors))
    )
    stderr = "\n".join("%s: error: %s" % (e["file"], e["message"]) for e in errors)
    return {
        "ok": ok,
        "returncode": 0 if ok else 2,
        "stdout": stdout,
        "stderr": stderr,
        "errors": errors,
        "warnings": warnings,
        "duration_ms": int((time.time() - start) * 1000),
        "mode": "simulated",
    }


def _run_make(base_path: str, jobs: int, timeout: int) -> Dict[str, Any]:
    start = time.time()
    nproc = jobs or (os.cpu_count() or 4)
    try:
        proc = subprocess.run(
            ["make", "-j%d" % nproc],
            cwd=base_path,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        stdout = proc.stdout[-20000:]
        stderr = proc.stderr[-20000:]
        returncode = proc.returncode
    except subprocess.TimeoutExpired as e:
        stdout = (e.stdout or b"").decode("utf-8", "replace")[-20000:] if isinstance(e.stdout, bytes) else str(e.stdout or "")[-20000:]
        stderr = "Build timed out after %ds" % timeout
        returncode = 124
    except OSError as e:
        stdout = ""
        stderr = "Could not run make: %s" % e
        returncode = 127

    errors: List[Dict[str, Any]] = []
    warnings_list: List[str] = []
    for m in GCC_ERROR_RE.finditer(stderr):
        severity = m.group(4)
        entry = {
            "file": m.group(1),
            "line": int(m.group(2)),
            "message": m.group(5),
        }
        if "error" in severity:
            errors.append(entry)
        else:
            warnings_list.append("%s:%s: %s" % (m.group(1), m.group(2), m.group(5)))

    duration_ms = int((time.time() - start) * 1000)
    return {
        "ok": returncode == 0 and not errors,
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
        "errors": errors,
        "warnings": warnings_list,
        "duration_ms": duration_ms,
        "mode": "make",
    }


def run_build_check(
    db: Database,
    project_id: str,
    prefer_make: bool = True,
    make_timeout: int = 900,
    triggered_by: str = "manual",
) -> Dict[str, Any]:
    """Run a build check. Uses real make when a checkout is configured,
    otherwise the simulated consistency check."""
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")

    base_path = project.get("base_path")
    result = None
    if prefer_make and base_path and project_mgr.is_expansion_checkout(base_path):
        result = _run_make(base_path, os.cpu_count() or 4, make_timeout)
        # If make itself could not run, fall back to the simulation
        if result["returncode"] == 127:
            result = None
    if result is None:
        result = _simulate(db, project_id, project)

    check = db.save_build_check(
        project_id,
        result["ok"],
        result["returncode"],
        result["stdout"],
        result["stderr"],
        result["errors"],
        result["warnings"],
        result["duration_ms"],
        triggered_by,
    )
    check["errors"] = json.loads(check.get("errors_json") or "[]")
    check["warnings"] = json.loads(check.get("warnings_json") or "[]")
    return {"check": check, "mode": result["mode"], "errors": result["errors"],
            "warnings": result["warnings"], "ok": result["ok"]}
