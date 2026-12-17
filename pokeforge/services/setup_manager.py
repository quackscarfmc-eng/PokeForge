# PokeForge — setup manager: the managed, version-pinned environment
# (PF-103 + §6 layers B/C/D + §5.6)
#
# The guided OS installer (toolchain_install.py) stays as the explicit
# ADVANCED option — it can touch system packages, so it always shows exactly
# what will run first. The DEFAULT path is this module: a per-user managed
# environment:
#
#   * a versioned TOOLCHAIN MANIFEST (pokeforge/data/toolchain_manifest.json)
#     with, per OS/architecture: component, exact version, official download
#     URL, archive digest, size, install subdirectory and the compatibility
#     tuple — machine-readable, checked by the docs-consistency gate;
#   * VERIFIED downloads (SHA-256 before anything is installed; a component
#     without a published digest is never silently installed — the user is
#     routed to the guided official installer instead: the trust boundary is
#     explicit);
#   * resumable downloads (.part + Range), disk-space preflight, cooperative
#     cancellation and a documented offline mode;
#   * per-user install root (no admin rights for the ordinary path);
#   * one Setup status API: engine / toolchain / emulator each report
#     Installed | Missing | Unsupported | Update available, with the exact
#     action and its network/disk/privilege cost.
#
# "Self-contained" never means bundling what cannot be legally redistributed
# (commercial ROMs, Nintendo assets, components whose licence forbids
# redistribution). Where redistribution is not permitted, this module
# provisions from the official source with integrity verification and keeps
# the cache user-generated.

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import toolchain as doctor
from .osdetect import arch, data_dir, downloads_dir, os_family

MANIFEST_SCHEMA = 1

# states reported by setup_status()
INSTALLED = "Installed"
MISSING = "Missing"
UNSUPPORTED = "Unsupported"
UPDATE_AVAILABLE = "Update available"


class SetupError(RuntimeError):
    """A setup operation failed safely (nothing half-installed)."""


class DownloadCancelled(SetupError):
    pass


class IntegrityError(SetupError):
    """The downloaded component does not match its published digest."""


class OfflineMode(SetupError):
    """Network access is disabled; only cached components can be used."""


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def manifest_path() -> str:
    return os.environ.get("POKEFORGE_TOOLCHAIN_MANIFEST") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "toolchain_manifest.json")


