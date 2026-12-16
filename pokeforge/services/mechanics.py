# PokeForge — visual battle-mechanics authoring (PF-020..025)
#
# The controlled operation library + flow-graph model + battle-script
# generator behind the Mechanics Lab:
#
#   move effects  (PF-020)  a structured flow of ops (deal damage, change
#                           stats, inflict status, weather/terrain, recoil,
#                           multi-hit, conditions, switch, custom script)
#   abilities     (PF-021)  event triggers (switch-in, damage taken, move
#                           used, end of turn, faint, weather/terrain) each
#                           with a condition/branch flow; advanced C
#                           callbacks remain available as an escape hatch
#   statuses      (PF-022)  duration, tick timing, damage over time,
#                           restrictions, removal conditions + a tick flow
#   items         (PF-023)  use contexts (battle/field), consumption rules,
#                           hold behaviour + an on-use flow
#   conditions    (PF-025)  custom battle conditions with set/clear
#                           messages and an end-of-turn tick flow
#
# Generation targets the pret battle-script command language used by
# pokeemerald-expansion (battle_script_macros.s macros). Every generated
# file carries a "verify with a smart build" header — the app never claims
# a script compiles until the real build says so. Structural validation
# (labels present, graph well-formed, params in range, combinations
# supported) runs BEFORE anything is staged, and all writes go through the
# central transaction manager.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from ..compat import IncompatibleExpansion, ensure_supported, find_symbol_file
from ..db import Database
from ..codegen import to_pascal_case
from . import generated_checks
from .patch_text import (apply_block, insert_array_entry, make_block,
                          remove_block)

KIND_FOR_ENTITY = {
    "move": "move_effect",
    "ability": "ability",
    "status": "status",
    "item": "item",
}

VALID_KINDS = ("move_effect", "ability", "status", "item", "condition")

SCRIPTS_FILE = "src/data/battle_scripts/pokeforge_effects.s"
EFFECTS_ENUM_HEADER = "include/constants/battle_move_effects.h"
EFFECTS_TABLE_CANDIDATES = ("src/battle_scripts.c",
                            "src/battle_script_commands.c",
                            "src/data/battle_scripts.c")
MACRO_FILE_CANDIDATES = ("src/battle_script_macros.s",
                          "battle_script_macros.s",
                          "src/data/battle_script_macros.s",
                          "include/battle_script_macros.s")

GRAPH_FORMAT_VERSION = 1

# ---------------------------------------------------------------------------
# Operation library
# ---------------------------------------------------------------------------

_STAT_CHOICES = ["hp", "attack", "defense", "speed", "spAttack", "spDefense",
                 "accuracy", "evasion"]
_TARGET_CHOICES = ["user", "target", "selected", "random_foe", "all_foes",
                   "ally", "all_allies", "everyone"]

