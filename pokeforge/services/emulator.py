# PokeForge — emulator launcher (roadmap F3.1)
#
# One click from the app: build finished -> the ROM opens in the user's
# configured emulator (mGBA / VBA-M autodetected, or an explicit path in
# project settings / the settings view).

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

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


def latest_rom(base_path: Optional[str], project_dir: Optional[str] = None) -> Optional[str]:
    """Newest .gba: prefer the published ROM next to the checkout, then the
    checkout itself."""
    candidates: List[str] = []
    for d in (project_dir, os.path.dirname(os.path.abspath(base_path)) if base_path else None,
              base_path):
        if d and os.path.isdir(d):
            for name in os.listdir(d):
                if name.endswith(".gba"):
                    full = os.path.join(d, name)
                    try:
                        candidates.append((os.path.getmtime(full), full))
                    except OSError:
                        pass
    if not candidates:
        return None
    return max(candidates)[1]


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
