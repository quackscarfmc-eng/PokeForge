# PokeForge — smart builder
#
# The build check used to be a passive reporter: run `make`, list the
# problems, stop. The smart build replaces it entirely and is an active
# repair loop that always produces a real ROM:
#
#     preflight sanity -> make -> diagnose -> FIX -> make -> ... -> ROM
#
# Design rules:
#   * it NEVER simulates: no checkout or no devkitARM toolchain is a
#     hard stop with guidance, not a fallback to a consistency check;
#   * every fix is derived from a diagnostic the build itself flagged
#     (the builder never "guesses" repairs for a healthy checkout);
#   * all file repairs go through the same apply engine the editors use,
#     so patches stay idempotent, marker-wrapped and reversible;
#   * a crashing fixer is quarantined (recorded, build continues) — a
#     fixer bug must never kill the whole build;
#   * every repair is recorded in an audit trail (build_checks.fixes_json)
#     and streamed to the UI through the on_event callback;
#   * the loop stops as soon as an iteration makes no progress — the
#     remaining errors are reported with guidance instead of being
#     retried forever;
#   * on success the linked .gba is copied next to the checkout so the
#     project folder always contains the playable game.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import projects as project_mgr
from . import apply_engine
from . import toolchain as toolchain_doc
from . import applog
from . import incremental
from .build_check import (_run_make, _devkit_env, parse_gcc_issues, GCC_ERROR_RE)
from ..constants import (BODY_COLORS, BUILTIN_ABILITIES, EGG_GROUPS, GROWTH_RATES,
                         MOVE_CATEGORIES, MOVE_TARGETS, POKEMON_TYPES)
from ..db import Database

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
           changed: bool = True, guidance: Optional[str] = None) -> Dict[str, Any]:
    return {
        "fixer": fixer,
        "title": title,
        "detail": detail,
        "files": files or [],
        "changed": changed,
        "guidance": guidance,
    }


# ---------------------------------------------------------------------------
# Run context
# ---------------------------------------------------------------------------


class _Ctx:
    """Everything the fixers may look at for one smart-build run."""

    def __init__(self, db: Database, project_id: str, project: Dict[str, Any],
                 base_path: Optional[str], emit: Callable[..., None]):
        self.db = db
        self.project_id = project_id
        self.project = project
        self.base_path = base_path
        self.emit = emit
        self.env: Optional[Dict[str, str]] = None
        self.diagnostics: List[_Diag] = []
        self.stdout = ""
        self.stderr = ""
        self.returncode = -1
        self.iteration = 0
        self.fixes: List[Dict[str, Any]] = []
        self.error_signatures: List[Tuple[Tuple[str, int, str], ...]] = []
        self.clean_done = False

    # -- helpers ------------------------------------------------------------

    def update_from_result(self, result: Dict[str, Any]) -> None:
        self.stdout = result.get("stdout") or ""
        self.stderr = result.get("stderr") or ""
        self.returncode = result.get("returncode", -1)
        self.diagnostics = parse_diagnostics(self.stderr, self.stdout)
        seen = {d.message for d in self.diagnostics}
        # structured issues from the check (the simulated mode reports its
        # errors as dicts, not gcc-format stderr) — fold them in as
        # pseudo-diagnostics so the fixers see everything that was flagged
        for e in result.get("errors") or []:
            if isinstance(e, dict) and e.get("message") not in seen:
                self.diagnostics.append(_Diag("gcc", e.get("message", ""),
                                              file=e.get("file") or "",
                                              line=e.get("line") or 0))
                seen.add(e.get("message", ""))
        for w in result.get("warnings") or []:
            if isinstance(w, str) and w not in seen:
                self.diagnostics.append(_Diag("warning", w))
                seen.add(w)
        sig = tuple(sorted((d.file, d.line, d.raw) for d in self.diagnostics
                           if d.kind in ("gcc", "linker")))
        self.error_signatures.append(sig)

    def record(self, fix: Dict[str, Any]) -> bool:
        self.fixes.append(fix)
        self.emit("fix", fix=fix)
        return bool(fix.get("changed"))

    def db_constants(self) -> Dict[str, List[str]]:
        """constant_name lists per entity kind, for this project."""
        out: Dict[str, List[str]] = {}
        for kind in ("species", "moves", "types", "abilities", "items", "statuses"):
            out[kind] = [r["constant_name"]
                         for r in self.db.list_entities(kind, self.project_id)]
        return out

    def find_entity_by_constant(self, constant: str) -> Optional[Tuple[str, Dict[str, Any]]]:
        for kind in ("species", "moves", "types", "abilities", "items", "statuses"):
            row = self.db.find_by_constant(kind, constant, self.project_id)
            if row:
                return kind, row
        return None


# ---------------------------------------------------------------------------
# Checkout knowledge (parsed lazily, cached per run)
# ---------------------------------------------------------------------------

_ENUM_CACHE: Dict[str, Tuple[float, Dict[str, set]]] = {}


def _locate_devkitarm(db: Any = None) -> Optional[str]:
    """Return the devkitARM bin directory, or None.

    Delegates to the toolchain service's tiered discovery (env overrides,
    the Settings toolchain path, standard roots, PATH derivation, bounded
    filesystem scan) so a devkitARM installed outside /opt/devkitpro is
    still found and the build can actually produce a ROM."""
    try:
        return toolchain_doc.locate_devkitarm_bin(db=db)
    except Exception:
        return None


def _checkout_constants(base_path: Optional[str]) -> Dict[str, set]:
    """Identifier sets (SPECIES_*, MOVE_*, ...) defined by the checkout headers."""
    if not base_path or not os.path.isdir(base_path):
        return {}
    sources = {
        "SPECIES": "include/constants/species.h",
        "MOVE": "include/constants/moves.h",
        "ABILITY": "include/constants/abilities.h",
        "ITEM": "include/constants/items.h",
        "TYPE": "include/constants/pokemon.h",
    }
    out: Dict[str, set] = {}
    for prefix, rel in sources.items():
        full = os.path.join(base_path, rel)
        try:
            mtime = os.path.getmtime(full)
        except OSError:
            continue
        cached = _ENUM_CACHE.get(full)
        if cached and cached[0] == mtime:
            out[prefix] = cached[1]
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        names = set(re.findall(r"\b%s_[A-Z0-9_]+\b" % prefix, text))
        out[prefix] = names
        _ENUM_CACHE[full] = (mtime, names)
    return out


def _known_constants(ctx: _Ctx, prefix: str) -> set:
    """Checkout-defined constants + the project's own entities of that kind."""
    checkout = _checkout_constants(ctx.base_path)
    sets = [checkout.get(prefix, set())]
    kind = {"SPECIES": "species", "MOVE": "moves", "ABILITY": "abilities",
            "ITEM": "items", "TYPE": "types"}.get(prefix, "")
    if kind:
        sets.append({r["constant_name"]
                     for r in ctx.db.list_entities(kind, ctx.project_id)})
    return set().union(*sets)


# ---------------------------------------------------------------------------
# Entity sanitizers — repair database records so the validators pass
# ---------------------------------------------------------------------------

_BUILTIN_TYPE_CONSTS = {t["constant"] for t in POKEMON_TYPES}
_BUILTIN_ABILITY_CONSTS = {a["constant"] for a in BUILTIN_ABILITIES}