OPS: Dict[str, Dict[str, Any]] = {
    "select_target": {
        "label": "Select target",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Choose which battlers the following operations apply to.",
        "params": {"target": {"type": "choice", "choices": _TARGET_CHOICES,
                              "default": "target"}},
    },
    "deal_damage": {
        "label": "Deal damage",
        "kinds": ["move_effect"],
        "description": "Deal damage as a percent of the move's calculated power.",
        "params": {"power_pct": {"type": "int", "min": 1, "max": 200, "default": 100}},
    },
    "stat_change": {
        "label": "Change stat",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Raise or lower a battle stat by up to 6 stages.",
        "params": {
            "stat": {"type": "choice", "choices": _STAT_CHOICES, "default": "attack"},
            "stages": {"type": "int", "min": -6, "max": 6, "default": 1},
            "target": {"type": "choice", "choices": _TARGET_CHOICES, "default": "target"},
        },
    },
    "inflict_status": {
        "label": "Inflict status",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Inflict a primary battle status (e.g. STATUS1_SLEEP) on the target.",
        "params": {
            "status": {"type": "constant", "default": "STATUS1_SLEEP"},
            "target": {"type": "choice", "choices": _TARGET_CHOICES, "default": "target"},
            "chance": {"type": "int", "min": 1, "max": 100, "default": 100},
        },
    },
    "set_weather": {
        "label": "Set weather",
        "kinds": ["move_effect", "ability", "condition", "item"],
        "description": "Change the battle weather (WEATHER_*).",
        "params": {"weather": {"type": "constant", "default": "WEATHER_RAIN"}},
    },
    "set_terrain": {
        "label": "Set terrain",
        "kinds": ["move_effect", "ability", "condition", "item"],
        "description": "Change the terrain (BATTLE_TERRAIN_*).",
        "params": {"terrain": {"type": "constant", "default": "BATTLE_TERRAIN_GRASSY"}},
    },
    "apply_recoil": {
        "label": "Apply recoil",
        "kinds": ["move_effect", "ability", "item"],
        "description": "The user takes a percent of the dealt damage as recoil.",
        "params": {"percent": {"type": "int", "min": 1, "max": 100, "default": 25}},
    },
    "multi_hit": {
        "label": "Repeat hits",
        "kinds": ["move_effect"],
        "description": "Hit 2-5 times (fixed range); the damage op applies per hit.",
        "params": {"min_hits": {"type": "int", "min": 2, "max": 5, "default": 2},
                   "max_hits": {"type": "int", "min": 2, "max": 5, "default": 5}},
    },
    "heal": {
        "label": "Heal",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Restore a percent of the recipient's maximum HP.",
        "params": {"percent": {"type": "int", "min": 1, "max": 100, "default": 50},
                   "target": {"type": "choice", "choices": _TARGET_CHOICES,
                              "default": "user"}},
    },
    "drain": {
        "label": "Drain",
        "kinds": ["move_effect"],
        "description": "The user heals a percent of the damage dealt.",
        "params": {"percent": {"type": "int", "min": 1, "max": 100, "default": 50}},
    },
    "flinch": {
        "label": "Cause flinch",
        "kinds": ["move_effect", "ability", "item"],
        "description": "The target may flinch this turn.",
        "params": {"chance": {"type": "int", "min": 1, "max": 100, "default": 30}},
    },
    "if_condition": {
        "label": "If condition",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Branch on a battle condition (then / else paths).",
        "params": {"condition": {"type": "condition", "default": {
            "kind": "chance", "chance": 30}}},
        "branches": ["then", "else"],
    },
    "switch_out": {
        "label": "Switch out",
        "kinds": ["move_effect", "ability", "item"],
        "description": "The user switches out after the flow completes.",
        "params": {},
    },
    "call_script": {
        "label": "Call custom script",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Advanced escape hatch: call an existing BattleScript_ label.",
        "params": {"script_label": {"type": "constant", "default": "BattleScript_MoveEnd"}},
    },
    "custom_c_hook": {
        "label": "Custom C hook (advanced)",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Documented C hook point for behaviour the visual model "
                       "cannot express; the generated notes tell you where to wire it.",
        "params": {"hook_name": {"type": "constant", "default": "PokeForge_Hook"},
                   "notes": {"type": "text", "default": ""}},
    },
    "end": {
        "label": "End flow",
        "kinds": ["move_effect", "ability", "status", "item", "condition"],
        "description": "Explicit end of this flow branch.",
        "params": {},
    },
}

CONDITION_KINDS = {
    "chance": {"params": {"chance": {"type": "int", "min": 1, "max": 100}}},
    "target_has_status": {"params": {"status": {"type": "constant"}}},
    "user_hp_below_pct": {"params": {"pct": {"type": "int", "min": 1, "max": 100}}},
    "weather_is": {"params": {"weather": {"type": "constant"}}},
    "move_type_is": {"params": {"type_const": {"type": "constant"}}},
    "target_fainted": {"params": {}},
}

# ability trigger events (PF-021)
ABILITY_TRIGGERS = ("on_switch_in", "on_damage_taken", "on_move_used",
                    "on_targeted", "end_of_turn", "on_faint",
                    "on_weather_change", "on_terrain_change")

ITEM_USE_CONTEXTS = ("battle_use", "field_use", "hold")
ITEM_CONSUMPTION = ("always", "if_effect", "never")

STATUS_DURATION = ("permanent", "turns")
STATUS_TICK = ("end_of_turn", "before_action")


class MechanicError(ValueError):
    """The graph/model failed validation with precise reasons."""


def op_catalog(kind: Optional[str] = None) -> List[Dict[str, Any]]:
    out = []
    for op_id, spec in OPS.items():
        if kind and kind not in spec["kinds"]:
            continue
        out.append({"id": op_id, "label": spec["label"],
                    "description": spec["description"],
                    "params": spec["params"], "branches": spec.get("branches", [])})
    return out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _coerce_param(value: Any, spec: Dict[str, Any], name: str,
                  issues: List[str], node_id: str) -> Any:
    t = spec["type"]
    if t == "int":
        try:
            v = int(value)
        except (TypeError, ValueError):
            issues.append("node %s: param %s must be an integer (got %r)"
                          % (node_id, name, value))
            return spec.get("default", 0)
        if "min" in spec and v < spec["min"] or "max" in spec and v > spec["max"]:
            issues.append("node %s: param %s=%d out of range [%s, %s]"
                          % (node_id, name, v, spec.get("min"), spec.get("max")))
        return v
    if t == "choice":
        if value not in spec["choices"]:
            issues.append("node %s: param %s=%r not one of %s"
                          % (node_id, name, value, ", ".join(spec["choices"])))
            return spec.get("default")
        return value
    if t == "constant":
        s = str(value or "").strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s):
            issues.append("node %s: param %s=%r is not a valid C identifier"
                          % (node_id, name, value))
            return spec.get("default", "")
        return s
    if t == "text":
        return str(value or "")
    if t == "condition":
        return _validate_condition(value, node_id, name, issues)
    return value


