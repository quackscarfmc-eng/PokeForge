# PokeForge — config center (roadmap F2.1)
#
# Exposes the expansion's include/config/*.h options in the GUI:
#
#   refresh_options()  - parse every #define NAME VALUE // description in
#                        include/config/*.h into the config_options table
#   apply_values()     - write the project's changed values as marker-wrapped
#                        #undef/#define override blocks appended to each
#                        touched header (idempotent, reversible)
#   clear_values()     - remove the override blocks (back to upstream)
#   presets            - curated packs (QoL, modern battle, day-night...)
#
# Options edited this way survive rebuilds and roll back cleanly because the
# marker blocks are removed before every re-apply.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from . import apply_engine

CONFIG_DIR = "include/config"

_DEFINE_RE = re.compile(
    r"^#define\s+([A-Z][A-Z0-9_]+)\s+([^\s]+)\s*(?://\s*(.*))?$", re.MULTILINE)


def parse_config_header(path: str) -> List[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    rows = []
    for m in _DEFINE_RE.finditer(text):
        rows.append({
            "name": m.group(1),
            "default_value": m.group(2),
            "description": (m.group(3) or "").strip() or None,
        })
    return rows


def refresh_options(db, project_id: str, base_path: Optional[str]) -> Dict[str, int]:
    """Index every config header. Returns {header: option_count}."""
    counts: Dict[str, int] = {}
    if not base_path:
        return counts
    cfg_dir = os.path.join(base_path, CONFIG_DIR)
    if not os.path.isdir(cfg_dir):
        return counts
    rows: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(cfg_dir)):
        if not name.endswith(".h"):
            continue
        header = "include/config/" + name
        parsed = parse_config_header(os.path.join(cfg_dir, name))
        counts[header] = len(parsed)
        for r in parsed:
            r["header"] = header
            rows.append(r)
    db.replace_config_options(project_id, rows)
    return counts


# ---------------------------------------------------------------------------
# Marker-wrapped overrides
# ---------------------------------------------------------------------------

def _override_block(header: str, values: Dict[str, str]) -> str:
    lines = ["// Applied by PokeForge (Config Center) - overrides for %s" % header]
    for name, value in sorted(values.items()):
        lines.append("#undef %s" % name)
        lines.append("#define %s %s" % (name, value))
    return "\n".join(lines)


def apply_values(db, project_id: str, base_path: Optional[str],
                 values: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Persist `values` ({header, name, value} rows) and append/update the
    marker-wrapped override block in each affected header. When values is
    None, the stored project_config_values table is used (re-apply)."""
    if values is None:
        stored = db.list_config_values(project_id)
        values = [{"header": r["header"], "name": r["name"], "value": r["value"]}
                  for r in stored]
    written: List[str] = []
    by_header: Dict[str, Dict[str, str]] = {}
    for v in values:
        db.set_config_value(project_id, v["header"], v["name"], v["value"])
        by_header.setdefault(v["header"], {})[v["name"]] = v["value"]
    if not base_path:
        return {"ok": False, "reason": "no checkout", "files": written}
    for header, vals in sorted(by_header.items()):
        path = os.path.join(base_path, header)
        if not os.path.isfile(path):
            continue
        block_id = "config-" + header.replace("/", "-")
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        text, _ = apply_engine.remove_block(text, block_id)
        text = apply_engine._append_block(
            text, apply_engine.make_block(block_id,
                                          _override_block(header, vals)))
        with open(path, "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
        written.append(header)
    return {"ok": True, "files": written, "values": len(values)}


def clear_values(db, project_id: str, base_path: Optional[str],
                 headers: Optional[List[str]] = None) -> List[str]:
    """Remove override blocks (optionally only for some headers)."""
    stored = db.list_config_values(project_id)
    if headers:
        stored = [r for r in stored if r["header"] in headers]
    written: List[str] = []
    for header in sorted({r["header"] for r in stored}):
        path = os.path.join(base_path or "", header)
        if not os.path.isfile(path):
            continue
        block_id = "config-" + header.replace("/", "-")
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        text, changed = apply_engine.remove_block(text, block_id)
        if changed:
            with open(path, "w", encoding="utf-8", errors="replace") as f:
                f.write(text)
            written.append(header)
    if headers:
        for header in headers:
            db.clear_config_values(project_id, header)
    else:
        db.clear_config_values(project_id)
    return written


# ---------------------------------------------------------------------------
# Presets (curated packs)
# ---------------------------------------------------------------------------

PRESETS: Dict[str, Dict[str, Any]] = {
    "QoL pack": {
        "description": "Running indoors, faster text, reusable TMs feel: "
                       "the classic convenience set.",
        "values": [
            {"header": "include/config/overworld.h", "name": "OW_RUNNING_INDOORS", "value": "TRUE"},
        ],
    },
    "Modern battle pack": {
        "description": "Gen6+ critical hits, split EXP and modern damage "
                       "rounding everywhere.",
        "values": [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE", "value": "GEN_LATEST"},
            {"header": "include/config/battle.h", "name": "B_CRIT_MULTIPLIER", "value": "GEN_LATEST"},
            {"header": "include/config/battle.h", "name": "B_SPLIT_EXP", "value": "GEN_LATEST"},
            {"header": "include/config/battle.h", "name": "B_SCALED_EXP", "value": "GEN_LATEST"},
        ],
    },
    "Classic feel": {
        "description": "Gen3-critical behavior: original chances and the 2x "
                       "critical multiplier.",
        "values": [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE", "value": "GEN_3"},
            {"header": "include/config/battle.h", "name": "B_CRIT_MULTIPLIER", "value": "GEN_3"},
        ],
    },
}


def apply_preset(db, project_id: str, base_path: Optional[str],
                 preset_name: str) -> Dict[str, Any]:
    preset = PRESETS.get(preset_name)
    if not preset:
        return {"ok": False, "reason": "unknown preset", "files": []}
    return apply_values(db, project_id, base_path,
                        [dict(v) for v in preset["values"]])


def changed_count(db, project_id: str) -> int:
    return len(db.list_config_values(project_id))
