# PokeForge — OS-aware toolchain & dependency installer
#
# The toolchain doctor (services/toolchain.py) answers WHERE devkitARM is.
# This module answers HOW to get everything that is missing, automatically:
#
#   * detects the operating system family (Linux distro / macOS / Windows),
#     the distro id and the package manager that is actually available,
#   * turns the doctor's component report (make, git, python3, host gcc,
#     devkitARM) into a concrete, OS-specific install plan,
#   * runs the plan step by step with LIVE streamed output, downloading the
#     official devkitPro packages straight from GitHub releases,
#   * every step carries ordered FALLBACK strategies: when the primary
#     install route fails (mirror 404, package renamed, network policy
#     blocks GitHub, ...) the runner transparently retries the next
#     alternative and only reports failure after all of them failed,
#   * resolves administrator rights the desktop way: sudo when passwordless,
#     pkexec (GUI password prompt) when present, and as a last resort writes
#     a ready-made shell script the user can run in any terminal,
#   * writes a full per-run install log under <data>/logs/toolchain/ so a
#     failed install can be diagnosed afterwards (same idea as the build
#     logs from the error-log system).
#
# Everything is stdlib-only and testable: the plan builder is a pure
# function of (report, family, distro, pkg manager) and the runner accepts
# injected elevation modes and fake commands.

from __future__ import annotations

import datetime
import os
import platform
import re
import shutil
import subprocess
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import applog
from . import toolchain as doctor

DEVKITPRO_WIKI = "https://devkitpro.org/wiki/Getting_Started"
DKP_PACMAN_RELEASES = "https://github.com/devkitPro/pacman/releases"
DKP_INSTALLER_RELEASES = "https://github.com/devkitPro/installer/releases"

# Current official devkitPro repository layout
# (https://devkitpro.org/wiki/devkitPro_pacman):
#   [dkp-libs]   Server = https://pkg.devkitpro.org/packages
#   [dkp-linux]  Server = https://pkg.devkitpro.org/packages/linux/$arch/
#
# Older PokeForge versions wrote a single [devkitpro] block pointing at
# .../packages/linux/$arch - that URL does not host a devkitpro.db, so
# pacman fails with "failed retrieving file 'devkitpro.db' ... 404".  The
# repo step below removes any stale block of that shape before adding the
# current one, and carries fallback variants (forced db refresh, alternate
# layout, best-effort) plus mirror-independent toolchain fallbacks.
DKP_KEY_FINGERPRINT = "BC26F752D25B92CE272E0F44F7FD5492264BB9D0"
DKP_KEYSERVER = "keyserver.ubuntu.com"
DKP_KEYRING_URL = "https://pkg.devkitpro.org/devkitpro-keyring.pkg.tar.zst"
DKP_LIBS_SERVER = "https://pkg.devkitpro.org/packages"
DKP_APT_INSTALLER = "https://apt.devkitpro.org/install-devkitpro-pacman"

_DKP_REPO_BLOCK_CURRENT = """[dkp-libs]
Server = https://pkg.devkitpro.org/packages
SigLevel = Optional

[dkp-linux]
Server = https://pkg.devkitpro.org/packages/linux/$arch/
SigLevel = Optional

"""

_DKP_REPO_BLOCK_ROOT_ONLY = """[dkp-libs]
Server = https://pkg.devkitpro.org/packages/
SigLevel = Optional

"""

# Components the direct-download fallback needs.  devkitARM is no longer a
# single package: the toolchain ships as devkitarm-* components plus the
# devkit-env meta package and the gba-tools utilities (gbafix, ...).
_DKP_EXTRACT_COMPONENTS = (
    ("devkit-env", r"^devkit-env([-_.].*)?$"),
    ("devkitarm-binutils", r"^devkitarm-binutils([-_.].*)?$"),
    ("devkitarm-crtls", r"^devkitarm-crtls([-_.].*)?$"),
    ("devkitarm-gcc", r"^devkitarm-gcc([-_.].*)?$"),
    ("devkitarm-newlib", r"^devkitarm-newlib([-_.].*)?$"),
    ("devkitarm-rules", r"^devkitarm-rules([-_.].*)?$"),
    ("gba-tools", r"^gba-tools([-_.].*)?$"),
)

COMPONENT_LABELS = {
    "make": "GNU make",
    "git": "git",
    "python3": "Python 3",
    "gcc": "Host C compiler (gcc)",
    "devkitarm": "devkitARM (arm-none-eabi GCC)",
}

_DKP_PACMAN_BIN_DIRS = ("/opt/devkitpro/pacman/bin",)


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


# ---------------------------------------------------------------------------
# GitHub release asset resolution (official devkitPro packages)
# ---------------------------------------------------------------------------


class StepResolutionError(RuntimeError):
    """A step could not produce its argv (e.g. release lookup failed)."""


def _download_tool() -> Optional[str]:
    return shutil.which("curl") or shutil.which("wget")


def _fetch_text(url: str, timeout: int = 30) -> str:
    tool = _download_tool()
    if not tool:
        raise StepResolutionError("no curl/wget available to query releases")
    argv = [tool, "-sSL", "--max-time", str(timeout), url] if tool == "curl" \
        else [tool, "-q", "-O", "-", "-T", str(timeout), url]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise StepResolutionError("%s failed (exit %d)" % (tool, proc.returncode))
        return proc.stdout or ""
    except (OSError, subprocess.TimeoutExpired) as e:
        raise StepResolutionError(str(e))


def latest_release_asset(repo: str, pattern: str) -> Tuple[Optional[str], Optional[str]]:
    """(url, filename) of the newest GitHub release asset matching `pattern`,
    preferring this machine's architecture. (None, reason) when offline."""
    body = _fetch_text("https://api.github.com/repos/%s/releases/latest" % repo)
    urls = re.findall(r'"browser_download_url"\s*:\s*"([^"]+)"', body)
    names = [u.rsplit("/", 1)[-1] for u in urls]
    pairs = list(zip(names, urls))
    if not pairs:
        return None, "release assets not found for %s" % repo
    a = arch()
    for pref in (a, "x86_64" if a == "amd64" else None):
        if not pref:
            continue
        for name, url in pairs:
            if re.search(pattern, name, re.IGNORECASE) and pref in name:
                return url, name
    for name, url in pairs:
        if re.search(pattern, name, re.IGNORECASE):
            return url, name
    return None, "no asset matching %s in %s" % (pattern, repo)


def resolve_argv_value(argv: Any) -> List[str]:
    """Turn a Step/fallback argv (list or callable) into a list of str."""
    if callable(argv):
        return [str(a) for a in argv()]
    return [str(a) for a in (argv or [])]


def _fetch_file(url: str, dest: str, timeout: int = 300) -> None:
    """Download `url` to `dest` or raise StepResolutionError."""
    tool = _download_tool()
    if not tool:
        raise StepResolutionError("no curl/wget available to download")
    argv = [tool, "-sSL", "--fail", "--max-time", str(timeout), "-o", dest,
            url] if tool == "curl" \
        else [tool, "-q", "-T", str(timeout), "-O", dest, url]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout + 60)
        if proc.returncode != 0 or not os.path.isfile(dest):
            raise StepResolutionError(
                "%s could not fetch %s (exit %d)"
                % (tool, url, proc.returncode))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise StepResolutionError(str(e))