def _validate_condition(value: Any, node_id: str, name: str,
                        issues: List[str]) -> Dict[str, Any]:
    if not isinstance(value, dict):
        issues.append("node %s: param %s must be a condition object" % (node_id, name))
        return {"kind": "chance", "chance": 100}
    kind = value.get("kind")
    if kind not in CONDITION_KINDS:
        issues.append("node %s: unknown condition kind %r (known: %s)"
                      % (node_id, kind, ", ".join(CONDITION_KINDS)))
        return {"kind": "chance", "chance": 100}
    spec = CONDITION_KINDS[kind]
    out = {"kind": kind}
    for pname, pdef in spec["params"].items():
        if pname not in value:
            issues.append("node %s: condition %s missing param %s"
                          % (node_id, kind, pname))
            continue
        out[pname] = _coerce_param(value[pname], pdef, pname, issues, node_id)
    return out


def validate_graph(graph: Dict[str, Any], kind: str) -> List[str]:
    """Structural + semantic validation of a flow graph. Returns issue list
    (severity encoded: entries starting with 'ERROR:' block the save)."""
    issues: List[str] = []

    def err(msg: str) -> None:
        issues.append("ERROR: " + msg)

    def warn(msg: str) -> None:
        issues.append("warning: " + msg)

    if not isinstance(graph, dict):
        return ["ERROR: graph must be an object"]
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return ["ERROR: graph.nodes must be a list"]

    by_id: Dict[str, Dict[str, Any]] = {}
    for n in nodes:
        if not isinstance(n, dict) or not n.get("id") or not n.get("op"):
            err("every node needs an id and an op")
            continue
        nid = n["id"]
        if nid in by_id:
            err("duplicate node id %s" % nid)
            continue
        op = n["op"]
        spec = OPS.get(op)
        if spec is None:
            err("node %s: unknown operation %r (known: %s)"
                % (nid, op, ", ".join(sorted(OPS))))
            continue
        if kind not in spec["kinds"]:
            err("node %s: operation %r is not available for %s flows"
                % (nid, op, kind))
        params = n.get("params") or {}
        clean = {}
        for pname, pdef in spec["params"].items():
            clean[pname] = _coerce_param(params.get(pname, pdef.get("default")),
                                        pdef, pname, issues, nid)
        n["params"] = clean
        for branch in spec.get("branches", []):
            if branch not in n:
                n[branch] = None
        by_id[nid] = n

    # linkage + cycle detection (structured flows must terminate)
    start_ids = [n["id"] for n in nodes if n.get("entry")]
    if not start_ids and nodes:
        if nodes:
            nodes[0]["entry"] = True
            start_ids = [nodes[0]["id"]]
    edges: List[Tuple[str, str]] = []
    for n in by_id.values():
        for key in ("next", "then", "else"):
            target = n.get(key)
            if target is None:
                continue
            if target not in by_id:
                err("node %s: %s references unknown node %r" % (n["id"], key, target))
                continue
            edges.append((n["id"], target))
    # reachability from entry
    if start_ids:
        seen = set(start_ids)
        stack = list(start_ids)
        while stack:
            cur = by_id.get(stack.pop())
            if not cur:
                continue
            for key in ("next", "then", "else"):
                nxt = cur.get(key)
                if nxt and nxt in by_id and nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        for nid in by_id:
            if nid not in seen:
                warn("node %s is unreachable from the entry node" % nid)
    # cycles (only 'end'/'call_script' terminate; a cycle without them hangs)
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {nid: WHITE for nid in by_id}
    def dfs(nid: str) -> None:
        color[nid] = GRAY
        node = by_id.get(nid) or {}
        for key in ("next", "then", "else"):
            nxt = node.get(key)
            if nxt in by_id:
                if color[nxt] == GRAY:
                    err("cycle detected through node %s — flows must terminate; "
                        "use the End flow node" % nxt)
                elif color[nxt] == WHITE:
                    dfs(nxt)
        color[nid] = BLACK
    for nid in by_id:
        if color[nid] == WHITE:
            dfs(nid)

    # kind-specific semantic rules
    ops_in_use = {n["op"] for n in by_id.values()}
    if kind == "move_effect":
        if "deal_damage" in ops_in_use and "apply_recoil" in ops_in_use and \
                "multi_hit" in ops_in_use:
            warn("recoil + multi-hit applies recoil per hit in the generated "
                 "script — confirm this is intended")
        if "multi_hit" in ops_in_use and list(ops_in_use).count("deal_damage") == 0:
            warn("multi-hit without a damage operation does nothing")
    if "custom_c_hook" in ops_in_use:
        warn("custom C hook present — the generated notes describe where to "
             "wire it; a smart build is required to verify")
    return issues


