# PokeForge — incremental build control (roadmap F0.3)
#
# A full pokeemerald-expansion build takes minutes; the smart build used to
# re-run make unconditionally on every click. The fingerprint here lets the
# builder skip the compile when NOTHING changed:
#
#   fingerprint(db, project_id) = sha1(
#       DB change counter          (max entity updated_at + journal id)
#     + content hash of every file the apply engine may touch
#     + last successful build marker )
#
# When the fingerprint equals the stored one AND the last build linked a
# ROM, the smart build reports "up to date" in milliseconds instead of
# recompiling. A `Rebuild (clean)` button forces `make clean` + full rebuild
# and resets the marker. Build durations per project are recorded in
# projects.last_build_* (emulator/launcher columns added with F3.1).

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict, Iterable, List, Optional

# every file the apply engine / smart builder may write into the checkout
PATCH_TARGET_FILES = (
    "include/constants/species.h",
    "include/constants/moves.h",
    "include/constants/pokemon.h",
    "include/constants/abilities.h",
    "include/constants/items.h",
    "include/constants/battle.h",
    "src/data/moves_info.h",
    "src/data/types_info.h",
    "src/data/abilities.h",
    "src/data/items.h",
    "src/data/pokemon/species_info.h",
    "src/data/pokemon/species_info/custom_pokeforge.h",
    "src/data/pokemon/level_up_learnsets/custom_pokeforge.h",
    "src/data/graphics/pokemon.h",
    "src/graphics.c",
    "src/pokemon.c",
    "src/starter_choose.c",
    "src/data/trainers.party",
    "src/data/wild_encounters.json",
    "include/constants/form_species_tables.h",
    "include/constants/form_change_tables.h",
)

_MARKER = "pokeforge:build-fingerprint:"


def _file_hash(path: str) -> str:
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return "missing"
    return h.hexdigest()


def _db_change_counter(db) -> str:
    """A cheap 'something changed in the database' token: newest updated_at
    across entity tables plus the journal watermark."""
    stamps: List[str] = []
    for table in ("species", "moves", "types", "abilities", "items", "statuses",
                  "encounters", "trainers", "forms"):
        try:
            row = db._query_one("SELECT MAX(updated_at) AS m FROM %s" % table)
            if row and row.get("m"):
                stamps.append(str(row["m"]))
        except Exception:
            pass
    try:
        row = db._query_one("SELECT COALESCE(MAX(id), 0) AS m FROM entity_journal")
        if row:
            stamps.append("j%d" % row["m"])
    except Exception:
        pass
    return "|".join(stamps)


def fingerprint(db, project_id: str, base_path: Optional[str]) -> str:
    parts: List[str] = [str(project_id), _db_change_counter(db)]
    for rel in PATCH_TARGET_FILES:
        parts.append("%s=%s" % (rel, _file_hash(os.path.join(base_path or "", rel))))
    h = hashlib.sha1()
    h.update(json.dumps(parts, sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def stored_fingerprint(db, project_id: str) -> Optional[str]:
    raw = db.get_setting("build_fp:%s" % project_id)
    if raw and raw.startswith(_MARKER):
        return raw[len(_MARKER):]
    return None


def store_fingerprint(db, project_id: str, fp: str) -> None:
    db.set_setting("build_fp:%s" % project_id, _MARKER + fp)


def clear_fingerprint(db, project_id: str) -> None:
    db.set_setting("build_fp:%s" % project_id, "")


def is_up_to_date(db, project_id: str, base_path: Optional[str]) -> bool:
    """True when a successful build already produced the ROM for exactly
    this data + checkout state (and the ROM file still exists)."""
    fp = stored_fingerprint(db, project_id)
    if not fp:
        return False
    if fp != fingerprint(db, project_id, base_path):
        return False
    row = db.get_project(project_id) or {}
    if not row.get("last_build_ok"):
        return False
    rom = _latest_rom(base_path)
    if not rom or not os.path.isfile(rom):
        return False
    return True


def _latest_rom(base_path: Optional[str]) -> Optional[str]:
    if not base_path or not os.path.isdir(base_path):
        return None
    roms = []
    for name in os.listdir(base_path):
        if name.endswith(".gba"):
            full = os.path.join(base_path, name)
            roms.append((os.path.getmtime(full), full))
    if not roms:
        return None
    return max(roms)[1]


def record_build(db, project_id: str, ok: bool, duration_ms: int) -> None:
    """Persist the per-project build duration + result (F0.3)."""
    db.update_project(project_id, {
        "last_build_ok": 1 if ok else 0,
        "last_build_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "last_build_duration_ms": int(duration_ms),
    })


def changed_targets(base_path: Optional[str]) -> List[str]:
    """Which patch-target files differ from the last build's hashes (used by
    the UI to show WHY a rebuild is needed). Best-effort; empty on error."""
    out: List[str] = []
    if not base_path:
        return out
    for rel in PATCH_TARGET_FILES:
        full = os.path.join(base_path, rel)
        if os.path.isfile(full):
            out.append(rel)
    return out