def _clamp(v: Any, lo: int, hi: int, default: int) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _sanitize_species(ctx: _Ctx, row: Dict[str, Any]) -> List[str]:
    repairs: List[str] = []
    updates: Dict[str, Any] = {}
    known_types = _known_constants(ctx, "TYPE")
    known_abilities = _known_constants(ctx, "ABILITY") | _BUILTIN_ABILITY_CONSTS

    for col, lo, hi in [
        ("base_hp", 1, 255), ("base_attack", 1, 255), ("base_defense", 1, 255),
        ("base_speed", 1, 255), ("base_sp_attack", 1, 255), ("base_sp_defense", 1, 255),
        ("catch_rate", 0, 255), ("exp_yield", 0, 255), ("gender_ratio", 0, 255),
        ("egg_cycles", 0, 255), ("friendship", 0, 255),
    ]:
        v = _clamp(row.get(col), lo, hi, 50)
        if v != row.get(col):
            updates[col] = v
            repairs.append("%s: %s -> %d" % (col, row.get(col), v))

    types = list(row.get("types") or [])
    fixed_types = [t for t in types if t in known_types]
    if len(fixed_types) != len(types):
        repairs.append("dropped unknown type(s): %s"
                       % ", ".join(t for t in types if t not in known_types))
    if not fixed_types:
        fixed_types = ["TYPE_NORMAL"]
        repairs.append("types -> [TYPE_NORMAL]")
    types = fixed_types[:2]

    abilities = list(row.get("abilities") or [])
    fixed_ab = [a for a in abilities if a in known_abilities or a == "ABILITY_NONE"]
    if len(fixed_ab) != len(abilities):
        dropped = [a for a in abilities if a not in fixed_ab]
        if fixed_ab:
            repairs.append("replaced unknown ability/ies: %s -> ABILITY_NONE"
                           % ", ".join(dropped))
    if not fixed_ab:
        if abilities:
            repairs.append("abilities %s -> [ABILITY_NONE] (none of them exist)"
                           % ", ".join(abilities))
        fixed_ab = ["ABILITY_NONE"]
    abilities = fixed_ab[:3]

    if row.get("growth_rate") not in GROWTH_RATES:
        repairs.append("growth_rate %s -> GROWTH_MEDIUM_FAST" % row.get("growth_rate"))
        updates["growth_rate"] = "GROWTH_MEDIUM_FAST"
    eggs = [e for e in (row.get("egg_groups") or []) if e in EGG_GROUPS]
    if not eggs:
        eggs = ["EGG_GROUP_NONE"]
        repairs.append("egg_groups -> [EGG_GROUP_NONE]")
    if row.get("body_color") not in BODY_COLORS:
        repairs.append("body_color %s -> BODY_COLOR_RED" % row.get("body_color"))
        updates["body_color"] = "BODY_COLOR_RED"
    if not (row.get("species_name") or "").strip():
        updates["species_name"] = "PokeMon"
        repairs.append("empty species name -> 'PokeMon'")
    sid = _clamp(row.get("species_id"), 0, 65535, row.get("species_id") or 0)
    if sid != row.get("species_id"):
        updates["species_id"] = sid
        repairs.append("species_id -> %d" % sid)

    # learnset: drop moves the checkout does not define
    known_moves = _known_constants(ctx, "MOVE")
    learn = [m for m in (row.get("learnset_moves") or [])
             if m.get("move_constant") in known_moves]
    if len(learn) != len(row.get("learnset_moves") or []):
        repairs.append("dropped %d learnset move(s) with unknown constants"
                       % (len(row.get("learnset_moves") or []) - len(learn)))

    # evolutions: drop targets that do not exist
    known_species = _known_constants(ctx, "SPECIES")
    evos = [e for e in (row.get("evolutions") or [])
            if e.get("target_species") in known_species]
    if len(evos) != len(row.get("evolutions") or []):
        repairs.append("dropped %d evolution(s) with unknown targets"
                       % (len(row.get("evolutions") or []) - len(evos)))

    if not repairs:
        return []
    updates.update({
        "types": types, "abilities": abilities, "egg_groups": eggs,
        "learnset_moves": learn, "evolutions": evos,
    })
    ctx.db.update_entity("species", row["id"], updates)
    return repairs


def _sanitize_move(ctx: _Ctx, row: Dict[str, Any]) -> List[str]:
    repairs: List[str] = []
    updates: Dict[str, Any] = {}
    known_types = _known_constants(ctx, "TYPE")
    if row.get("type") not in known_types:
        repairs.append("type %s -> TYPE_NORMAL" % row.get("type"))
        updates["type"] = "TYPE_NORMAL"
    for col, lo, hi, dflt in (("power", 0, 511, 0), ("accuracy", 0, 100, 100),
                              ("pp", 1, 40, 10), ("crit_stage", 0, 24, 0)):
        v = _clamp(row.get(col), lo, hi, dflt)
        if v != row.get(col):
            updates[col] = v
            repairs.append("%s: %s -> %d" % (col, row.get(col), v))
    pr = _clamp(row.get("priority"), -7, 5, 0)
    if pr != row.get("priority"):
        updates["priority"] = pr
        repairs.append("priority: %s -> %d" % (row.get("priority"), pr))
    if row.get("category") not in {c["constant"] for c in MOVE_CATEGORIES}:
        updates["category"] = "DAMAGE_CATEGORY_PHYSICAL"
        repairs.append("category -> DAMAGE_CATEGORY_PHYSICAL")
    if row.get("target") not in {t["constant"] for t in MOVE_TARGETS}:
        updates["target"] = "TARGET_SELECTED"
        repairs.append("target -> TARGET_SELECTED")
    if not (row.get("name") or "").strip():
        updates["name"] = "Poke Move"
        repairs.append("empty move name -> 'Poke Move'")
    mid = _clamp(row.get("move_id"), 0, 65535, row.get("move_id") or 0)
    if mid != row.get("move_id"):
        updates["move_id"] = mid
        repairs.append("move_id -> %d" % mid)
    if not repairs:
        return []
    ctx.db.update_entity("moves", row["id"], updates)
    return repairs


def _sanitize_trivial(ctx: _Ctx, kind: str, row: Dict[str, Any]) -> List[str]:
    """Repairs shared by types / abilities / items / statuses."""
    repairs: List[str] = []
    updates: Dict[str, Any] = {}
    id_col = {"types": "type_id", "abilities": "ability_id", "items": "item_id",
              "statuses": "status_id"}[kind]
    v = _clamp(row.get(id_col), 0, 65535, row.get(id_col) or 0)
    if v != row.get(id_col):
        updates[id_col] = v
        repairs.append("%s -> %d" % (id_col, v))
    if not (row.get("name") or "").strip():
        updates["name"] = "PokeForge"
        repairs.append("empty name -> 'PokeForge'")
    if kind == "statuses" and row.get("category") not in ("volatile", "non_volatile", "field"):
        updates["category"] = "volatile"
        repairs.append("status category -> volatile")
    if kind == "items":
        price = row.get("price") or 0
        if price < 0:
            updates["price"] = 0
            repairs.append("negative price -> 0")
        fp = _clamp(row.get("fling_power"), 0, 255, 0)
        if fp != row.get("fling_power"):
            updates["fling_power"] = fp
            repairs.append("fling_power -> %d" % fp)
        if row.get("is_tm") and not row.get("tm_move_constant"):
            updates["is_tm"] = 0
            repairs.append("TM item without move -> regular item")
    if not repairs:
        return []
    ctx.db.update_entity(kind, row["id"], updates)
    return repairs


