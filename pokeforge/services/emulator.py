# PokeForge — emulator launcher (roadmap F3.1, artifact rework PF-028)
#
# One click from the app: build finished -> the EXACT ROM that build
# produced opens in the user's configured emulator (mGBA / VBA-M
# autodetected, or an explicit path in project settings).
#
# PF-028: ROM selection is ARTIFACT-FIRST. A successful smart build records
# its exact output (path + sha1 + validation) in build_artifacts; the
# launcher uses that record and never guesses by modification time. Only
# when no artifact exists (e.g. a brand-new project with a hand-copied
# ROM) does it fall back to a directory scan — and the result then carries
# an explicit warning instead of pretending to be sure.

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from . import rom_validate

_EMULATOR_CANDIDATES = [
    "mgba-qt", "mgba",
    "VisualBoyAdvance-M", "visualboyadvance-m", "vbam", "vba-m",
    "sameboy", "mGBA",
]


def autodetect() -> Optional[str]:
    """First known GBA emulator binary on PATH, or None."""
    for name in _EMULATOR_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


def known_emulator_names() -> List[str]:
    return list(_EMULATOR_CANDIDATES)


def latest_rom(db, project_id: str,
               base_path: Optional[str], project_dir: Optional[str] = None
               ) -> Dict[str, Any]:
    """The ROM to launch: the recorded build artifact when one exists;
    otherwise an honest fallback with a warning (PF-028)."""
    result = rom_validate.select_artifact(db, project_id, base_path)
    if result.get("source") == "none" and project_dir:
        # also look next to the checkout (published ROMs live there)
        for full in rom_validate.find_roms(project_dir):
            result = {"path": full, "source": "mtime-guess",
                      "warning": "No build artifact recorded; using %s."
                      % full}
            break
    return result


def launch(emulator_path: str, rom_path: str) -> Dict[str, Any]:
    """Start the emulator detached from the app. Returns {ok, error}."""
    if not emulator_path or not os.path.isfile(emulator_path):
        return {"ok": False, "error": "emulator not found: %s" % emulator_path}
    if not rom_path or not os.path.isfile(rom_path):
        return {"ok": False, "error": "ROM not found: %s" % rom_path}
    try:
        subprocess.Popen([emulator_path, rom_path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return {"ok": True, "error": ""}
    except OSError as e:
        return {"ok": False, "error": str(e)}