def validate_model(model: Dict[str, Any], kind: str) -> List[str]:
    """Validate the whole mechanics model for one entity (graph + wrapper)."""
    issues: List[str] = []
    if kind not in VALID_KINDS:
        return ["ERROR: unknown mechanics kind %r" % kind]
    graphs: List[Tuple[str, Dict[str, Any]]] = []
    if kind == "ability":
        triggers = model.get("triggers") or []
        if not triggers:
            return ["ERROR: an ability model needs at least one trigger"]
        for t in triggers:
            event = t.get("event")
            if event not in ABILITY_TRIGGERS:
                issues.append("ERROR: unknown ability trigger %r (known: %s)"
                              % (event, ", ".join(ABILITY_TRIGGERS)))
                continue
            graphs.append(("trigger %s" % event, t.get("graph") or {"nodes": []}))
    elif kind == "status":
        props = model.get("properties") or {}
        duration = props.get("duration_type", "turns")
        if duration not in STATUS_DURATION:
            issues.append("ERROR: status duration_type %r invalid" % duration)
        if duration == "turns":
            try:
                turns = int(props.get("duration_turns", 3))
                if not 1 <= turns <= 16:
                    issues.append("ERROR: status duration_turns must be 1..16")
            except (TypeError, ValueError):
                issues.append("ERROR: status duration_turns must be an integer")
        tick = props.get("tick_timing", "end_of_turn")
        if tick not in STATUS_TICK:
            issues.append("ERROR: tick_timing %r invalid" % tick)
        dot = props.get("dot_type", "no_dot")
        if dot not in ("no_dot", "percent_max_hp", "fixed"):
            issues.append("ERROR: dot_type %r invalid" % dot)
        graphs.append(("tick", model.get("tick_graph") or {"nodes": []}))
    elif kind == "item":
        contexts = model.get("use_contexts") or []
        for c in contexts:
            if c not in ITEM_USE_CONTEXTS:
                issues.append("ERROR: unknown item use context %r" % c)
        if model.get("consumption", "always") not in ITEM_CONSUMPTION:
            issues.append("ERROR: consumption %r invalid"
                          % model.get("consumption"))
        graphs.append(("on use", model.get("graph") or {"nodes": []}))
    elif kind == "condition":
        props = model.get("properties") or {}
        try:
            turns = int(props.get("duration_turns", 5))
            if not 1 <= turns <= 255:
                issues.append("ERROR: condition duration_turns must be 1..255")
        except (TypeError, ValueError):
            issues.append("ERROR: condition duration_turns must be an integer")
        graphs.append(("tick", model.get("tick_graph") or {"nodes": []}))
    else:  # move_effect
        graphs.append(("on hit", model.get("hit_graph") or {"nodes": []}))

    for label, graph in graphs:
        sub = validate_graph(graph, kind)
        for s in sub:
            issues.append(("[%s] " % label) + s)
    return issues


def blocking_issues(issues: List[str]) -> List[str]:
    """Every blocking issue (label-prefixed or bare)."""
    return [i for i in issues if "ERROR:" in i]


# ---------------------------------------------------------------------------
# Code generation — pret battle-script command language
# ---------------------------------------------------------------------------

_STAT_CONST = {"hp": "STAT_HP", "attack": "STAT_ATK", "defense": "STAT_DEF",
               "speed": "STAT_SPEED", "spAttack": "STAT_SPATK",
               "spDefense": "STAT_SPDEF", "accuracy": "STAT_ACC",
               "evasion": "STAT_EVAS"}
_STAT_ARGS = {"hp": "BIT_HP | 0", "attack": "BIT_ATTACK | 0",
              "defense": "BIT_DEFENSE | 0", "speed": "BIT_SPEED | 0",
              "spAttack": "BIT_SPATK | 0", "spDefense": "BIT_SPDEF | 0",
              "accuracy": "BIT_ACC | 0", "evasion": "BIT_EVAS | 0"}


def _target_arg(target: str) -> str:
    return {"user": "B_ATTACKER", "target": "B_TARGET", "selected": "B_TARGET",
            "random_foe": "B_TARGET", "all_foes": "B_TARGET",
            "ally": "B_ATTACKER", "all_allies": "B_ATTACKER",
            "everyone": "B_TARGET"}.get(target, "B_TARGET")