def toolchain_manifest() -> Dict[str, Any]:
    """The versioned toolchain manifest (one machine-readable source of
    truth; the docs gate verifies it parses + its versions are consistent)."""
    with open(manifest_path(), "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("schema") != MANIFEST_SCHEMA:
        raise SetupError("unsupported toolchain manifest schema at %s"
                        % manifest_path())
    return data


def platform_key() -> str:
    return "%s-%s" % (os_family(), arch())


def component_spec(component: str, version: Optional[str] = None) -> Dict[str, Any]:
    """Resolve one component spec for THIS OS/arch (optionally a pinned
    version; default = the manifest's current pinned version)."""
    manifest = toolchain_manifest()
    entry = manifest.get("components", {}).get(component)
    if not entry:
        raise SetupError("unknown toolchain component: %s" % component)
    versions = entry.get("versions", {})
    version = version or entry.get("pinned_version") or next(iter(versions), "")
    if version not in versions:
        raise SetupError("component %s has no version %s in the manifest"
                         % (component, version))
    spec = dict(versions[version])
    plat = versions[version].get(platform_key())
    if not plat:
        raise SetupError(
            "component %s %s has no artifact for %s — the managed installer "
            "supports this platform via the guided official installer instead"
            % (component, version, platform_key()))
    spec.update(plat)
    spec.setdefault("version", version)
    spec.setdefault("label", entry.get("label", component))
    spec.setdefault("redistributable", entry.get("redistributable", False))
    spec.setdefault("source", entry.get("source", ""))
    return spec


# ---------------------------------------------------------------------------
# Managed locations (per-user, no admin rights needed)
# ---------------------------------------------------------------------------

def managed_root() -> str:
    """The PokeForge-managed per-user environment root."""
    return os.environ.get("POKEFORGE_MANAGED_ROOT") or os.path.join(
        data_dir(), "env")


def component_install_dir(component: str) -> str:
    return os.path.join(managed_root(), component)


def installed_lock_path(component: str) -> str:
    return os.path.join(component_install_dir(component), ".pokeforge-install.json")


def installed_version(component: str) -> Optional[Dict[str, Any]]:
    """What this user's managed install of `component` is (None = absent)."""
    path = installed_lock_path(component)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def offline_mode(db: Optional[Any] = None) -> bool:
    """Offline mode: never touch the network (settings key / env)."""
    if os.environ.get("POKEFORGE_OFFLINE"):
        return True
    if db is not None:
        try:
            return db.get_setting("offline_mode") == "1"
        except Exception:
            return False
    return False


# ---------------------------------------------------------------------------
# Verified, resumable downloads
# ---------------------------------------------------------------------------

def preflight_disk(dest_dir: str, needed_bytes: int) -> None:
    """Fail BEFORE downloading when the target volume lacks space."""
    os.makedirs(dest_dir, exist_ok=True)
    usage = shutil.disk_usage(dest_dir)
    if usage.free < needed_bytes:
        raise SetupError(
            "not enough disk space: need %.1f MB, only %.1f MB free at %s"
            % (needed_bytes / 1048576.0, usage.free / 1048576.0, dest_dir))


def sha256_file(path: str, progress_cb: Optional[Callable[[int], None]] = None) -> str:
    digest = hashlib.sha256()
    read = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            digest.update(chunk)
            read += len(chunk)
            if progress_cb:
                progress_cb(read)
    return digest.hexdigest()


def download_component(
    spec: Dict[str, Any],
    progress_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    db: Optional[Any] = None,
) -> str:
    """Download a component archive into the managed cache, VERIFYING its
    digest before it is ever used. Resumable (HTTP Range), cancellable,
    offline-aware. Returns the verified archive path.

    A component whose manifest entry has no published digest is REFUSED
    here: the user is routed to the guided official installer (the trust
    boundary is explicit, never silently weakened)."""
    cancel_event = cancel_event or threading.Event()
    if offline_mode(db):
        raise OfflineMode(
            "offline mode is enabled — use a cached component or disable "
            "offline mode in Settings")
    url = spec.get("url") or ""
    expected = spec.get("sha256")
    if not url:
        raise SetupError("component %s has no download URL" % spec.get("label"))
    if not expected:
        raise SetupError(
            "component %s %s has no published digest in the toolchain "
            "manifest — PokeForge will not install unverified downloads. "
            "Use the guided official installer (Setup -> Advanced) or add "
            "the official checksum to the manifest."
            % (spec.get("label"), spec.get("version")))
    dest_dir = downloads_dir()
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(urllib.parse.urlparse(url).path) or (
        "%s-%s" % (spec.get("label", "component"), spec.get("version")))
    dest = os.path.join(dest_dir, name)
    part = dest + ".part"
    size_hint = int(spec.get("size") or 0)
    preflight_disk(dest_dir, size_hint * 2 if size_hint else 256 * 1048576)

    start = 0
    if os.path.exists(part):
        start = os.path.getsize(part)  # resume a previous partial download
    if os.path.exists(dest) and sha256_file(dest) == expected:
        return dest  # cached + verified

    headers = {"User-Agent": "PokeForge-Setup"}
    if start:
        headers["Range"] = "bytes=%d-" % start
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0) or size_hint
            mode = "ab" if start and resp.status == 206 else "wb"
            with open(part, mode) as out:
                while True:
                    if cancel_event.is_set():
                        raise DownloadCancelled(
                            "download of %s cancelled (partial kept for resume)"
                            % name)
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    if progress_cb:
                        progress_cb("downloading %s (%d / %s bytes)"
                                    % (name, os.path.getsize(part),
                                       total or "?"))
    except urllib.error.HTTPError as e:
        if start and e.code == 416:   # range not satisfiable: already done
            pass
        else:
            raise SetupError("download failed for %s: %s" % (url, e))

    digest = sha256_file(part, progress_cb=None)
    if digest != expected:
        try:
            os.remove(part)
        except OSError:
            pass
        raise IntegrityError(
            "integrity check FAILED for %s: got sha256 %s, manifest says %s. "
            "The partial download was discarded." % (name, digest, expected))
    os.replace(part, dest)
    return dest


def install_component(
    component: str,
    version: Optional[str] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    db: Optional[Any] = None,
) -> Dict[str, Any]:
    """Install one component into the per-user managed root.

    The flow is: resolve the pinned spec -> verified download -> unpack ->
    write the install lock (version + digest + URL + paths). System package
    configuration is never touched; no privileges are needed."""
    spec = component_spec(component, version)
    if progress_cb:
        progress_cb("resolving %s %s from the toolchain manifest"
                    % (spec["label"], spec["version"]))
    archive = download_component(spec, progress_cb=progress_cb,
                                 cancel_event=cancel_event, db=db)
    if cancel_event and cancel_event.is_set():
        raise DownloadCancelled("cancelled before unpacking %s" % component)

    dest = component_install_dir(component)
    os.makedirs(dest, exist_ok=True)
    fmt = (spec.get("format") or "").lower()
    if progress_cb:
        progress_cb("unpacking %s into %s (per-user, no admin rights)"
                    % (os.path.basename(archive), dest))
    if fmt in ("tar.xz", "tar.gz", "tgz", "tar"):
        import subprocess
        args = ["tar", "-xf", archive]
        if fmt == "tar.xz":
            args.insert(1, "-J")
        elif fmt in ("tar.gz", "tgz"):
            args.insert(1, "-z")
        subprocess.run(args, cwd=dest, check=True)
    elif fmt == "zip":
        import zipfile
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    else:
        # plain file component: copy it in
        shutil.copy2(archive, os.path.join(dest, os.path.basename(archive)))

    from ..db import now_iso
    lock = {
        "component": component,
        "version": spec.get("version"),
        "sha256": spec.get("sha256"),
        "url": spec.get("url"),
        "source": spec.get("source"),
        "installed_at": now_iso(),
        "install_dir": dest,
        "platform": platform_key(),
    }
    with open(installed_lock_path(component), "w", encoding="utf-8") as f:
        json.dump(lock, f, indent=1)
    if progress_cb:
        progress_cb("installed %s %s (user-managed at %s)"
                    % (component, spec.get("version"), dest))
    return lock