def _sanitize_all_entities(ctx: _Ctx) -> List[str]:
    """Validate + auto-repair every entity in the project. Returns a
    human-readable list of repairs (empty when everything was healthy)."""
    repairs: List[str] = []
    for row in ctx.db.list_entities("species", ctx.project_id):
        repairs.extend("%s: %s" % (row["constant_name"], r)
                       for r in _sanitize_species(ctx, row))
    for row in ctx.db.list_entities("moves", ctx.project_id):
        repairs.extend("%s: %s" % (row["constant_name"], r)
                       for r in _sanitize_move(ctx, row))
    for kind in ("types", "abilities", "items", "statuses"):
        for row in ctx.db.list_entities(kind, ctx.project_id):
            repairs.extend("%s: %s" % (row["constant_name"], r)
                           for r in _sanitize_trivial(ctx, kind, row))
    repairs.extend(_sanitize_trainers(ctx))
    repairs.extend(_sanitize_encounters(ctx))
    return repairs


def _fallback_species(ctx: _Ctx) -> str:
    """A safe species constant used to replace dangling references."""
    rows = ctx.db.list_entities("species", ctx.project_id)
    if rows:
        return rows[0]["constant_name"]
    return "SPECIES_TREECKO"


def _sanitize_trainers(ctx: _Ctx) -> List[str]:
    """Repair trainer parties that reference constants which no longer
    exist (e.g. after a species was renamed outside PokeForge)."""
    known_species = _known_constants(ctx, "SPECIES")
    known_items = _known_constants(ctx, "ITEM")
    known_abilities = _known_constants(ctx, "ABILITY") | _BUILTIN_ABILITY_CONSTS
    known_moves = _known_constants(ctx, "MOVE")
    fallback = _fallback_species(ctx)
    repairs: List[str] = []
    for trow in ctx.db.list_entities("trainers", ctx.project_id):
        party = trow.get("party") or []
        changed = False
        for m in party:
            if m.get("species_constant") and m["species_constant"] not in known_species:
                repairs.append("trainer %s: party species %s -> %s"
                               % (trow.get("trainer_name"), m["species_constant"],
                                  fallback))
                m["species_constant"] = fallback
                changed = True
            if m.get("held_item_constant") and m["held_item_constant"] not in known_items:
                repairs.append("trainer %s: unknown item %s dropped"
                               % (trow.get("trainer_name"), m["held_item_constant"]))
                m["held_item_constant"] = None
                changed = True
            if m.get("ability_constant") and m["ability_constant"] not in known_abilities:
                repairs.append("trainer %s: unknown ability %s dropped"
                               % (trow.get("trainer_name"), m["ability_constant"]))
                m["ability_constant"] = None
                changed = True
            moves = [mv for mv in (m.get("moves") or []) if mv in known_moves]
            if len(moves) != len(m.get("moves") or []):
                repairs.append("trainer %s: dropped %d unknown party move(s)"
                               % (trow.get("trainer_name"),
                                  len(m.get("moves") or []) - len(moves)))
                m["moves"] = moves
                changed = True
        if changed:
            ctx.db.update_entity("trainers", trow["id"], {"party": party})
    return repairs


def _sanitize_encounters(ctx: _Ctx) -> List[str]:
    """Repair wild-encounter rows that reference constants which no longer
    exist."""
    known_species = _known_constants(ctx, "SPECIES")
    known_items = _known_constants(ctx, "ITEM")
    fallback = _fallback_species(ctx)
    repairs: List[str] = []
    for erow in ctx.db.list_entities("encounters", ctx.project_id):
        updates: Dict[str, Any] = {}
        if erow.get("species_constant") and erow["species_constant"] not in known_species:
            updates["species_constant"] = fallback
            repairs.append("encounter %s/%s: %s -> %s"
                           % (erow.get("map_label"), erow.get("method"),
                              erow["species_constant"], fallback))
        if erow.get("held_item_constant") and erow["held_item_constant"] not in known_items:
            updates["held_item_constant"] = None
            repairs.append("encounter %s/%s: unknown item dropped"
                           % (erow.get("map_label"), erow.get("method")))
        if updates:
            ctx.db.update_entity("encounters", erow["id"], updates)
    return repairs


# ---------------------------------------------------------------------------
# Fixer pack #1 (roadmap F0.4) — proactive preflight data repairs
#
# Each of these repairs a breakage class that WOULD fail the make. They run
# in the preflight ("data repair") phase so most bad states never reach the
# compiler at all, and they also stay wired into UndeclaredIdentifierFixer
# (via _sanitize_all_entities) for anything that slips through.
# ---------------------------------------------------------------------------

MAX_TABLE_SLOTS = {"land_mons": 12, "water_mons": 12, "rock_smash_mons": 12,
                   "fishing_mons": 10}


def _checkout_map_labels(ctx: _Ctx) -> List[str]:
    """Map labels that actually exist in the checkout (wild_encounters.json
    entries first, then data/maps folders)."""
    labels: List[str] = []
    wej = os.path.join(ctx.base_path or "", "src/data/wild_encounters.json")
    if os.path.isfile(wej):
        try:
            with open(wej, "r", encoding="utf-8") as f:
                data = json.load(f)
            for group in data.get("wild_encounter_groups") or []:
                for entry in group.get("encounters") or []:
                    label = entry.get("map")
                    if label:
                        labels.append(label)
        except (ValueError, OSError):
            pass
    maps_dir = os.path.join(ctx.base_path or "", "data/maps")
    if os.path.isdir(maps_dir):
        for name in sorted(os.listdir(maps_dir)):
            if os.path.isfile(os.path.join(maps_dir, name, "map.json")):
                label = "MAP_" + name.upper()
                if label not in labels:
                    labels.append(label)
    return labels


def _fix_duplicate_constants(ctx: _Ctx) -> List[str]:
    """Renumber duplicate constant_name values within the same project
    (second SPECIES_XYZ becomes SPECIES_XYZ_PF, with reference propagation)."""
    repairs: List[str] = []
    for kind in ("species", "moves", "types", "abilities", "items", "statuses"):
        seen: Dict[str, int] = {}
        taken = set()
        for row in ctx.db.list_entities(kind, ctx.project_id):
            taken.add(row["constant_name"])
        for row in ctx.db.list_entities(kind, ctx.project_id):
            name = row["constant_name"]
            seen[name] = seen.get(name, 0) + 1
            if seen[name] > 1:
                new = name + "_PF"
                while new in taken:
                    new += "X"
                taken.add(new)
                touched = _rename_constant(ctx, kind, name, new)
                repairs.append("duplicate constant %s -> %s" % (name, new))
                if touched:
                    repairs.append("  references updated: %s" % ", ".join(touched))
    return repairs


def _fix_duplicate_ids(ctx: _Ctx) -> List[str]:
    """Proactive duplicate-ID renumbering (prevents gcc 'duplicate case')."""
    repairs: List[str] = []
    id_cols = {"species": "species_id", "moves": "move_id", "types": "type_id",
               "abilities": "ability_id", "items": "item_id",
               "statuses": "status_id"}
    for kind, col in id_cols.items():
        rows = ctx.db.list_entities(kind, ctx.project_id)
        seen: Dict[int, str] = {}
        used = {r[col] for r in rows}
        nxt = (max(used) + 1) if used else 1
        for r in rows:
            if r[col] in seen:
                old = r[col]
                while nxt in used:
                    nxt += 1
                ctx.db.update_entity(kind, r["id"], {col: nxt})
                used.add(nxt)
                repairs.append("%s %s: duplicate %s %d -> %d"
                               % (kind, r["constant_name"], col, old, nxt))
            else:
                seen[r[col]] = r["constant_name"]
    return repairs


