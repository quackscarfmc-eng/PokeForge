# PokeForge — smart-build data repair
#
# The run context (_Ctx), the DB sanitizers and the proactive data repairs
# that run before the first make pass.  All repairs work on the project
# DATABASE, never on the checkout files - file repairs go through the
# apply engine from the fixers.
# (split out of smart_builder.py)

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import apply_engine
from . import toolchain as toolchain_doc
from .build_diagnostics import _Diag, _mkfix, parse_diagnostics
from ..constants import (BODY_COLORS, BUILTIN_ABILITIES, EGG_GROUPS,
                         GROWTH_RATES, MOVE_CATEGORIES, MOVE_TARGETS,
                         POKEMON_TYPES)
from ..db import Database


# ---------------------------------------------------------------------------
# Run context
# ---------------------------------------------------------------------------


class _Ctx:
    """Everything the fixers may look at for one smart-build run."""

    def __init__(self, db: Database, project_id: str, project: Dict[str, Any],
                 base_path: Optional[str], emit: Callable[..., None],
                 repair_policy: str = "report"):
        self.db = db
        self.project_id = project_id
        self.project = project
        self.base_path = base_path
        self.emit = emit
        # PF-006 repair policy: "report" (default — only SAFE fixes run;
        # confirm/lossy repairs are REPORTED as recommendations), "auto"
        # (safe + confirm), "all" (lossy too — requires explicit opt-in)
        self.repair_policy = repair_policy if repair_policy in ("report", "auto", "all") else "report"
        self.recommendations: List[str] = []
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


def _may_apply(ctx: _Ctx, classification: str) -> bool:
    """PF-006: may this repair class run under the active policy?"""
    policy = getattr(ctx, "repair_policy", "report")
    if policy == "all":
        return True
    if policy == "auto":
        return classification in ("safe", "confirm")
    return classification == "safe"