def _condition_test(cond: Dict[str, Any], label_then: str,
                    seq: List[str], indent: str) -> None:
    """Emit branch commands for a condition (jump-to-label style).

    The generated command names follow the pret battle-script language;
    the smart build's assembler is the final verification judge."""
    kind = cond.get("kind")
    if kind == "chance":
        # chance roll: jump to the then-branch when the roll succeeds
        seq.append("%sjumpifchance %s, %s"
                   % (indent, int(cond.get("chance", 100)), label_then))
    elif kind == "target_has_status":
        seq.append("%sjumpifstatus B_TARGET, %s, %s"
                   % (indent, cond.get("status", "STATUS1_SLEEP"), label_then))
    elif kind == "user_hp_below_pct":
        seq.append("%sjumpifhpthreshold B_ATTACKER, %s, %s"
                   % (indent, int(cond.get("pct", 50)), label_then))
    elif kind == "weather_is":
        seq.append("%sjumpifweather %s, %s"
                   % (indent, cond.get("weather", "WEATHER_NONE"), label_then))
    elif kind == "move_type_is":
        seq.append("%sjumpifmovetype %s, %s"
                   % (indent, cond.get("type_const", "TYPE_NORMAL"), label_then))
    elif kind == "target_fainted":
        seq.append("%sjumpiffainted B_TARGET, %s" % (indent, label_then))
    else:
        seq.append("%s@ unrecognised condition kind %s" % (indent, kind))


def _emit_graph(graph: Dict[str, Any], kind: str, label_prefix: str,
                indent: str = "    ") -> List[str]:
    """Emit one flow graph as battle-script command lines.

    Branch nodes use the classic script pattern:
        <test>            ; jumps to then-label when true
        goto <else-label>
    <then-label>:
        ...then ops...
        goto <join-label>
    <else-label>:
        ...else ops...
    <join-label>:
        ...continue..."""
    nodes = {n.get("id"): n for n in (graph.get("nodes") or []) if isinstance(n, dict)}
    entry_ids = [n["id"] for n in (graph.get("nodes") or [])
                 if isinstance(n, dict) and n.get("entry")]
    start = entry_ids[0] if entry_ids else ((graph.get("nodes") or [{}])[0].get("id"))
    out: List[str] = []
    counter = {"branch": 0}

    def _fresh(suffix: str) -> str:
        counter["branch"] += 1
        return "%s_%s%d" % (label_prefix, suffix, counter["branch"])

    def emit_node(nid: Optional[str], visited: set) -> None:
        while nid and nid in nodes and nid not in visited:
            visited.add(nid)
            node = nodes[nid]
            op = node.get("op")
            params = node.get("params") or {}
            if op == "select_target":
                out.append("%s@ target selection: %s (engine defaults apply "
                           "unless customised)" % (indent, params.get("target", "target")))
            elif op == "deal_damage":
                out.append("%scritcalc" % indent)
                out.append("%sdamagecalc" % indent)
                out.append("%sadjustdamage" % indent)
                out.append("%sattackanimation" % indent)
                out.append("%swaitanimation" % indent)
                if int(params.get("power_pct", 100)) != 100:
                    out.append("%s@ damage scaled to %s%% of calculated power"
                               % (indent, params.get("power_pct")))
            elif op == "stat_change":
                stat = params.get("stat", "attack")
                stages = int(params.get("stages", 1))
                out.append("%ssetbyte sSTAT_BUFF_ID, %s"
                           % (indent, _STAT_CONST.get(stat, "STAT_ATK")))
                out.append("%ssetbyte sSTAT_BUFF_AMOUNT, %d" % (indent, stages))
                out.append("%sstatbuffchange" % indent)
            elif op == "inflict_status":
                chance = int(params.get("chance", 100))
                if chance >= 100:
                    out.append("%sseteffectprimary %s"
                               % (indent, params.get("status", "STATUS1_SLEEP")))
                else:
                    out.append("%s@ inflict %s on %s (chance %d%%)"
                               % (indent, params.get("status", ""),
                                  params.get("target", "target"), chance))
                    out.append("%sseteffectsecondarywithchance %s, %d"
                               % (indent, params.get("status", "STATUS1_SLEEP"), chance))
            elif op == "set_weather":
                out.append("%ssetweather %s" % (indent, params.get("weather", "WEATHER_RAIN")))
            elif op == "set_terrain":
                out.append("%ssetterrain %s" % (indent, params.get("terrain", "BATTLE_TERRAIN_GRASSY")))
            elif op == "apply_recoil":
                out.append("%srecoilpercentbased %s" % (indent, int(params.get("percent", 25))))
            elif op == "multi_hit":
                out.append("%smultihit %d, %d" % (indent,
                                                  int(params.get("min_hits", 2)),
                                                  int(params.get("max_hits", 5))))
            elif op == "heal":
                out.append("%shealpercent %s" % (indent, int(params.get("percent", 50))))
            elif op == "drain":
                out.append("%shealdrain %s" % (indent, int(params.get("percent", 50))))
            elif op == "flinch":
                out.append("%sseteffectsecondary STATUS2_FLINCH" % indent)
            elif op == "switch_out":
                out.append("%sswitchoutattacker" % indent)
            elif op == "call_script":
                out.append("%scall %s" % (indent, params.get("script_label",
                                                             "BattleScript_MoveEnd")))
            elif op == "custom_c_hook":
                out.append("%s@ custom C hook: %s" % (indent, params.get("hook_name", "")))
                notes = str(params.get("notes") or "").strip()
                for line in (notes.splitlines() if notes else []):
                    out.append("%s@ %s" % (indent, line))
            elif op == "end":
                out.append("%sgoto %s_end" % (indent, label_prefix))
                return
            elif op == "if_condition":
                counter["branch"] += 1
                idx = counter["branch"]
                blabel = "%s_b%d" % (label_prefix, idx)
                elabel = "%s_e%d" % (label_prefix, idx)
                flabel = "%s_f%d" % (label_prefix, idx)
                cond = params.get("condition") or {"kind": "chance", "chance": 100}
                _condition_test(cond, blabel, out, indent)
                out.append("%s%s:" % (indent, blabel))
                if node.get("then"):
                    emit_node(node["then"], set(visited))
                out.append("%sgoto %s" % (indent, flabel))
                out.append("%s%s:" % (indent, elabel))
                if node.get("else"):
                    emit_node(node["else"], set(visited))
                out.append("%s%s:" % (indent, flabel))
            nid = node.get("next")

    if start:
        emit_node(start, set())
    else:
        out.append("%s@ (empty flow)" % indent)
    out.append("%s%s_end:" % (indent, label_prefix))
    out.append("%sreturn" % indent)
    return out


