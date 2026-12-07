# PokeForge — toolchain doctor + devkitPro discovery
#
# The doctor answers one question reliably: WHERE is devkitARM, and can
# we compile a ROM with it?
#
# Discovery (single source of truth, used by the smart builder, the make
# runner and Settings) probes, in order:
#
#   1. $POKEFORGE_DEVKITPRO   - explicit override for the app
#   2. $DEVKITPRO             - the devkitPro standard variable
#   3. the "toolchain_path"   - the path the user set in Settings
#      setting in the database
#   4. standard install roots (/opt/devkitpro, /usr/local/devkitpro,
#      ~/devkitpro, ~/.local/share/devkitpro, ~/dkroot/opt/devkitpro ...)
#   5. PATH                   - arm-none-eabi-gcc found on PATH implies
#                               its devkitPro root (bin -> devkitARM -> root)
#   6. a bounded filesystem scan around the executable and the standard
#      roots - catches devkitPro unpacked into a custom prefix (flatpak,
#      portable install, CI sandbox, "extracted anywhere" bundles) like
#      <prefix>/toolchain/root/opt/devkitpro
#
# The result is cached for a short time (the scan is filesystem work) and
# the doctor additionally probes gcc/make/git versions and produces an
# actionable, per-distro install checklist when nothing is found.
#
# The detection result is cached in the settings table ("toolchain_report")
# so Settings and Build & Safety can display it without re-probing.

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional

from ..db import Database

GCC_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+)")

# module-level cache: (monotonic_time, devkitpro_root or None)
_LOCATE_CACHE_TTL = 30.0
_locate_cache: Dict[str, Any] = {"ts": 0.0, "root": None, "scanned": False}

SETTING_TOOLCHAIN_PATH = "toolchain_path"

# names never descended into during the bounded scan (huge trees that can
# never contain a devkitPro install)
_SCAN_PRUNE = {".git", "node_modules", "__pycache__", "site-packages",
               "build", "src", "include", "data", "asm", "tools", "docs",
               "sound", "graphics", "fonts", ".cache", "dist-new"}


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


def _is_devkitpro_root(path: str) -> bool:
    """A devkitPro root contains devkitARM/bin/arm-none-eabi-gcc."""
    return bool(path) and os.path.isfile(
        os.path.join(path, "devkitARM", "bin", "arm-none-eabi-gcc"))


def locate_make(db: Optional[Database] = None) -> Optional[str]:
    """Host make, including devkitPro's bundled msys2 make on Windows
    (the devkitPro installer ships it, but it is usually NOT on PATH)."""
    for name in ("make", "gmake"):
        path = shutil.which(name)
        if path:
            return path
    if os_family() == "windows":
        candidates = []
        if os.environ.get("DEVKITPRO"):
            candidates.append(os.path.join(os.environ["DEVKITPRO"],
                                           "msys2", "usr", "bin",
                                           "make.exe"))
        for root in ("C:/devkitPro", os.path.join(
                os.environ.get("ProgramFiles", "C:/Program Files"),
                "devkitPro")):
            candidates.append(os.path.join(root, "msys2", "usr", "bin",
                                           "make.exe"))
        for cand in candidates:
            if cand and os.path.isfile(cand):
                return cand
    return None


def _exe_dir() -> str:
    import sys
    try:
        argv0 = sys.argv[0] if sys.argv else os.getcwd()
        return os.path.dirname(os.path.abspath(argv0)) or os.getcwd()
    except Exception:
        return os.getcwd()


def _scan_roots() -> List[str]:
    """Roots the bounded scan searches below (deduplicated)."""
    roots: List[str] = []
    home = os.path.expanduser("~")

    def add(p: str) -> None:
        if p and os.path.isdir(p) and p not in roots:
            roots.append(p)

    # the executable and up to four ancestors (portable / extracted setups
    # keep the toolchain next to the app)
    d = _exe_dir()
    for _ in range(5):
        add(d)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    add(os.getcwd())
    add("/opt")
    add("/usr/local")
    add(home)
    return roots


def _probe_prefix(prefix: str) -> Optional[str]:
    """Check `<prefix>/devkitpro` and `<prefix>/opt/devkitpro`."""
    for cand in (os.path.join(prefix, "devkitpro"),
                 os.path.join(prefix, "opt", "devkitpro"),
                 os.path.join(prefix, "devkitPro")):
        if _is_devkitpro_root(cand):
            return cand
    return None


