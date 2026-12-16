# PokeForge — external tool integrations (PF-033..035)
#
# PoryMap (map editing), PoryScript (script compilation) and Hex Maniac
# Advance (ROM data editing) interoperate with the SAME checkout PokeForge
# manages. Each integration is:
#   * DETECTED (executable found on PATH, common install roots, or a path
#     saved in project settings) — never assumed,
#   * HONEST (missing tool -> an actionable message, never a fake success),
#   * NON-DESTRUCTIVE (PoryScript compiles only produce the files the tool
#     itself writes; PokeForge does not rewrite map or script sources).
#
# PF-033 PoryMap  : open the project's data/maps in PoryMap so map layout
#                   and encounter edits made there are seen by the PokeForge
#                   map index on the next refresh.
# PF-034 PoryScript: compile .pory scripts in data/scripts/ when the tool
#                   is installed, streaming its output; a missing tool
#                   reports how to get it instead of failing a build.
# PF-035 Hex Maniac Advance: hand the recorded build ROM to HMA (a
#                   Windows-native tool; on other OSes the integration
#                   reports that and still reveals the ROM file), plus a
#                   data-export handoff note so edits round-trip through
#                   PokeForge's apply engine.

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

_PORYMAP_NAMES = ("porymap", "Porymap")
_PORYMAP_ROOTS = (
    "/opt/porymap", "/usr/local/porymap",
    os.path.expanduser("~/.local/share/porymap"),
)
_PORYSCRIPT_NAMES = ("poryscript",)
_HMA_NAMES = ("Hex Maniac Advance", "hexmaniacadvance", "hma")
_HMA_ROOTS = (
    "C:/Program Files/Hex Maniac Advance",
    os.path.expanduser("~/.local/share/hex-maniac-advance"),
)


def _find_tool(names, roots, settings_key: str, db=None,
               project_id: str = "") -> Optional[str]:
    """Tiered discovery: project setting -> PATH -> common roots."""
    if db and project_id:
        project = db.get_project(project_id) or {}
        saved = project.get(settings_key)
        if saved and os.path.isfile(saved):
            return saved
    for name in names:
        which = shutil.which(name)
        if which:
            return which
    for root in roots:
        for name in names:
            candidate = os.path.join(root, name + (".exe" if os.name == "nt" else ""))
            if os.path.isfile(candidate):
                return candidate
            candidate = os.path.join(root, name)
            if os.path.isfile(candidate):
                return candidate
    return None


# ---------------------------------------------------------------------------
# PoryMap
# ---------------------------------------------------------------------------

def porymap_available(db=None, project_id: str = "") -> Optional[str]:
    return _find_tool(_PORYMAP_NAMES, _PORYMAP_ROOTS, "porymap_path",
                      db, project_id)