def _repo_packages(db_path: str, name_re: str) -> Dict[str, str]:
    """{package name: file name} for every entry matching `name_re` in a
    pacman repository database (a tar archive of <pkg>/desc files)."""
    import tarfile
    out: Dict[str, str] = {}
    try:
        with tarfile.open(db_path, "r:*") as tf:
            for member in tf.getmembers():
                if not (member.isfile() and member.name.endswith("/desc")):
                    continue
                fh = tf.extractfile(member)
                if fh is None:
                    continue
                text = fh.read().decode("utf-8", "replace")
                nm = re.search(r"^%NAME%\s*\n(.+?)\s*$", text, re.M)
                fn = re.search(r"^%FILENAME%\s*\n(.+?)\s*$", text, re.M)
                if nm and fn and re.match(name_re, nm.group(1), re.I):
                    out[nm.group(1)] = fn.group(1)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise StepResolutionError("cannot read repository database %s (%s)"
                                  % (os.path.basename(db_path), e))
    return out


def _pick_repo_package(pkgs: Dict[str, str], wanted: str) -> str:
    """Exact name first, else a versioned variant (devkitarm-gcc-16.1.0),
    else the closest (shortest) match."""
    if wanted in pkgs:
        return pkgs[wanted]
    for n in sorted(pkgs):
        if n.lower().startswith(wanted.lower()):
            return pkgs[n]
    return pkgs[min(pkgs, key=len)]


def _dkp_extract_argv() -> List[str]:
    """argv for the mirror-independent fallback: resolve the official
    devkitARM component packages in the devkitPro repository databases,
    download them and unpack them into the home directory
    (-> ~/opt/devkitpro, which the toolchain doctor finds on its own).

    Needs no pacman, no repository configuration and no root rights - it
    works whenever https is reachable, even when every pacman mirror or
    GitHub is blocked.
    """
    d = downloads_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        raise StepResolutionError(str(e))
    a = arch()
    db_urls = ["https://pkg.devkitpro.org/packages/linux/%s/dkp-linux.db" % a,
               DKP_LIBS_SERVER + "/dkp-libs.db"]
    picks: List[Tuple[str, str]] = []          # (url, filename)
    picked: List[str] = []
    missing: List[str] = []
    for wanted, name_re in _DKP_EXTRACT_COMPONENTS:
        hit: Optional[Tuple[str, str]] = None
        errors: List[str] = []
        for db_url in db_urls:
            db_path = os.path.join(d, db_url.rsplit("/", 1)[-1])
            try:
                _fetch_file(db_url, db_path, timeout=120)
                pkgs = _repo_packages(db_path, name_re)
            except StepResolutionError as e:
                errors.append(str(e))
                continue
            if pkgs:
                fname = _pick_repo_package(pkgs, wanted)
                hit = (db_url.rsplit("/", 1)[0] + "/" + fname, fname)
                break
        if hit is None:
            missing.append("%s (%s)" % (wanted, "; ".join(errors) or "not "
                                        "found in any repository"))
            continue
        if hit[1] not in picked:
            picks.append(hit)
            picked.append(hit[1])
    if missing:
        raise StepResolutionError(
            "could not resolve devkitARM components on pkg.devkitpro.org "
            "(%s)" % "; ".join(missing))
    home = os.path.expanduser("~")
    tool = _download_tool() or "curl"
    lines = ["set -e"]
    for url, fname in picks:
        dest = os.path.join(d, fname)
        if tool == "curl":
            lines.append("curl -sSL --fail --max-time 900 -o '%s' '%s'"
                         % (dest, url))
        else:
            lines.append("wget -q -O '%s' '%s'" % (dest, url))
        lines.append(
            "mkdir -p '%(h)s' && "
            "(tar --zstd -xf '%(p)s' -C '%(h)s' 2>/dev/null "
            "|| tar -I zstd -xf '%(p)s' -C '%(h)s' 2>/dev/null "
            "|| tar -xf '%(p)s' -C '%(h)s')"
            % {"p": dest, "h": home})
        lines.append("echo 'unpacked %s'" % fname)
    lines.append("echo 'devkitARM installed under %s/opt/devkitpro'"
                 % home)
    return ["sh", "-c", "\n".join(lines)]


def _dkp_pacman_argv() -> List[str]:
    """devkitPro pacman binary when one is installed (any name/layout)."""
    for cand in ("dkp-pacman",
                 os.path.join(_DKP_PACMAN_BIN_DIRS[0], "dkp-pacman"),
                 os.path.join(_DKP_PACMAN_BIN_DIRS[0], "pacman")):
        if cand and (shutil.which(cand)
                     or os.path.isfile(cand) and "/" in cand):
            return [cand, "-Sy", "--needed", "--noconfirm",
                    "devkitARM", "gba-tools"]
    raise StepResolutionError("devkitPro's pacman is not installed")


def _dkp_apt_installer_argv() -> List[str]:
    """Download + run devkitPro's official apt installer script (the
    documented Debian/Ubuntu route; it adds the apt.devkitpro.org repo and
    installs devkitpro-pacman)."""
    d = downloads_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        raise StepResolutionError(str(e))
    dest = os.path.join(d, "install-devkitpro-pacman")
    tool = _download_tool()
    if not tool:
        raise StepResolutionError("no curl/wget available to download")
    if tool == "curl":
        dl = "curl -fsSL -A dkp-apt --fail -o '%s' '%s'" % (dest,
                                                            DKP_APT_INSTALLER)
    else:
        dl = "wget -U dkp-apt -q -O '%s' '%s'" % (dest, DKP_APT_INSTALLER)
    return ["sh", "-c", "%s || exit 1; sh '%s'" % (dl, dest)]


def _devkitarm_fallbacks(route: str) -> List[Dict[str, Any]]:
    """Ordered alternatives for the devkitARM install step.

    route 'pacman' - system pacman with the dkp repositories (Arch and
        friends): explicit package names, then devkitPro's own pacman,
        then the direct download.
    route 'apt'    - devkitPro pacman already installed: retry with the
        explicit binary, then the direct download.
    route 'direct' - the download itself is primary; a /opt variant needs
        root for systems that prefer the standard location.
    """
    fbs: List[Dict[str, Any]] = []
    if route == "pacman":
        fbs.append({
            "title": "explicit packages (devkitARM + gba-tools)",
            "detail": "Retries with explicit package names in case the "
                      "mirror does not offer the gba-dev package group.",
            "argv": ["pacman", "-Syy", "--needed", "--noconfirm",
                     "devkitARM", "gba-tools"],
            "copy_text": "sudo pacman -Syy --needed --noconfirm "
                         "devkitARM gba-tools",
        })
        fbs.append({
            "title": "devkitPro's own pacman (dkp-pacman)",
            "detail": "Uses devkitpro-pacman when it is installed - it "
                      "carries its own repository configuration and "
                      "keyring.",
            "argv": ["dkp-pacman", "-Syyu", "--needed", "--noconfirm",
                     "devkitARM", "gba-tools"],
            "copy_text": "sudo dkp-pacman -Syyu --needed --noconfirm "
                         "devkitARM gba-tools",
        })
    elif route == "apt":
        fbs.append({
            "title": "devkitPro pacman under /opt/devkitpro",
            "detail": "Retries with the explicit binary path in case the "
                      " pacman wrapper is not on PATH.",
            "argv": _dkp_pacman_argv,
            "copy_text": "sudo /opt/devkitpro/pacman/bin/pacman -Sy "
                         "--needed --noconfirm devkitARM gba-tools",
        })
    fbs.append({
        "title": "direct download from pkg.devkitpro.org (no pacman)",
        "detail": "Resolves the official devkitARM component packages in "
                  "the repository databases, downloads them and unpacks "
                  "them into ~/opt/devkitpro. No package manager, no "
                  "repository setup, no root rights - works whenever the "
                  "site itself is reachable.",
        "argv": _dkp_extract_argv,
        "needs_root": False,
        "copy_text": "# (resolved at run time) downloads the devkitarm-* + "
                     "gba-tools packages from pkg.devkitpro.org and "
                     "unpacks them into ~/opt/devkitpro",
    })
    return fbs