def _bounded_scan(max_listdirs: int = 96, max_probes: int = 6000) -> Optional[str]:
    """Look for a devkitPro root near the executable / standard roots.

    Pattern: any <A>/devkitpro, <A>/opt/devkitpro where A is a root, one
    of its direct children, or one of its grandchildren. This catches the
    common custom-prefix layouts (…/toolchain/root/opt/devkitpro,
    …/deps/dkp/opt/devkitpro) while staying cheap: a handful of listdir
    calls plus a few thousand existence probes at the very most, and only
    when every standard location already failed.
    """
    probes = 0
    listdirs = 0
    for root in _scan_roots():
        if probes >= max_probes or listdirs >= max_listdirs:
            break
        hit = _probe_prefix(root)
        if hit:
            return hit
        probes += 3
        try:
            children = sorted(os.listdir(root))
        except OSError:
            continue
        listdirs += 1
        children = [c for c in children if c not in _SCAN_PRUNE
                    and not c.startswith(".")]
        for child in children:
            if probes >= max_probes:
                break
            cpath = os.path.join(root, child)
            hit = _probe_prefix(cpath)
            if hit:
                return hit
            probes += 3
            if listdirs >= max_listdirs or not os.path.isdir(cpath):
                continue
            try:
                grandchildren = sorted(os.listdir(cpath))
            except OSError:
                continue
            listdirs += 1
            for gchild in grandchildren:
                if probes >= max_probes:
                    break
                if gchild in _SCAN_PRUNE or gchild.startswith("."):
                    continue
                hit = _probe_prefix(os.path.join(cpath, gchild))
                if hit:
                    return hit
                probes += 3
    return None


def _path_derived_root() -> Optional[str]:
    """arm-none-eabi-gcc on PATH implies its devkitPro root when the
    layout matches devkitPro's (…/devkitARM/bin/arm-none-eabi-gcc)."""
    gcc = shutil.which("arm-none-eabi-gcc")
    if not gcc:
        return None
    # gcc -> bin -> devkitARM -> devkitpro root
    bin_dir = os.path.dirname(os.path.abspath(gcc))
    arm_dir = os.path.dirname(bin_dir)
    if os.path.basename(arm_dir).lower() != "devkitarm":
        return None
    root = os.path.dirname(arm_dir)
    if _is_devkitpro_root(root):
        return root
    return None


def locate_devkitpro(db: Optional[Database] = None,
                     refresh: bool = False,
                     allow_scan: bool = True) -> Optional[str]:
    """Return the devkitPro root (…/devkitARM/bin/arm-none-eabi-gcc).

    Tiered discovery, cached ~30 s; `refresh=True` forces a re-probe
    (Settings "Detect now" uses it). Returns None when nothing is found.
    """
    now = time.monotonic()
    if not refresh and _locate_cache["ts"] and \
            now - _locate_cache["ts"] < _LOCATE_CACHE_TTL:
        cached = _locate_cache["root"]
        if cached is None and not _locate_cache["scanned"]:
            pass  # a previous miss without the scan -> keep probing below
        else:
            return cached

    root: Optional[str] = None
    source = ""

    # 1. explicit app override
    env_override = os.environ.get("POKEFORGE_DEVKITPRO")
    if env_override and _is_devkitpro_root(env_override):
        root, source = env_override, "POKEFORGE_DEVKITPRO env"
    # 2. the standard devkitPro variable
    if root is None and os.environ.get("DEVKITPRO") \
            and _is_devkitpro_root(os.environ["DEVKITPRO"]):
        root, source = os.environ["DEVKITPRO"], "DEVKITPRO env"
    # 3. the user-configured path from Settings
    if root is None and db is not None:
        try:
            custom = db.get_setting(SETTING_TOOLCHAIN_PATH)
        except Exception:
            custom = None
        if custom and _is_devkitpro_root(custom):
            root, source = custom, "Settings"
    # 4. standard install locations
    if root is None:
        home = os.path.expanduser("~")
        candidates = ["/opt/devkitpro", "/usr/local/devkitpro",
                      "/usr/share/devkitpro",
                      os.path.join(home, "devkitpro"),
                      os.path.join(home, "opt", "devkitpro"),
                      os.path.join(home, ".local", "share", "devkitpro"),
                      os.path.join(home, "dkroot", "opt", "devkitpro"),
                      os.path.join(home, ".devkitpro")]
        if os_family() == "windows":
            candidates = [os.path.join(
                os.environ.get("ProgramFiles", "C:/Program Files"),
                "devkitPro"), "C:/devkitPro"] + candidates
        for cand in candidates:
            if _is_devkitpro_root(cand):
                root, source = cand, "standard location"
                break
    # 5. derived from PATH
    if root is None:
        root = _path_derived_root()
        if root:
            source = "PATH (arm-none-eabi-gcc)"
    # 6. bounded filesystem scan around the app (skipped when
    #    POKEFORGE_NO_SCAN is set - used by tests and CI)
    scanned = False
    if root is None and allow_scan and not os.environ.get("POKEFORGE_NO_SCAN"):
        root = _bounded_scan()
        scanned = True
        if root:
            source = "filesystem scan"

    _locate_cache.update({"ts": now, "root": root, "scanned": scanned,
                          "source": source})
    if root:
        try:
            logger().info("devkitPro located at %s (via %s)", root, source)
        except Exception:
            pass
    return root


