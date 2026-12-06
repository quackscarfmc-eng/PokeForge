# PokeForge — toolchain doctor (roadmap F0.2)
#
# Preflight used to hard-stop with a one-line "install devkitPro" hint.
# The doctor replaces that with real diagnostics:
#
#   * DEVKITPRO / DEVKITARM environment variables,
#   * devkitARM installation probing (standard + known locations),
#   * arm-none-eabi-gcc presence AND version,
#   * host make availability and version,
#   * git (needed for submodule init + restore fixes),
#   * a guided, per-distro install checklist when something is missing.
#
# The detection result is cached in the settings table ("toolchain_report")
# so Settings and Build & Safety can display it without re-probing, and so
# the smart builder can show actionable errors instead of hard stops.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from ..db import Database

GCC_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+)")


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def _which_any(names: List[str]) -> Optional[str]:
    for n in names:
        path = shutil.which(n)
        if path:
            return path
    return None


def _gcc_version(bin_dir: str) -> str:
    """arm-none-eabi-gcc --version, e.g. '13.2.0'. Empty on failure."""
    gcc = os.path.join(bin_dir, "arm-none-eabi-gcc")
    try:
        proc = subprocess.run([gcc, "--version"], capture_output=True, text=True,
                              timeout=30)
        m = GCC_VERSION_RE.search(proc.stdout or "")
        return m.group(1) if m else _first_line(proc.stdout)[:80]
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _cmd_version(cmd: List[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        m = re.search(r"(\d+(\.\d+)+)", proc.stdout or proc.stderr or "")
        return m.group(1) if m else _first_line(proc.stdout or proc.stderr)[:60]
    except (OSError, subprocess.TimeoutExpired):
        return ""


def locate_devkitpro() -> Optional[str]:
    """Return the devkitPro root when a devkitARM install can be found."""
    candidates = [
        os.environ.get("DEVKITPRO") or "",
        "/opt/devkitpro",
        os.path.expanduser("~/devkitpro"),
        os.path.expanduser("~/dkroot/opt/devkitpro"),
    ]
    for dkp in candidates:
        if dkp and os.path.isdir(os.path.join(dkp, "devkitARM", "bin")):
            return dkp
    return None


def detect() -> Dict[str, Any]:
    """Probe the machine for everything a real ROM build needs.

    Returns a report dict:
      ready          bool  - every hard requirement present
      devkitpro      str   - root path or ""
      devkitarm_bin  str   - devkitARM/bin path or ""
      gcc_version    str
      make_path / make_version
      git_path
      problems       [str] - human-readable hard blockers
      notes          [str] - soft warnings
      checklist      [str] - guided install steps when not ready
      env            dict  - env vars to use for make (only when ready)
    """
    report: Dict[str, Any] = {
        "ready": False, "devkitpro": "", "devkitarm_bin": "",
        "gcc_version": "", "make_path": "", "make_version": "",
        "git_path": "", "problems": [], "notes": [], "checklist": [],
        "env": {},
    }

    # 1. devkitPro / devkitARM
    dkp = locate_devkitpro()
    if not dkp:
        report["problems"].append(
            "devkitARM (arm-none-eabi toolchain) not found - the ROM cannot be "
            "compiled without it")
        report["checklist"].extend(_install_checklist())
    else:
        report["devkitpro"] = dkp
        bin_dir = os.path.join(dkp, "devkitARM", "bin")
        report["devkitarm_bin"] = bin_dir
        gcc_ver = _gcc_version(bin_dir)
        report["gcc_version"] = gcc_ver
        if not gcc_ver:
            report["problems"].append(
                "arm-none-eabi-gcc is missing or not runnable in %s" % bin_dir)
            report["checklist"].append(
                "Reinstall devkitARM (the devkitARM package of devkitPro) - "
                "see https://devkitpro.org/wiki/Getting_Started")

    # 2. host make
    make_path = _which_any(["make"])
    report["make_path"] = make_path or ""
    if not make_path:
        report["problems"].append("host 'make' not found on PATH")
        report["checklist"].append(
            "Install GNU make (Debian/Ubuntu: sudo apt install make; "
            "Fedora: sudo dnf install make; Arch: sudo pacman -S make)")
    else:
        report["make_version"] = _cmd_version(["make", "--version"])

    # 3. git (used by fixers: submodule init, restore wild_encounters.json)
    git_path = _which_any(["git"])
    report["git_path"] = git_path or ""
    if not git_path:
        report["notes"].append(
            "git not found - some auto-fixes (submodule init, upstream "
            "restore) will be unavailable")

    if not report["problems"]:
        report["ready"] = True
        dkp_env = {
            "DEVKITPRO": report["devkitpro"],
            "DEVKITARM": os.path.join(report["devkitpro"], "devkitARM"),
            "PATH": os.path.join(report["devkitpro"], "devkitARM", "bin")
                    + os.pathsep
                    + os.path.join(report["devkitpro"], "tools", "bin")
                    + os.pathsep + os.environ.get("PATH", ""),
        }
        report["env"] = dkp_env
    return report


def _install_checklist() -> List[str]:
    """Guided per-distro install checklist (F0.2 acceptance: the app guides
    the user to a first successful build without external docs)."""
    steps = [
        "Install devkitPro's pacman (Debian/Ubuntu):",
        "    1. sudo apt update && sudo apt install git make",
        "    2. Download devkitpro-pacman*.deb from "
           "https://github.com/devkitPro/pacman/releases",
        "    3. sudo gdebi devkitpro-pacman*.deb   (or: sudo dpkg -i ...)",
        "    4. sudo dkp-pacman -Sy devkitARM gba-tools",
        "  Fedora/Arch: follow https://devkitpro.org/wiki/Getting_Started",
        "Set the environment variables before starting PokeForge:",
        "    export DEVKITPRO=/opt/devkitpro",
        "    export DEVKITARM=$DEVKITPRO/devkitARM",
        "Then run the smart build again. The smart build never simulates - "
        "it needs this toolchain to produce a real ROM.",
    ]
    return steps


def report_summary(report: Dict[str, Any]) -> str:
    """One-line status for badges/cards."""
    if report.get("ready"):
        return ("devkitARM %s at %s, make %s"
                % (report.get("gcc_version") or "?", report.get("devkitpro", "?"),
                   report.get("make_version") or "?"))
    problems = report.get("problems") or []
    return problems[0] if problems else "toolchain status unknown"


def save_report(db: Database, report: Dict[str, Any]) -> None:
    db.set_setting("toolchain_report", json.dumps(report))


def load_report(db: Database) -> Optional[Dict[str, Any]]:
    raw = db.get_setting("toolchain_report")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def detect_and_store(db: Database) -> Dict[str, Any]:
    report = detect()
    save_report(db, report)
    return report
