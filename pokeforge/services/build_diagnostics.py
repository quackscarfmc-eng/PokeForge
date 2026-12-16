# PokeForge — build diagnostics parsing
#
# gcc / make / ld output -> normalized _Diag records, plus the fix-record
# shape every fixer returns and the ROM header verification.
# (split out of smart_builder.py, which keeps the fixers + orchestration)

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from .build_check import GCC_ERROR_RE, parse_gcc_issues


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

# make-level: make[1]: *** No rule to make target 'tools/gbagfx/gbagfx', needed by ...
NO_RULE_RE = re.compile(r"No rule to make target '([^']+)'")
# make: *** No rule to make target 'arm-none-eabi-gcc', needed by ...
TOOLCHAIN_RE = re.compile(
    r"(arm-none-eabi-\w+:\s*(?:command not found|Command not found|No such file or directory)"
    r"|DEVKITARM\s+is\s+not\s+set"
    r"|make\[\d*\]:\s*\*\*\*\s*\[.*\]\s*Error\s+\d+.*arm-none"
    r"|/bin/sh:\s*1:\s*arm-none-eabi-\w+:\s*not\s+found)",
    re.IGNORECASE)
# ld: ... section `.text' will not fit in region `rom' / region `rom' overflowed by 1234 bytes
OVERFLOW_RE = re.compile(r"(region `\w+' overflowed by \d+ bytes|will not fit in region)")
UNDEF_REF_RE = re.compile(r"undefined reference to `([^']+)'")
REDEF_ENUM_RE = re.compile(r"re(?:definition|declaration) of enumerator '([A-Z0-9_]+)'")
UNDECLARED_RE = re.compile(r"'([A-Za-z0-9_]+)' undeclared")
DUP_CASE_RE = re.compile(r"duplicate case value")
NO_NEWLINE_RE = re.compile(r"no newline at end of file")
MISSING_FILE_RE = re.compile(r"fatal error:\s*([^:]+):\s*No such file or directory")

GENERATED_FILES = (
    "custom_pokeforge.h",          # species info + learnsets (generated)
)
PATCH_ANCHOR_FILES = (
    "src/data/moves_info.h", "src/data/types_info.h", "src/data/abilities.h",
    "src/data/items.h", "include/constants/species.h", "include/constants/moves.h",
    "include/constants/pokemon.h", "include/constants/abilities.h",
    "include/constants/items.h", "include/constants/battle.h",
    "src/data/trainers.party",
)
TOOL_SUBMODULES = ("tools/gbagfx", "tools/preproc", "tools/gbafix")

ROM_TITLE_OFFSET = 0xA0
ROM_CODE_OFFSET = 0xAC


class _Diag:
    """One normalized build diagnostic."""

    __slots__ = ("kind", "file", "line", "message", "raw")

    def __init__(self, kind: str, message: str, file: str = "", line: int = 0,
                 raw: str = ""):
        self.kind = kind          # gcc | make | linker | toolchain
        self.file = file
        self.line = line
        self.message = message
        self.raw = raw or message

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return "<_Diag %s %s:%s %s>" % (self.kind, self.file, self.line, self.message)



def parse_diagnostics(stderr: str, stdout: str = "") -> List[_Diag]:
    """Parse make/gcc/ld output into normalized diagnostics."""
    diags: List[_Diag] = []
    text = (stderr or "") + "\n" + (stdout or "")
    for issue in parse_gcc_issues(stderr or ""):
        diags.append(_Diag("gcc", issue["message"], issue["file"], issue["line"],
                           "%s:%s: %s: %s" % (issue["file"], issue["line"],
                                               issue["severity"], issue["message"])))
    for m in TOOLCHAIN_RE.finditer(text):
        diags.append(_Diag("toolchain", m.group(0)))
    for m in NO_RULE_RE.finditer(text):
        diags.append(_Diag("make", "No rule to make target '%s'" % m.group(1),
                           file=m.group(1)))
    for m in REDEF_ENUM_RE.finditer(text):
        if any(m.group(1) in d.message for d in diags if d.kind == "gcc"):
            continue  # already normalized by the gcc pass
        diags.append(_Diag("gcc", m.group(0)))
    for m in OVERFLOW_RE.finditer(text):
        diags.append(_Diag("linker", m.group(0)))
    return diags


