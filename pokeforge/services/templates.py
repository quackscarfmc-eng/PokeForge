# PokeForge — project templates (roadmap F4.1)
#
# Starter packs for the new-project wizard: each template seeds a content
# skeleton (species / moves / trainers / encounters) that is complete enough
# to compile and demonstrate the editors, so a new project "builds and boots
# on first try" after the smart build.

from __future__ import annotations

from typing import Any, Dict

from ..db import Database

TEMPLATES = {
    "Empty project": {
        "description": "No content - start from scratch.",
    },
    "Starter pack": {
        "description": "One starter species with a signature move, ability, "
                       "held item and two Route 101 encounters.",
    },
    "Battle tower pack": {
        "description": "Two trainers with ready parties of existing species "
                       "for instant battle testing.",
    },
}


def apply_template(db: Database, project_id: str, template: str) -> Dict[str, Any]:
    """Seed a template's content skeleton. Returns a summary dict."""
    if template not in TEMPLATES:
        raise ValueError("unknown template: %s" % template)
    if template == "Empty project":
        return {"template": template, "created": []}

    created: list = []
    if template == "Starter pack":
        ability = db.create_entity("abilities", project_id, {
            "constant_name": "ABILITY_LEAF_GUARD_PLUS", "ability_id":
                db.next_id_for("abilities", project_id),
            "name": "Leaf Guard Plus", "description":
                "Boosts grass moves by 30% when the holder is at full HP.",
            "effect_flags": [],
        })
        created.append(ability["constant_name"])

        move = db.create_entity("moves", project_id, {
            "constant_name": "MOVE_BLOOM_BURST",
            "move_id": db.next_id_for("moves", project_id),
            "name": "Bloom Burst", "description":
                "A burst of flower energy that may lower the target's Sp. Def.",
            "effect": "EFFECT_HIT",
            "power": 90, "type": "TYPE_GRASS", "category": "DAMAGE_CATEGORY_SPECIAL",
            "target": "TARGET_SELECTED", "pp": 15, "accuracy": 95,
            "priority": 0, "crit_stage": 0, "flags": [],
        })
        created.append(move["constant_name"])

        item = db.create_entity("items", project_id, {
            "constant_name": "ITEM_BLOOM_SEED",
            "item_id": db.next_id_for("items", project_id),
            "name": "Bloom Seed", "description":
                "A seed that powers up grass moves.",
            "pocket": "POCKET_ITEMS", "price": 500,
            "effect": "ITEM_EFFECT_NONE", "hold_effect": "HOLD_EFFECT_NONE",
            "fling_power": 30, "importance": 0,
            "category": "ITEM_CATEGORY_ITEMS", "is_tm": False,
        })
        created.append(item["constant_name"])

        sid = db.next_id_for("species", project_id)
        species = db.create_entity("species", project_id, {
            "constant_name": "SPRIGLING", "species_id": sid,
            "species_name": "Sprigling", "types": ["TYPE_GRASS"],
            "abilities": [ability["constant_name"]],
            "base_hp": 55, "base_attack": 50, "base_defense": 55,
            "base_speed": 60, "base_sp_attack": 75, "base_sp_defense": 65,
            "catch_rate": 45, "exp_yield": 64, "gender_ratio": 127,
            "growth_rate": "GROWTH_MEDIUM_FAST", "egg_groups": ["EGG_GROUP_GRASS"],
            "body_color": "BODY_COLOR_GREEN",
            "learnset_moves": [
                {"level": 1, "move_constant": "MOVE_TACKLE"},
                {"level": 1, "move_constant": "MOVE_GROWL"},
                {"level": 7, "move_constant": move["constant_name"]},
            ],
            "evolutions": [],
        })
        created.append(species["constant_name"])

        for sp, mn, mx in (("SPECIES_WURMPLE", 2, 4), (species["constant_name"], 3, 5)):
            db.create_entity("encounters", project_id, {
                "map_label": "MAP_ROUTE101", "location": "Route 101",
                "method": "grass", "species_constant": sp,
                "min_level": mn, "max_level": mx, "encounter_rate": 20,
            })
        created.append("2 Route 101 encounters")

    elif template == "Battle tower pack":
        known = [r["constant_name"] for r in
                 db.list_entities("species", project_id)] or ["SPECIES_TREECKO"]
        trainers = [
            ("Tower Ace Victor", [
                {"species_constant": known[0], "level": 50, "iv": 12,
                 "moves": ["MOVE_TACKLE", "MOVE_GROWL"]},
                {"species_constant": known[-1], "level": 50, "iv": 12,
                 "moves": ["MOVE_TACKLE"]},
            ], ["AI_FLAG_CHECK_BAD_MOVE", "AI_FLAG_CHECK_VIABILITY"]),
            ("Tower Maven Iris", [
                {"species_constant": known[-1], "level": 55, "iv": 15,
                 "moves": ["MOVE_TACKLE"]},
            ], ["AI_FLAG_CHECK_BAD_MOVE", "AI_FLAG_TRY_TO_FAINT"]),
        ]
        for name, party, ai in trainers:
            t = db.create_entity("trainers", project_id, {
                "trainer_class": "PKMN_TRAINER", "trainer_name": name,
                "party": party, "party_size": len(party),
                "ai_flags": ai, "double_battle": False, "items": [],
            })
            created.append(t.get("constant_name") or name)
    return {"template": template, "created": created}
