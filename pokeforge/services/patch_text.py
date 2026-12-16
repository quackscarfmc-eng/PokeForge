# PokeForge — pure text-patching primitives
#
# Marker-wrapped block insertion/removal and data-table surgery on
# pokeemerald-expansion source files.  Everything here is a pure
# string -> string function: no I/O, no database, no project state, which
# makes the whole layer trivially testable.
# (split out of apply_engine.py, which keeps the plan orchestration)

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from ..constants import STARTER_AREA_MAPS, WILD_MAP_BASE_LABELS

MARKER_BEGIN = "// >>> PokeForge: {constant} >>>"
MARKER_END = "// <<< PokeForge: {constant} <<<"


class AnchorNotFound(ValueError):
    """An insertion anchor is missing from the target file (PF-009).

    Never a warning, never a silent append: the caller must treat the
    checkout as incompatible (or the requirement list in
    pokeforge/compat/profiles.py as stale)."""

    def __init__(self, pattern: str, kind: str, detail: str = ""):
        self.pattern = pattern
        self.kind = kind
        msg = "%s anchor not found: %r%s" % (
            kind, pattern, (" (%s)" % detail) if detail else "")
        super().__init__(msg)


def make_block(constant: str, content: str) -> str:
    return "%s\n%s\n%s" % (MARKER_BEGIN.format(constant=constant), content,
                           MARKER_END.format(constant=constant))


def remove_block(text: str, constant: str) -> Tuple[str, bool]:
    begin = MARKER_BEGIN.format(constant=constant)
    end = MARKER_END.format(constant=constant)
    return _remove_marked(text, begin, end)


def _remove_marked(text: str, begin: str, end: str) -> Tuple[str, bool]:
    if begin not in text or end not in text:
        return text, False
    start = text.index(begin)
    stop = text.index(end) + len(end)
    if stop < len(text) and text[stop] == "\n":
        stop += 1
    pre = text[:start]
    if pre.endswith("\n\n"):
        start -= 1
    return text[:start] + text[stop:], True


def _append_block(text: str, block: str) -> str:
    if not text.endswith("\n"):
        text += "\n"
    return text + "\n" + block + "\n"


def insert_before_line(text: str, block: str, pattern: str,
                      strict: bool = True) -> str:
    """Insert a marker block before the first line matching `pattern`.

    strict=True (the default) raises AnchorNotFound instead of appending
    when the anchor line is missing (PF-009)."""
    lines = text.split("\n")
    rx = re.compile(pattern)
    for i, line in enumerate(lines):
        if rx.search(line):
            lines.insert(i, block)
            return "\n".join(lines)
    if strict:
        raise AnchorNotFound(pattern, "insert_before")
    return _append_block(text, block)


def insert_after_line(text: str, block: str, pattern: str,
                     strict: bool = True) -> str:
    lines = text.split("\n")
    rx = re.compile(pattern)
    for i, line in enumerate(lines):
        if rx.search(line):
            lines.insert(i + 1, block)
            return "\n".join(lines)
    if strict:
        raise AnchorNotFound(pattern, "insert_after")
    return _append_block(text, block)


def insert_array_entry(text: str, block: str, strict: bool = True) -> str:
    """Insert before the final '};' closing an array initializer.

    strict=True (the default) raises AnchorNotFound when no initializer
    terminator exists — appending struct members outside an array would
    generate uncompilable code (PF-009)."""
    idx = text.rfind("\n};")
    if idx != -1:
        return text[:idx] + "\n" + block + text[idx:]
    lines = text.split("\n")
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == "};":
            lines.insert(i, block)
            return "\n".join(lines)
    if strict:
        raise AnchorNotFound("}; (array initializer terminator)", "array_entry")
    return _append_block(text, block)


def apply_block(text: str, constant: str, content: str, kind: str,
                pattern: str = "", strict: bool = True) -> str:
    """Idempotently place a marker block into file text.

    strict=True (the default) propagates AnchorNotFound from anchor-based
    insertions; only kind="append" (deliberate trailing blocks fully owned
    by PokeForge) may fall back to appending."""
    text, _removed = remove_block(text, constant)
    block = make_block(constant, content)
    if kind == "enum" or kind == "include":
        if not pattern:
            pattern = r"^\s*%s[,\s]" % re.escape(constant)
        return insert_before_line(text, block, pattern, strict=strict)
    if kind == "include_after":
        return insert_after_line(text, block, pattern, strict=strict)
    if kind == "array_entry":
        return insert_array_entry(text, block, strict=strict)
    return _append_block(text, block)