def _pacman_repo_script(block: str, tail: str) -> str:
    """The sh script for the dkp-repo step: clean stale blocks, add
    `block`, import the signing key (best effort - SigLevel Optional does
    not require it), then run `tail` (the pacman sync whose exit code
    decides success)."""
    return "\n".join([
        "# remove stale devkitPro repository blocks (older PokeForge versions",
        "# wrote a [devkitpro] block whose URL returns 404 today)",
        "sed -i -e '/^\\[devkitpro\\]$/,+2d' -e '/^\\[dkp-libs\\]$/,+2d' "
        "-e '/^\\[dkp-linux\\]$/,+2d' /etc/pacman.conf",
        "grep -q '^\\[dkp-libs\\]' /etc/pacman.conf || cat >> /etc/pacman.conf "
        "<<'PF-DKP-BLOCK'",
        block + "PF-DKP-BLOCK",
        "pacman-key --recv-keys %s --keyserver %s 2>/dev/null || true"
        % (DKP_KEY_FINGERPRINT, DKP_KEYSERVER),
        "pacman-key --lsign-key %s 2>/dev/null || true" % DKP_KEY_FINGERPRINT,
        "pacman -U --noconfirm %s 2>/dev/null || true" % DKP_KEYRING_URL,
        tail,
    ])


_DKP_REPO_COPY_TEXT = (
    "printf '%%s\\n' '[dkp-libs]' "
    "'Server = https://pkg.devkitpro.org/packages' 'SigLevel = Optional' "
    "'' '[dkp-linux]' "
    "'Server = https://pkg.devkitpro.org/packages/linux/$arch/' "
    "'SigLevel = Optional' | sudo tee -a /etc/pacman.conf && "
    "sudo pacman-key --recv-keys %s --keyserver %s; sudo pacman -Sy"
    % (DKP_KEY_FINGERPRINT, DKP_KEYSERVER))


def _dkp_repo_step() -> Step:
    """Enable the devkitPro repositories with the CURRENT official layout,
    removing stale blocks written by older versions first.  Carries
    fallback variants; the last one is best-effort so the plan reaches the
    toolchain step, whose own fallbacks do not depend on the repositories."""
    return Step(
        "dkp-repo", "Enable the devkitPro repository",
        "Adds the current official [dkp-libs] + [dkp-linux] sections to "
        "/etc/pacman.conf (cleaning up stale blocks from earlier attempts), "
        "imports the devkitPro signing key and syncs the databases.",
        argv=["sh", "-c", _pacman_repo_script(_DKP_REPO_BLOCK_CURRENT,
                                              "pacman -Sy")],
        needs_root=True, provides=("_dkp_repo",),
        copy_text=_DKP_REPO_COPY_TEXT,
        fallbacks=[
            {"title": "forced database refresh (-Syy)",
             "detail": "Re-downloads every repository database - fixes "
                       "stale or corrupted sync databases that make pacman "
                       "fail with retrieval errors.",
             "argv": ["sh", "-c", _pacman_repo_script(
                 _DKP_REPO_BLOCK_CURRENT, "pacman -Syy")],
             "copy_text": _DKP_REPO_COPY_TEXT.replace("sudo pacman -Sy",
                                                      "sudo pacman -Syy")},
            {"title": "single-repository layout",
             "detail": "Uses only [dkp-libs] at the repository root - "
                       "covers mirrors that do not serve the split "
                       "dkp-linux layout.",
             "argv": ["sh", "-c", _pacman_repo_script(
                 _DKP_REPO_BLOCK_ROOT_ONLY, "pacman -Sy")],
             "copy_text": _DKP_REPO_COPY_TEXT},
            {"title": "best-effort setup (continue anyway)",
             "detail": "Configures the repositories without failing the "
                       "plan - the toolchain step below carries fallbacks "
                       "that work without them.",
             "argv": ["sh", "-c", _pacman_repo_script(
                 _DKP_REPO_BLOCK_CURRENT,
                 "pacman -Sy || true; echo 'repository setup finished "
                 "(best effort) - continuing'")],
             "copy_text": _DKP_REPO_COPY_TEXT},
        ])


# ---------------------------------------------------------------------------
# Install plan
# ---------------------------------------------------------------------------


class Step:
    """One install action. `argv` is a list or a callable returning one.

    `fallbacks` is an ordered list of alternative attempt specs, each a
    dict with keys title, detail, argv (list or callable), copy_text and
    an optional needs_root.  The runner executes the primary argv first
    and, when it fails, every fallback in order - the step only fails
    after all attempts failed.  A fallback whose argv cannot be resolved
    (e.g. its release lookup failed) is skipped like an unavailable
    mirror, not an error.
    """

    def __init__(self, key: str, title: str, detail: str = "",
                 argv: Any = None, needs_root: bool = False,
                 guided: bool = False, url: str = "",
                 copy_text: str = "", provides: Tuple[str, ...] = (),
                 fallbacks: Optional[List[Dict[str, Any]]] = None):
        self.key = key
        self.title = title
        self.detail = detail
        self.argv = argv
        self.needs_root = needs_root
        self.guided = guided          # user performs this manually
        self.url = url                # link for guided steps
        self.copy_text = copy_text    # exact command text for the clipboard
        self.provides = provides      # component keys this step installs
        self.fallbacks = fallbacks or []

    def resolve_argv(self) -> List[str]:
        return resolve_argv_value(self.argv)

    def __repr__(self):  # pragma: no cover - debugging aid
        return "<Step %s root=%s guided=%s>" % (self.key, self.needs_root,
                                                self.guided)


class Plan:
    def __init__(self, family: str, pkg: str, os_desc: str,
                 distro_id: str = ""):
        self.family = family
        self.pkg = pkg
        self.os_desc = os_desc
        self.distro_id = distro_id
        self.steps: List[Step] = []
        self.notes: List[str] = []

    def add(self, step: Step) -> None:
        self.steps.append(step)

    def guided_steps(self) -> List[Step]:
        return [s for s in self.steps if s.guided]

    def auto_steps(self) -> List[Step]:
        return [s for s in self.steps if not s.guided]


def _host_packages(family: str, pkg: str, missing: List[str]) -> List[str]:
    """Disto package names for the missing host components."""
    maps = {
        "apt": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                "gcc": ["gcc"]},
        "dnf": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                "gcc": ["gcc"]},
        "yum": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                "gcc": ["gcc"]},
        "pacman": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                   "gcc": ["gcc"]},
        "zypper": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                   "gcc": ["gcc"]},
        "apk": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                "gcc": ["gcc"]},
        "brew": {"make": ["make"], "git": ["git"], "python3": ["python3"],
                 "gcc": []},
        "winget": {"make": [], "git": [], "python3": [], "gcc": []},
    }
    table = maps.get(pkg, {})
    names: List[str] = []
    for key in missing:
        for n in table.get(key, []):
            if n not in names:
                names.append(n)
    return names


def _apt_quoted(names: List[str]) -> str:
    return " ".join(names)


