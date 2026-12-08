# PokeForge — OS-aware toolchain & dependency installer
# (split from toolchain_install.py; see that module for the runner)

from __future__ import annotations

import os
import shutil
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import toolchain as doctor
from .dkp import (DKP_APT_INSTALLER, StepResolutionError, _dkp_apt_installer_argv,
                  _dkp_deb_install_argv, _dkp_extract_argv, _dkp_pacman_argv,
                  _download_tool, latest_release_asset,
                  _macos_pkg_install_argv, _macos_pkg_path,
                  _windows_installer_argv, resolve_argv_value)
from .osdetect import downloads_dir, linux_distro, os_description, os_family, \
    package_manager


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

COMPONENT_LABELS = {
    "make": "GNU make",
    "git": "git",
    "python3": "Python 3",
    "gcc": "Host C compiler (gcc)",
    "devkitarm": "devkitARM (arm-none-eabi GCC)",
}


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


# ---------------------------------------------------------------------------
# Host toolchain steps (make / git / python3 / gcc)
#
# One builder per package manager, registered in the _LINUX_HOST_STEPS
# catalog: turning "these host tools are missing" into the concrete install
# step is a table lookup, not an elif chain.  Adding a distro = adding one
# catalog row (plus its name map in _host_packages).
# ---------------------------------------------------------------------------


def _apt_host_step(names: List[str], provides: Tuple[str, ...]) -> Step:
    return Step(
        "host-packages",
        "Install build tools (apt: %s)" % " ".join(names),
        "Debian/Ubuntu package manager installs the missing host "
        "tools. Administrator rights are requested once.",
        argv=["sh", "-c",
              "apt-get update && DEBIAN_FRONTEND=noninteractive "
              "apt-get install -y --no-install-recommends %s"
              % " ".join(names)],
        needs_root=True,
        copy_text="sudo sh -c 'apt-get update && "
                  "DEBIAN_FRONTEND=noninteractive apt-get install "
                  "-y --no-install-recommends %s'" % " ".join(names),
        provides=provides,
        fallbacks=[{
            "title": "install without refreshing package lists",
            "detail": "Skips apt-get update - a single broken "
                      "third-party repository then cannot block "
                      "the install when the package cache is "
                      "already populated.",
            "argv": ["sh", "-c",
                     "DEBIAN_FRONTEND=noninteractive apt-get "
                     "install -y --no-install-recommends %s"
                     % " ".join(names)],
            "copy_text": "sudo apt-get install -y "
                         "--no-install-recommends %s" % " ".join(names),
        }])


def _dnf_family_host_step(pkg: str, names: List[str],
                          provides: Tuple[str, ...]) -> Step:
    return Step(
        "host-packages",
        "Install build tools (%s: %s)" % (pkg, " ".join(names)),
        "Fedora/RHEL package manager installs the missing host tools.",
        argv=[pkg, "install", "-y"] + names,
        needs_root=True,
        copy_text="sudo %s install -y %s" % (pkg, " ".join(names)),
        provides=provides,
        fallbacks=[{
            "title": "install from cache only (-C)",
            "detail": "Uses the local metadata cache - works "
                      "when the mirror is unreachable but the "
                      "packages were fetched before.",
            "argv": [pkg, "-C", "install", "-y"] + names,
            "copy_text": "sudo %s -C install -y %s"
                         % (pkg, " ".join(names)),
        }])


def _dnf_host_step(names: List[str],
                   provides: Tuple[str, ...]) -> Step:
    return _dnf_family_host_step("dnf", names, provides)


def _yum_host_step(names: List[str],
                   provides: Tuple[str, ...]) -> Step:
    return _dnf_family_host_step("yum", names, provides)


