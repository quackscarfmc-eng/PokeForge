# PokeForge — effect catalog (roadmap F1.4, conditions rework PF-019)
#
# Parses the checkout's effect headers into the effects_cache table so the
# move / item editors get a searchable picker with descriptions instead of
# raw constants:
#
#   moves    -> include/constants/battle_move_effects.h  (EFFECT_* enum)
#   hold     -> include/constants/hold_effects.h         (HOLD_EFFECT_* enum)
#
# PF-019: entries inside #if/#ifdef/#ifndef blocks now carry the guarding
# condition. `availability()` reports whether a conditionally compiled effect
# is actually available under the project's CURRENT Config Center values —
# an effect behind a disabled config flag is no longer presented as
# universally usable:
#   available   unconditional, or its guard evaluates true
#   conditional guard present and cannot be evaluated locally
#   disabled    the guard evaluates FALSE under the current config values

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

EFFECT_SOURCES = {
    "move_effect": {
        "path": "include/constants/battle_move_effects.h",
        "prefix": "EFFECT_",
        "label": "Battle move effects",
    },
    "hold_effect": {
        "path": "include/constants/hold_effects.h",
        "prefix": "HOLD_EFFECT_",
        "label": "Item hold effects",
    },
}

_ENUM_RE = re.compile(r"enum\s+\w*\s*\{(.*?)\}", re.DOTALL)
_ENTRY_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]+)\s*(?:=\s*([^,]+))?,\s*(?://\s*(.*))?$",
                       re.MULTILINE)