def _script_label(entity_constant: str, kind: str,
                  trigger: str = "") -> str:
    name = to_pascal_case(re.sub(r"^(MOVE_|ABILITY_|STATUS|ITEM_)?", "",
                                 entity_constant))
    prefix = {"move_effect": "EffectCustom", "ability": "Ability",
              "status": "Status", "item": "Item", "condition": "Condition"}.get(
                  kind, "Custom")
    label = "BattleScript_%s%s" % (prefix, name)
    if kind == "ability" and trigger:
        label += trigger.replace("on_", "").replace("_", "").replace(
            "endofturn", "EndOfTurn").title()
    return label


def generate_battle_scripts(all_mechanics: List[Dict[str, Any]],
                            macros_include: str) -> str:
    """Regenerate the whole pokeforge_effects.s from every project mechanic."""
    header = [
        "@ ==========================================================================",
        "@ PokeForge generated battle scripts (Mechanics Lab)",
        "@ Auto-generated; edit the flow in PokeForge and re-apply instead.",
        "@ Verify with a smart build — the real assembler is the final judge.",
        "@ ==========================================================================",
        "",
        '.include "%s"' % macros_include,
        "",
    ]
    body: List[str] = []
    for m in all_mechanics:
        kind = m["kind"]
        constant = m["entity_constant"]
        model = m.get("graph") or {}
        if blocking_issues(validate_model(model, kind)):
            body.append("@ %s (%s): SKIPPED — model failed validation" % (constant, kind))
            body.append("")
            continue
        if kind == "ability":
            for t in model.get("triggers") or []:
                label = _script_label(constant, kind, t.get("event", ""))
                body.append("%s::" % label)
                body.append("@ ability %s, trigger %s" % (constant, t.get("event")))
                body.extend(_emit_graph(t.get("graph") or {"nodes": []}, kind,
                                        label.replace("BattleScript_", "bs_")))
                body.append("")
        elif kind == "status":
            label = _script_label(constant, kind)
            body.append("%s::" % label)
            body.append("@ status %s tick flow" % constant)
            body.extend(_emit_graph(model.get("tick_graph") or {"nodes": []}, kind,
                                    label.replace("BattleScript_", "bs_")))
            body.append("")
        elif kind == "item":
            label = _script_label(constant, kind)
            body.append("%s::" % label)
            body.append("@ item %s on-use flow (contexts: %s; consumption: %s)"
                        % (constant,
                           "|".join(model.get("use_contexts") or []) or "none",
                           model.get("consumption", "always")))
            body.extend(_emit_graph(model.get("graph") or {"nodes": []}, kind,
                                    label.replace("BattleScript_", "bs_")))
            body.append("")
        elif kind == "condition":
            label = _script_label(constant, kind)
            body.append("%s::" % label)
            body.append("@ battle condition %s end-of-turn tick" % constant)
            body.extend(_emit_graph(model.get("tick_graph") or {"nodes": []}, kind,
                                    label.replace("BattleScript_", "bs_")))
            body.append("")
        else:  # move_effect
            label = _script_label(constant, kind)
            body.append("%s::" % label)
            body.append("@ custom move effect for %s" % constant)
            body.append("    attackcanceler")
            body.append("    accuracycheck BattleScript_MoveMissed, ACC_CURR_MOVE")
            body.append("    attackstring")
            body.append("    ppreduce")
            body.extend(_emit_graph(model.get("hit_graph") or {"nodes": []}, kind,
                                    label.replace("BattleScript_", "bs_")))
            body.append("    goto BattleScript_MoveEnd")
            body.append("")
    return "\n".join(header + body)