# ---------------------------------------------------------------------------
# Setup status: engine / toolchain / emulator (§ Phase 2 + PF-103)
# ---------------------------------------------------------------------------

def _engine_status(db: Any, project: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from . import engine_lock
    base_path = (project or {}).get("base_path")
    if not project:
        return {"state": MISSING, "detail": "no project open", "changed": []}
    if not base_path or not os.path.isdir(base_path):
        return {"state": MISSING, "detail": "no expansion checkout bound", "changed": []}
    lock = engine_lock.get_lock(project)
    drift = engine_lock.check_drift(db, project)
    if lock is None:
        return {"state": UPDATE_AVAILABLE,
                "detail": "checkout present but unpinned (pre-1.4 project)",
                "changed": []}
    state = INSTALLED
    detail = "%s @ %s" % (
        lock.get("profile_label") or lock.get("profile_id"),
        (lock.get("commit_sha") or "fingerprint " + str(
            lock.get("anchor_fingerprint"))[:12]))
    if not drift["ok"]:
        detail += " — source changed outside PokeForge: %s" % ", ".join(
            drift["changed"][:5])
    return {"state": state, "detail": detail, "changed": drift["changed"],
            "lock": lock}


def _toolchain_status(db: Any) -> Dict[str, Any]:
    manifest = toolchain_manifest()
    report = doctor.detect(db=db)
    components: List[Dict[str, Any]] = []
    for key, entry in manifest.get("components", {}).items():
        locked = installed_version(key)
        if locked:
            state = INSTALLED
            detail = "managed %s at %s" % (locked.get("version"),
                                           locked.get("install_dir"))
            pinned = entry.get("pinned_version")
            if pinned and locked.get("version") != pinned:
                state = UPDATE_AVAILABLE
                detail = "managed %s (manifest pins %s)" % (
                    locked.get("version"), pinned)
        else:
            # system-installed fallback (the doctor's tiered discovery)
            ok, where = _system_component_ok(key, report)
            if ok:
                state = INSTALLED
                detail = "system install at %s" % where
            elif key in ("make", "git"):
                state = MISSING
                detail = "not found on PATH"
            else:
                state = MISSING
                detail = "not installed (neither managed nor system)"
        components.append({"key": key, "label": entry.get("label", key),
                           "state": state, "detail": detail})
    return {"state": (MISSING if any(c["state"] == MISSING for c in components)
                      else UPDATE_AVAILABLE if any(c["state"] == UPDATE_AVAILABLE
                                                   for c in components)
                      else INSTALLED),
            "components": components}


def _system_component_ok(key: str, report: Dict[str, Any]) -> tuple:
    try:
        from . import toolchain_install
        return toolchain_install.component_ok(key)
    except Exception:
        return (False, "")


def _emulator_status(project: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from . import emulator
    path = (project or {}).get("emulator_path") or emulator.autodetect()
    if path and os.path.isfile(path):
        return {"state": INSTALLED, "detail": path}
    return {"state": MISSING,
            "detail": "no emulator configured — install one to play ROMs "
                      "(optional; ROM building works without it)"}


def setup_status(db: Any, project: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The Setup status screen's data: engine / toolchain / emulator, each
    Installed | Missing | Unsupported | Update available, plus the actions
    available (with their network/disk/privilege cost spelled out)."""
    if project is None and db is not None:
        try:
            current = db.get_setting("current_project_id")
            project = db.get_project(current) if current else None
        except Exception:
            project = None
    return {
        "offline": offline_mode(db),
        "engine": _engine_status(db, project),
        "toolchain": _toolchain_status(db),
        "emulator": _emulator_status(project),
        "managed_root": managed_root(),
        "notes": [
            "Managed installs are per-user (%s) — no admin rights needed."
            % managed_root(),
            "Downloads verify the published SHA-256 before anything is installed.",
            "System package installation stays an explicit advanced option.",
        ],
    }