def _download_step(plan: Plan, key: str, repo: str, pattern: str,
                   title: str, detail: str,
                   fallbacks: Optional[List[Dict[str, Any]]] = None) -> None:
    """Download the latest official release asset into downloads_dir().
    Falls back to a guided step when the release lookup fails (offline)."""
    def _argv() -> List[str]:
        url, name = latest_release_asset(repo, pattern)
        if not url:
            raise StepResolutionError(name or "asset not found")
        dest_dir = downloads_dir()
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, name)
        tool = _download_tool()
        if not tool:
            raise StepResolutionError("no curl/wget available to download")
        return [tool, "-sSL", "--fail", "-o", dest, url] if tool == "curl" \
            else [tool, "-q", "-O", dest, url]

    plan.add(Step(key, title, detail, argv=_argv, needs_root=False,
                  url=DKP_PACMAN_RELEASES if "pacman" in repo else DKP_INSTALLER_RELEASES,
                  copy_text="download the latest installer from %s"
                            % (DKP_PACMAN_RELEASES if "pacman" in repo
                               else DKP_INSTALLER_RELEASES),
                  fallbacks=fallbacks or []))


def build_install_plan(report: Optional[Dict[str, Any]] = None,
                       db: Optional[Any] = None,
                       family: Optional[str] = None,
                       distro: Optional[Dict[str, str]] = None,
                       pkg: Optional[str] = None) -> Plan:
    """Turn the doctor report into an ordered, OS-specific install plan.

    Pure function of (report, family, distro, pkg) when overrides are
    passed - the tests rely on that. Never mutates the system: running the
    plan is the runner's job.
    """
    if report is None:
        report = doctor.detect(db=db)
    family = family or os_family()
    distro = distro if distro is not None else linux_distro()
    if pkg is None:
        pkg = package_manager() if family == "linux" else \
            ("brew" if family == "macos" and shutil.which("brew")
             else "winget" if family == "windows" and shutil.which("winget")
             else "")
    missing = [k for k, v in (report.get("components") or {}).items()
               if not v.get("ok")]

    plan = Plan(family, pkg, os_description(family, distro),
                distro.get("id", "") if family == "linux" else "")

    # ---- host packages -------------------------------------------------
    host_names = _host_packages(family, pkg, [m for m in missing
                                              if m != "devkitarm"])
    host_missing = [m for m in missing if m != "devkitarm"]

    if family == "linux":
        if pkg == "apt":
            if host_missing:
                plan.add(Step(
                    "host-packages",
                    "Install build tools (apt: %s)" % _apt_quoted(host_names),
                    "Debian/Ubuntu package manager installs the missing host "
                    "tools. Administrator rights are requested once.",
                    argv=["sh", "-c",
                          "apt-get update && DEBIAN_FRONTEND=noninteractive "
                          "apt-get install -y --no-install-recommends %s"
                          % _apt_quoted(host_names)],
                    needs_root=True,
                    copy_text="sudo sh -c 'apt-get update && "
                              "DEBIAN_FRONTEND=noninteractive apt-get install "
                              "-y --no-install-recommends %s'"
                              % _apt_quoted(host_names),
                    provides=tuple(host_missing),
                    fallbacks=[{
                        "title": "install without refreshing package lists",
                        "detail": "Skips apt-get update - a single broken "
                                  "third-party repository then cannot block "
                                  "the install when the package cache is "
                                  "already populated.",
                        "argv": ["sh", "-c",
                                 "DEBIAN_FRONTEND=noninteractive apt-get "
                                 "install -y --no-install-recommends %s"
                                 % _apt_quoted(host_names)],
                        "copy_text": "sudo apt-get install -y "
                                     "--no-install-recommends %s"
                                     % _apt_quoted(host_names),
                    }]))
        elif pkg in ("dnf", "yum"):
            if host_missing:
                plan.add(Step(
                    "host-packages",
                    "Install build tools (%s: %s)" % (pkg, _apt_quoted(host_names)),
                    "Fedora/RHEL package manager installs the missing host tools.",
                    argv=[pkg, "install", "-y"] + host_names,
                    needs_root=True,
                    copy_text="sudo %s install -y %s" % (pkg, _apt_quoted(host_names)),
                    provides=tuple(host_missing),
                    fallbacks=[{
                        "title": "install from cache only (-C)",
                        "detail": "Uses the local metadata cache - works "
                                  "when the mirror is unreachable but the "
                                  "packages were fetched before.",
                        "argv": [pkg, "-C", "install", "-y"] + host_names,
                        "copy_text": "sudo %s -C install -y %s"
                                     % (pkg, _apt_quoted(host_names)),
                    }]))
        elif pkg == "pacman":
            if host_missing:
                plan.add(Step(
                    "host-packages",
                    "Install build tools (pacman: %s)" % _apt_quoted(host_names),
                    "Arch package manager installs the missing host tools.",
                    argv=["pacman", "-Sy", "--needed", "--noconfirm"] + host_names,
                    needs_root=True,
                    copy_text="sudo pacman -Sy --needed --noconfirm %s"
                              % _apt_quoted(host_names),
                    provides=tuple(host_missing),
                    fallbacks=[{
                        "title": "forced database refresh (-Syy)",
                        "detail": "Re-downloads every repository database - "
                                  "fixes stale mirror data that makes pacman "
                                  "fail with retrieval errors.",
                        "argv": ["pacman", "-Syy", "--needed", "--noconfirm"]
                                + host_names,
                        "copy_text": "sudo pacman -Syy --needed --noconfirm %s"
                                     % _apt_quoted(host_names),
                    }]))
        elif pkg in ("zypper", "apk"):
            if host_missing:
                cmd = ["zypper", "-n", "install"] if pkg == "zypper" \
                    else ["apk", "add"]
                plan.add(Step(
                    "host-packages",
                    "Install build tools (%s: %s)" % (pkg, _apt_quoted(host_names)),
                    "%s installs the missing host tools." % pkg.capitalize(),
                    argv=cmd + host_names,
                    needs_root=True,
                    copy_text="sudo %s %s"
                              % (" ".join(cmd), _apt_quoted(host_names)),
                    provides=tuple(host_missing),
                    fallbacks=[{
                        "title": "refresh package index first",
                        "detail": "Refreshes the package metadata, then "
                                  "retries - covers stale or missing "
                                  "repository indexes.",
                        "argv": ["sh", "-c",
                                 ("zypper -n refresh; zypper -n install "
                                  if pkg == "zypper" else
                                  "apk update && apk add ")
                                 + _apt_quoted(host_names)],
                        "copy_text": "sudo %s %s"
                                     % ("zypper -n refresh && zypper -n "
                                        "install" if pkg == "zypper"
                                        else "apk update && apk add",
                                        _apt_quoted(host_names)),
                    }]))
        if pkg not in ("apt", "dnf", "yum", "pacman", "zypper", "apk") \
                and host_missing:
            plan.notes.append(
                "No supported package manager found - install %s manually "
                "and re-detect." % ", ".join(COMPONENT_LABELS.get(m, m)
                                             for m in host_missing))
    elif family == "macos":
        if not shutil.which("brew") and pkg != "brew":
            plan.add(Step(
                "homebrew", "Install Homebrew (package manager)",
                "Homebrew is the easiest way to fetch git/python3 on macOS. "
                "Open the link and run the shown command.",
                guided=True, url="https://brew.sh",
                copy_text='/bin/bash -c "$(curl -fsSL '
                          'https://raw.githubusercontent.com/Homebrew/install/'
                          'HEAD/install.sh)"'))
        if host_missing:
            plan.add(Step(
                "host-packages",
                "Install build tools (brew: %s)" % " ".join(host_names),
                "Command line tools provide make; brew provides the rest.",
                argv=["brew", "install"] + host_names,
                copy_text="brew install %s" % " ".join(host_names),
                provides=tuple(m for m in host_missing if m != "make"),
                fallbacks=[{
                    "title": "official Homebrew installer script",
                    "detail": "Runs the standard install.sh from "
                              "raw.githubusercontent.com when the brew "
                              "binary itself is broken or outdated.",
                    "argv": ["sh", "-c",
                             '/bin/bash -c "$(curl -fsSL '
                             'https://raw.githubusercontent.com/Homebrew/'
                             'install/HEAD/install.sh)"'],
                    "copy_text": '/bin/bash -c "$(curl -fsSL '
                                 'https://raw.githubusercontent.com/Homebrew/'
                                 'install/HEAD/install.sh)"',
                }]))
            plan.add(Step(
                "clt", "Install Apple command line tools (provides make)",
                "Run 'xcode-select --install' and finish the GUI dialog; it "
                "ships make and git.",
                guided=True, copy_text="xcode-select --install"))
        elif not shutil.which("make"):
            plan.add(Step(
                "clt", "Install Apple command line tools (provides make)",
                "Run 'xcode-select --install' and finish the GUI dialog; it "
                "ships make and git.",
                guided=True, copy_text="xcode-select --install"))
    elif family == "windows":
        if "git" in missing:
            if pkg == "winget":
                plan.add(Step(
                    "git-winget", "Install git (winget: Git.Git)",
                    "Windows package manager installs Git; UAC is handled by "
                    "the OS.",
                    argv=["winget", "install", "--id", "Git.Git", "-e",
                          "--accept-source-agreements",
                          "--accept-package-agreements"],
                    copy_text='winget install --id Git.Git -e',
                    provides=("git",),
                    fallbacks=[{
                        "title": "winget from the B.cray source",
                        "detail": "Retries after refreshing the winget "
                                  "sources - fixes stale or unreachable "
                                  "winget mirrors.",
                        "argv": ["winget", "source", "update"],
                        "copy_text": "winget source update && "
                                     "winget install --id Git.Git -e",
                    }]))
            plan.add(Step(
                "git-manual", "Install git (Git for Windows)",
                "Only needed when the automatic install failed: download "
                "and run the Git for Windows installer.",
                guided=True, url="https://git-scm.com/download/win",
                provides=("git",)))
        if "python3" in missing:
            if pkg == "winget":
                plan.add(Step(
                    "python-winget",
                    "Install Python 3 (winget: Python.Python.3.12)",
                    "Some engine build tools call python3.",
                    argv=["winget", "install", "--id", "Python.Python.3.12",
                          "-e", "--accept-source-agreements",
                          "--accept-package-agreements"],
                    copy_text='winget install --id Python.Python.3.12 -e',
                    provides=("python3",)))
            plan.add(Step(
                "python-manual", "Install Python 3 (python.org)",
                "Only needed when the automatic install failed.",
                guided=True, url="https://www.python.org/downloads/windows/",
                provides=("python3",)))
        if "gcc" in missing:
            plan.notes.append(
                "Host gcc comes with devkitPro's msys2 after the devkitPro "
                "installer runs (or with MSYS2 mingw-w64 gcc).")
    else:
        plan.notes.append(
            "Unknown operating system - follow the manual guide at %s"
            % DEVKITPRO_WIKI)

    # ---- devkitPro / devkitARM -----------------------------------------
    if "devkitarm" in missing:
        if family == "linux" and pkg == "apt":
            _download_step(
                plan, "dkp-pacman-download", "devkitPro/pacman",
                r"\.deb$",
                "Download devkitPro pacman (.deb)",
                "Fetches the newest official devkitpro-pacman package from "
                "GitHub releases (no rights needed for the download).",
                fallbacks=[{
                    "title": "official apt.devkitpro.org installer script",
                    "detail": "Downloads the documented installer script "
                              "from apt.devkitpro.org when GitHub releases "
                              "are unreachable.",
                    "argv": ["sh", "-c",
                             "(curl -fsSL -A dkp-apt --fail -o "
                             "'%s/install-devkitpro-pacman' '%s' || "
                             "wget -U dkp-apt -q -O "
                             "'%s/install-devkitpro-pacman' '%s') || exit 1"
                             % (downloads_dir(), DKP_APT_INSTALLER,
                                downloads_dir(), DKP_APT_INSTALLER)],
                    "copy_text": "wget -U dkp-apt %s" % DKP_APT_INSTALLER,
                }])
            plan.add(Step(
                "dkp-pacman-install", "Install devkitPro pacman",
                "Installs the downloaded .deb; the devkitPro repositories "
                "come preconfigured.",
                argv=lambda: _dkp_deb_install_argv(),
                needs_root=True,
                copy_text="sudo apt-get install -y "
                          "<devkitpro-pacman .deb you downloaded>",
                provides=("_dkp_pacman",),
                fallbacks=[{
                    "title": "run the apt.devkitpro.org installer script",
                    "detail": "The script adds the devkitPro apt repository "
                              "and installs devkitpro-pacman in one go - "
                              "the official route when the GitHub .deb "
                              "route failed.",
                    "argv": lambda: _dkp_apt_installer_argv(),
                    "needs_root": True,
                    "copy_text": "wget -U dkp-apt %s && sudo sh "
                                 "install-devkitpro-pacman"
                                 % DKP_APT_INSTALLER,
                }]))
            plan.add(Step(
                "devkitarm", "Install devkitARM + GBA tools (dkp-pacman)",
                "devkitPro's own package manager fetches the cross compiler "
                "and GBA tools into /opt/devkitpro.",
                argv=["dkp-pacman", "-Syyu", "--needed", "--noconfirm",
                      "devkitARM", "gba-tools"],
                needs_root=True, url=DEVKITPRO_WIKI,
                copy_text="sudo dkp-pacman -Syyu --needed --noconfirm "
                          "devkitARM gba-tools",
                provides=("devkitarm",),
                fallbacks=_devkitarm_fallbacks("apt")))
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Only needed when every automatic route failed: follow the "
                "official guide, then re-run detection.",
                guided=True, url=DEVKITPRO_WIKI,
                provides=("devkitarm",)))
        elif family == "linux" and pkg in ("pacman", "dnf", "yum",
                                           "zypper", "apk"):
            if pkg != "pacman":
                # Fedora/openSUSE/Alpine/Void: distros that ship pacman as
                # an installable package (official devkitPro route)
                install_cmd = {"dnf": "dnf install -y",
                               "yum": "yum install -y",
                               "zypper": "zypper -n install",
                               "apk": "apk add"}[pkg]
                plan.add(Step(
                    "dkp-pacman-dnf", "Install the pacman package (%s)" % pkg,
                    "This distribution ships pacman as a package; it "
                    "manages the devkitPro repositories (official route "
                    "for Fedora/openSUSE/Alpine/Void).",
                    argv=["sh", "-c",
                          "command -v pacman || %s pacman" % install_cmd],
                    needs_root=True, provides=("_pacman_bin",),
                    copy_text="sudo sh -c 'command -v pacman || %s pacman'"
                              % install_cmd))
            plan.add(_dkp_repo_step())
            plan.add(Step(
                "devkitarm", "Install devkitARM + GBA tools (pacman)",
                "The system pacman with the devkitPro repositories fetches "
                "the cross compiler and GBA tools into /opt/devkitpro.",
                argv=["pacman", "-Sy", "--needed", "--noconfirm", "gba-dev"],
                needs_root=True, url=DEVKITPRO_WIKI,
                copy_text="sudo pacman -Sy --needed --noconfirm gba-dev",
                provides=("devkitarm",),
                fallbacks=_devkitarm_fallbacks("pacman")))
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Only needed when every automatic route failed: follow the "
                "official guide, then re-run detection.",
                guided=True, url=DEVKITPRO_WIKI,
                provides=("devkitarm",)))
        elif family == "linux":
            # any other distro (no usable package manager): the direct
            # download needs nothing but https and tar
            plan.add(Step(
                "devkitarm", "Install devkitARM + GBA tools (direct download)",
                "Resolves the official devkitARM component packages in the "
                "devkitPro repository databases, downloads them and unpacks "
                "them into ~/opt/devkitpro - no package manager involved.",
                argv=_dkp_extract_argv, needs_root=False,
                url=DEVKITPRO_WIKI, provides=("devkitarm",)))
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Only needed when the automatic download failed: follow the "
                "official guide, then point PokeForge at the toolchain in "
                "Settings -> Toolchain.",
                guided=True, url=DEVKITPRO_WIKI,
                provides=("devkitarm",)))
        elif family == "macos":
            _download_step(
                plan, "dkp-pacman-download", "devkitPro/pacman", r"\.pkg$",
                "Download devkitPro pacman (.pkg)",
                "Fetches the newest official devkitPro pacman macOS package.")
            plan.add(Step(
                "dkp-pacman-install", "Install devkitPro pacman (.pkg)",
                "Runs the macOS installer package; administrator password is "
                "requested by the OS.",
                argv=lambda: _macos_pkg_install_argv(),
                needs_root=True,
                copy_text="sudo installer -pkg <devkitpro-pacman .pkg> "
                          "-target /",
                provides=("_dkp_pacman",),
                fallbacks=[{
                    "title": "open the installer GUI (open)",
                    "detail": "Hands the downloaded .pkg to the macOS "
                              "installer GUI - useful when the silent "
                              "installer -pkg route refuses.",
                    "argv": lambda: ["open", _macos_pkg_path()],
                    "copy_text": "open <devkitpro-pacman .pkg>",
                }]))
            plan.add(Step(
                "devkitarm", "Install devkitARM + GBA tools (pacman)",
                "devkitPro's package manager fetches the cross compiler and "
                "GBA tools into /opt/devkitpro.",
                argv=["/opt/devkitpro/pacman/bin/pacman", "-Syyu", "--needed",
                      "--noconfirm", "devkitARM", "gba-tools"],
                needs_root=True, url=DEVKITPRO_WIKI,
                copy_text="sudo /opt/devkitpro/pacman/bin/pacman -Syyu "
                          "--needed --noconfirm devkitARM gba-tools",
                provides=("devkitarm",),
                fallbacks=_devkitarm_fallbacks("apt")))
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Only needed when every automatic route failed: follow the "
                "official guide, then re-run detection.",
                guided=True, url=DEVKITPRO_WIKI,
                provides=("devkitarm",)))
        elif family == "windows":
            _download_step(
                plan, "dkp-installer-download", "devkitPro/installer", r"\.exe$",
                "Download the devkitPro installer",
                "Fetches the newest official devkitPro installer from GitHub "
                "releases.")
            plan.add(Step(
                "devkitarm", "Run the devkitPro installer",
                "Starts the downloaded installer. When asked, keep GBA "
                "Development selected - it installs devkitARM, make (msys2) "
                "and the GBA tools. UAC is handled by the OS.",
                argv=lambda: _windows_installer_argv(), url=DEVKITPRO_WIKI,
                copy_text="run the downloaded devkitPro installer and keep "
                          "GBA Development selected",
                provides=("devkitarm",)))
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Only needed when the automatic route failed: download the "
                "installer from the releases page and run it manually.",
                guided=True, url=DKP_INSTALLER_RELEASES,
                provides=("devkitarm",)))
        else:
            plan.add(Step(
                "devkitarm-manual", "Install devkitARM (manual)",
                "Follow the official guide to install devkitARM, then point "
                "PokeForge at it in Settings -> Toolchain.",
                guided=True, url=DEVKITPRO_WIKI,
                provides=("devkitarm",)))

    plan.notes.append(
        "Commands are the official devkitPro installation route "
        "(https://devkitpro.org/wiki/Getting_Started); every step retries "
        "ordered fallbacks when its primary mirror fails.")
    return plan