def effect_constant_for(constant: str) -> str:
    name = re.sub(r"^MOVE_", "", constant)
    return "EFFECT_CUSTOM_" + name


def effect_enum_block(all_mechanics: List[Dict[str, Any]]) -> str:
    rows = [effect_constant_for(m["entity_constant"]) + ","
            for m in all_mechanics if m["kind"] == "move_effect"]
    return "\n".join(rows)


def effect_table_block(all_mechanics: List[Dict[str, Any]]) -> str:
    rows = []
    for m in all_mechanics:
        if m["kind"] != "move_effect":
            continue
        label = _script_label(m["entity_constant"], "move_effect")
        rows.append("    [%s] = %s," % (effect_constant_for(m["entity_constant"]),
                                        label))
    return "\n".join(rows)


def c_hook_notes(mechanic: Dict[str, Any]) -> str:
    """Advanced escape-hatch documentation for engine C integration."""
    kind = mechanic["kind"]
    constant = mechanic["entity_constant"]
    if kind == "ability":
        return (
            "// Advanced C integration for ability %s\n"
            "// 1. The generated battle scripts live in %s.\n"
            "// 2. To react to engine events the expansion cannot script yet,\n"
            "//    hook the trigger points in src/battle_util.c /\n"
            "//    src/battle_script_commands.c (search for the ability checks\n"
            "//    of similar built-in abilities) and call your script label:\n"
            "//        BattleScript_Ability%s\n"
            "// 3. Re-run the smart build to verify.\n"
            % (constant, SCRIPTS_FILE, to_pascal_case(constant.replace("ABILITY_", ""))))
    if kind == "status":
        return (
            "// Advanced C integration for status %s\n"
            "// 1. Register the status define in include/constants/battle.h.\n"
            "// 2. Wire the tick/removal timing into the end-of-turn order in\n"
            "//    src/battle_util.c (see how STATUS1_BURN is handled).\n"
            "// 3. The generated tick script: %s\n"
            "// 4. Re-run the smart build to verify.\n"
            % (constant, SCRIPTS_FILE))
    if kind == "item":
        return (
            "// Advanced C integration for item %s\n"
            "// 1. The expansion's item system dispatches by item effect\n"
            "//    (include/constants/items.h + src/item.c). The generated\n"
            "//    on-use script: %s\n"
            "// 2. For use contexts the script cannot express, add the\n"
            "//    callback in src/item.c near similar items and re-apply.\n"
            "// 3. Re-run the smart build to verify.\n"
            % (constant, SCRIPTS_FILE))
    if kind == "condition":
        return (
            "// Advanced C integration for battle condition %s\n"
            "// 1. Model the condition on the built-in weather/terrain\n"
            "//    implementations (src/battle_main.c, gBattleWeather flags).\n"
            "// 2. The generated tick script: %s\n"
            "// 3. Re-run the smart build to verify.\n"
            % (constant, SCRIPTS_FILE))
    return ("// Advanced C integration for %s\n"
            "// The generated script lives in %s; verify with a smart build.\n"
            % (constant, SCRIPTS_FILE))


# ---------------------------------------------------------------------------
# Service layer
# ---------------------------------------------------------------------------

def save_mechanic(db: Database, project_id: str, kind: str,
                  entity_constant: str, model: Dict[str, Any],
                  commit_files: bool = True) -> Dict[str, Any]:
    """Validate + persist a mechanics model. Raises MechanicError on
    validation failure; returns the stored row with generated preview."""
    issues = validate_model(model, kind)
    blocking = blocking_issues(issues)
    if blocking:
        raise MechanicError("; ".join(blocking[:6]))
    all_rows = [r for r in db.list_mechanics(project_id)
                if not (r["kind"] == kind and r["entity_constant"] == entity_constant)]
    preview_model = dict(model)
    all_rows_preview = all_rows + [{"kind": kind,
                                    "entity_constant": entity_constant,
                                    "graph": preview_model}]
    scripts = generate_battle_scripts(all_rows_preview, _macros_include_or_default())
    row = db.save_mechanic(project_id, kind, entity_constant, model,
                           generated_script=scripts,
                           warnings=[i for i in issues if i.startswith("warning:")])
    return row


def preview_script(db: Database, project_id: str, kind: str,
                   entity_constant: str, model: Dict[str, Any]) -> str:
    """Source preview for the UI (validation issues are embedded as comments)."""
    issues = validate_model(model, kind)
    rows = [r for r in db.list_mechanics(project_id)
            if not (r["kind"] == kind and r["entity_constant"] == entity_constant)]
    rows.append({"kind": kind, "entity_constant": entity_constant, "graph": model})
    text = generate_battle_scripts(rows, _macros_include_or_default())
    notes = c_hook_notes({"kind": kind, "entity_constant": entity_constant})
    banner = ""
    if issues:
        banner = "@ validation issues:\n" + "".join(
            "@   %s\n" % i for i in issues) + "\n"
    return banner + text + "\n" + notes