def _fix_learnset(ctx: _Ctx) -> List[str]:
    """Clamp learnset levels to 1-100 and guarantee a non-empty learnset."""
    repairs: List[str] = []
    for row in ctx.db.list_entities("species", ctx.project_id):
        learn = list(row.get("learnset_moves") or [])
        changed = False
        fixed: List[Dict[str, Any]] = []
        for m in learn:
            try:
                lvl = int(m.get("level", 1))
            except (TypeError, ValueError):
                lvl = 1
            if lvl < 1 or lvl > 100:
                repairs.append("%s: learnset level %s -> %s"
                               % (row["constant_name"], m.get("level"),
                                  min(max(lvl, 1), 100)))
                lvl = min(max(lvl, 1), 100)
                changed = True
            fixed.append({"level": lvl, "move_constant": m.get("move_constant")})
        if not fixed:
            fixed = [{"level": 1, "move_constant": "MOVE_TACKLE"}]
            changed = True
            repairs.append("%s: empty learnset -> [lvl 1 MOVE_TACKLE]"
                           % row["constant_name"])
        if changed:
            ctx.db.update_entity("species", row["id"], {"learnset_moves": fixed})
    return repairs


def _fix_party_size(ctx: _Ctx) -> List[str]:
    """Truncate trainer parties to the 6-Pokémon battle limit."""
    repairs: List[str] = []
    for trow in ctx.db.list_entities("trainers", ctx.project_id):
        party = trow.get("party") or []
        if len(party) > 6:
            dropped = len(party) - 6
            ctx.db.update_entity("trainers", trow["id"], {
                "party": party[:6], "party_size": 6})
            repairs.append("trainer %s: party %d -> 6 (%d dropped)"
                           % (trow.get("trainer_name"), len(party), dropped))
        elif trow.get("party_size") not in (len(party), None) and party:
            ctx.db.update_entity("trainers", trow["id"],
                                 {"party_size": len(party)})
            repairs.append("trainer %s: party_size %s -> %d"
                           % (trow.get("trainer_name"), trow.get("party_size"),
                              len(party)))
        # levels must sit in 1..100 for the party encoder
        changed = False
        for m in party:
            try:
                lvl = int(m.get("level", 50))
            except (TypeError, ValueError):
                lvl = 50
            clamped = min(max(lvl, 1), 100)
            if clamped != m.get("level"):
                m["level"] = clamped
                changed = True
        if changed:
            ctx.db.update_entity("trainers", trow["id"], {"party": party})
            repairs.append("trainer %s: party level(s) clamped to 1-100"
                           % trow.get("trainer_name"))
    return repairs


def _fix_encounter_overflow_and_maps(ctx: _Ctx) -> List[str]:
    """GBA wild tables are exactly 12 slots (10 for fishing). Overflow rows
    are relocated to another known map with free slots; encounters pointing
    at maps that do not exist in the checkout move to the first known map."""
    repairs: List[str] = []
    known_maps = _checkout_map_labels(ctx)
    if not known_maps:
        return repairs
    fallback_map = known_maps[0]
    rows = ctx.db.list_entities("encounters", ctx.project_id)

    # 1. unknown map relocation
    for row in rows:
        if row.get("map_label") not in known_maps:
            ctx.db.update_entity("encounters", row["id"],
                                 {"map_label": fallback_map})
            repairs.append("encounter %s: unknown map %s -> %s"
                           % (row.get("location") or row["id"],
                              row.get("map_label"), fallback_map))

    # 2. slot overflow per (map, method)
    MAX_PER_METHOD = {"grass": 12, "water": 12, "rock_smash": 12,
                      "fishing_old": 3, "fishing_good": 3, "fishing_super": 4}
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in ctx.db.list_entities("encounters", ctx.project_id):
        groups.setdefault((row["map_label"], row["method"]), []).append(row)
    for (map_label, method), encs in groups.items():
        cap = MAX_PER_METHOD.get(method, 12)
        if len(encs) <= cap:
            continue
        overflow = encs[cap:]
        # find a known map with space in the same method
        moved = 0
        for target in known_maps:
            if target == map_label:
                continue
            occupancy = len([e for e in ctx.db.list_entities(
                "encounters", ctx.project_id)
                if e["map_label"] == target and e["method"] == method])
            for row in list(overflow):
                if occupancy >= cap:
                    break
                ctx.db.update_entity("encounters", row["id"],
                                     {"map_label": target})
                occupancy += 1
                overflow.remove(row)
                moved += 1
        dropped = len(overflow)
        for row in overflow:
            ctx.db.delete_entity("encounters", row["id"])
        detail = []
        if moved:
            detail.append("%d relocated" % moved)
        if dropped:
            detail.append("%d dropped" % dropped)
        repairs.append("map %s/%s: %d rows exceed the %d-slot table (%s)"
                       % (map_label, method, len(encs), cap,
                          ", ".join(detail) or "no change"))
    return repairs


def _preflight_data_repair(ctx: _Ctx) -> None:
    """Run every proactive fixer and record ONE audit entry when anything
    was repaired (kept cheap: each fixer returns [] when healthy)."""
    repairs: List[str] = []
    repairs.extend(_fix_duplicate_constants(ctx))
    repairs.extend(_fix_duplicate_ids(ctx))
    repairs.extend(_sanitize_all_entities(ctx))
    repairs.extend(_fix_learnset(ctx))
    repairs.extend(_fix_party_size(ctx))
    repairs.extend(_fix_encounter_overflow_and_maps(ctx))
    if repairs:
        if ctx.base_path:
            apply_engine.resync_all_files(ctx.db, ctx.project_id)
        ctx.record(_mkfix(
            "data-repair", "Repaired %d project data issue(s)" % len(repairs),
            "; ".join(repairs[:12]) + (" ..." if len(repairs) > 12 else ""),
            changed=True))


# ---------------------------------------------------------------------------
# Constant renaming with reference propagation
# ---------------------------------------------------------------------------


def _rename_constant(ctx: _Ctx, kind: str, old: str, new: str) -> List[str]:
    """Rename an entity constant and every cross-reference stored in the
    project database (learnsets target evolution targets, trainer parties,
    encounter slots)."""
    touched: List[str] = []
    row = ctx.db.find_by_constant(kind, old, ctx.project_id)
    if row:
        ctx.db.update_entity(kind, row["id"], {"constant_name": new})
        touched.append("%s %s -> %s" % (kind, old, new))
    # evolution targets
    for srow in ctx.db.list_entities("species", ctx.project_id):
        evos = srow.get("evolutions") or []
        changed = False
        for e in evos:
            if e.get("target_species") == old:
                e["target_species"] = new
                changed = True
        if changed:
            ctx.db.update_entity("species", srow["id"], {"evolutions": evos})
            touched.append("%s evolution target" % srow["constant_name"])
    # trainer parties (species / held item / ability / moves)
    for trow in ctx.db.list_entities("trainers", ctx.project_id):
        party = trow.get("party") or []
        changed = False
        for m in party:
            for col in ("species_constant", "held_item_constant", "ability_constant"):
                if m.get(col) == old:
                    m[col] = new
                    changed = True
            moves = m.get("moves") or []
            if old in moves:
                m["moves"] = [new if mv == old else mv for mv in moves]
                changed = True
        if changed:
            ctx.db.update_entity("trainers", trow["id"], {"party": party})
            touched.append("trainer %s party" % trow.get("trainer_name"))
    # wild encounter slots
    for erow in ctx.db.list_entities("encounters", ctx.project_id):
        updates: Dict[str, Any] = {}
        if erow.get("species_constant") == old:
            updates["species_constant"] = new
        if erow.get("held_item_constant") == old:
            updates["held_item_constant"] = new
        if updates:
            ctx.db.update_entity("encounters", erow["id"], updates)
            touched.append("encounters %s/%s" % (erow.get("map_label"),
                                                 erow.get("method")))
    return touched


# ---------------------------------------------------------------------------
# Fixers (make mode)
# ---------------------------------------------------------------------------