def locate_devkitarm_bin(db: Optional[Database] = None,
                         refresh: bool = False) -> Optional[str]:
    """The devkitARM bin directory (…/devkitARM/bin), or None."""
    root = locate_devkitpro(db=db, refresh=refresh)
    if not root:
        return None
    return os.path.join(root, "devkitARM", "bin")


def locate_source(db: Optional[Database] = None) -> str:
    """Human phrase describing how devkitPro was found ('' when absent)."""
    locate_devkitpro(db=db)
    return _locate_cache.get("source") or ""


def set_toolchain_path(db: Database, path: Optional[str]) -> bool:
    """Persist (or clear) a user-chosen devkitPro root. Returns validity."""
    if path:
        path = os.path.abspath(os.path.expanduser(path))
        if not _is_devkitpro_root(path):
            return False
        db.set_setting(SETTING_TOOLCHAIN_PATH, path)
    else:
        db.set_setting(SETTING_TOOLCHAIN_PATH, "")
    locate_devkitpro(db=db, refresh=True)
    return True


def env_for_root(devkitpro_root: str) -> Dict[str, str]:
    """The environment make needs for a given devkitPro root."""
    env = dict(os.environ)
    if not devkitpro_root:
        return env
    root = os.path.abspath(devkitpro_root)
    env["DEVKITPRO"] = root
    env["DEVKITARM"] = os.path.join(root, "devkitARM")
    tools_bin = os.path.join(root, "tools", "bin")
    arm_bin = os.path.join(root, "devkitARM", "bin")
    prepend = [arm_bin, tools_bin]
    if os_family() == "windows":
        # msys2 provides make, bash, and the shell utilities the build uses
        prepend.append(os.path.join(root, "msys2", "usr", "bin"))
    prepend_str = os.pathsep.join(p for p in prepend if os.path.isdir(p))
    if prepend_str:
        env["PATH"] = prepend_str + os.pathsep + env.get("PATH", "")
    return env


def os_family() -> str:
    """'linux' | 'macos' | 'windows' | 'unknown' (single source used by the
    doctor report and by the toolchain installer)."""
    return {"Linux": "linux", "Darwin": "macos",
            "Windows": "windows"}.get(platform.system(), "unknown")


def make_env(db: Optional[Database] = None) -> Dict[str, str]:
    """Environment for `make` using whatever devkitPro was discovered."""
    root = locate_devkitpro(db=db)
    if root:
        return env_for_root(root)
    return dict(os.environ)


def logger():
    from . import applog
    return applog.logger()


# ---------------------------------------------------------------------------
# The doctor
# ---------------------------------------------------------------------------