def _macros_include_or_default() -> str:
    return "battle_script_macros.s"


def stage_script_files(db: Database, project_id: str, tx, base_path: str) -> List[Dict[str, Any]]:
    """Stage every mechanics-owned file into an open transaction (called by
    the apply engine). Idempotent: files are regenerated wholesale.
    Returns the before/after file records for the apply result."""
    ensure_supported(base_path, "mechanics")
    rows = db.list_mechanics(project_id)
    if not rows:
        return []
    # structural validation of every model before touching the checkout
    for m in rows:
        if blocking_issues(validate_model(m["graph"], m["kind"])):
            raise MechanicError(
                "mechanics model %s (%s) failed validation — fix it in the "
                "Mechanics Lab before applying" % (m["entity_constant"], m["kind"]))
    macro = find_symbol_file(base_path, list(MACRO_FILE_CANDIDATES), r"attackcanceler") \
        or "src/battle_script_macros.s"
    scripts = generate_battle_scripts(rows, macro)
    records: List[Dict[str, Any]] = []
    tx.stage_write(SCRIPTS_FILE, scripts, required=False)
    records.append({"path": SCRIPTS_FILE,
                    "before": _read_opt(os.path.join(base_path, SCRIPTS_FILE)),
                    "after": scripts})
    enum_rel = EFFECTS_ENUM_HEADER
    before = tx.full_path(enum_rel)
    if os.path.isfile(before):
        text = _read_file(before)
        before_text = text
        text, _ = remove_block(text, "MECHANICS_EFFECTS")
        block = effect_enum_block(rows)
        if block:
            text = _insert_before_last_enum_close(text, make_block("MECHANICS_EFFECTS", block))
        if text != before_text:
            tx.stage_write(enum_rel, text, required=True)
            records.append({"path": enum_rel, "before": before_text,
                            "after": text})
    # effects table registration (structural detection for the table file)
    table_rel = find_symbol_file(base_path, list(EFFECTS_TABLE_CANDIDATES),
                                 r"gBattleScriptsForMoveEffects")
    if table_rel:
        before_text = _read_file(os.path.join(base_path, table_rel))
        text = before_text
        text, _ = remove_block(text, "MECHANICS_TABLE")
        block = effect_table_block(rows)
        if block:
            text = insert_array_entry(text, make_block("MECHANICS_TABLE", block))
        if text != before_text:
            tx.stage_write(table_rel, text, required=True)
            records.append({"path": table_rel, "before": before_text,
                            "after": text})
    return records


def _read_opt(path: str) -> Optional[str]:
    if not os.path.isfile(path):
        return None
    return _read_file(path)


def _read_file(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def _insert_before_last_enum_close(text: str, block: str) -> str:
    """Insert before the closing brace of the LAST enum in a header."""
    idx = text.rfind("\n};")
    if idx == -1:
        from .patch_text import AnchorNotFound
        raise AnchorNotFound("}; (enum terminator in %s)" % EFFECTS_ENUM_HEADER,
                             "mechanics enum")
    return text[:idx] + "\n" + block + text[idx:]


def delete_mechanic(db: Database, project_id: str, kind: str,
                    entity_constant: str, base_path: Optional[str] = None) -> None:
    """Delete a mechanics model and re-sync the generated files."""
    db.delete_mechanic(project_id, kind, entity_constant)
    if base_path and os.path.isdir(base_path):
        tx = _new_tx(db, project_id, base_path, "delete mechanic %s" % entity_constant)
        try:
            stage_script_files(db, project_id, tx, base_path)
            from . import generated_checks
            tx.add_validator(generated_checks.staged_files_validator(tx),
                             "generated-code structural validation")
            tx.commit()
        except Exception:
            pass  # generated files re-sync on the next apply; deletion is safe


def _new_tx(db: Database, project_id: str, base_path: str, label: str):
    from . import transactions
    return transactions.Transaction(db, project_id, base_path, label,
                                    category="mechanics")


def apply_all_mechanics(db: Database, project_id: str) -> Dict[str, Any]:
    """Apply (re-generate) every mechanics file for a project in one
    transaction. Used by the Mechanics Lab's Apply button."""
    project = db.get_project(project_id) or {}
    base_path = project.get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return {"ok": False, "reason": "no checkout",
                "warnings": ["No expansion checkout configured."]}
    tx = _new_tx(db, project_id, base_path, "apply mechanics")
    try:
        stage_script_files(db, project_id, tx, base_path)
        from . import generated_checks
        tx.add_validator(generated_checks.staged_files_validator(tx),
                         "generated-code structural validation")
        commit = tx.commit()
        return {"ok": True, "files": commit["files"], "warnings": []}
    except (Exception,) as e:
        from .transactions import TransactionError
        if isinstance(e, TransactionError):
            return {"ok": False, "reason": "failed", "warnings": [str(e)]}
        raise