def _recommend(ctx: _Ctx, message: str) -> None:
    """Record a repair the current policy does not auto-apply; surfaced as
    a recommendation with instructions to approve."""
    ctx.recommendations.append(message)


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
        if _may_apply(ctx, "lossy"):
            repairs.append("dropped unknown type(s): %s"
                           % ", ".join(t for t in types if t not in known_types))
        else:
            _recommend(ctx, "%s: drop unknown type(s) %s — the build will fail "
                       "until the types exist or are removed (approve lossy "
                       "repairs, or fix the species' types)"
                       % (row.get("constant_name"),
                          ", ".join(t for t in types if t not in known_types)))
            fixed_types = list(types)  # keep the data; do not touch it
    if not fixed_types:
        fixed_types = ["TYPE_NORMAL"]
        repairs.append("types -> [TYPE_NORMAL]")
    types = fixed_types[:2]

    abilities = list(row.get("abilities") or [])
    fixed_ab = [a for a in abilities if a in known_abilities or a == "ABILITY_NONE"]
    if len(fixed_ab) != len(abilities):
        dropped = [a for a in abilities if a not in fixed_ab]
        if fixed_ab or not abilities:
            if _may_apply(ctx, "lossy"):
                repairs.append("replaced unknown ability/ies: %s -> ABILITY_NONE"
                               % ", ".join(dropped))
            else:
                _recommend(ctx, "%s: replace unknown ability/ies %s — kept "
                           "as-is (approve lossy repairs or fix the species' "
                           "abilities)" % (row.get("constant_name"),
                                           ", ".join(dropped)))
                fixed_ab = list(abilities)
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
    learn_all = list(row.get("learnset_moves") or [])
    learn = [m for m in learn_all if m.get("move_constant") in known_moves]
    if len(learn) != len(learn_all):
        if _may_apply(ctx, "lossy"):
            repairs.append("dropped %d learnset move(s) with unknown constants"
                           % (len(learn_all) - len(learn)))
        else:
            _recommend(ctx, "%s: drop %d learnset move(s) with unknown "
                       "constants — kept as-is (approve lossy repairs or fix "
                       "the learnset)" % (row.get("constant_name"),
                                          len(learn_all) - len(learn)))
            learn = learn_all

    # evolutions: drop targets that do not exist
    known_species = _known_constants(ctx, "SPECIES")
    evos_all = list(row.get("evolutions") or [])
    evos = [e for e in evos_all if e.get("target_species") in known_species]
    if len(evos) != len(evos_all):
        if _may_apply(ctx, "lossy"):
            repairs.append("dropped %d evolution(s) with unknown targets"
                           % (len(evos_all) - len(evos)))
        else:
            _recommend(ctx, "%s: drop %d evolution(s) with unknown targets "
                       "— kept as-is (approve lossy repairs or fix the "
                       "evolutions)" % (row.get("constant_name"),
                                        len(evos_all) - len(evos)))
            evos = evos_all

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
    human-readable list of repairs (empty when everything was healthy).

    Reference repairs in trainer parties / encounters are LOSSY (they
    replace or drop user-chosen constants): under the default report-only
    policy they are detected and reported, never applied (PF-006)."""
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
    if _may_apply(ctx, "lossy"):
        repairs.extend(_sanitize_trainers(ctx))
        repairs.extend(_sanitize_encounters(ctx))
    else:
        _audit_dangling_refs(ctx)
    return repairs


def _audit_dangling_refs(ctx: _Ctx) -> None:
    """Detect-only pass over trainer parties / encounter rows: reports the
    same problems _sanitize_trainers/_sanitize_encounters would fix, without
    touching a single row (PF-006 diagnostics-first)."""
    known_species = _known_constants(ctx, "SPECIES")
    known_items = _known_constants(ctx, "ITEM")
    known_abilities = _known_constants(ctx, "ABILITY") | _BUILTIN_ABILITY_CONSTS
    known_moves = _known_constants(ctx, "MOVE")
    for trow in ctx.db.list_entities("trainers", ctx.project_id):
        for m in trow.get("party") or []:
            if m.get("species_constant") and m["species_constant"] not in known_species:
                _recommend(ctx, "trainer %s: party species %s does not exist — "
                           "pick a real species in the trainer editor"
                           % (trow.get("trainer_name"), m["species_constant"]))
            if m.get("held_item_constant") and m["held_item_constant"] not in known_items:
                _recommend(ctx, "trainer %s: held item %s does not exist"
                           % (trow.get("trainer_name"), m["held_item_constant"]))
            if m.get("ability_constant") and m["ability_constant"] not in known_abilities:
                _recommend(ctx, "trainer %s: ability %s does not exist"
                           % (trow.get("trainer_name"), m["ability_constant"]))
            bad_moves = [mv for mv in (m.get("moves") or []) if mv not in known_moves]
            if bad_moves:
                _recommend(ctx, "trainer %s: party move(s) %s do not exist"
                           % (trow.get("trainer_name"), ", ".join(bad_moves)))
    for erow in ctx.db.list_entities("encounters", ctx.project_id):
        if erow.get("species_constant") and erow["species_constant"] not in known_species:
            _recommend(ctx, "encounter %s/%s: species %s does not exist"
                       % (erow.get("map_label"), erow.get("method"),
                          erow["species_constant"]))
        if erow.get("held_item_constant") and erow["held_item_constant"] not in known_items:
            _recommend(ctx, "encounter %s/%s: item %s does not exist"
                       % (erow.get("map_label"), erow.get("method"),
                          erow["held_item_constant"]))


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
    (second SPECIES_XYZ becomes SPECIES_XYZ_PF, with reference propagation).

    CONFIRM class (PF-006): it renames user-chosen constants, so in the
    default report-only policy it becomes a recommendation instead."""
    if not _may_apply(ctx, "confirm"):
        # count only; report without touching anything
        for kind in ("species", "moves", "types", "abilities", "items", "statuses"):
            counts: Dict[str, int] = {}
            for row in ctx.db.list_entities(kind, ctx.project_id):
                counts[row["constant_name"]] = counts.get(row["constant_name"], 0) + 1
            for name, n in counts.items():
                if n > 1:
                    _recommend(ctx, "%s: duplicate constant %s (%d rows) — "
                               "renumbering needs approved (confirm) repairs; "
                               "fix the duplicates in the editor for full "
                               "control" % (kind, name, n))
        return []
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
            if _may_apply(ctx, "confirm"):
                fixed = [{"level": 1, "move_constant": "MOVE_TACKLE"}]
                changed = True
                repairs.append("%s: empty learnset -> [lvl 1 MOVE_TACKLE]"
                               % row["constant_name"])
            else:
                _recommend(ctx, "%s: empty learnset would get a default lvl 1 "
                           "MOVE_TACKLE — the build will fail with an empty "
                           "learnset array; add a move in the editor or "
                           "approve confirm repairs" % row["constant_name"])
        if changed:
            ctx.db.update_entity("species", row["id"], {"learnset_moves": fixed})
    return repairs


