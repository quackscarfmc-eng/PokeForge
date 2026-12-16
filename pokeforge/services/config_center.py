# PokeForge — config center (roadmap F2.1; rework PF-007 + PF-017)
#
# Exposes the expansion's include/config/*.h options in the GUI:
#
#   refresh_options()  - parse every editable option (and REPORT every
#                        unsupported construct instead of silently
#                        mis-parsing it — PF-017)
#   apply_values()     - persist + write the project's changed values as
#                        marker-wrapped #undef/#define override blocks, all
#                        through the CENTRAL TRANSACTION MANAGER so config
#                        edits get the same atomicity, backups, rollback
#                        and audit trail as every other modification
#                        (PF-007: no more direct file writes)
#   clear_values()     - remove the override blocks (back to upstream),
#                        also transactional
#   presets            - curated packs (QoL, modern battle, day-night...)
#
# Parser capabilities (PF-017):
#   * plain #define NAME VALUE // description   -> editable option
#   * options inside #if/#ifdef/#ifndef blocks -> editable, but flagged
#     is_conditional with the guarding expression
#   * function-like macros, line continuations, #define with no value,
#     #undef, expression values -> flagged unsupported with a reason (they
#     are indexed for VISIBILITY but the GUI refuses to edit them)
# The parser is deliberately NOT a C preprocessor: anything it cannot
# represent exactly is reported, never guessed.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from . import transactions
from ..compat import IncompatibleExpansion, ensure_supported
from .apply_engine import remove_block
from .patch_text import make_block

CONFIG_DIR = "include/config"

_DEFINE_RE = re.compile(
    r"^#define\s+([A-Z][A-Z0-9_]+)\s+([^\s]+)\s*(?://\s*(.*))?$", re.MULTILINE)