def detect(db: Optional[Database] = None, refresh: bool = False) -> Dict[str, Any]:
    """Probe the machine for everything a real ROM build needs.

    Returns a report dict:
      ready          bool  - every hard requirement present
      devkitpro      str   - root path or ""
      devkitarm_bin  str   - devkitARM/bin path or ""
      source         str   - how devkitPro was found ("" when absent)
      gcc_version    str
      make_path / make_version
      git_path
      problems       [str] - human-readable hard blockers
      notes          [str] - soft warnings
      checklist      [str] - guided install steps when not ready
      env            dict  - env vars to use for make (only when ready)
    """
    report: Dict[str, Any] = {
        "ready": False, "devkitpro": "", "devkitarm_bin": "", "source": "",
        "gcc_version": "", "make_path": "", "make_version": "",
        "git_path": "", "problems": [], "notes": [], "checklist": [],
        "env": {},
    }

    # 1. devkitPro / devkitARM (tiered discovery - see module header)
    dkp = locate_devkitpro(db=db, refresh=refresh)
    if not dkp:
        report["problems"].append(
            "devkitARM (arm-none-eabi toolchain) not found - the ROM cannot be "
            "compiled without it")
        report["checklist"].extend(_install_checklist())
    else:
        report["devkitpro"] = dkp
        report["source"] = locate_source(db)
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

    # 2. host make (incl. devkitPro's bundled msys2 make on Windows)
    make_path = _which_any(["make", "gmake"]) or locate_make(db=db)
    report["make_path"] = make_path or ""
    if not make_path:
        report["problems"].append("host 'make' not found on PATH")
        report["checklist"].append(
            "Install GNU make (Debian/Ubuntu: sudo apt install make; "
            "Fedora: sudo dnf install make; Arch: sudo pacman -S make; "
            "Windows/macOS: comes with devkitPro / Xcode command line "
            "tools - or let PokeForge install everything for you: "
            "Settings -> Toolchain -> Install missing dependencies)")
    else:
        report["make_version"] = _cmd_version([make_path, "--version"])

    # 3. git (used by fixers: submodule init, restore wild_encounters.json)
    git_path = _which_any(["git"])
    report["git_path"] = git_path or ""
    if not git_path:
        report["notes"].append(
            "git not found - some auto-fixes (submodule init, upstream "
            "restore) will be unavailable")

    # 4. python3 + host gcc: soft requirements (engine build tools / host
    #    tools compiled during make) - flagged, but they do not gate ready
    py_path = _which_any(["python3", "python"])
    cc_path = _which_any(["gcc", "cc", "clang"])
    if not py_path:
        report["notes"].append("python3 not found - some engine build "
                               "tools need it")
    if not cc_path:
        report["notes"].append("no host C compiler (gcc/cc/clang) found - "
                               "make needs one to build the engine tools")

    # 5. component map for the OS-aware installer (services/
    #    toolchain_install.py): the setup prompt and window read these.
    report["components"] = {
        "devkitarm": {"ok": bool(dkp), "detail": dkp or "not found"},
        "make": {"ok": bool(make_path), "detail": make_path or "not found"},
        "git": {"ok": bool(git_path), "detail": git_path or "not found"},
        "python3": {"ok": bool(py_path), "detail": py_path or "not found"},
        "gcc": {"ok": bool(cc_path), "detail": cc_path or "not found"},
    }
    report["missing"] = [k for k, v in report["components"].items()
                         if not v["ok"]]
    report["os_family"] = os_family()

    if not report["problems"]:
        report["ready"] = True
        report["env"] = env_for_root(report["devkitpro"])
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
        "Already installed somewhere else? Two ways to point PokeForge at it:",
        "    a. Settings -> Toolchain (devkitPro): Browse to the folder that",
        "       contains devkitARM/ and tools/ - it is remembered.",
        "    b. export POKEFORGE_DEVKITPRO=/path/to/devkitpro before starting",
        "Or set the standard variables (e.g. in ~/.profile):",
        "    export DEVKITPRO=/opt/devkitpro",
        "    export DEVKITARM=$DEVKITPRO/devkitARM",
        "Then run the smart build again. The smart build never simulates - "
        "it needs this toolchain to produce a real ROM.",
    ]
    return steps


def report_summary(report: Dict[str, Any]) -> str:
    """One-line status for badges/cards."""
    if report.get("ready"):
        src = report.get("source")
        base = ("devkitARM %s at %s, make %s"
                % (report.get("gcc_version") or "?", report.get("devkitpro", "?"),
                   report.get("make_version") or "?"))
        if src and src not in ("standard location",):
            base += " (%s)" % src
        return base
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


def detect_and_store(db: Database, refresh: bool = False) -> Dict[str, Any]:
    report = detect(db=db, refresh=refresh)
    save_report(db, report)
    return report