def open_in_porymap(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    """PF-033: launch PoryMap on this project's checkout."""
    if not base_path or not os.path.isdir(os.path.join(base_path, "data/maps")):
        return {"ok": False,
                "reason": "no checkout",
                "guidance": "Bind a pokeemerald-expansion checkout first — "
                            "PoryMap edits its data/maps folder."}
    exe = porymap_available(db, project_id)
    if not exe:
        return {"ok": False, "reason": "porymap-not-found",
                "guidance": "Install PoryMap (https://github.com/huderlem/porymap) "
                            "and put it on PATH, or save its path in Settings -> "
                            "External tools."}
    try:
        subprocess.Popen([exe, "-p", base_path],
                         start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return {"ok": False, "reason": str(e)}
    return {"ok": True, "tool": exe,
            "note": "Map edits made in PoryMap appear in PokeForge after "
                    "Encounters -> Refresh map index."}


# ---------------------------------------------------------------------------
# PoryScript
# ---------------------------------------------------------------------------

def poryscript_available(db=None, project_id: str = "") -> Optional[str]:
    return _find_tool(_PORYSCRIPT_NAMES, (), "poryscript_path", db, project_id)


def find_pory_scripts(base_path: Optional[str]) -> List[str]:
    out: List[str] = []
    if not base_path:
        return out
    scripts_dir = os.path.join(base_path, "data/scripts")
    for root, _dirs, files in os.walk(scripts_dir):
        for name in files:
            if name.endswith(".pory"):
                out.append(os.path.relpath(os.path.join(root, name), base_path))
    return sorted(out)


def compile_pory_scripts(db, project_id: str, base_path: Optional[str,
                    ]) -> Dict[str, Any]:
    """PF-034: compile the checkout's .pory scripts with the real tool.

    PoryScript is optional: a project without .pory files is fine, and a
    missing binary returns guidance instead of pretending to compile."""
    scripts = find_pory_scripts(base_path)
    if not scripts:
        return {"ok": True, "compiled": 0,
                "note": "No .pory scripts in data/scripts — nothing to do."}
    exe = poryscript_available(db, project_id)
    if not exe:
        return {"ok": False, "reason": "poryscript-not-found",
                "scripts": scripts,
                "guidance": "This checkout has %d .pory script(s) but the "
                            "poryscript tool was not found. Install it from "
                            "https://github.com/huderlem/poryscript and put it "
                            "on PATH (or save its path in Settings -> External "
                            "tools) so they can be compiled."
                            % len(scripts)}
    failures: List[str] = []
    for rel in scripts:
        full = os.path.join(base_path or "", rel)
        out_file = full[:-len(".pory")] + ".inc"
        try:
            proc = subprocess.run([exe, "compile", "-i", full, "-o", out_file],
                                  capture_output=True, text=True, timeout=60)
            if proc.returncode != 0:
                failures.append("%s: %s" % (rel, (proc.stderr or "").strip()))
        except (subprocess.TimeoutExpired, OSError) as e:
            failures.append("%s: %s" % (rel, e))
    return {"ok": not failures, "compiled": len(scripts) - len(failures),
            "failed": failures}


# ---------------------------------------------------------------------------
# Hex Maniac Advance
# ---------------------------------------------------------------------------

def hma_available(db=None, project_id: str = "") -> Optional[str]:
    return _find_tool(_HMA_NAMES, _HMA_ROOTS, "hma_path", db, project_id)


def open_rom_in_hma(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    """PF-035: hand the RECORDED build ROM to Hex Maniac Advance.

    HMA is a Windows-native tool: on other platforms the integration
    reveals the artifact and explains the workflow instead of failing
    silently. Data edited in HMA lives in the ROM; PokeForge re-applies
    project content on every build, so ROM-level edits made in HMA should
    be limited to things PokeForge does not own (music, assembly tweaks),
    and the project DB remains the single source of truth for the content
    PokeForge manages."""
    from . import rom_validate
    artifact = rom_validate.select_artifact(db, project_id, base_path)
    rom = artifact.get("path")
    if not rom or not os.path.isfile(rom):
        return {"ok": False, "reason": "no-rom",
                "guidance": "Build the project first; HMA edits the built ROM."}
    exe = hma_available(db, project_id)
    if not exe:
        return {"ok": False, "reason": "hma-not-found", "rom": rom,
                "guidance": "Hex Maniac Advance was not found. It is a "
                            "Windows tool — install it and save its path in "
                            "Settings -> External tools, or open the ROM "
                            "manually: %s" % rom}
    if os.name != "nt":
        return {"ok": False, "reason": "hma-not-runnable-here", "rom": rom,
                "guidance": "Hex Maniac Advance is a Windows tool and this "
                            "system is not Windows. The ROM artifact is "
                            "ready at: %s" % rom}
    try:
        subprocess.Popen([exe, rom], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return {"ok": False, "reason": str(e), "rom": rom}
    return {"ok": True, "rom": rom, "tool": exe}


def external_tools_status(db, project_id: str,
                          base_path: Optional[str]) -> Dict[str, Any]:
    """One status line for the Settings page."""
    return {
        "porymap": {"found": porymap_available(db, project_id) or False,
                    "maps": os.path.isdir(os.path.join(base_path or "",
                                                       "data/maps"))},
        "poryscript": {"found": poryscript_available(db, project_id) or False,
                       "scripts": find_pory_scripts(base_path)},
        "hma": {"found": hma_available(db, project_id) or False},
    }