def _dkp_deb_install_argv() -> List[str]:
    """Find the downloaded devkitpro-pacman .deb (newest first)."""
    d = downloads_dir()
    debs = [f for f in (sorted(os.listdir(d), reverse=True)
                        if os.path.isdir(d) else [])
            if f.endswith(".deb")]
    if not debs:
        raise StepResolutionError(
            "no devkitpro-pacman .deb found in %s (download step failed?)"
            % d)
    return ["apt-get", "install", "-y", "--no-install-recommends",
            os.path.join(d, debs[0])]


def _macos_pkg_install_argv() -> List[str]:
    return ["installer", "-pkg", _macos_pkg_path(), "-target", "/"]


def _macos_pkg_path() -> str:
    d = downloads_dir()
    pkgs = [f for f in (sorted(os.listdir(d), reverse=True)
                        if os.path.isdir(d) else [])
            if f.endswith(".pkg")]
    if not pkgs:
        raise StepResolutionError(
            "no devkitpro-pacman .pkg found in %s (download step failed?)"
            % d)
    return os.path.join(d, pkgs[0])


def _windows_installer_argv() -> List[str]:
    d = downloads_dir()
    exes = [f for f in (sorted(os.listdir(d), reverse=True)
                        if os.path.isdir(d) else [])
            if f.lower().endswith(".exe")]
    if not exes:
        raise StepResolutionError(
            "no devkitPro installer .exe found in %s (download step failed?)"
            % d)
    return [os.path.join(d, exes[0])]