def _gcc_errors(stderr: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in GCC_ERROR_RE.finditer(stderr or ""):
        if "error" in m.group(4):
            out.append({"file": m.group(1), "line": int(m.group(2)),
                        "message": m.group(5)})
    return out



# ---------------------------------------------------------------------------
# Fix records
# ---------------------------------------------------------------------------


def _mkfix(fixer: str, title: str, detail: str, files: Optional[List[str]] = None,
           changed: bool = True, guidance: Optional[str] = None,
           classification: str = "safe") -> Dict[str, Any]:
    """One fix/finding record in the build audit trail.

    classification (PF-006): "safe" (applied automatically under every
    policy), "confirm" (needs the auto policy or approval), "lossy"
    (changes/deletes user data — never automatic by default)."""
    return {
        "fixer": fixer,
        "title": title,
        "detail": detail,
        "files": files or [],
        "changed": changed,
        "guidance": guidance,
        "classification": classification,
    }


# ---------------------------------------------------------------------------
# ROM verification
# ---------------------------------------------------------------------------


def verify_rom(base_path: str, start_ts: Optional[float] = None) -> Dict[str, Any]:
    """Identify the ROM the make just produced.

    PF-028: never a blind newest-.gba guess. Preference order:
      1. the canonical make output (pokeemerald.gba) when it was written
         during this build (mtime >= start_ts);
      2. a .gba in the checkout that appeared/changed during this build;
      3. newest .gba (with an explicit 'stale' warning in the result)."""
    if not base_path or not os.path.isdir(base_path):
        return {"found": False, "reason": "no checkout"}
    canonical = os.path.join(base_path, "pokeemerald.gba")
    candidates = []
    for name in os.listdir(base_path):
        if name.endswith(".gba"):
            full = os.path.join(base_path, name)
            try:
                candidates.append((os.path.getmtime(full), full))
            except OSError:
                continue
    if not candidates:
        return {"found": False, "reason": "no .gba produced"}
    rom = None
    stale = False
    if start_ts is not None and os.path.isfile(canonical) \
            and os.path.getmtime(canonical) >= start_ts:
        rom = canonical
    elif start_ts is not None:
        fresh = [c for c in candidates if c[0] >= start_ts]
        if fresh:
            rom = max(fresh)[1]
    if rom is None:
        rom = max(candidates)[1]
        stale = True
    size = os.path.getsize(rom)
    title = code = ""
    try:
        with open(rom, "rb") as f:
            head = f.read(0xC0)
        if len(head) >= 0xB0:
            title = head[ROM_TITLE_OFFSET:ROM_TITLE_OFFSET + 12].decode(
                "ascii", "replace").rstrip("\x00")
            code = head[ROM_CODE_OFFSET:ROM_CODE_OFFSET + 4].decode(
                "ascii", "replace")
    except OSError:
        pass
    out = {"found": True, "path": rom, "size": size, "title": title, "code": code,
           "size_ok": size >= 16 * 1024 * 1024}
    if stale:
        out["stale_guess"] = True
        out["warning"] = ("No ROM was written during this build run; reporting the "
                          "newest existing .gba instead.")
    return out


# ---------------------------------------------------------------------------
# The smart builder
# ---------------------------------------------------------------------------


def _journal_message(event: str, data: Dict[str, Any]) -> str:
    """Compact one-line rendering of a builder event for the journal."""
    if event == "start":
        return "Smart build started for %s" % data.get("project", "")
    if event == "mode":
        return "Build mode: real make (no simulation)"
    if event == "note":
        return str(data.get("text", ""))
    if event == "stage":
        return "[stage] %s" % data.get("label", "")
    if event == "build-start":
        return "Make pass %d started" % data.get("iteration", 1)
    if event == "build-done":
        return ("Make pass %d finished: %s (%d errors, %d warnings, %sms)"
                % (data.get("iteration", 1),
                   "OK" if data.get("ok") else "FAILED",
                   data.get("errors", 0), data.get("warnings", 0),
                   data.get("duration_ms", 0)))
    if event == "fix-start":
        return "Fixer running: %s" % data.get("fixer", "")
    if event == "fix":
        fix = data.get("fix") or {}
        return "[%s] %s%s" % (
            "FIXED" if fix.get("changed") else "NOTED",
            fix.get("title", ""),
            " - %s" % fix.get("detail", "") if fix.get("detail") else "")
    if event == "done":
        if data.get("cancelled"):
            return "Build cancelled by user"
        if data.get("ok"):
            rom = data.get("rom") or {}
            size = rom.get("size", 0)
            return "Done: playable ROM produced (%.1f MB) after %d pass(es)" % (
                size / 1048576.0, data.get("iterations", 0))
        return "Stopped: %s" % (data.get("stop_reason") or "build failed")
    return ""