def replace_array_init(text: str, anchor: str, block_constant: str,
                       new_entries: str, keep: int = 0,
                       fallback: str = "") -> Tuple[str, bool]:
    """Replace the entries of the array initializer that follows `anchor`
    with a PokeForge block followed by `keep` of the original entries.

    Returns (new_text, changed). Re-applying strips the old block first.
    """
    lines = text.split("\n")
    anchor_idx = None
    for i, line in enumerate(lines):
        if anchor in line:
            anchor_idx = i
            break
    if anchor_idx is None:
        return text, False
    open_idx = None
    for j in range(anchor_idx, min(anchor_idx + 6, len(lines))):
        if "{" in lines[j]:
            open_idx = j
            break
    if open_idx is None:
        return text, False
    close_idx = None
    for j in range(open_idx, len(lines)):
        if lines[j].strip().startswith("};"):
            close_idx = j
            break
    if close_idx is None:
        return text, False

    inner = "\n".join(lines[open_idx + 1:close_idx])
    inner, _ = remove_block(inner, block_constant)
    original = [l for l in inner.split("\n") if l.strip()]
    if keep > 0:
        kept = original[-keep:] if len(original) > keep else original
    else:
        kept = []
    if not kept and fallback:
        kept = [l.strip() for l in fallback.split("\n") if l.strip()]

    block = make_block(block_constant, new_entries) if new_entries else None
    new_inner_lines: List[str] = []
    if block:
        new_inner_lines.extend(block.split("\n"))
    new_inner_lines.extend(kept)

    new_lines = lines[:open_idx + 1] + new_inner_lines + lines[close_idx:]
    return "\n".join(new_lines), True


# ---------------------------------------------------------------------------
# Type effectiveness table sync (gTypeEffectivenessTable)
# ---------------------------------------------------------------------------

_TABLE_START_RX = re.compile(
    r"const uq4_12_t gTypeEffectivenessTable\[NUMBER_OF_MON_TYPES\]"
    r"\[NUMBER_OF_MON_TYPES\]\s*=\s*\{")
_ROW_RX = re.compile(r"^\s*\[([A-Z0-9_]+)\]\s*=\s*\{([^}]*)\},?\s*$")


def _mult_token(mult: float) -> str:
    if abs(mult - 1.0) < 1e-9:
        return "______"
    if float(mult) == int(mult):
        return "X(%d.0)" % int(mult)
    return "X(%g)" % mult


def sync_type_table(text: str, custom_types: List[Dict[str, Any]]) -> str:
    """Extend gTypeEffectivenessTable with the project's custom types.

    Every existing row gains one new column per custom type (defensive
    multipliers) and a new offensive row is appended per custom type, wrapped
    in a PokeForge marker block. Fully idempotent: existing custom rows and
    columns are stripped before the table is re-extended.
    """
    m = _TABLE_START_RX.search(text)
    if not m:
        return text
    start = m.end()
    end = text.find("\n};", start)
    if end == -1:
        return text
    body = text[start:end]

    custom_keys = {t["constant_name"] for t in custom_types}
    rows: List[Tuple[str, List[str]]] = []
    header_lines: List[str] = []
    for line in body.split("\n"):
        rm = _ROW_RX.match(line)
        if rm and rm.group(1) not in custom_keys:
            rows.append((rm.group(1), [t.strip() for t in rm.group(2).split(",") if t.strip()]))
        elif not rm and not line.strip().startswith("["):
            header_lines.append(line)

    if not rows:
        return text

    # rebuild: strip any previously-added custom columns, then add one new
    # column per custom type (custom types are always the LAST enum entries,
    # so their columns are the trailing ones). The pristine table is square,
    # so the base column count equals the base row count.
    base_n = len(rows)
    order = [r[0] for r in rows]
    pad = max(len(k) for k in order) + 2
    out_lines: List[str] = []
    for key, tokens in rows:
        toks = list(tokens[:base_n])
        for ct in custom_types:
            defensive = (ct.get("decoded_defensive") or {}).get(key, 1.0)
            toks.append(_mult_token(float(defensive)))
        out_lines.append("    [%s]%s= {%s}," % (key, " " * (pad - len(key)), ", ".join(toks)))

    if custom_types:
        block_rows: List[str] = []
        for ct in custom_types:
            offensive = ct.get("decoded_offensive") or {}
            toks = [_mult_token(float(offensive.get(k, 1.0))) for k in order]
            # custom-vs-custom columns
            for other in custom_types:
                toks.append(_mult_token(float(offensive.get(other["constant_name"], 1.0))))
            block_rows.append("    [%s]%s= {%s}," % (
                ct["constant_name"], " " * (pad - len(ct["constant_name"])), ", ".join(toks)))
        block = make_block("TYPE_ROWS", "\n".join(block_rows))
        out_lines.append(block)

    new_body = "\n".join(out_lines)
    return text[:start] + "\n" + new_body + text[end:]