def plan_copy_text(plan: Plan) -> str:
    """Every auto command as plain text - the clipboard fallback. Steps with
    a prepared copy_text use it verbatim (it is already shell-quoted);
    ordered fallback alternatives are listed beneath each step."""
    lines = ["# PokeForge toolchain setup for %s" % plan.os_desc, ""]
    for s in plan.auto_steps():
        if s.copy_text:
            lines.append("# %s" % s.title)
            lines.append(s.copy_text)
        else:
            try:
                argv = s.resolve_argv()
            except StepResolutionError as e:
                lines.append("# %s: resolve first (%s)" % (s.title, e))
                continue
            text = " ".join(argv if not s.needs_root else ["sudo"] + argv)
            lines.append("# %s" % s.title)
            lines.append(text)
        for i, fb in enumerate(s.fallbacks or [], 1):
            ftext = fb.get("copy_text") or ""
            if not ftext:
                try:
                    fargv = resolve_argv_value(fb.get("argv"))
                    ftext = " ".join(
                        fargv if not fb.get("needs_root", s.needs_root)
                        else ["sudo"] + fargv)
                except StepResolutionError:
                    continue
            lines.append("#   alternative %d (%s)" % (i, fb.get("title", "")))
            lines.append(ftext)
        lines.append("")
    for s in plan.guided_steps():
        lines.append("# (manual) %s -> %s" % (s.title, s.url or s.copy_text))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Component refresh (cheap targeted checks between steps)
# ---------------------------------------------------------------------------