class _Fixer:
    id = "fixer"
    label = "Fixer"

    def matches(self, ctx: _Ctx) -> bool:  # pragma: no cover - overridden
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:  # pragma: no cover
        return None

    @staticmethod
    def _diags(ctx: _Ctx, kind: Optional[str] = None) -> List[_Diag]:
        if kind:
            return [d for d in ctx.diagnostics if d.kind == kind]
        return ctx.diagnostics


class ToolchainFixer(_Fixer):
    id = "toolchain"
    label = "Locate devkitARM"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "toolchain" for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        bin_dir = _locate_devkitarm(ctx.db)
        if bin_dir:
            env = _devkit_env(ctx.db)
            if bin_dir not in env.get("PATH", ""):
                env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
            dkp = os.path.dirname(os.path.dirname(bin_dir))
            env.setdefault("DEVKITPRO", dkp)
            env.setdefault("DEVKITARM", os.path.dirname(bin_dir))
            ctx.env = env
            return _mkfix(self.id, "devkitARM located",
                          "Using toolchain at %s" % bin_dir, changed=True)
        return _mkfix(
            self.id, "devkitARM not found",
            "No arm-none-eabi toolchain on this machine.",
            changed=False,
            guidance="Install devkitPro (devkitARM + gba-tools) from "
                     "https://devkitpro.org and set DEVKITPRO/DEVKITARM, or "
                     "point Settings -> Toolchain (devkitPro) at an existing "
                     "install - the smart build then compiles a real ROM.")


