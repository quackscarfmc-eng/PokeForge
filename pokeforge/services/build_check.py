# PokeForge — build check service
# Runs a REAL `make` against the project's pokeemerald-expansion checkout when
# one is configured; falls back to the web app's simulated consistency check
# (duplicate IDs, dangling references) otherwise.

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from . import projects as project_mgr
from ..db import Database
GCC_ERROR_RE = re.compile(r"^([^\s:]+):(\d+):(\d+):\s*(error|warning|fatal error):\s*(.*)$", re.MULTILINE)
# tools like trainerproc report "file:line:" without a column
GCC_ERROR_NOCOL_RE = re.compile(
    r"^([^\s:]+):(\d+):\s*(error|warning|fatal error):\s*(.*)$", re.MULTILINE)


def parse_gcc_issues(stderr: str) -> List[Dict[str, Any]]:
    """Parse gcc (file:line:col:) AND tool (file:line:) diagnostics from a
    build's stderr. Returns dicts {file, line, severity, message}."""
    out: List[Dict[str, Any]] = []
    for m in GCC_ERROR_RE.finditer(stderr or ""):
        out.append({"file": m.group(1), "line": int(m.group(2)),
                    "severity": m.group(4), "message": m.group(5)})
    for m in GCC_ERROR_NOCOL_RE.finditer(stderr or ""):
        out.append({"file": m.group(1), "line": int(m.group(2)),
                    "severity": m.group(3), "message": m.group(4)})
    return out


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


def _devkit_env() -> Dict[str, str]:
    """Return an env dict with DEVKITPRO/DEVKITARM set when a devkitPro
    toolchain can be located (standard locations or an existing env)."""
    env = dict(os.environ)
    if env.get("DEVKITPRO") and env.get("DEVKITARM"):
        return env
    candidates = [
        "/opt/devkitpro",                      # standard install
        os.path.expanduser("~/devkitpro"),
        os.path.expanduser("~/dkroot/opt/devkitpro"),
    ]
    for dkp in candidates:
        if os.path.isdir(os.path.join(dkp, "devkitARM", "bin")):
            env["DEVKITPRO"] = dkp
            env["DEVKITARM"] = os.path.join(dkp, "devkitARM")
            env["PATH"] = (os.path.join(dkp, "devkitARM", "bin")
                           + os.pathsep + os.path.join(dkp, "tools", "bin")
                           + os.pathsep + env.get("PATH", ""))
            return env
    return env


def _terminate_tree(proc: subprocess.Popen) -> None:
    """Terminate make and every child it spawned (its own process group)."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _run_make(base_path: str, jobs: int, timeout: int,
              env: Optional[Dict[str, str]] = None,
              command: Optional[List[str]] = None,
              on_output: Optional[Callable[[str, str], None]] = None,
              cancel: Optional["threading.Event"] = None) -> Dict[str, Any]:
    """Run make (or a custom command) and return the standard result dict.

    Unlike a plain subprocess.run this pumps stdout/stderr line by line so
    the UI can stream compiler output live (on_output(line, 'stdout'|'stderr')),
    and it can be cancelled mid-build through the `cancel` event (the whole
    process group is terminated). The result gains a "cancelled" flag.
    """
    start = time.time()
    nproc = jobs or (os.cpu_count() or 4)
    cmd = command or ["make", "-j%d" % nproc]

    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []
    cancelled = False
    timed_out = False
    returncode = -1

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=base_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            env=env or _devkit_env(),
            start_new_session=True,   # own process group -> killable tree
        )
    except OSError as e:
        return {
            "ok": False, "returncode": 127, "stdout": "",
            "stderr": "Could not run make: %s" % e, "errors": [],
            "warnings": [], "duration_ms": int((time.time() - start) * 1000),
            "mode": "make", "cancelled": False,
        }

    def pump(stream, chunks: List[str], tag: str) -> None:
        try:
            for line in iter(stream.readline, ""):
                chunks.append(line)
                if on_output is not None:
                    try:
                        on_output(line.rstrip("\r\n"), tag)
                    except Exception:
                        pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    readers = [
        threading.Thread(target=pump, args=(proc.stdout, stdout_chunks, "stdout"), daemon=True),
        threading.Thread(target=pump, args=(proc.stderr, stderr_chunks, "stderr"), daemon=True),
    ]
    for r in readers:
        r.start()

    deadline = time.time() + max(1, timeout)
    try:
        while True:
            try:
                proc.wait(timeout=0.15)
                returncode = proc.returncode
                break
            except subprocess.TimeoutExpired:
                pass
            if cancel is not None and cancel.is_set():
                cancelled = True
                _terminate_tree(proc)
                returncode = proc.returncode if proc.returncode is not None else 130
                break
            if time.time() > deadline:
                timed_out = True
                _terminate_tree(proc)
                returncode = 124
                break
        for r in readers:
            r.join(timeout=5)
    finally:
        if proc.poll() is None:  # pragma: no cover - safety net
            _terminate_tree(proc)

    stdout = "".join(stdout_chunks)[-20000:]
    stderr = "".join(stderr_chunks)[-20000:]
    if cancelled:
        stderr += "\nBuild cancelled by user."
    elif timed_out:
        stderr += "\nBuild timed out after %ds" % timeout

    errors: List[Dict[str, Any]] = []
    warnings_list: List[str] = []
    for issue in parse_gcc_issues(stderr):
        entry = {"file": issue["file"], "line": issue["line"],
                 "message": issue["message"]}
        if "error" in issue["severity"]:
            errors.append(entry)
        else:
            warnings_list.append("%s:%s: %s" % (issue["file"], issue["line"],
                                                issue["message"]))

    duration_ms = int((time.time() - start) * 1000)
    return {
        "ok": returncode == 0 and not errors and not cancelled,
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
        "errors": errors,
        "warnings": warnings_list,
        "duration_ms": duration_ms,
        "mode": "make",
        "cancelled": cancelled,
    }


def run_build_check(
    db: Database,
    project_id: str,
    prefer_make: bool = True,
    make_timeout: int = 900,
    triggered_by: str = "manual",
    on_output: Optional[Callable[[str, str], None]] = None,
    cancel: Optional["threading.Event"] = None,
) -> Dict[str, Any]:
    """Run a build check. Uses real make when a checkout is configured,
    otherwise the simulated consistency check. `on_output` streams make
    output line by line; `cancel` aborts a running make."""
    project = db.get_project(project_id)
    if not project:
        raise KeyError("Project not found")

    base_path = project.get("base_path")
    result = None
    if prefer_make and base_path and project_mgr.is_expansion_checkout(base_path):
        result = _run_make(base_path, os.cpu_count() or 4, make_timeout,
                           on_output=on_output, cancel=cancel)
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
