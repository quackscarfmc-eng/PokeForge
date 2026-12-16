# PokeForge — ROM artifact validation (PF-027/PF-028)
#
# Structural checks a linked ROM must pass before it is treated as a build
# artifact: plausible size, Nintendo logo bytes, header complement checksum.
# Plus the exact-artifact selection policy: a recorded build artifact wins
# over ANY newest-.gba guess.

from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, Optional

# the 156-byte GBA logo starts at 0x04; we check the first 32 bytes which
# are enough to distinguish a linked GBA ROM from arbitrary output
_LOGO_PREFIX = bytes((
    0x24, 0xFF, 0xAE, 0x51, 0x69, 0x9A, 0xA2, 0x21, 0x3D, 0x84, 0x82, 0x0A,
    0x84, 0xE4, 0x09, 0xAD, 0x11, 0x24, 0x8B, 0x98, 0xC0, 0x81, 0x7F, 0x21,
    0xA3, 0x52, 0xBE, 0x19, 0x93, 0x09, 0xCE, 0x2B))

ROM_TITLE_OFFSET = 0xA0
ROM_CODE_OFFSET = 0xAC

MIN_ROM_SIZE = 1024 * 1024        # anything under 1 MB is not a GBA ROM
MAX_ROM_SIZE = 64 * 1024 * 1024   # 64 MB: the sane GBA address space


def validate_rom(path: str) -> Dict[str, Any]:
    """Structural validation of a linked ROM file."""
    result: Dict[str, Any] = {"path": path, "ok": False, "problems": []}
    if not path or not os.path.isfile(path):
        result["problems"].append("file not found")
        return result
    size = os.path.getsize(path)
    result["size"] = size
    if size < MIN_ROM_SIZE:
        result["problems"].append("suspiciously small for a GBA ROM (%d bytes)" % size)
    if size > MAX_ROM_SIZE:
        result["problems"].append("exceeds the GBA ROM region (%d bytes)" % size)
    if size % 4 != 0:
        result["problems"].append("size is not word aligned")
    try:
        with open(path, "rb") as f:
            head = f.read(0x200)
    except OSError as e:
        result["problems"].append("cannot read: %s" % e)
        return result
    result["sha1"] = atomic_io_sha1(path)
    if len(head) < 0xBE:
        result["problems"].append("file shorter than a GBA header")
        return result
    result["title"] = head[ROM_TITLE_OFFSET:ROM_TITLE_OFFSET + 12].decode(
        "ascii", "replace").rstrip("\x00")
    result["code"] = head[ROM_CODE_OFFSET:ROM_CODE_OFFSET + 4].decode(
        "ascii", "replace")
    (entry,) = struct.unpack_from("<I", head, 0x00)
    result["entry_point"] = "0x%08X" % entry
    if not (0x08000000 <= entry < 0x09000000):
        result["problems"].append(
            "entry point 0x%08X is outside the GBA ROM region" % entry)
    if head[0x04:0x24] != _LOGO_PREFIX:
        result["problems"].append("Nintendo logo bytes missing — not a valid GBA ROM")
    # header complement checksum at 0xBD over bytes 0xA0..0xBC
    chk = 0
    for i in range(0xA0, 0xBD):
        chk += -head[i] - 1
    chk &= 0xFF
    result["header_checksum"] = {"computed": chk, "stored": head[0xBD]}
    if chk != head[0xBD]:
        result["problems"].append(
            "header complement checksum mismatch (computed 0x%02X, stored 0x%02X)"
            % (chk, head[0xBD]))
    result["ok"] = not result["problems"]
    return result


def atomic_io_sha1(path: str) -> str:
    from . import atomic_io
    return atomic_io.sha1_file(path)


def find_roms(directory: str) -> List[str]:
    if not directory or not os.path.isdir(directory):
        return []
    out = []
    for name in sorted(os.listdir(directory)):
        if name.endswith(".gba"):
            out.append(os.path.join(directory, name))
    return out


def select_artifact(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    """The EXACT ROM to launch: a recorded build artifact first (PF-028);
    only when none exists do we fall back to a directory scan, and the
    result then says so loudly instead of pretending to be sure."""
    artifact = db.latest_artifact(project_id)
    if artifact:
        path = artifact.get("rom_path")
        if path and os.path.isfile(path):
            return {
                "path": path,
                "source": "build-artifact",
                "build_id": artifact.get("build_check_id"),
                "fingerprint": artifact.get("fingerprint"),
                "created_at": artifact.get("created_at"),
                "validation": artifact.get("validation") or {},
            }
    # no recorded artifact: honest fallback with an explicit warning
    candidates: List[Dict[str, Any]] = []
    for d in (base_path,
              os.path.dirname(os.path.abspath(base_path)) if base_path else None):
        for full in find_roms(d or ""):
            try:
                candidates.append({"path": full, "mtime": os.path.getmtime(full)})
            except OSError:
                continue
    if not candidates:
        return {"path": "", "source": "none", "warning": "no ROM found"}
    newest = max(candidates, key=lambda c: c["mtime"])
    return {
        "path": newest["path"],
        "source": "mtime-guess",
        "warning": "No build artifact recorded for this project; using the "
                   "newest .gba (%s). Build once with the smart builder so the "
                   "exact ROM is tracked." % os.path.basename(newest["path"]),
    }
