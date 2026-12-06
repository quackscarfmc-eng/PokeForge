# PokeForge — effect catalog (roadmap F1.4)
#
# Parses the checkout's effect headers into the effects_cache table so the
# move / item editors get a searchable picker with descriptions instead of
# raw constants:
#
#   moves    -> include/constants/battle_move_effects.h  (EFFECT_* enum)
#   hold     -> include/constants/hold_effects.h         (HOLD_EFFECT_* enum)
#
# The parser understands plain enum lists (`EFFECT_X,`), explicit values
# (`EFFECT_X = 5,`) and trailing `// description` comments. Conditional
# entries inside #if blocks are included (they exist for expansion configs
# the user is likely to enable); the count is reported to the UI.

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
_COND_RE = re.compile(r"^\s*#", re.MULTILINE)


def parse_enum_header(path: str, prefix: str) -> List[Dict[str, Any]]:
    """Parse a C header holding one or more enums of constants."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for block in _ENUM_RE.finditer(text):
        body = block.group(1)
        line_offset = text[:block.start(1)].count("\n") + 1
        value = 0
        for m in _ENTRY_RE.finditer(body):
            name, explicit, comment = m.group(1), m.group(2), m.group(3)
            if not name.startswith(prefix):
                # an unrelated constant inside the same enum block: still
                # count it towards explicit-value bookkeeping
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
                    value = value
            line_no = line_offset + body[:m.start()].count("\n")
            rows.append({
                "constant": name,
                "value": value,
                "description": (comment or "").strip() or None,
                "source_file": os.path.basename(path),
                "source_line": line_no,
            })
            value += 1
    # de-duplicate (headers may repeat constants across #if/#else branches)
    seen = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r["constant"] in seen:
            continue
        seen.add(r["constant"])
        out.append(r)
    return out


def refresh_catalog(db, project_id: str, base_path: Optional[str]) -> Dict[str, int]:
    """Re-index every effect catalog for this project. Returns counts."""
    counts: Dict[str, int] = {}
    for kind, spec in EFFECT_SOURCES.items():
        path = os.path.join(base_path or "", spec["path"])
        rows = parse_enum_header(path, spec["prefix"]) if base_path else []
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