# ---------------------------------------------------------------------------
# Wild encounters (real wild_encounters.json layout)
# ---------------------------------------------------------------------------

_METHOD_KEYS = {
    "grass": "land_mons",
    "water": "water_mons",
    "rock_smash": "rock_smash_mons",
    "fishing_old": "fishing_mons",
    "fishing_good": "fishing_mons",
    "fishing_super": "fishing_mons",
}
_FISHING_SLOTS = {"fishing_old": (0, 3), "fishing_good": (3, 6), "fishing_super": (6, 10)}


def _maps_group(data: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    for group in data.get("wild_encounter_groups", []):
        if group.get("for_maps"):
            return group.get("encounters")
    return None


def _find_map_entry(encounters: List[Dict[str, Any]], map_label: str) -> Optional[Dict[str, Any]]:
    base = WILD_MAP_BASE_LABELS.get(map_label, "g" + map_label.replace("MAP_", ""))
    for e in encounters:
        if e.get("map") == map_label or e.get("base_label") == base:
            return e
    return None


def merge_wild_encounters(existing: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge encounter rows (snake_case) into the real wild_encounters.json
    structure: wild_encounter_groups[for_maps].encounters[map].land_mons..."""
    encounters = _maps_group(existing)
    if encounters is None:
        raise ValueError("wild_encounters.json has no for_maps group")

    by_map: Dict[str, List[Dict[str, Any]]] = {}
    for e in rows:
        by_map.setdefault(e["map_label"], []).append(e)

    for map_label, encs in by_map.items():
        entry = _find_map_entry(encounters, map_label)
        if entry is None:
            continue  # unknown map — cannot create new maps here
        for method, m_encs in _group_by(encs, "method").items():
            key = _METHOD_KEYS.get(method)
            if not key:
                continue
            mons = [{"min_level": e["min_level"], "max_level": e["max_level"],
                     "species": e["species_constant"]} for e in m_encs]
            if key == "fishing_mons":
                table = entry.setdefault("fishing_mons", {"encounter_rate": 30, "mons": []})
                lo, hi = _FISHING_SLOTS.get(method, (0, 10))
                slots = table.setdefault("mons", [])
                while len(slots) < hi:
                    slots.append({"min_level": 5, "max_level": 10,
                                  "species": "SPECIES_MAGIKARP"})
                for i, mon in enumerate(mons):
                    idx = lo + (i % (hi - lo))
                    slots[idx] = mon
            else:
                table = entry.setdefault(key, {"encounter_rate": m_encs[0]["encounter_rate"],
                                               "mons": []})
                slots = table.setdefault("mons", [])
                for i, mon in enumerate(mons):
                    if i < len(slots):
                        slots[i] = mon
                    else:
                        slots.append(mon)
    return existing


def _group_by(rows: List[Dict[str, Any]], key: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r[key], []).append(r)
    return out


def apply_starter_area_distribution(data: Dict[str, Any],
                                    custom_species: List[str],
                                    slot_levels: Dict[str, Tuple[int, int]],
                                    originals: Optional[Dict[str, List[Dict[str, Any]]]] = None,
                                    ) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]]]:
    """Put every custom species into the Route 101/102/103 land encounter
    tables (first slots, so they are easy to find immediately).

    `originals` maps map_label -> pristine mons list; entries not present are
    captured on first run and returned so the caller can persist them. The
    pristine slots are restored before the custom species are overlaid, which
    keeps the patch idempotent and reversible when species are removed.
    """
    encounters = _maps_group(data)
    if encounters is None:
        return data, originals or {}
    originals = dict(originals or {})
    for map_label in STARTER_AREA_MAPS:
        entry = _find_map_entry(encounters, map_label)
        if entry is None:
            continue
        table = entry.setdefault("land_mons", {"encounter_rate": 20, "mons": []})
        slots = table.setdefault("mons", [])
        if not slots:
            continue
        if map_label not in originals:
            originals[map_label] = [dict(s) for s in slots]
        restored = [dict(s) for s in originals[map_label]]
        lo, hi = slot_levels.get(map_label, (2, 4))
        for i, species in enumerate(custom_species[:len(restored)]):
            restored[i] = {"min_level": lo, "max_level": hi, "species": species}
        table["mons"] = restored
    return data, originals


# ---------------------------------------------------------------------------
# Starter bag (src/starter_choose.c)
# ---------------------------------------------------------------------------


def apply_starter_override(text: str, custom_species: List[str]) -> str:
    """Replace the first starter-bag slots with custom species (the player
    is offered them in the very first battle on Route 101); the remaining
    slots keep the original starter macros. Fully deterministic: the array
    body is always rebuilt as [customs..., original macros...]."""
    customs = [c for c in custom_species[:3]]
    canonical = ["GRASS_STARTER", "FIRE_STARTER", "WATER_STARTER"]
    entries = customs + canonical[len(customs):]
    block_content = "\n".join("    %s," % e for e in entries)
    new_text, changed = replace_array_init(
        text,
        anchor="static const u16 sStarterMon[STARTER_MON_COUNT]",
        block_constant="POKEFORGE_STARTERS",
        new_entries=block_content,
        keep=0,
    )
    return new_text if changed else text




_COUNT_LINES_RX = re.compile(
    r"#define TRAINERS_COUNT_EMERALD\s+(\d+)\s*\n"
    r"#define MAX_TRAINERS_COUNT_EMERALD\s+(\d+)")


def sync_opponents_header(text: str, labels: List[str]) -> str:
    """Register custom trainer ids in include/constants/opponents.h.

    The trainer enum is a hand-maintained header (NOT generated by
    trainerproc), so new trainers need #define entries plus bumped
    TRAINERS_COUNT_EMERALD / MAX_TRAINERS_COUNT_EMERALD. Fully idempotent:
    an existing PokeForge block is stripped (restoring the pristine count
    lines) before the new one is written.
    """
    # 1. strip an existing PokeForge block, restoring the pristine counts
    begin = MARKER_BEGIN.format(constant="TRAINERS")
    end = MARKER_END.format(constant="TRAINERS")
    if begin in text and end in text:
        span = text[text.index(begin):text.index(end) + len(end)]
        ids = [int(v) for _, v in re.findall(
            r"#define (TRAINER_POKEFORGE_[A-Z0-9_]+)\s+(\d+)", span)]
        m_max = re.search(r"#define MAX_TRAINERS_COUNT_EMERALD\s+(\d+)", span)
        if ids and m_max:
            base_count = min(ids)
            base_max = int(m_max.group(1)) - len(ids)
            restored = ("#define TRAINERS_COUNT_EMERALD     %d\n"
                        "#define MAX_TRAINERS_COUNT_EMERALD %d"
                        % (base_count, base_max))
            text = text.replace(span, restored)

    m = _COUNT_LINES_RX.search(text)
    if not m or not labels:
        return text
    base_count, base_max = int(m.group(1)), int(m.group(2))
    defines = "\n".join("#define %s %d" % (l, base_count + i)
                        for i, l in enumerate(labels))
    block = make_block("TRAINERS", "%s\n"
                       "#define TRAINERS_COUNT_EMERALD     %d\n"
                       "#define MAX_TRAINERS_COUNT_EMERALD %d"
                       % (defines, base_count + len(labels), base_max + len(labels)))
    return text[:m.start()] + block + text[m.end():]


