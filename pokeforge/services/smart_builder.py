# PokeForge — smart builder
#
# The build check used to be a passive reporter: run `make`, list the
# problems, stop. The smart builder turns it into an active repair loop:
#
#     preflight sanity -> make -> diagnose -> FIX -> make -> ... -> verify ROM
#
# Design rules:
#   * every fix is derived from a diagnostic the build itself flagged
#     (the builder never "guesses" repairs for a healthy checkout);
#   * all file repairs go through the same apply engine the editors use,
#     so patches stay idempotent, marker-wrapped and reversible;
#   * every repair is recorded in an audit trail (build_checks.fixes_json)
#     and streamed to the UI through the on_event callback;
#   * the loop stops as soon as an iteration makes no progress — the
#     remaining errors are reported with guidance instead of being
#     retried forever.
#
# The builder works in two modes, mirroring build_check:
#   * "make"       — a real pokeemerald-expansion checkout is configured
#                    and a toolchain is available (or can be located);
#   * "simulated"  — no checkout / no toolchain: the consistency
#                    simulation flags issues, the same loop fixes them at
#                    the database level.

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import projects as project_mgr
from . import apply_engine
from .build_check import (_run_make, _simulate, _devkit_env, parse_gcc_issues)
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
        self.warning_sweep_done = False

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


def _locate_devkitarm() -> Optional[str]:
    """Return the devkitARM bin directory, or None."""
    for dkp in ("/opt/devkitpro", os.path.expanduser("~/devkitpro"),
                os.path.expanduser("~/dkroot/opt/devkitpro")):
        cand = os.path.join(dkp, "devkitARM", "bin", "arm-none-eabi-gcc")
        if os.path.isfile(cand):
            return os.path.join(dkp, "devkitARM", "bin")
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isfile(os.path.join(d, "arm-none-eabi-gcc")):
            return d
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
        bin_dir = _locate_devkitarm()
        if bin_dir:
            env = _devkit_env()
            if bin_dir not in env.get("PATH", ""):
                env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
            dkp = os.path.dirname(os.path.dirname(bin_dir))
            env.setdefault("DEVKITPRO", dkp)
            env.setdefault("DEVKITARM", os.path.dirname(bin_dir))
            ctx.env = env
            return _mkfix(self.id, "devkitARM located",
                          "Using toolchain at %s" % bin_dir, changed=True)
        return _mkfix(
            self.id, "devkitARM not found", "No arm-none-eabi toolchain on this machine.",
            changed=False,
            guidance="Install devkitPro (devkitARM + gba-tools) from https://devkitpro.org "
                     "and set DEVKITPRO/DEVKITARM, or bind a project without a checkout "
                     "to use the simulated consistency check.")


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
                                  env=ctx.env or _devkit_env())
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
# Fixers (simulated mode)
# ---------------------------------------------------------------------------

_DUP_ID_RE = re.compile(
    r"Duplicate (species|move|type) id (\d+)(?: \(([^&]+)&([^)]+)\))?")
_UNKNOWN_TYPE_RE = re.compile(r"(\w+) references unknown type (\w+)")


