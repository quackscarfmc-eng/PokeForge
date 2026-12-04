# PokeForge — build service (low-level make runner)
#
# The standalone "build check" feature was replaced by the smart builder
# (services/smart_builder.py): every build now runs a REAL `make` against
# the project's pokeemerald-expansion checkout and auto-repairs what it
# can. This module keeps the shared plumbing the smart builder drives:
#
#   * parse_gcc_issues - turn gcc/tool diagnostics into structured dicts
#   * _devkit_env     - locate devkitPro (devkitARM) toolchain paths
#   * _run_make       - streamable, cancellable, process-group-safe make

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional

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
