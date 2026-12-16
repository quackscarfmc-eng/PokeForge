# PokeForge — project dependency explorer (PF-029)
#
# Builds the reference graph between a project's entities (and the
# checkout constants they lean on) so creators can see what depends on
# what BEFORE deleting or renaming anything:
#
#   species  -> learnset moves, evolution targets, abilities, types,
#               encounters, trainer parties, forms
#   moves    -> species learnsets, trainer parties, types, TM items
#   items    -> encounters (held items), trainer parties, form triggers
#   trainers -> species / moves / items in parties
#   mechanics graphs -> every constant they reference
#
# Reports:
#   dangling()   references pointing at constants that do not exist
#                (project + checkout combined)
#   orphans()    entities nothing points at (safe-to-delete candidates)
#   graph()      edges {source, source_kind, target, target_kind, via}

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from . import map_index

# checkout-defined constants (see build_repair._checkout_constants for the
# caching variant); kept local so the explorer has no repair dependencies
_SOURCES = {
    "SPECIES": "include/constants/species.h",
    "MOVE": "include/constants/moves.h",
    "ABILITY": "include/constants/abilities.h",
    "ITEM": "include/constants/items.h",
    "TYPE": "include/constants/pokemon.h",
}


def checkout_constants(base_path: Optional[str]) -> Dict[str, Set[str]]:
    out: Dict[str, Set[str]] = {}
    if not base_path:
        return out
    import os
    for prefix, rel in _SOURCES.items():
        full = os.path.join(base_path, rel)
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            out[prefix] = set()
            continue
        out[prefix] = set(re.findall(r"\b%s_[A-Z0-9_]+\b" % prefix, text))
    return out


def _project_constants(db, project_id: str) -> Dict[str, Set[str]]:
    out = {
        "SPECIES": set(), "MOVE": set(), "ABILITY": set(),
        "ITEM": set(), "TYPE": set(),
    }
    for kind, prefix in (("species", "SPECIES"), ("moves", "MOVE"),
                         ("abilities", "ABILITY"), ("items", "ITEM"),
                         ("types", "TYPE")):
        out[prefix] = {r["constant_name"]
                       for r in db.list_entities(kind, project_id)}
    return out


def graph(db, project_id: str, base_path: Optional[str] = None) -> List[Dict[str, str]]:
    """Every reference edge in the project."""
    edges: List[Dict[str, str]] = []

    def edge(src, src_kind, target, target_kind, via):
        if target:
            edges.append({"source": src, "source_kind": src_kind,
                          "target": target, "target_kind": target_kind,
                          "via": via})

    for s in db.list_entities("species", project_id):
        src = s["constant_name"]
        for m in s.get("learnset_moves") or []:
            edge(src, "species", m.get("move_constant"), "moves", "learnset")
        for e in s.get("evolutions") or []:
            edge(src, "species", e.get("target_species"), "species", "evolution")
        for t in s.get("types") or []:
            edge(src, "species", t, "types", "typing")
        for a in s.get("abilities") or []:
            edge(src, "species", a, "abilities", "ability slot")
        edge(src, "species", s.get("cry_id"), "checkout", "cry")
    for mv in db.list_entities("moves", project_id):
        src = mv["constant_name"]
        edge(src, "moves", mv.get("type"), "types", "move type")
        if mv.get("effect") and mv["effect"].startswith("EFFECT_CUSTOM_"):
            edge(src, "moves", src, "mechanics", "custom effect")
    for it in db.list_entities("items", project_id):
        src = it["constant_name"]
        if it.get("tm_move_constant"):
            edge(src, "items", it["tm_move_constant"], "moves", "TM")
    for en in db.list_entities("encounters", project_id):
        src = "encounter %s/%s" % (en.get("map_label"), en.get("method"))
        edge(src, "encounters", en.get("species_constant"), "species", "wild slot")
        edge(src, "encounters", en.get("held_item_constant"), "items", "held item")
        edge(src, "encounters", en.get("map_label"), "maps", "map")
    for tr in db.list_entities("trainers", project_id):
        src = "trainer %s" % (tr.get("trainer_name") or tr["id"])
        for m in tr.get("party") or []:
            edge(src, "trainers", m.get("species_constant"), "species", "party")
            edge(src, "trainers", m.get("held_item_constant"), "items", "party item")
            edge(src, "trainers", m.get("ability_constant"), "abilities", "party ability")
            for mv in m.get("moves") or []:
                edge(src, "trainers", mv, "moves", "party moves")
    for f in db.list_forms(project_id):
        edge("form %s" % f["constant"], "forms", f.get("species_constant"),
             "species", "base species")
        edge("form %s" % f["constant"], "forms", f.get("trigger_item"),
             "items", "trigger item")
    for m in db.list_mechanics(project_id):
        blob = str(m.get("graph"))
        for const in re.findall(r"\b(?:SPECIES|MOVE|ABILITY|ITEM|TYPE|STATUS1)_[A-Z0-9_]+\b",
                                blob):
            edge("mechanics %s" % m["entity_constant"], "mechanics", const,
                 "checkout", "op param")
    return edges


def _known(db, project_id: str, base_path: Optional[str]) -> Dict[str, Set[str]]:
    known = _project_constants(db, project_id)
    checkout = checkout_constants(base_path)
    for prefix, consts in checkout.items():
        known[prefix] = known.get(prefix, set()) | consts
    # a species referenced by another project species (evolution) is a valid
    # target too — covered by SPECIES project set already
    return known


def dangling(db, project_id: str, base_path: Optional[str] = None) -> List[Dict[str, str]]:
    """References to constants that exist neither in the project nor the
    checkout — the #1 cause of gcc 'undeclared identifier' build errors."""
    known = _known(db, project_id, base_path)
    out: List[Dict[str, str]] = []

    def prefix_of(constant: str) -> str:
        for prefix in ("SPECIES", "MOVE", "ABILITY", "ITEM", "TYPE"):
            if (constant or "").startswith(prefix + "_"):
                return prefix
        return ""

    def check(src, src_kind, target, via):
        if not target:
            return
        p = prefix_of(target)
        if p and target not in known.get(p, set()):
            out.append({"source": src, "source_kind": src_kind,
                        "target": target, "via": via,
                        "problem": "%s does not exist in this project or the "
                                   "checkout" % target})

    for e in graph(db, project_id, base_path):
        if e["target_kind"] in ("checkout", "moves", "species", "types",
                                "abilities", "items"):
            check(e["source"], e["source_kind"], e["target"], e["via"])
    return out


def orphans(db, project_id: str) -> List[Dict[str, Any]]:
    """Entities nothing references (deleting them cannot break anything)."""
    referenced: Dict[str, Set[str]] = {"species": set(), "moves": set(),
                                       "items": set(), "abilities": set(),
                                       "types": set()}
    for e in graph(db, project_id):
        if e["target_kind"] in referenced:
            referenced[e["target_kind"]].add(e["target"])
    out: List[Dict[str, Any]] = []
    for kind in ("species", "moves", "items", "abilities", "types"):
        for row in db.list_entities(kind, project_id):
            c = row["constant_name"]
            if c not in referenced[kind]:
                out.append({"kind": kind, "constant": c,
                            "name": row.get("species_name")
                            or row.get("name") or c})
    return out


def summary(db, project_id: str, base_path: Optional[str] = None) -> Dict[str, Any]:
    edges = graph(db, project_id, base_path)
    return {
        "edges": len(edges),
        "dangling": dangling(db, project_id, base_path),
        "orphans": orphans(db, project_id),
    }