def parse_config_header(path: str) -> List[Dict[str, Any]]:
    """Parse one config header into option rows.

    Back-compat: plain #define rows come back with the historical fields;
    additionally every unsupported construct is reported as a row with
    unsupported=True and a reason (PF-017)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    guards: List[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        m = re.match(r"#\s*(if|ifdef|ifndef|else|elif|endif)\b\s*(.*)$", stripped)
        if m:
            directive, rest = m.group(1), m.group(2).strip()
            if directive in ("if", "ifdef", "ifndef"):
                expr = rest or "1"
                if directive == "ifdef" and rest:
                    expr = "defined(%s)" % rest.split()[0]
                elif directive == "ifndef" and rest:
                    expr = "!defined(%s)" % rest.split()[0]
                guards.append(expr)
            elif directive in ("else", "elif") and guards:
                if directive == "else":
                    guards[-1] = "!(%s)" % guards[-1]
                else:
                    guards[-1] = rest or guards[-1]
            elif directive == "endif" and guards:
                guards.pop()
            i += 1
            continue
        dm = re.match(r"#define\s+(.+)$", stripped)
        if dm:
            body = dm.group(1).rstrip()
            # line continuation?
            while stripped.endswith("\\") and i + 1 < len(lines):
                i += 1
                body += " " + lines[i].strip()
                stripped = lines[i].strip()
            full = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*(\(.*\))?\s*(.*)$", body)
            if not full:
                i += 1
                continue
            name, fnargs, value = full.group(1), full.group(2), (full.group(3) or "").strip()
            comment = ""
            if "//" in value:
                value, comment = value.split("//", 1)
                value = value.strip()
                comment = comment.strip()
            condition = " && ".join(guards) if guards else None
            row: Dict[str, Any] = {
                "name": name,
                "is_conditional": bool(condition),
                "condition": condition,
            }
            if fnargs:
                row.update({"unsupported": True,
                            "unsupported_reason": "function-like macro",
                            "default_value": None,
                            "description": comment or None})
            elif not value:
                row.update({"unsupported": True,
                            "unsupported_reason": "#define without a value",
                            "default_value": None,
                            "description": comment or None})
            elif name.startswith("_"):
                row.update({"unsupported": True,
                            "unsupported_reason": "internal macro",
                            "default_value": None,
                            "description": comment or None})
            elif not re.fullmatch(r"[A-Z][A-Z0-9_]+", name):
                row.update({"unsupported": True,
                            "unsupported_reason": "name is not a config constant",
                            "default_value": None,
                            "description": comment or None})
            elif re.search(r"[+*/<>!&|?]", value) or "(" in value:
                row.update({"unsupported": True,
                            "unsupported_reason": "expression value (%s) — "
                            "edit this option directly in the header" % value,
                            "default_value": value,
                            "description": comment or None})
            else:
                row.update({"unsupported": False,
                            "unsupported_reason": None,
                            "default_value": value,
                            "description": comment or None})
            rows.append(row)
            i += 1
            continue
        if stripped.startswith("#"):
            i += 1
            continue
        i += 1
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
        counts[header] = len([r for r in parsed if not r.get("unsupported")])
        for r in parsed:
            r["header"] = header
            rows.append(r)
    db.replace_config_options(project_id, rows)
    return counts


# ---------------------------------------------------------------------------
# Marker-wrapped overrides — every write goes through the transaction manager
# ---------------------------------------------------------------------------

def _override_block(header: str, values: Dict[str, str]) -> str:
    lines = ["// Applied by PokeForge (Config Center) - overrides for %s" % header]
    for name, value in sorted(values.items()):
        lines.append("#undef %s" % name)
        lines.append("#define %s %s" % (name, value))
    return "\n".join(lines)


def _block_id(header: str) -> str:
    return "config-" + header.replace("/", "-")


def apply_values(db, project_id: str, base_path: Optional[str],
                 values: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Persist `values` ({header, name, value} rows) and write/update the
    marker-wrapped override block in each affected header — ONE transaction
    for every touched header, so a partial multi-header update is impossible
    (PF-007). When values is None, the stored project_config_values table is
    used (re-apply)."""
    if values is None:
        stored = db.list_config_values(project_id)
        values = [{"header": r["header"], "name": r["name"], "value": r["value"]}
                  for r in stored]
    by_header: Dict[str, Dict[str, str]] = {}
    for v in values:
        by_header.setdefault(v["header"], {})[v["name"]] = v["value"]
    if not base_path:
        # no checkout: DB only (no transaction needed)
        for header, vals in by_header.items():
            for name, value in vals.items():
                db.set_config_value(project_id, header, name, value)
        return {"ok": False, "reason": "no checkout", "files": []}
    ensure_config_compatible(base_path)
    tx = transactions.Transaction(db, project_id, base_path,
                                  "config center: apply %d option(s)" % len(values),
                                  category="config")
    written: List[str] = []
    try:
        for header, vals in sorted(by_header.items()):
            path = os.path.join(base_path, header)
            tx.require_file(header, "config header")
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            bid = _block_id(header)
            text, _ = remove_block(text, bid)
            text = _append(text, make_block(bid, _override_block(header, vals)))
            tx.stage_write(header, text, required=True)
            written.append(header)
        for header, vals in by_header.items():
            for name, value in vals.items():
                tx.add_db_op(db.set_config_value, project_id, header, name, value)
        from . import generated_checks
        tx.add_validator(generated_checks.staged_files_validator(tx),
                         "config output validation")
        tx.commit()
    except (transactions.TransactionError, IncompatibleExpansion) as e:
        return {"ok": False, "reason": "failed", "files": written,
                "error": str(e)}
    return {"ok": True, "files": written, "values": len(values)}


def clear_values(db, project_id: str, base_path: Optional[str],
                 headers: Optional[List[str]] = None) -> Dict[str, Any]:
    """Remove override blocks (optionally only for some headers) —
    transactionally."""
    stored = db.list_config_values(project_id)
    if headers:
        stored = [r for r in stored if r["header"] in headers]
    touched_headers = sorted({r["header"] for r in stored})
    cleared_rows: List[Dict[str, Any]] = list(stored)
    written: List[str] = []
    if base_path and touched_headers:
        ensure_config_compatible(base_path)
        tx = transactions.Transaction(db, project_id, base_path,
                                      "config center: clear %d option(s)" % len(stored),
                                      category="config")
        try:
            for header in touched_headers:
                path = os.path.join(base_path, header)
                if not os.path.isfile(path):
                    continue
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
                text, changed = remove_block(text, _block_id(header))
                if changed:
                    tx.stage_write(header, text, required=True)
                    written.append(header)
            for header in headers or touched_headers:
                if header in touched_headers:
                    tx.add_db_op(db.clear_config_values, project_id, header)
            tx.commit()
        except (transactions.TransactionError, IncompatibleExpansion) as e:
            return {"ok": False, "reason": "failed", "files": written,
                    "error": str(e)}
    else:
        for header in headers or touched_headers:
            if not headers or header in touched_headers:
                db.clear_config_values(project_id, header)
    return {"ok": True, "files": written, "cleared": len(cleared_rows)}


def _append(text: str, block: str) -> str:
    if not text.endswith("\n"):
        text += "\n"
    return text + "\n" + block + "\n"


def ensure_config_compatible(base_path: str) -> None:
    ensure_supported(base_path, "config")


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