def parse_enum_header(path: str, prefix: str) -> List[Dict[str, Any]]:
    """Parse a C header holding one or more enums of constants.

    Conditionally compiled entries (inside #if blocks) keep their guard
    expression in `condition` (PF-019)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for block in _ENUM_RE.finditer(text):
        body = block.group(1)
        line_offset = text[:block.start(1)].count("\n") + 1
        # track the #if/#ifdef/#ifndef stack while walking the enum body
        guards: List[str] = []
        pos = 0
        value = 0
        for m in re.finditer(r"^\s*#\s*(if|ifdef|ifndef|else|elif|endif)\b(.*)$",
                             body, re.MULTILINE):
            prelude = body[pos:m.start()]
            _emit_entries(prelude, guards, prefix, line_offset,
                          body[:pos].count("\n"), rows)
            directive, rest = m.group(1), m.group(2).strip()
            if directive in ("if", "ifdef", "ifndef"):
                guards.append(_guard_expr(directive, rest))
            elif directive in ("else", "elif") and guards:
                if directive == "else":
                    guards[-1] = "!(%s)" % guards[-1]
                else:
                    guards[-1] = rest
            elif directive == "endif" and guards:
                guards.pop()
            pos = m.end()
        _emit_entries(body[pos:], guards, prefix, line_offset,
                      body[:pos].count("\n"), rows)
    # de-duplicate (headers may repeat constants across #if/#else branches)
    # — an unconditional definition wins over a conditional one
    seen: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        prev = seen.get(r["constant"])
        if prev is None or (prev.get("condition") and not r.get("condition")):
            seen[r["constant"]] = r
    return list(seen.values())


def _guard_expr(directive: str, rest: str) -> str:
    if directive == "ifdef":
        return "defined(%s)" % rest.split()[0]
    if directive == "ifndef":
        return "!defined(%s)" % rest.split()[0]
    return rest or "1"


def _emit_entries(chunk: str, guards: List[str], prefix: str,
                  line_offset: int, line_delta: int,
                  rows: List[Dict[str, Any]]) -> None:
    condition = " && ".join(guards) if guards else None
    value = 0
    for m in _ENTRY_RE.finditer(chunk):
        name, explicit, comment = m.group(1), m.group(2), m.group(3)
        if not name.startswith(prefix):
            try:
                if explicit:
                    value = int(str(explicit).strip(), 0) + 1
                else:
                    value += 1
            except ValueError:
                value += 1
            continue
        if explicit:
            try:
                value = int(str(explicit).strip(), 0)
            except ValueError:
                pass
        line_no = line_offset + line_delta + chunk[:m.start()].count("\n")
        rows.append({
            "constant": name,
            "value": value,
            "description": (comment or "").strip() or None,
            "source_file": "",
            "source_line": line_no,
            "condition": condition,
        })
        value += 1


def refresh_catalog(db, project_id: str, base_path: Optional[str]) -> Dict[str, int]:
    """Re-index every effect catalog for this project. Returns counts."""
    counts: Dict[str, int] = {}
    for kind, spec in EFFECT_SOURCES.items():
        path = os.path.join(base_path or "", spec["path"])
        rows = []
        if base_path and os.path.isfile(path):
            rows = parse_enum_header(path, spec["prefix"])
            for r in rows:
                r["source_file"] = spec["path"]
        counts[kind] = db.replace_effects(project_id, kind, rows)
    return counts


def catalog_counts(db, project_id: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for kind in EFFECT_SOURCES:
        out[kind] = len(db.list_effects(project_id, kind))
    return out


def search(db, project_id: str, kind: str, query: str,
           limit: int = 60) -> List[Dict[str, Any]]:
    """Search the catalog by constant substring or description words."""
    rows = db.list_effects(project_id, kind)
    q = (query or "").strip().lower()
    if not q:
        return rows[:limit]
    words = q.split()
    scored = []
    for r in rows:
        hay = (r["constant"] + " " + (r.get("description") or "")).lower()
        score = sum(1 for w in words if w in hay)
        if score:
            scored.append((score, r))
    scored.sort(key=lambda t: (-t[0], t[1]["constant"]))
    return [r for _, r in scored[:limit]]


def is_known(db, project_id: str, kind: str, constant: str) -> bool:
    return db.effect_known(project_id, kind, constant)


# ---------------------------------------------------------------------------
# Conditional availability (PF-019)
# ---------------------------------------------------------------------------

_SIMPLE_DEFINE_RX = re.compile(r"^(?:!?)defined\(\s*([A-Z][A-Z0-9_]+)\s*\)$")
_FLAG_RX = re.compile(r"^!?[A-Z][A-Z0-9_]*$")


def _eval_guard(guard: str, values: Dict[str, str]) -> Optional[bool]:
    """Best-effort local evaluation of a guard expression against the
    project's config values. Returns None when it cannot be decided."""
    m = _SIMPLE_DEFINE_RX.match(guard)
    if m:
        return m.group(0).startswith("!") == (values.get(m.group(1)) is None)
    m = _FLAG_RX.match(guard)
    if m:
        neg = guard.startswith("!")
        flag = guard.lstrip("!")
        v = values.get(flag)
        if v is None:
            return None if not neg else True
        truth = str(v).upper() in ("TRUE", "1")
        return (not truth) if neg else truth
    return None


def config_values(db, project_id: str) -> Dict[str, str]:
    """The project's active Config Center overrides as {name: value}."""
    return {r["name"]: r["value"] for r in db.list_config_values(project_id)}


def availability(db, project_id: str, kind: str, constant: str) -> str:
    """'available' | 'conditional' | 'disabled' for one catalog entry."""
    for r in db.list_effects(project_id, kind):
        if r["constant"] != constant:
            continue
        guard = r.get("condition")
        if not guard:
            return "available"
        verdict = _eval_guard(guard, config_values(db, project_id))
        return {"True": "available", "False": "disabled"}.get(str(verdict), "conditional")
    return "unknown"


def availability_summary(db, project_id: str) -> Dict[str, int]:
    """Counts of available / conditional / disabled effects across kinds."""
    out = {"available": 0, "conditional": 0, "disabled": 0, "unknown": 0}
    values = config_values(db, project_id)
    for kind in EFFECT_SOURCES:
        for r in db.list_effects(project_id, kind):
            guard = r.get("condition")
            if not guard:
                out["available"] += 1
                continue
            verdict = _eval_guard(guard, values)
            if verdict is True:
                out["available"] += 1
            elif verdict is False:
                out["disabled"] += 1
            else:
                out["conditional"] += 1
    return out