def component_ok(key: str, db: Optional[Any] = None) -> Tuple[bool, str]:
    """Is component `key` usable right now? (detail = path / reason)"""
    if key == "devkitarm":
        root = doctor.locate_devkitpro(db=db, refresh=True)
        return (bool(root), root or "not found")
    if key == "make":
        p = shutil.which("make") or doctor.locate_make()
        return (bool(p), p or "not found")
    if key == "git":
        p = shutil.which("git")
        return (bool(p), p or "not found")
    if key == "python3":
        p = shutil.which("python3") or shutil.which("python")
        return (bool(p), p or "not found")
    if key == "gcc":
        p = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
        return (bool(p), p or "not found")
    return (False, "unknown component")


# ---------------------------------------------------------------------------
# Elevation resolution
# ---------------------------------------------------------------------------

_TERMINALS = (
    ("x-terminal-emulator", ["-e"]),
    ("gnome-terminal", ["--"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("mate-terminal", ["-e"]),
    ("tilix", ["-e"]),
    ("alacritty", ["-e"]),
    ("kitty", ["-e"]),
    ("foot", []),
)


def resolve_elevation(needs_root: bool, argv: List[str],
                      forced: Optional[str] = None) -> Tuple[str, List[str], Optional[str]]:
    """Pick how to run `argv`.

    Returns (mode, final_argv, script_path):
      mode 'none'      - run as-is
      mode 'sudo'      - passwordless sudo available
      mode 'pkexec'    - GUI polkit prompt
      mode 'terminal'  - root steps written to a script and launched in the
                         user's terminal (sudo inside asks for the password)
      mode 'script'    - script written, but no terminal found: the UI
                         offers copy / open
    """
    if not needs_root:
        return "none", list(argv), None
    if forced:
        if forced in ("script", "terminal"):
            return forced, list(argv), _write_root_script([argv])
        return forced, list(argv), None
    if os.environ.get("POKEFORGE_NO_SUDO"):
        return "script", list(argv), _write_root_script([argv])
    if shutil.which("sudo"):
        try:
            proc = subprocess.run(["sudo", "-n", "true"], capture_output=True,
                                  timeout=10)
            if proc.returncode == 0:
                return "sudo", ["sudo"] + _env_wrapper(argv), None
        except (OSError, subprocess.TimeoutExpired):
            pass
    if shutil.which("pkexec"):
        return "pkexec", ["pkexec"] + _env_wrapper(argv), None
    script = _write_root_script([argv])
    for term, flag in _TERMINALS:
        path = shutil.which(term)
        if path:
            return "terminal", [path] + flag + ["bash", script], script
    return "script", list(argv), script


def _env_wrapper(argv: List[str]) -> List[str]:
    """DEBIAN_FRONTEND=noninteractive for apt so installs never block on a
    TUI prompt inside a GUI-launched process."""
    if argv and os.path.basename(argv[0]).startswith(("apt-get", "apt", "dpkg")):
        return ["env", "DEBIAN_FRONTEND=noninteractive"] + argv
    return list(argv)


def _write_root_script(steps: List[List[str]]) -> str:
    """A bash script running every root step with sudo; kept next to the
    logs so the user can inspect/run it."""
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(d, "install-root-%s.sh" % stamp)
    lines = ["#!/usr/bin/env bash",
             "# PokeForge - toolchain steps that need administrator rights.",
             "# You will be asked for your password by sudo.",
             "set -e", ""]
    for argv in steps:
        text = " ".join(argv)
        if text.startswith("apt-get"):
            text = ("DEBIAN_FRONTEND=noninteractive " + text)
        lines.append("sudo %s" % text)
    lines.append("")
    lines.append('echo "Done - return to PokeForge and press Re-detect."')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.chmod(path, 0o755)
    return path


# ---------------------------------------------------------------------------
# The runner
# ---------------------------------------------------------------------------


class InstallRunner:
    """Executes a Plan step by step with streamed output.

    Callbacks (all optional, called from the worker thread that calls
    run_plan):
      on_event(kind, **data) with kinds:
        plan-start, step-start, out, step-done, step-fail, step-skip,
        step-manual, script-fallback, plan-done
    """

    def __init__(self, db: Optional[Any] = None,
                 on_event: Optional[Callable[..., None]] = None,
                 cancel_event: Optional[threading.Event] = None,
                 elevation: Optional[str] = None):
        self.db = db
        self.on_event = on_event or (lambda *a, **k: None)
        self.cancel_event = cancel_event or threading.Event()
        self.elevation = elevation          # test override
        self.log_path = ""
        self._log_fh = None
        self.proc: Optional[subprocess.Popen] = None

    # ---- logging -------------------------------------------------------

    def _open_log(self, plan: Plan) -> None:
        os.makedirs(toolchain_logs_dir(), exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.log_path = os.path.join(toolchain_logs_dir(),
                                     "install-%s.log" % stamp)
        self._log_fh = open(self.log_path, "w", encoding="utf-8",
                            errors="replace")
        self._log_line("PokeForge toolchain install log")
        self._log_line("system: %s (family=%s pkg=%s)"
                       % (plan.os_desc, plan.family, plan.pkg))
        self._log_line("started: %s" % stamp.replace("-", " ", 1))
        self._log_line("")

    def _log_line(self, text: str) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.write(text if text.endswith("\n") else text + "\n")
                self._log_fh.flush()
            except (OSError, ValueError):
                pass

    def _close_log(self) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None

    # ---- execution -----------------------------------------------------

    def run_plan(self, plan: Plan) -> Dict[str, Any]:
        """Run the plan; returns a summary dict."""
        result: Dict[str, Any] = {
            "ok": True, "cancelled": False, "failed": [], "manual": [],
            "skipped": [], "script_path": None, "log_path": "",
            "ready": False, "report": None,
        }
        self._open_log(plan)
        applog.logger().info("toolchain install: plan start (%s, %d steps)",
                             plan.os_desc, len(plan.steps))
        self.on_event("plan-start", os_desc=plan.os_desc, steps=len(plan.steps))
        try:
            for step in plan.steps:
                if self.cancel_event.is_set():
                    result["cancelled"] = True
                    break
                # skip steps whose (real) components are already satisfied;
                # keys starting with "_" are internal markers, never gates
                real = [c for c in step.provides if not c.startswith("_")]
                if real and all(component_ok(c, db=self.db)[0] for c in real):
                    result["skipped"].append(step.key)
                    self.on_event("step-skip", key=step.key,
                                  title=step.title, reason="already installed")
                    self._log_line("[skip] %s (already installed)" % step.key)
                    continue
                if step.guided:
                    result["manual"].append(step.key)
                    self.on_event("step-manual", key=step.key, title=step.title,
                                  url=step.url, copy_text=step.copy_text,
                                  detail=step.detail)
                    self._log_line("[manual] %s -> %s" % (step.key,
                                                          step.url or ""))
                    continue
                ok = self._run_step(step, result)
                if not ok:
                    result["ok"] = False
                    result["failed"].append(step.key)
                    break  # later steps depend on earlier ones
        finally:
            self._close_log()
        # final re-detect so the UI can flip to "ready"
        try:
            report = doctor.detect(db=self.db, refresh=True)
            doctor.save_report(self.db, report) if self.db is not None else None
            result["report"] = report
            result["ready"] = bool(report.get("ready"))
        except Exception as e:  # never break the summary on doctor errors
            applog.log_exception("toolchain install: final detect", e)
        result["log_path"] = self.log_path
        applog.logger().info(
            "toolchain install: done ok=%s cancelled=%s failed=%s manual=%s",
            result["ok"], result["cancelled"], result["failed"],
            result["manual"])
        self.on_event("plan-done", **result)
        return result

    def _run_step(self, step: Step, result: Dict[str, Any]) -> bool:
        """Run one step through its ordered attempt list: the primary argv
        first, then every fallback. The step fails only when ALL attempts
        failed; an attempt whose argv cannot be resolved (offline lookup,
        missing binary) is skipped like an unavailable mirror."""
        attempts: List[Tuple[str, Dict[str, Any]]] = [("primary", {
            "title": step.title, "argv": step.argv,
            "copy_text": step.copy_text, "needs_root": step.needs_root,
        })]
        for i, fb in enumerate(step.fallbacks or [], 1):
            attempts.append(("fallback %d: %s" % (i, fb.get("title", "?")),
                             fb))
        failures: List[str] = []
        last_tail = ""
        executed = False
        for idx, (label, spec) in enumerate(attempts):
            if self.cancel_event.is_set():
                result["cancelled"] = True
                self.on_event("step-fail", key=step.key, title=step.title,
                              error="cancelled by user", output_tail="")
                return False
            try:
                argv = resolve_argv_value(spec.get("argv"))
            except StepResolutionError as e:
                failures.append("%s could not be prepared: %s" % (label, e))
                self._log_line("[unavailable] %s (%s)" % (label, e))
                continue
            status, error, tail = self._execute_attempt(step, spec, argv,
                                                        result, attempt=idx)
            executed = True
            last_tail = "\n".join(tail[-8:]) if tail else ""
            if status == "ok":
                via = "" if idx == 0 else label
                self._log_line("[ok] %s%s" % (step.key,
                                              " (via %s)" % via if via
                                              else ""))
                self.on_event("step-done", key=step.key, title=step.title,
                              via=via)
                return True
            if status == "manual":
                return True
            if status == "cancelled":
                result["cancelled"] = True
                self.on_event("step-fail", key=step.key, title=step.title,
                              error="cancelled by user",
                              output_tail=last_tail)
                return False
            failures.append("%s failed: %s" % (label, error))
            nxt = attempts[idx + 1] if idx + 1 < len(attempts) else None
            if nxt:
                self._log_line("[fallback] %s: %s - trying %s"
                               % (step.key, failures[-1], nxt[0]))
                self.on_event("step-fallback", key=step.key,
                              title=step.title, error=error,
                              failed=label,
                              next_title=nxt[1].get("title", ""))
        # nothing could even be prepared (offline release lookup, missing
        # binaries): hand the whole step to the user - not a plan failure
        if not executed:
            detail = "; ".join(failures) or "could not prepare the step"
            self.on_event("step-manual", key=step.key, title=step.title,
                          url=step.url, copy_text=step.copy_text,
                          detail="could not prepare the step: %s" % detail)
            result["manual"].append(step.key)
            self._log_line("[manual] %s (%s)" % (step.key, detail))
            return True
        # every executed attempt failed
        if len(attempts) == 1:
            raw = failures[-1]
            error = raw.split(": ", 1)[1] if ": " in raw else raw
        else:
            error = "%d attempt(s) failed - last: %s" % (len(failures),
                                                         failures[-1])
        self._log_line("[failed] %s (%s)" % (step.key, error))
        self.on_event("step-fail", key=step.key, title=step.title,
                      error=error, output_tail=last_tail)
        if step.url:
            # every mirror failed - hand the user the official guide
            self.on_event("step-manual", key=step.key, title=step.title,
                          url=step.url, copy_text=step.copy_text,
                          detail="All automatic attempts failed - the "
                                 "official guide describes the manual "
                                 "route.")
            result["manual"].append(step.key)
        return False

    def _execute_attempt(self, step: Step, spec: Dict[str, Any],
                         argv: List[str], result: Dict[str, Any],
                         attempt: int = 0) -> Tuple[str, str, List[str]]:
        """Run one attempt with elevation + streamed output.

        Returns (status, error, output_tail); status is one of
        'ok', 'fail', 'manual', 'cancelled'.
        """
        needs_root = bool(spec.get("needs_root", step.needs_root))
        mode, final_argv, script = resolve_elevation(
            needs_root, argv, forced=self.elevation)
        if script:
            result["script_path"] = script
        self.on_event("step-start", key=step.key, title=step.title,
                      mode=mode, argv=final_argv, attempt=attempt)
        self._log_line("[run:%s] %s" % (mode, " ".join(final_argv)))
        applog.logger().info("toolchain install step %s attempt=%d mode=%s "
                             "argv=%s", step.key, attempt, mode,
                             " ".join(final_argv))

        if mode == "script":
            # nothing executed here; surface the script for the user
            self.on_event("script-fallback", key=step.key, title=step.title,
                          script=script,
                          copy_text="sudo bash %s" % (script or ""))
            self.on_event("step-manual", key=step.key, title=step.title,
                          url="", copy_text="sudo bash %s" % (script or ""),
                          detail="Administrator rights could not be "
                                 "requested from the GUI. Run the script "
                                 "below in a terminal, then press "
                                 "Re-detect.")
            result["manual"].append(step.key)
            return "manual", "", []

        env = self._env_for(list(argv))
        try:
            self.proc = subprocess.Popen(
                final_argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, env=env,
                start_new_session=(os.name != "nt"))
        except OSError as e:
            self._log_line("[error] %s" % e)
            return "fail", str(e), []

        # cancel watchdog: a silent step (no output for minutes) must still
        # be cancellable - the watcher terminates the process when the event
        # is set, which unblocks the readline loop below
        proc = self.proc
        watcher = threading.Thread(target=self._watch_cancel, args=(proc,),
                                   daemon=True, name="pf-install-cancel")
        watcher.start()

        tail: List[str] = []
        code: Optional[int] = None
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                tail.append(line)
                if len(tail) > 40:
                    tail.pop(0)
                self._log_line(line)
                self.on_event("out", key=step.key, line=line)
                if self.cancel_event.is_set():
                    self._terminate_proc(proc)
            code = proc.wait(timeout=900)
        except (subprocess.TimeoutExpired, OSError) as e:
            self._terminate_proc(proc)
            return "fail", str(e), tail
        finally:
            self.proc = None
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except (OSError, ValueError):
                pass

        if self.cancel_event.is_set():
            return "cancelled", "cancelled by user", tail

        if code != 0:
            self._log_line("[exit %d]" % code)
            return "fail", "exit code %d" % code, tail

        return "ok", "", tail

    def _watch_cancel(self, proc: subprocess.Popen) -> None:
        """Terminate `proc` when the cancel event fires (checked every
        0.2 s, independent of process output)."""
        while not self.cancel_event.wait(0.2):
            if proc.poll() is not None:
                return
        if proc.poll() is None:
            self._terminate_proc(proc)

    def _env_for(self, argv: List[str]) -> Dict[str, str]:
        env = dict(os.environ)
        if argv and os.path.basename(argv[0]) == "dkp-pacman":
            head = _DKP_PACMAN_BIN_DIRS[0]
            if os.path.isdir(head):
                env["PATH"] = head + os.pathsep + env.get("PATH", "")
            elif os.path.isfile(os.path.join(head, "pacman")):
                env["PATH"] = head + os.pathsep + env.get("PATH", "")
            # the .deb/.pkg installs the binary as dkp-pacman; older layouts
            # only ship pacman - prefer whichever exists
            if not shutil.which("dkp-pacman", path=env["PATH"]) and \
                    os.path.isfile(os.path.join(head, "pacman")):
                argv[0] = os.path.join(head, "pacman")
        return env

    def _terminate_proc(self, proc: subprocess.Popen) -> None:
        if proc is None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        except OSError:
            pass
