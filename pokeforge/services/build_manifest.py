# PokeForge — build input manifest (PF-008)
#
# A build may be skipped ONLY when EVERY relevant input is demonstrably
# unchanged. The old fingerprint hashed a fixed file list plus a DB change
# COUNTER (timestamps!), which missed whole input classes: config values,
# graphics assets, generated files, the expansion revision, the generator
# version, the toolchain. A stale "up to date" verdict then shipped an old
# ROM (analysis finding 3.5).
#
# The manifest records every input group with a CONTENT hash, so any change
# anywhere invalidates the previous build:
#
#   expansion   git revision + describe + submodule SHAs + dirty file count
#   database    sha1 over the canonical dump of every project-owned table
#   config      all Config Center values + content hashes of all headers
#   assets      graphics_assets rows + content hashes of imported files
#   sources     content hashes of every file the apply engine may write
#   mechanics   generated battle-script files
#   generator   the codegen/app version that produced the outputs
#   toolchain   devkitARM gcc version + make version + devkitARM root
#   build       jobs, make command, environment overrides that affect codegen

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from typing import Any, Dict, List, Optional

from ..db import SNAPSHOT_TABLES
from . import atomic_io

MANIFEST_VERSION = 2


def _code_version() -> str:
    from ..db import APP_VERSION
    return "%s/manifest-v%d" % (APP_VERSION, MANIFEST_VERSION)


# -- canonical content hashing ------------------------------------------------

def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str, ensure_ascii=True)


def _hash_obj(obj: Any) -> str:
    return hashlib.sha1(_canonical(obj).encode("utf-8")).hexdigest()


def _hash_file(path: str) -> str:
    return atomic_io.sha1_file(path)


# -- input groups ---------------------------------------------------------------

def database_fingerprint(db, project_id: str) -> str:
    """Content hash over EVERY project-owned table (not a timestamp counter!)."""
    groups: Dict[str, Any] = {}
    for table in SNAPSHOT_TABLES:
        try:
            rows = db.list_entities(table, project_id)
        except Exception:
            rows = []
        groups[table] = rows
    for table in ("forms", "graphics_assets", "project_config_values",
                  "mechanics"):
        try:
            rows = db._query(
                "SELECT * FROM %s WHERE project_id = ? ORDER BY 1" % table,
                (project_id,))
        except Exception:
            rows = []
        groups[table] = rows
    return _hash_obj(groups)


