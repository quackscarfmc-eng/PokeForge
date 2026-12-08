# PokeForge — OS-aware toolchain & dependency installer
# (split from toolchain_install.py; see that module for the runner)

from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from .osdetect import arch, downloads_dir


DKP_LIBS_SERVER = "https://pkg.devkitpro.org/packages"
DKP_APT_INSTALLER = "https://apt.devkitpro.org/install-devkitpro-pacman"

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

_DKP_PACMAN_BIN_DIRS = ("/opt/devkitpro/pacman/bin",)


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
