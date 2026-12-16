# PokeForge — incremental build control (roadmap F0.3, rework PF-008/PF-028)
#
# A full pokeemerald-expansion build takes minutes; the smart build used to
# re-run make unconditionally on every click. The manifest here decides
# whether the compile can be SKIPPED — and it only ever says "up to date"
# when EVERY input (expansion revision, database content, config values,
# graphics assets, generated sources, generator version, toolchain,
# build options) is demonstrably unchanged AND the exact ROM artifact of
# that build still exists on disk.
#
#   manifest = build_manifest.compute_manifest(...)   (see build_manifest.py)
#   up_to_date = stored manifest == current manifest
#                AND last build ok
#                AND the recorded build artifact's ROM still exists
#
# A `Rebuild (clean)` forces `make clean` + full rebuild and resets the
# marker. Build durations per project are recorded in
# projects.last_build_*. Successful builds record their EXACT ROM artifact
# (path + sha1 + size + validation) in build_artifacts; the emulator
# launches that artifact, never a newest-.gba guess (PF-028).

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

from . import build_manifest
from . import rom_validate

_MARKER = "pokeforge:build-fingerprint:"


# ---------------------------------------------------------------------------
# Compatibility shims (old callers) — now manifest-backed
# ---------------------------------------------------------------------------

def fingerprint(db, project_id: str, base_path: Optional[str]) -> str:
    """The build fingerprint is now the manifest hash (PF-008)."""
    return build_manifest.manifest_fingerprint(
        build_manifest.compute_manifest(db, project_id, base_path))


def stored_fingerprint(db, project_id: str) -> Optional[str]:
    raw = db.get_setting("build_fp:%s" % project_id)
    if raw and raw.startswith(_MARKER):
        return raw[len(_MARKER):]
    return None


def store_fingerprint(db, project_id: str, fp: str) -> None:
    db.set_setting("build_fp:%s" % project_id, _MARKER + fp)


def clear_fingerprint(db, project_id: str) -> None:
    db.set_setting("build_fp:%s" % project_id, "")
    build_manifest.clear_manifest(db, project_id)


def is_up_to_date(db, project_id: str, base_path: Optional[str]) -> bool:
    """True ONLY when every build input is unchanged, the last build
    succeeded, and its EXACT ROM artifact still exists."""
    stored_fp = stored_fingerprint(db, project_id)
    if not stored_fp:
        return False
    if stored_fp != fingerprint(db, project_id, base_path):
        return False
    row = db.get_project(project_id) or {}
    if not row.get("last_build_ok"):
        return False
    # the artifact the last build produced must still be there (PF-028)
    artifact = db.latest_artifact(project_id)
    if not artifact:
        return False
    rom = artifact.get("rom_path")
    if not rom or not os.path.isfile(rom):
        return False
    # and it must still be the file we recorded (not replaced by hand)
    if os.path.getsize(rom) != (artifact.get("rom_size") or 0):
        return False
    return True


def why_not_up_to_date(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    """Explain (for the UI) which input groups changed since the last build."""
    stored = build_manifest.load_manifest(db, project_id)
    if not stored:
        return {"up_to_date": False, "changed": ["no previous build manifest"]}
    current = build_manifest.compute_manifest(db, project_id, base_path)
    changed = build_manifest.diff_inputs(current, stored)
    artifact = db.latest_artifact(project_id)
    missing_rom = bool(artifact and not os.path.isfile(artifact.get("rom_path") or ""))
    if missing_rom:
        changed.append("the ROM artifact of the last build is gone")
    return {"up_to_date": not changed, "changed": changed}


# ---------------------------------------------------------------------------
# Recording build outcomes
# ---------------------------------------------------------------------------

def record_build(db, project_id: str, ok: bool, duration_ms: int) -> None:
    """Persist the per-project build duration + result (F0.3)."""
    db.update_project(project_id, {
        "last_build_ok": 1 if ok else 0,
        "last_build_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "last_build_duration_ms": int(duration_ms),
    })


def record_success(db, project_id: str, duration_ms: int,
                   base_path: Optional[str], rom_path: str,
                   build_check_id: str = "",
                   build_options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Record a successful build: project fields + manifest + fingerprint +
    the EXACT ROM artifact with structural validation (PF-028)."""
    record_build(db, project_id, True, duration_ms)
    manifest = build_manifest.compute_manifest(db, project_id, base_path,
                                               build_options)
    build_manifest.store_manifest(db, project_id, manifest)
    store_fingerprint(db, project_id,
                      build_manifest.manifest_fingerprint(manifest))
    validation = rom_validate.validate_rom(rom_path)
    artifact = db.record_artifact(
        project_id,
        rom_path=rom_path,
        rom_sha1=(validation.get("sha1")
                  or _sha1_of(rom_path)),
        rom_size=os.path.getsize(rom_path) if os.path.isfile(rom_path) else 0,
        fingerprint=build_manifest.manifest_fingerprint(manifest),
        manifest=manifest,
        validation=validation,
        build_check_id=build_check_id,
    )
    return {"artifact": artifact, "validation": validation}


def record_failure(db, project_id: str, duration_ms: int) -> None:
    """A failed build invalidates any previous up-to-date verdict."""
    record_build(db, project_id, False, duration_ms)
    clear_fingerprint(db, project_id)


def _sha1_of(path: str) -> str:
    from . import atomic_io
    return atomic_io.sha1_file(path)


# ---------------------------------------------------------------------------
# Emulator/launcher integration
# ---------------------------------------------------------------------------

def build_rom_for_launch(db, project_id: str,
                         base_path: Optional[str]) -> Dict[str, Any]:
    """The ROM the emulator should launch: the recorded build artifact when
    one exists; an explicit, honest fallback otherwise (PF-028)."""
    return rom_validate.select_artifact(db, project_id, base_path)