def _fix_party_size(ctx: _Ctx) -> List[str]:
    """Truncate trainer parties to the 6-Pokémon battle limit.

    LOSSY class (PF-006): truncation deletes party members; report-only by
    default, applied solely with an explicit all-repairs approval."""
    repairs: List[str] = []
    for trow in ctx.db.list_entities("trainers", ctx.project_id):
        party = trow.get("party") or []
        if len(party) > 6:
            if _may_apply(ctx, "lossy"):
                dropped = len(party) - 6
                ctx.db.update_entity("trainers", trow["id"], {
                    "party": party[:6], "party_size": 6})
                repairs.append("trainer %s: party %d -> 6 (%d dropped)"
                               % (trow.get("trainer_name"), len(party), dropped))
            else:
                _recommend(ctx, "trainer %s: party of %d exceeds the 6-slot "
                           "battle limit — remove members in the trainer "
                           "editor (truncation deletes data and is never "
                           "automatic)" % (trow.get("trainer_name"), len(party)))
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
    at maps that do not exist in the checkout move to the first known map.

    CONFIRM class (PF-006): relocates content; report-only by default."""
    repairs: List[str] = []
    known_maps = _checkout_map_labels(ctx)
    if not known_maps:
        return repairs
    fallback_map = known_maps[0]
    rows = ctx.db.list_entities("encounters", ctx.project_id)

    # 1. unknown map relocation
    for row in rows:
        if row.get("map_label") not in known_maps:
            if _may_apply(ctx, "confirm"):
                ctx.db.update_entity("encounters", row["id"],
                                     {"map_label": fallback_map})
                repairs.append("encounter %s: unknown map %s -> %s"
                               % (row.get("location") or row["id"],
                                  row.get("map_label"), fallback_map))
            else:
                _recommend(ctx, "encounter %s: map %s does not exist in this "
                           "checkout — pick a real map in the encounter editor "
                           "(relocation needs approved (confirm) repairs)"
                           % (row.get("location") or row["id"],
                              row.get("map_label")))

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
        if not _may_apply(ctx, "confirm"):
            _recommend(ctx, "map %s/%s: %d rows exceed the %d-slot table — "
                       "move or delete the extra encounters in the editor "
                       "(relocation needs approved (confirm) repairs)"
                       % (map_label, method, len(encs), cap))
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
    """Run every proactive fixer under the active repair policy and record
    ONE audit entry when anything was repaired, plus a RECOMMENDATIONS entry
    for everything the policy deliberately left untouched (PF-006)."""
    repairs: List[str] = []
    before_recommend = list(ctx.recommendations)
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
            changed=True, classification="safe"))
    new_recommendations = [r for r in ctx.recommendations if r not in before_recommend]
    if new_recommendations:
        ctx.record(_mkfix(
            "data-repair-recommendations",
            "%d issue(s) found and NOT auto-repaired" % len(new_recommendations),
            "Diagnostics-first mode (report-only repairs): nothing was "
            "changed. " + "; ".join(new_recommendations[:12])
            + (" ..." if len(new_recommendations) > 12 else ""),
            changed=False, classification="lossy",
            guidance="Fix these in the editors (full control), or enable "
                     "more automatic repairs in Settings -> Repair policy "
                     "(confirm repairs apply with 'auto', lossy repairs only "
                     "with explicit 'all' approval)."))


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