def _pacman_host_step(names: List[str],
                      provides: Tuple[str, ...]) -> Step:
    return Step(
        "host-packages",
        "Install build tools (pacman: %s)" % " ".join(names),
        "Arch package manager installs the missing host tools.",
        argv=["pacman", "-Sy", "--needed", "--noconfirm"] + names,
        needs_root=True,
        copy_text="sudo pacman -Sy --needed --noconfirm %s"
                  % " ".join(names),
        provides=provides,
        fallbacks=[{
            "title": "forced database refresh (-Syy)",
            "detail": "Re-downloads every repository database - "
                      "fixes stale mirror data that makes pacman "
                      "fail with retrieval errors.",
            "argv": ["pacman", "-Syy", "--needed", "--noconfirm"] + names,
            "copy_text": "sudo pacman -Syy --needed --noconfirm %s"
                         % " ".join(names),
        }])


def _refresh_index_host_step(pkg: str, cmd: List[str], refresh_argv: str,
                             refresh_copy: str, names: List[str],
                             provides: Tuple[str, ...]) -> Step:
    """zypper/apk family: plain install with a refresh-index fallback."""
    return Step(
        "host-packages",
        "Install build tools (%s: %s)" % (pkg, " ".join(names)),
        "%s installs the missing host tools." % pkg.capitalize(),
        argv=cmd + names,
        needs_root=True,
        copy_text="sudo %s %s" % (" ".join(cmd), " ".join(names)),
        provides=provides,
        fallbacks=[{
            "title": "refresh package index first",
            "detail": "Refreshes the package metadata, then "
                      "retries - covers stale or missing "
                      "repository indexes.",
            "argv": ["sh", "-c", refresh_argv + " ".join(names)],
            "copy_text": "sudo %s %s" % (refresh_copy, " ".join(names)),
        }])


def _zypper_host_step(names: List[str],
                      provides: Tuple[str, ...]) -> Step:
    return _refresh_index_host_step(
        "zypper", ["zypper", "-n", "install"],
        "zypper -n refresh; zypper -n install ",
        "zypper -n refresh && zypper -n install", names, provides)


def _apk_host_step(names: List[str],
                   provides: Tuple[str, ...]) -> Step:
    return _refresh_index_host_step(
        "apk", ["apk", "add"],
        "apk update && apk add ",
        "apk update && apk add", names, provides)


_LINUX_HOST_STEPS: Dict[str, Callable[[List[str], Tuple[str, ...]], Step]] = {
    "apt": _apt_host_step,
    "dnf": _dnf_host_step,
    "yum": _yum_host_step,
    "pacman": _pacman_host_step,
    "zypper": _zypper_host_step,
    "apk": _apk_host_step,
}


def _clt_step() -> Step:
    return Step(
        "clt", "Install Apple command line tools (provides make)",
        "Run 'xcode-select --install' and finish the GUI dialog; it "
        "ships make and git.",
        guided=True, copy_text="xcode-select --install")


def _winget_component_step(key: str, winget_id: str, title: str,
                           detail: str, provides: Tuple[str, ...],
                           fallbacks: Optional[List[Dict[str, Any]]] = None
                           ) -> Step:
    """winget install for one Windows component (UAC handled by the OS)."""
    return Step(
        key, title, detail,
        argv=["winget", "install", "--id", winget_id, "-e",
              "--accept-source-agreements",
              "--accept-package-agreements"],
        copy_text="winget install --id %s -e" % winget_id,
        provides=provides,
        fallbacks=fallbacks or [])


def _add_macos_host_steps(plan: Plan, pkg: str, host_missing: List[str],
                          names: List[str]) -> None:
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
            "Install build tools (brew: %s)" % " ".join(names),
            "Command line tools provide make; brew provides the rest.",
            argv=["brew", "install"] + names,
            copy_text="brew install %s" % " ".join(names),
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
        plan.add(_clt_step())
    elif not shutil.which("make"):
        plan.add(_clt_step())


