# PokeForge — OS-aware toolchain & dependency installer
# (split from toolchain_install.py; see that module for the runner)

from __future__ import annotations

import os
import platform
import shutil
from typing import Callable, Dict, Optional

from . import applog


# ---------------------------------------------------------------------------
# OS / distro / package-manager detection
# ---------------------------------------------------------------------------


def os_family(system: Optional[str] = None) -> str:
    """'linux' | 'macos' | 'windows' | 'unknown'."""
    system = system or platform.system()
    return {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(
        system, "unknown")


def arch() -> str:
    m = (platform.machine() or "").lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m, m or "unknown")


def linux_distro(path: Optional[str] = None) -> Dict[str, str]:
    """Parse /etc/os-release into a small dict (empty dict when absent)."""
    path = path or "/etc/os-release"
    info: Dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if "=" not in line:
                    continue
                key, _, value = line.strip().partition("=")
                value = value.strip().strip('"')
                if key in ("ID", "ID_LIKE", "VERSION_ID", "PRETTY_NAME", "NAME"):
                    info[key.lower()] = value
    except OSError:
        pass
    return info


def package_manager(which: Optional[Callable[[str], Optional[str]]] = None) -> str:
    """The package manager binary actually present on this machine."""
    which = which or shutil.which
    for name in ("apt-get", "dnf", "yum", "pacman", "zypper", "apk"):
        if which(name):
            return {"apt-get": "apt", "yum": "yum"}.get(name, name)
    return ""


def os_description(family: Optional[str] = None, distro: Optional[Dict[str, str]] = None) -> str:
    """One human line, e.g. 'Linux - Debian GNU/Linux 13 (x86_64)'."""
    family = family or os_family()
    machine = arch()
    if family == "linux":
        distro = distro if distro is not None else linux_distro()
        pretty = distro.get("pretty_name") or distro.get("name") \
            or "Linux (unknown distribution)"
        return "Linux - %s (%s)" % (pretty, machine)
    if family == "macos":
        try:
            ver = platform.mac_ver()[0]
        except Exception:
            ver = ""
        return "macOS %s (%s)" % (ver or "", machine)
    if family == "windows":
        try:
            ver = platform.win32_ver()[0]
        except Exception:
            ver = ""
        return "Windows %s (%s)" % (ver or "", machine)
    return "Unknown operating system (%s)" % machine


def data_dir() -> str:
    """<data>/toolchain - downloads and fallback install scripts live here."""
    base = os.path.dirname(applog.default_log_dir())
    return os.path.join(base, "toolchain")


def downloads_dir() -> str:
    return os.path.join(data_dir(), "downloads")


def toolchain_logs_dir() -> str:
    return os.path.join(applog.default_log_dir(), "toolchain")