class SimDuplicateIdFixer(_Fixer):
    id = "sim-duplicate-id"
    label = "Reassign duplicate ids"

    def matches(self, ctx: _Ctx) -> bool:
        return any(_DUP_ID_RE.search(d.message) for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        notes: List[str] = []
        for kind, col in (("species", "species_id"), ("moves", "move_id"),
                          ("types", "type_id")):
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
                    notes.append("%s %s: id %d -> %d"
                                 % (kind, r["constant_name"], old, nxt))
                else:
                    seen[r[col]] = r["constant_name"]
        if not notes:
            return None
        if ctx.base_path:
            apply_engine.resync_all_files(ctx.db, ctx.project_id)
        return _mkfix(self.id, "Reassigned duplicate ids", "; ".join(notes),
                      changed=True)


class SimUnknownTypeFixer(_Fixer):
    id = "sim-unknown-type"
    label = "Fix unknown type references"

    def matches(self, ctx: _Ctx) -> bool:
        return any(_UNKNOWN_TYPE_RE.search(d.message) for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        notes: List[str] = []
        db_types = {r["constant_name"].upper(): r["constant_name"]
                    for r in ctx.db.list_entities("types", ctx.project_id)}
        for row in ctx.db.list_entities("species", ctx.project_id):
            types = list(row.get("types") or [])
            new_types = []
            changed = False
            for t in types:
                if t in _BUILTIN_TYPE_CONSTS or t in db_types.values():
                    new_types.append(t)
                elif t.upper() in db_types:
                    new_types.append(db_types[t.upper()])
                    changed = True
                    notes.append("%s: %s -> %s" % (row["constant_name"], t,
                                                   db_types[t.upper()]))
                else:
                    new_types.append("TYPE_NORMAL")
                    changed = True
                    notes.append("%s: %s -> TYPE_NORMAL" % (row["constant_name"], t))
            if changed:
                ctx.db.update_entity("species", row["id"], {"types": new_types})
        if not notes:
            return None
        if ctx.base_path:
            apply_engine.resync_all_files(ctx.db, ctx.project_id)
        return _mkfix(self.id, "Replaced unknown type references", "; ".join(notes),
                      changed=True)


class SimPendingPlanFixer(_Fixer):
    id = "sim-pending-plan"
    label = "Apply pending plan"

    def matches(self, ctx: _Ctx) -> bool:
        return any("validated but not marked applied" in d.message
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        for p in ctx.db.list_plans(ctx.project_id, limit=10):
            if p["status"] == "validated" and not p["is_blocked"]:
                result = apply_engine.apply_plan(ctx.db, p["id"])
                files = [f["path"] for f in result.get("files") or []]
                return _mkfix(self.id, 'Applied pending plan "%s"' % p["summary"],
                              "Applied through the standard engine (backup taken).",
                              files=files, changed=True)
        return None


class SimExpansionVersionFixer(_Fixer):
    id = "sim-expansion-version"
    label = "Detect expansion version"

    def matches(self, ctx: _Ctx) -> bool:
        return any("Expansion version not set" in d.message for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path:
            return None
        version = project_mgr.detect_expansion_version(ctx.base_path)
        if not version:
            return _mkfix(self.id, "Could not detect version",
                          "No git tags in the checkout.", changed=False)
        ctx.db.update_project(ctx.project_id, {"expansion_version": version})
        return _mkfix(self.id, "Expansion version set", "Detected %s" % version,
                      changed=True)


def _sim_warnings(ctx: _Ctx) -> List[str]:
    """Warning strings of the last simulated run (pseudo-diagnostics)."""
    return [d.message for d in ctx.diagnostics if d.kind == "warning"]


SIM_FIXERS: List[_Fixer] = [
    SimDuplicateIdFixer(),
    SimUnknownTypeFixer(),
    SimPendingPlanFixer(),
    SimExpansionVersionFixer(),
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


class SmartBuilder:
    """Diagnose -> fix -> rebuild loop around the build check."""

    def __init__(
        self,
        db: Database,
        project_id: str,
        prefer_make: bool = True,
        max_iterations: int = 8,
        make_timeout: int = 900,
        jobs: Optional[int] = None,
        on_event: Optional[Callable[..., None]] = None,
        make_command: Optional[List[str]] = None,
        cancel: Optional["threading.Event"] = None,
    ):
        self.db = db
        self.project_id = project_id
        self.prefer_make = prefer_make
        self.max_iterations = max(1, max_iterations)
        self.make_timeout = make_timeout
        self.jobs = jobs
        self.make_command = make_command
        self.cancel = cancel
        self._on_event = on_event or (lambda *a, **k: None)

    # -- events -------------------------------------------------------------

    def emit(self, event: str, **data) -> None:
        try:
            self._on_event(event, **data)
        except Exception:
            pass

    def _cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    # -- preflight ------------------------------------------------------------

    def _preflight(self, ctx: _Ctx) -> str:
        """Sanity-check the environment and the patched checkout before the
        first make. Returns the effective mode ('make' or 'simulated')."""
        mode = "simulated"
        if self.prefer_make and ctx.base_path and \
                project_mgr.is_expansion_checkout(ctx.base_path):
            mode = "make"
        if mode == "make":
            # 1. toolchain
            ctx.env = _devkit_env()
            if _locate_devkitarm() is None:
                ctx.emit("note", text="devkitARM not found - falling back to simulated mode")
                ctx.record(_mkfix(
                    "toolchain", "devkitARM not found",
                    "No arm-none-eabi toolchain on this machine; running the "
                    "simulated consistency check instead.",
                    changed=False,
                    guidance="Install devkitPro (devkitARM + gba-tools) from "
                             "https://devkitpro.org to enable real ROM builds."))
                mode = "simulated"
            else:
                # 2. submodules: init anything git reports as uninitialized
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
                # 3. marker integrity
                stripped = apply_engine.strip_orphan_marker_blocks(ctx.base_path)
                if stripped:
                    res = apply_engine.resync_all_files(ctx.db, ctx.project_id)
                    files = [f["path"] for f in res.get("files") or []]
                    ctx.record(_mkfix(
                        "marker-integrity", "Repaired broken patch markers",
                        "Stripped unbalanced marker blocks (%s) and re-applied "
                        "every patch from the database." % ", ".join(stripped),
                        files=files, changed=True))
                # 4. wild encounters JSON sanity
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
        return mode

    # -- main loop -------------------------------------------------------------

    def _progress(self, pct: float, label: str) -> None:
        self.emit("stage", label=label, pct=max(0.0, min(100.0, pct)))

    def run(self) -> Dict[str, Any]:
        start = time.time()
        project = self.db.get_project(self.project_id)
        if not project:
            raise KeyError("Project not found")
        base_path = project.get("base_path")
        ctx = _Ctx(self.db, self.project_id, project, base_path, self.emit)

        self.emit("start", project=project.get("name", ""))
        self._progress(2, "Pre-flight checks")
        mode = self._preflight(ctx)
        ctx.emit("mode", mode=mode)

        result: Optional[Dict[str, Any]] = None
        stop_reason = ""
        cancelled = False
        fixers = MAKE_FIXERS if mode == "make" else SIM_FIXERS

        span = 85.0 / self.max_iterations  # progress per iteration

        while ctx.iteration < self.max_iterations:
            if self._cancelled():
                cancelled = True
                stop_reason = "Cancelled by user."
                break
            ctx.iteration += 1
            base_pct = 5 + (ctx.iteration - 1) * span
            self._progress(base_pct, "Building (iteration %d of %d, %s mode)"
                           % (ctx.iteration, self.max_iterations, mode))
            ctx.emit("build-start", iteration=ctx.iteration, mode=mode)

            if mode == "make":
                result = _run_make(
                    ctx.base_path, self.jobs or (os.cpu_count() or 4),
                    self.make_timeout, env=ctx.env, command=self.make_command,
                    on_output=lambda line, stream: self.emit(
                        "make-output", line=line, stream=stream),
                    cancel=self.cancel)
                result["mode"] = "make"
                if result.get("cancelled"):
                    cancelled = True
            else:
                result = _simulate(self.db, self.project_id, project)
                result["mode"] = "simulated"

            ctx.update_from_result(result)
            last_result = result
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
                # a passing build can still carry fixable warnings (e.g. a
                # validated-but-unapplied plan) - sweep them once, then
                # re-verify
                if not ctx.warning_sweep_done:
                    ctx.warning_sweep_done = True
                    self._progress(base_pct + span * 0.5,
                                   "Checking warnings (iteration %d)" % ctx.iteration)
                    sweep_progress = False
                    for fixer in fixers:
                        if not fixer.matches(ctx):
                            continue
                        fix = fixer.apply(ctx)
                        if fix is not None and ctx.record(fix):
                            sweep_progress = True
                    if sweep_progress:
                        continue
                break

            # -- diagnose & fix
            self._progress(base_pct + span * 0.5,
                           "Diagnosing %d error(s) (iteration %d)"
                           % (len(result.get("errors") or []), ctx.iteration))
            progress = False
            for fixer in fixers:
                if not fixer.matches(ctx):
                    continue
                ctx.emit("fix-start", fixer=fixer.label)
                fix = fixer.apply(ctx)
                if fix is None:
                    continue
                if ctx.record(fix):
                    progress = True
            self._progress(base_pct + span,
                           "Fixes applied (iteration %d)" % ctx.iteration)
            if not progress:
                stop_reason = ("No automatic fix applies to the remaining "
                               "%d error(s)." % len(result.get("errors") or []))
                break
        else:
            stop_reason = "Iteration limit (%d) reached." % self.max_iterations

        # -- verify ROM / final state
        if not cancelled:
            self._progress(92, "Verifying ROM" if mode == "make"
                           else "Verifying final state")
        rom = verify_rom(ctx.base_path) if mode == "make" else {"found": False}
        if mode == "make" and result and result.get("ok") and not rom.get("found"):
            result["warnings"] = list(result.get("warnings") or []) + [
                "make succeeded but no .gba was found in the checkout"]

        duration_ms = int((time.time() - start) * 1000)

        check = self.db.save_build_check(
            self.project_id,
            (result or {}).get("ok", False),
            (result or {}).get("returncode", 1),
            (result or {}).get("stdout", ""),
            (result or {}).get("stderr", ""),
            (result or {}).get("errors") or [],
            (result or {}).get("warnings") or [],
            duration_ms,
            "smart-builder",
            fixes=ctx.fixes,
            build_mode=mode,
            iterations=ctx.iteration,
        )
        check["errors"] = json.loads(check.get("errors_json") or "[]")
        check["warnings"] = json.loads(check.get("warnings_json") or "[]")

        outcome = {
            "ok": bool((result or {}).get("ok")) and not cancelled,
            "mode": mode,
            "iterations": ctx.iteration,
            "fixes": ctx.fixes,
            "check": check,
            "rom": rom,
            "stop_reason": stop_reason,
            "cancelled": cancelled,
            "duration_ms": duration_ms,
            "errors": (result or {}).get("errors") or [],
            "warnings": (result or {}).get("warnings") or [],
            "stdout": (result or {}).get("stdout", ""),
            "stderr": (result or {}).get("stderr", ""),
        }
        self._progress(100, "Cancelled" if cancelled else
                       ("Done" if outcome["ok"] else "Stopped"))
        self.emit("done", **{k: v for k, v in outcome.items() if k != "check"})
        return outcome


def run_smart_build(
    db: Database,
    project_id: str,
    prefer_make: bool = True,
    max_iterations: int = 8,
    make_timeout: int = 900,
    jobs: Optional[int] = None,
    on_event: Optional[Callable[..., None]] = None,
    make_command: Optional[List[str]] = None,
    cancel: Optional["threading.Event"] = None,
) -> Dict[str, Any]:
    """One-shot entry point used by the UI and tests."""
    return SmartBuilder(
        db, project_id,
        prefer_make=prefer_make,
        max_iterations=max_iterations,
        make_timeout=make_timeout,
        jobs=jobs,
        on_event=on_event,
        make_command=make_command,
        cancel=cancel,
    ).run()