def _add_windows_host_steps(plan: Plan, pkg: str,
                            missing: List[str]) -> None:
    if "git" in missing:
        if pkg == "winget":
            plan.add(_winget_component_step(
                "git-winget", "Git.Git",
                "Install git (winget: Git.Git)",
                "Windows package manager installs Git; UAC is handled by "
                "the OS.",
                ("git",),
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
            plan.add(_winget_component_step(
                "python-winget", "Python.Python.3.12",
                "Install Python 3 (winget: Python.Python.3.12)",
                "Some engine build tools call python3.",
                ("python3",)))
        plan.add(Step(
            "python-manual", "Install Python 3 (python.org)",
            "Only needed when the automatic install failed.",
            guided=True, url="https://www.python.org/downloads/windows/",
            provides=("python3",)))
    if "gcc" in missing:
        plan.notes.append(
            "Host gcc comes with devkitPro's msys2 after the devkitPro "
            "installer runs (or with MSYS2 mingw-w64 gcc).")


def _add_host_steps(plan: Plan, family: str, pkg: str,
                    missing: List[str]) -> None:
    """Host build tools (make / git / python3 / gcc) for the detected OS."""
    host_missing = [m for m in missing if m != "devkitarm"]
    names = _host_packages(family, pkg, host_missing)
    if family == "linux":
        builder = _LINUX_HOST_STEPS.get(pkg)
        if host_missing and builder:
            plan.add(builder(names, tuple(host_missing)))
        elif host_missing:
            plan.notes.append(
                "No supported package manager found - install %s manually "
                "and re-detect." % ", ".join(COMPONENT_LABELS.get(m, m)
                                             for m in host_missing))
    elif family == "macos":
        _add_macos_host_steps(plan, pkg, host_missing, names)
    elif family == "windows":
        _add_windows_host_steps(plan, pkg, missing)
    else:
        plan.notes.append(
            "Unknown operating system - follow the manual guide at %s"
            % DEVKITPRO_WIKI)


# ---------------------------------------------------------------------------
# devkitARM steps (per OS family)
# ---------------------------------------------------------------------------


def _devkitarm_manual_step(detail: str,
                           url: str = DEVKITPRO_WIKI) -> Step:
    """The guided last-resort step every devkitARM chain ends with."""
    return Step("devkitarm-manual", "Install devkitARM (manual)", detail,
                guided=True, url=url, provides=("devkitarm",))


def _add_devkitarm_steps(plan: Plan, family: str, pkg: str) -> None:
    """devkitPro / devkitARM install chain for the detected OS family."""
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
        plan.add(_devkitarm_manual_step(
            "Only needed when every automatic route failed: follow the "
            "official guide, then re-run detection."))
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
        plan.add(_devkitarm_manual_step(
            "Only needed when every automatic route failed: follow the "
            "official guide, then re-run detection."))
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
        plan.add(_devkitarm_manual_step(
            "Only needed when the automatic download failed: follow the "
            "official guide, then point PokeForge at the toolchain in "
            "Settings -> Toolchain."))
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
        plan.add(_devkitarm_manual_step(
            "Only needed when every automatic route failed: follow the "
            "official guide, then re-run detection."))
    elif family == "windows":
        _download_step(
            plan, "dkp-installer-download", "devkitPro/installer",
            r"\.exe$",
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
        plan.add(_devkitarm_manual_step(
            "Only needed when the automatic route failed: download the "
            "installer from the releases page and run it manually.",
            url=DKP_INSTALLER_RELEASES))
    else:
        plan.add(_devkitarm_manual_step(
            "Follow the official guide to install devkitARM, then point "
            "PokeForge at it in Settings -> Toolchain."))


# ---------------------------------------------------------------------------
# Plan assembly
# ---------------------------------------------------------------------------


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

    _add_host_steps(plan, family, pkg, missing)
    if "devkitarm" in missing:
        _add_devkitarm_steps(plan, family, pkg)

    plan.notes.append(
        "Commands are the official devkitPro installation route "
        "(https://devkitpro.org/wiki/Getting_Started); every step retries "
        "ordered fallbacks when its primary mirror fails.")
    return plan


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