def expansion_state(base_path: Optional[str]) -> Dict[str, Any]:
    """The exact expansion revision + submodule pins the build compiles."""
    state: Dict[str, Any] = {"revision": None, "describe": None,
                             "submodules": [], "dirty": None}
    if not base_path or not os.path.isdir(os.path.join(base_path, ".git")):
        state["revision"] = None
        return state

    def git(*args: str) -> Optional[str]:
        try:
            proc = subprocess.run(["git"] + list(args), cwd=base_path,
                                   capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                return proc.stdout.strip()
        except (subprocess.TimeoutExpired, OSError):
            pass
        return None

    state["revision"] = git("rev-parse", "HEAD")
    state["describe"] = git("describe", "--tags", "--always")
    sub = git("submodule", "status")
    if sub:
        state["submodules"] = [l.strip() for l in sub.splitlines() if l.strip()]
    dirty = git("status", "--porcelain")
    if dirty is not None:
        # only files under the paths the build consumes matter for staleness
        relevant = [l for l in dirty.splitlines()
                    if not l.split()[-1].startswith(".")]
        state["dirty"] = len(relevant)
    return state


def config_state(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    values = db.list_config_values(project_id)
    headers = {}
    if base_path and os.path.isdir(os.path.join(base_path, "include/config")):
        for name in sorted(os.listdir(os.path.join(base_path, "include/config"))):
            if name.endswith(".h"):
                rel = "include/config/" + name
                headers[rel] = _hash_file(os.path.join(base_path, rel))
    return {"values_hash": _hash_obj(values), "headers": headers}


def asset_state(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    try:
        rows = db._query(
            "SELECT * FROM graphics_assets WHERE project_id = ? ORDER BY 1",
            (project_id,))
    except Exception:
        rows = []
    files: Dict[str, str] = {}
    if base_path:
        for row in rows:
            rel = "graphics/pokemon/%s" % str(row.get("entity_constant") or "").replace(
                "SPECIES_", "").lower()
            for slot_file in ("front.png", "back.png", "icon.png",
                              "footprint.png", "normal.pal", "shiny.pal"):
                full = os.path.join(base_path, rel, slot_file)
                if os.path.isfile(full):
                    files["%s/%s" % (rel, slot_file)] = _hash_file(full)
    return {"rows_hash": _hash_obj(rows), "files": files}


SOURCE_FILES = (
    "include/constants/species.h",
    "include/constants/moves.h",
    "include/constants/pokemon.h",
    "include/constants/abilities.h",
    "include/constants/items.h",
    "include/constants/battle.h",
    "include/constants/opponents.h",
    "src/data/moves_info.h",
    "src/data/types_info.h",
    "src/data/abilities.h",
    "src/data/items.h",
    "src/data/pokemon/species_info.h",
    "src/data/pokemon/species_info/custom_pokeforge.h",
    "src/data/pokemon/level_up_learnsets/custom_pokeforge.h",
    "src/data/pokemon/form_species_tables.h",
    "src/data/pokemon/form_change_tables.h",
    "src/data/graphics/pokemon.h",
    "src/graphics.c",
    "src/pokemon.c",
    "src/starter_choose.c",
    "src/data/trainers.party",
    "src/data/wild_encounters.json",
    "src/data/battle_scripts/pokeforge_effects.s",
    "include/constants/battle_move_effects.h",
    "src/battle_scripts.c",
    "src/battle_script_macros.s",
)


def source_state(base_path: Optional[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not base_path:
        return out
    for rel in SOURCE_FILES:
        full = os.path.join(base_path, rel)
        if os.path.isfile(full):
            out[rel] = _hash_file(full)
    return out


def toolchain_state(db=None) -> Dict[str, Any]:
    """Toolchain identity: a compiler upgrade must invalidate old ROMs."""
    state: Dict[str, Any] = {"devkitarm": None, "gcc": None, "make": None}
    try:
        from . import toolchain as tc
        bin_dir = tc.locate_devkitarm_bin(db=db)
        state["devkitarm"] = bin_dir
        if bin_dir:
            gcc = os.path.join(bin_dir, "arm-none-eabi-gcc")
            if os.path.isfile(gcc):
                try:
                    proc = subprocess.run([gcc, "--version"], capture_output=True,
                                           text=True, timeout=15)
                    state["gcc"] = (proc.stdout or "").splitlines()[0] if proc.stdout else None
                except (subprocess.TimeoutExpired, OSError, IndexError):
                    pass
    except Exception:
        pass
    try:
        proc = subprocess.run(["make", "--version"], capture_output=True,
                              text=True, timeout=15)
        state["make"] = (proc.stdout or "").splitlines()[0] if proc.stdout else None
    except (subprocess.TimeoutExpired, OSError, IndexError):
        pass
    return state


# -- the manifest ----------------------------------------------------------------

def compute_manifest(db, project_id: str, base_path: Optional[str],
                     build_options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Every input that decides whether the last ROM is still current."""
    return {
        "manifest_version": MANIFEST_VERSION,
        "project_id": project_id,
        "expansion": expansion_state(base_path),
        "database": database_fingerprint(db, project_id),
        "config": config_state(db, project_id, base_path),
        "assets": asset_state(db, project_id, base_path),
        "sources": source_state(base_path),
        "generator": _code_version(),
        "toolchain": toolchain_state(db),
        "build": dict(build_options or {}),
    }


def manifest_fingerprint(manifest: Dict[str, Any]) -> str:
    return _hash_obj(manifest)


def store_manifest(db, project_id: str, manifest: Dict[str, Any]) -> None:
    db.set_setting("build_manifest:%s" % project_id,
                   json.dumps(manifest, sort_keys=True, default=str))


def load_manifest(db, project_id: str) -> Optional[Dict[str, Any]]:
    raw = db.get_setting("build_manifest:%s" % project_id)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def clear_manifest(db, project_id: str) -> None:
    db.set_setting("build_manifest:%s" % project_id, "")


def diff_inputs(current: Dict[str, Any], stored: Dict[str, Any]) -> List[str]:
    """WHICH input groups changed between two manifests (for the UI)."""
    changed: List[str] = []
    if stored.get("manifest_version") != current.get("manifest_version"):
        return ["manifest format changed"]
    for key in ("expansion", "database", "config", "assets", "sources",
                "generator", "toolchain", "build"):
        if _canonical(current.get(key)) != _canonical(stored.get(key)):
            changed.append(key)
    return changed