class SubmoduleFixer(_Fixer):
    id = "submodules"
    label = "Init git submodules"

    def matches(self, ctx: _Ctx) -> bool:
        if not ctx.base_path:
            return False
        # in-loop: only react to an actual make error about tools/ targets;
        # (proactive init of missing submodules happens in the preflight)
        return any(d.kind == "make" and "tools/" in d.message for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path or not os.path.isdir(os.path.join(ctx.base_path, ".git")):
            return _mkfix(self.id, "Cannot init submodules",
                          "Checkout is not a git repository.", changed=False)
        try:
            proc = subprocess.run(
                ["git", "submodule", "update", "--init", "--recursive"],
                cwd=ctx.base_path, capture_output=True, text=True, timeout=300)
        except (subprocess.TimeoutExpired, OSError) as e:
            return _mkfix(self.id, "Submodule init failed", str(e), changed=False)
        if proc.returncode != 0:
            return _mkfix(self.id, "Submodule init failed",
                          (proc.stderr or proc.stdout)[-400:], changed=False)
        return _mkfix(self.id, "git submodules initialised",
                      (proc.stdout or proc.stderr or "ok").strip()[-200:] or "ok",
                      changed=True)


class MissingGeneratedFileFixer(_Fixer):
    id = "missing-generated-file"
    label = "Regenerate missing file"

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind != "gcc":
                continue
            m = MISSING_FILE_RE.search(d.message)
            if m and os.path.basename(m.group(1)) in GENERATED_FILES:
                return True
            if d.kind == "gcc" and "No such file or directory" in d.message \
                    and "custom_pokeforge" in (d.file + d.message):
                return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path:
            return None
        result = apply_engine.regenerate_species_files(ctx.db, ctx.project_id)
        files = [f["path"] for f in result.get("files") or []]
        if not files:
            full = os.path.join(ctx.base_path,
                                "src/data/pokemon/species_info/custom_pokeforge.h")
            if os.path.isfile(full):
                return _mkfix(self.id, "Nothing to regenerate",
                              "Generated file is present and up to date.", changed=False)
            return _mkfix(self.id, "Could not regenerate",
                          "No custom species in the project to generate from.",
                          changed=False)
        return _mkfix(self.id, "Regenerated custom species files",
                      "Recreated from the project database: %s" % ", ".join(files),
                      files=files, changed=True)


class EnumRedefinitionFixer(_Fixer):
    id = "enum-redefinition"
    label = "Resolve constant collision"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "gcc" and REDEF_ENUM_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        collisions = set()
        for d in ctx.diagnostics:
            m = REDEF_ENUM_RE.search(d.message)
            if m:
                collisions.add(m.group(1))
        fixes: List[Dict[str, Any]] = []
        files: List[str] = []
        any_changed = False
        for constant in sorted(collisions):
            hit = ctx.find_entity_by_constant(constant)
            if hit:
                kind, row = hit
                new = constant + "_PF"
                taken = set()
                for lst in ctx.db_constants().values():
                    taken.update(lst)
                while new in taken:
                    new += "X"
                touched = _rename_constant(ctx, kind, constant, new)
                apply_engine.reapply_entity(ctx.db, ctx.project_id, kind,
                                            constant, mode="delete")
                apply_engine.reapply_entity(ctx.db, ctx.project_id, kind, new,
                                            mode="update")
                any_changed = True
                fixes.append("%s collides with an existing constant -> renamed to %s"
                             % (constant, new))
                if touched:
                    fixes.append("references updated: %s" % ", ".join(touched))
            else:
                # a marker block without a database entity -> strip and resync
                if ctx.base_path:
                    stripped = apply_engine.strip_orphan_marker_blocks(ctx.base_path)
                    result = apply_engine.resync_all_files(ctx.db, ctx.project_id)
                    files.extend(f["path"] for f in result.get("files") or [])
                    any_changed = True
                    fixes.append("removed orphan marker blocks: %s"
                                 % (", ".join(stripped) or "none"))
        if not fixes:
            return None
        return _mkfix(self.id, "Resolved enumerator collisions",
                      "; ".join(fixes), files=files, changed=any_changed)


class UndeclaredIdentifierFixer(_Fixer):
    id = "undeclared-identifier"
    label = "Repair entity references"

    _OUR_FILES = ("custom_pokeforge.h", "moves_info.h", "types_info.h",
                  "abilities.h", "items.h", "trainers.party", "species_info.h")

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind != "gcc":
                continue
            if UNDECLARED_RE.search(d.message) or "implicit declaration" in d.message:
                if any(name in (d.file + d.message) for name in self._OUR_FILES):
                    return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        repairs = _sanitize_all_entities(ctx)
        result = (apply_engine.resync_all_files(ctx.db, ctx.project_id)
                  if ctx.base_path else {"files": []})
        files = [f["path"] for f in result.get("files") or []]
        if not repairs and not files:
            return _mkfix(self.id, "No repairable reference found",
                          "The undeclared symbol is not PokeForge content.",
                          changed=False,
                          guidance="Check the error location — it points at code "
                                   "PokeForge did not generate.")
        detail = repairs and "; ".join(repairs) or "regenerated all patches"
        return _mkfix(self.id, "Repaired invalid references", detail,
                      files=files, changed=True)


class DuplicateCaseFixer(_Fixer):
    id = "duplicate-case"
    label = "Reassign duplicate ids"

    _ID_COLS = {"species": ("species_id", "SPECIES"),
                "moves": ("move_id", "MOVE")}

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "gcc" and DUP_CASE_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        notes: List[str] = []
        changed = False
        for kind, (col, _prefix) in self._ID_COLS.items():
            rows = ctx.db.list_entities(kind, ctx.project_id)
            seen: Dict[int, str] = {}
            used = {r[col] for r in rows}
            nxt = (max(used) + 1) if used else 1
            for r in rows:
                if r[col] in seen:
                    old = r[col]
                    while nxt in used:
                        nxt += 1
                    ctx.db.update_entity(kind, r["id"], {col: nxt})
                    used.add(nxt)
                    changed = True
                    notes.append("%s %s: id %d -> %d"
                                 % (kind, r["constant_name"], old, nxt))
                else:
                    seen[r[col]] = r["constant_name"]
        if not changed:
            return _mkfix(self.id, "No duplicate ids in project data",
                          "The duplicate case comes from upstream code.",
                          changed=False)
        if ctx.base_path:
            apply_engine.resync_all_files(ctx.db, ctx.project_id)
        return _mkfix(self.id, "Reassigned duplicate ids", "; ".join(notes),
                      changed=True)


class NoNewlineFixer(_Fixer):
    id = "no-newline"
    label = "Add missing newline"

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind == "gcc" and NO_NEWLINE_RE.search(d.message):
                if os.path.basename(d.file) in GENERATED_FILES:
                    return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path:
            return None
        fixed: List[str] = []
        for d in ctx.diagnostics:
            if d.kind == "gcc" and NO_NEWLINE_RE.search(d.message):
                full = os.path.join(ctx.base_path, d.file)
                if os.path.isfile(full):
                    with open(full, "r", encoding="utf-8", errors="surrogateescape") as f:
                        text = f.read()
                    if text and not text.endswith("\n"):
                        with open(full, "w", encoding="utf-8",
                                  errors="surrogateescape") as f:
                            f.write(text + "\n")
                        fixed.append(d.file)
        if not fixed:
            return None
        return _mkfix(self.id, "Added trailing newlines",
                      "Fixed: %s" % ", ".join(fixed), files=fixed, changed=True)


class StaleBuildFixer(_Fixer):
    id = "stale-build"
    label = "Clean stale objects"

    def matches(self, ctx: _Ctx) -> bool:
        if ctx.clean_done or not ctx.base_path:
            return False
        if any(d.kind == "toolchain" for d in ctx.diagnostics):
            return False
        if len(ctx.error_signatures) < 2:
            return False
        return ctx.error_signatures[-1] and ctx.error_signatures[-1] == ctx.error_signatures[-2]

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        try:
            proc = subprocess.run(["make", "clean"], cwd=ctx.base_path,
                                  capture_output=True, text=True, timeout=300,
                                  env=ctx.env or _devkit_env(ctx.db))
        except (subprocess.TimeoutExpired, OSError) as e:
            return _mkfix(self.id, "make clean failed", str(e), changed=False)
        ctx.clean_done = True
        if proc.returncode != 0:
            return _mkfix(self.id, "make clean failed",
                          (proc.stderr or "")[-300:], changed=False)
        return _mkfix(self.id, "Removed stale build objects",
                      "Identical errors repeated with no fixer progress — "
                      "ran `make clean`; the next pass is a full rebuild.",
                      changed=True)


class RomOverflowFixer(_Fixer):
    id = "rom-overflow"
    label = "ROM overflow (guidance)"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "linker" and OVERFLOW_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        return _mkfix(
            self.id, "ROM does not fit", "The linked ROM exceeds the GBA ROM region.",
            changed=False,
            guidance="Remove custom content (species, moves, trainers) in the "
                     "editors, or move to a ROM expansion / custom linker config. "
                     "PokeForge will not delete content automatically.")


MAKE_FIXERS: List[_Fixer] = [
    ToolchainFixer(),
    SubmoduleFixer(),
    MissingGeneratedFileFixer(),
    EnumRedefinitionFixer(),
    UndeclaredIdentifierFixer(),
    DuplicateCaseFixer(),
    NoNewlineFixer(),
    RomOverflowFixer(),
    StaleBuildFixer(),
]


# ---------------------------------------------------------------------------
# ROM verification
# ---------------------------------------------------------------------------


def verify_rom(base_path: str) -> Dict[str, Any]:
    """Find the newest .gba in the checkout and read its header."""
    if not base_path or not os.path.isdir(base_path):
        return {"found": False, "reason": "no checkout"}
    roms = []
    for name in os.listdir(base_path):
        if name.endswith(".gba"):
            full = os.path.join(base_path, name)
            roms.append((os.path.getmtime(full), full))
    if not roms:
        return {"found": False, "reason": "no .gba produced"}
    _, rom = max(roms)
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
    return {"found": True, "path": rom, "size": size, "title": title, "code": code,
            "size_ok": size >= 16 * 1024 * 1024}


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


class SmartBuilder:
    """Diagnose -> fix -> rebuild loop that produces a real ROM.

    There is no simulated mode: the builder runs a REAL make against the
    project's pokeemerald-expansion checkout. A missing checkout or a
    missing devkitARM toolchain stops the run with actionable guidance."""

    def __init__(
        self,
        db: Database,
        project_id: str,
        max_iterations: int = 8,
        make_timeout: int = 2400,
        jobs: Optional[int] = None,
        on_event: Optional[Callable[..., None]] = None,
        make_command: Optional[List[str]] = None,
        cancel: Optional["threading.Event"] = None,
        require_toolchain: bool = True,
        force_clean: bool = False,
    ):
        self.db = db
        self.project_id = project_id
        self.max_iterations = max(1, max_iterations)
        self.make_timeout = make_timeout
        self.jobs = jobs
        self.make_command = make_command
        self.cancel = cancel
        # tests drive a fake `make` without devkitARM installed
        self.require_toolchain = require_toolchain
        # F0.3: "Rebuild (clean)" forces make clean + full rebuild, skipping
        # the incremental up-to-date shortcut
        self.force_clean = force_clean
        # F0.5: every emitted event is buffered here and persisted into
        # build_events once the final check row exists
        self._journal: List[Tuple[str, str]] = []
        self._on_event = on_event or (lambda *a, **k: None)

    # -- events -------------------------------------------------------------

    _JOURNAL_EVENTS = ("start", "mode", "note", "stage", "build-start",
                       "build-done", "fix-start", "fix", "done")

    def emit(self, event: str, **data) -> None:
        # F0.5 build journal: persist the meaningful events (not the raw
        # make-output flood) as structured journal rows
        if event in self._JOURNAL_EVENTS and len(self._journal) < 4000:
            msg = _journal_message(event, data)
            if msg:
                self._journal.append((event, msg))
        # error-log system: tee every meaningful event (and every make
        # line) into the full per-build log file
        log = getattr(self, "_build_log", None)
        if log is not None:
            if event == "make-output":
                log.write(str(data.get("line", "")))
            else:
                msg = _journal_message(event, data)
                if msg:
                    log.write("[%s] %s" % (event, msg))
        try:
            self._on_event(event, **data)
        except Exception:
            pass

    def _cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    # -- preflight ------------------------------------------------------------

    def _preflight(self, ctx: _Ctx) -> bool:
        """Sanity-check the environment and the patched checkout before the
        first make. Returns True when the real-make loop may run; every
        failure is recorded as a guidance fix and stops the run."""
        # 1. a real checkout must be bound - the smart build never simulates
        if not ctx.base_path or not project_mgr.is_expansion_checkout(ctx.base_path):
            ctx.emit("note", text="no pokeemerald-expansion checkout bound to this project")
            ctx.record(_mkfix(
                "checkout", "No expansion checkout bound",
                "The smart build runs a REAL make and needs a "
                "pokeemerald-expansion checkout to compile. This project has "
                "none configured.",
                changed=False,
                guidance="Bind a checkout in Settings (Expansion checkout path) "
                         "or create a project with New project (clone "
                         "pokeemerald-expansion, use an existing checkout, or "
                         "pick the extracted Axolote Demo Hack folder)."))
            return False
        # 2. toolchain doctor (F0.2 + discovery overhaul): real diagnostics,
        #    guided checklist and TIERED DISCOVERY (env overrides, the
        #    Settings toolchain path, standard roots, PATH, filesystem scan).
        #    The smart build never simulates, so a missing toolchain stays a
        #    hard stop - but now the stop tells the user exactly what to do,
        #    and a devkitARM outside /opt/devkitpro is actually found.
        ctx.env = _devkit_env(self.db)
        tc_report = toolchain_doc.detect(db=self.db)
        toolchain_doc.save_report(self.db, tc_report)
        if self.require_toolchain and _locate_devkitarm(self.db) is None:
            ctx.emit("note", text="toolchain doctor: %s"
                     % toolchain_doc.report_summary(tc_report))
            for problem in tc_report.get("problems") or []:
                ctx.emit("note", text="toolchain problem: %s" % problem)
            ctx.record(_mkfix(
                "toolchain", "devkitARM not found",
                "; ".join(tc_report.get("problems") or
                          ["No arm-none-eabi toolchain was found on this "
                           "machine, so the ROM cannot be compiled."]),
                changed=False,
                guidance="\n".join(tc_report.get("checklist") or
                                   ["Install devkitPro (devkitARM + gba-tools) "
                                    "from https://devkitpro.org and set "
                                    "DEVKITPRO/DEVKITARM, or point Settings -> "
                                    "Toolchain (devkitPro) at your install, then "
                                    "run the smart build again. The smart build "
                                    "never simulates."])))
            return False
        if tc_report["ready"]:
            ctx.env = tc_report["env"]
            src = tc_report.get("source") or ""
            if src and src != "standard location":
                ctx.emit("note", text="devkitARM found via %s: %s"
                         % (src, tc_report.get("devkitpro")))
        else:
            bin_dir = _locate_devkitarm(self.db)
            if bin_dir:
                env = _devkit_env(self.db)
                env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
                dkp = os.path.dirname(os.path.dirname(bin_dir))
                env.setdefault("DEVKITPRO", dkp)
                env.setdefault("DEVKITARM", os.path.dirname(bin_dir))
                ctx.env = env
        # 3. submodules: init anything git reports as uninitialized
        if os.path.isdir(os.path.join(ctx.base_path, ".git")):
            try:
                proc = subprocess.run(
                    ["git", "submodule", "status"],
                    cwd=ctx.base_path, capture_output=True, text=True,
                    timeout=60)
                uninit = [l.split()[1] for l in (proc.stdout or "").splitlines()
                          if l.startswith("-")]
            except (subprocess.TimeoutExpired, OSError):
                uninit = []
            if uninit:
                ctx.record(SubmoduleFixer().apply(ctx) or
                           _mkfix("submodules", "submodule init attempted",
                                  "", changed=False))
        # 4. marker integrity
        stripped = apply_engine.strip_orphan_marker_blocks(ctx.base_path)
        if stripped:
            res = apply_engine.resync_all_files(ctx.db, ctx.project_id)
            files = [f["path"] for f in res.get("files") or []]
            ctx.record(_mkfix(
                "marker-integrity", "Repaired broken patch markers",
                "Stripped unbalanced marker blocks (%s) and re-applied "
                "every patch from the database." % ", ".join(stripped),
                files=files, changed=True))
        # 5. wild encounters JSON sanity
        wej = os.path.join(ctx.base_path, "src/data/wild_encounters.json")
        if os.path.isfile(wej):
            try:
                with open(wej, "r", encoding="utf-8") as f:
                    json.load(f)
            except (ValueError, OSError):
                ok = False
                if os.path.isdir(os.path.join(ctx.base_path, ".git")):
                    proc = subprocess.run(
                        ["git", "checkout", "--", "src/data/wild_encounters.json"],
                        cwd=ctx.base_path, capture_output=True, text=True,
                        timeout=60)
                    ok = proc.returncode == 0
                if ok:
                    res = apply_engine.resync_all_files(ctx.db, ctx.project_id)
                    ctx.record(_mkfix(
                        "json-integrity", "Restored wild_encounters.json",
                        "The file was not valid JSON; restored the upstream "
                        "copy from git and re-merged all encounter data.",
                        files=[f["path"] for f in res.get("files") or []],
                        changed=True))
                else:
                    ctx.record(_mkfix(
                        "json-integrity", "wild_encounters.json is broken",
                        "Not valid JSON and the upstream copy could not be "
                        "restored from git.", changed=False,
                        guidance="Restore src/data/wild_encounters.json "
                                 "manually (git checkout -- src/data/"
                                 "wild_encounters.json) and re-run."))
        # 6. proactive data repair (fixer pack #1, F0.4): repair everything
        #    that WOULD break the make before ever invoking the compiler
        self._progress(4, "Repairing project data (pre-build checks)")
        ctx.emit("note", text="pre-build data repair: duplicate constants/ids, "
                              "learnsets, party sizes, encounter slots/maps")
        _preflight_data_repair(ctx)
        return True

    # -- main loop -------------------------------------------------------------

    def _progress(self, pct: float, label: str) -> None:
        self.emit("stage", label=label, pct=max(0.0, min(100.0, pct)))

    def _apply_fixer(self, ctx: _Ctx, fixer: _Fixer) -> Optional[Dict[str, Any]]:
        """Run one fixer, quarantining crashes: a broken fixer is recorded
        as a NOTED fix so the build continues instead of dying (the fixer
        set is extensible and must never take the whole run down)."""
        try:
            return fixer.apply(ctx)
        except Exception as e:  # noqa: BLE001 - deliberate quarantine
            return _mkfix(
                fixer.id, "Fixer crashed",
                "%s raised %s: %s" % (fixer.label, type(e).__name__, e),
                changed=False,
                guidance="This is a PokeForge bug - the build continues with "
                         "the remaining fixers. Please report it. The "
                         "underlying compiler error still needs attention.")

    def _publish_rom(self, ctx: _Ctx, rom: Dict[str, Any],
                     project: Dict[str, Any]) -> None:
        """Copy the freshly linked ROM next to the checkout so the project
        folder always contains the playable game (e.g. AxoloteDemoHack/
        Axolote Demo Hack.gba)."""
        if not rom.get("found") or not ctx.base_path:
            return
        try:
            out_dir = os.path.dirname(os.path.abspath(ctx.base_path))
            safe = re.sub(r"[^\w\-. ]+", "_",
                          project.get("name") or "pokeforge").strip() or "pokeforge"
            dest = os.path.join(out_dir, safe + ".gba")
            if os.path.abspath(dest) != os.path.abspath(rom.get("path") or ""):
                shutil.copyfile(rom["path"], dest)
                rom["output_path"] = dest
                ctx.emit("note", text="ROM published: %s" % dest)
        except OSError as e:
            ctx.emit("note", text="Could not copy the ROM next to the checkout: %s" % e)

    def run(self) -> Dict[str, Any]:
        start = time.time()
        project = self.db.get_project(self.project_id)
        if not project:
            raise KeyError("Project not found")
        base_path = project.get("base_path")
        ctx = _Ctx(self.db, self.project_id, project, base_path, self.emit)

        # error-log system: every event and every make line of THIS run is
        # teed into a full (untruncated) per-build log file on disk; the
        # database only keeps the tail of the make output
        build_log = applog.BuildLog(project.get("name", ""))
        self._build_log = build_log
        self.emit("note", text="full build log: %s" % build_log.path)

        self.emit("start", project=project.get("name", ""))

        # F0.3 incremental control: nothing changed since the last successful
        # build AND the ROM is still there -> report up-to-date in seconds
        if not self.force_clean and \
                incremental.is_up_to_date(self.db, self.project_id, base_path):
            rom = verify_rom(base_path) if base_path else {"found": False}
            self._progress(100, "Up to date")
            self.emit("note", text="no data or checkout changes since the last "
                                   "successful build - skipping the compile")
            build_log.close()
            outcome = {
                "ok": True, "mode": "make", "iterations": 0,
                "fixes": [], "check": None, "rom": rom,
                "stop_reason": "", "cancelled": False,
                "duration_ms": int((time.time() - start) * 1000),
                "errors": [], "warnings": [], "stdout": "",
                "stderr": "", "up_to_date": True,
                "log_file": build_log.path,
            }
            self.emit("done", ok=True, iterations=0, fixes=[], rom=rom,
                      stop_reason="", cancelled=False,
                      duration_ms=outcome["duration_ms"])
            return outcome

        # F0.3 "Rebuild (clean)": run make clean once, up front
        if self.force_clean and base_path and os.path.isdir(base_path):
            self._progress(3, "Cleaning build tree (make clean)")
            self.emit("note", text="explicit clean rebuild requested - running make clean")
            try:
                subprocess.run(["make", "clean"], cwd=base_path,
                               capture_output=True, text=True, timeout=600,
                               env=ctx.env or _devkit_env(self.db))
                ctx.clean_done = True
            except (subprocess.TimeoutExpired, OSError) as e:
                ctx.emit("note", text="make clean failed: %s" % e)

        self._progress(2, "Pre-flight checks")
        can_build = self._preflight(ctx)
        ctx.emit("mode", mode="make")

        result: Optional[Dict[str, Any]] = None
        stop_reason = ""
        cancelled = False

        span = 85.0 / self.max_iterations  # progress per iteration

        while can_build and ctx.iteration < self.max_iterations:
            if self._cancelled():
                cancelled = True
                stop_reason = "Cancelled by user."
                break
            ctx.iteration += 1
            base_pct = 5 + (ctx.iteration - 1) * span
            self._progress(base_pct, "Building ROM (pass %d of %d)"
                           % (ctx.iteration, self.max_iterations))
            ctx.emit("build-start", iteration=ctx.iteration, mode="make")

            result = _run_make(
                ctx.base_path, self.jobs or (os.cpu_count() or 4),
                self.make_timeout, env=ctx.env, command=self.make_command,
                on_output=lambda line, stream: self.emit(
                    "make-output", line=line, stream=stream),
                cancel=self.cancel)
            result["mode"] = "make"
            if result.get("cancelled"):
                cancelled = True

            ctx.update_from_result(result)
            ctx.emit("build-done", iteration=ctx.iteration, ok=result["ok"],
                     errors=len(result.get("errors") or []),
                     warnings=len(result.get("warnings") or []),
                     duration_ms=result.get("duration_ms"),
                     cancelled=bool(result.get("cancelled")))

            if cancelled or self._cancelled():
                cancelled = True
                stop_reason = "Cancelled by user."
                break

            if result["ok"]:
                break

            # -- diagnose & fix
            self._progress(base_pct + span * 0.5,
                           "Diagnosing %d error(s) (pass %d)"
                           % (len(result.get("errors") or []), ctx.iteration))
            progress = False
            for fixer in MAKE_FIXERS:
                if not fixer.matches(ctx):
                    continue
                ctx.emit("fix-start", fixer=fixer.label)
                fix = self._apply_fixer(ctx, fixer)
                if fix is None:
                    continue
                if ctx.record(fix):
                    progress = True
            self._progress(base_pct + span,
                           "Fixes applied (pass %d)" % ctx.iteration)
            if not progress:
                stop_reason = ("No automatic fix applies to the remaining "
                               "%d error(s)." % len(result.get("errors") or []))
                break
        else:
            if can_build:
                stop_reason = "Iteration limit (%d) reached." % self.max_iterations
        if not can_build:
            stop_reason = ("Pre-flight failed: %s"
                           % (ctx.fixes[-1]["title"] if ctx.fixes
                              else "the project is not ready for a real build"))

        # -- verify ROM / final state
        if not cancelled:
            self._progress(92, "Verifying ROM")
        rom = verify_rom(ctx.base_path) if ctx.base_path else {"found": False}
        if can_build and result and result.get("ok") and not cancelled:
            if not rom.get("found"):
                result["warnings"] = list(result.get("warnings") or []) + [
                    "make succeeded but no .gba was found in the checkout"]
            else:
                self._publish_rom(ctx, rom, project)

        duration_ms = int((time.time() - start) * 1000)

        final = result or {"ok": False, "returncode": 1, "stdout": "",
                           "stderr": stop_reason, "errors": [], "warnings": [],
                           "duration_ms": 0}
        # close the full per-build log before referencing it from the row
        build_log.close()
        check = self.db.save_build_check(
            self.project_id,
            final.get("ok", False),
            final.get("returncode", 1),
            final.get("stdout", ""),
            final.get("stderr", ""),
            final.get("errors") or [],
            final.get("warnings") or [],
            duration_ms,
            "smart-builder",
            fixes=ctx.fixes,
            build_mode="make",
            iterations=ctx.iteration,
            log_file=build_log.path,
        )
        check["errors"] = json.loads(check.get("errors_json") or "[]")
        check["warnings"] = json.loads(check.get("warnings_json") or "[]")

        # F0.5: persist the buffered build journal under the check row
        try:
            for seq, (stream, message) in enumerate(self._journal):
                self.db.add_build_event(check["id"], seq, stream, message)
        except Exception:
            pass  # journaling must never break the build outcome

        # F0.3: record per-project build result/duration; on success store
        # the fingerprint so the next build can be skipped when up to date
        incremental.record_build(self.db, self.project_id, bool(final.get("ok")),
                                 duration_ms)
        if final.get("ok") and not cancelled:
            incremental.store_fingerprint(self.db, self.project_id,
                                          incremental.fingerprint(
                                              self.db, self.project_id, base_path))
        else:
            incremental.clear_fingerprint(self.db, self.project_id)

        outcome = {
            "ok": bool(final.get("ok")) and not cancelled and can_build,
            "mode": "make",
            "iterations": ctx.iteration,
            "fixes": ctx.fixes,
            "check": check,
            "rom": rom,
            "stop_reason": stop_reason,
            "cancelled": cancelled,
            "duration_ms": duration_ms,
            "errors": final.get("errors") or [],
            "warnings": final.get("warnings") or [],
            "stdout": final.get("stdout", ""),
            "stderr": final.get("stderr", ""),
            "log_file": build_log.path,
        }
        self._progress(100, "Cancelled" if cancelled else
                       ("Done - ROM ready" if outcome["ok"] else "Stopped"))
        # keep a summary in the rotating application log too, so failures
        # are diagnosable even without opening the per-build file
        try:
            log = applog.logger()
            if outcome["ok"]:
                log.info("smart build OK: %s (%d pass(es), %d fix(es), %.1fs, ROM %s)",
                         project.get("name", ""), ctx.iteration,
                         len([f for f in ctx.fixes if f.get("changed")]),
                         duration_ms / 1000.0, rom.get("path", ""))
            else:
                log.error("smart build STOPPED: %s (%d error(s) remain, log %s)",
                          stop_reason, len(final.get("errors") or []),
                          build_log.path)
        except Exception:
            pass
        self.emit("done", **{k: v for k, v in outcome.items() if k != "check"})
        return outcome


def run_smart_build(
    db: Database,
    project_id: str,
    max_iterations: int = 8,
    make_timeout: int = 2400,
    jobs: Optional[int] = None,
    on_event: Optional[Callable[..., None]] = None,
    make_command: Optional[List[str]] = None,
    cancel: Optional["threading.Event"] = None,
    require_toolchain: bool = True,
    force_clean: bool = False,
) -> Dict[str, Any]:
    """One-shot entry point used by the UI and tests."""
    return SmartBuilder(
        db, project_id,
        max_iterations=max_iterations,
        make_timeout=make_timeout,
        jobs=jobs,
        on_event=on_event,
        make_command=make_command,
        cancel=cancel,
        require_toolchain=require_toolchain,
        force_clean=force_clean,
    ).run()
