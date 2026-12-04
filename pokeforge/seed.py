# PokeForge — demo data seeder (port of scripts/seed.ts)
# Creates the "Axolote Demo Hack" project with sample custom content:
# 1 type, 1 ability, 1 move, 1 item, 1 status, 2 Pokémon, 5 wild encounters
# and 2 trainers — all using constants and graphics that exist in the
# CURRENT pokeemerald-expansion, so the project compiles against a real
# checkout as soon as one is bound.
#
# When the shipped "Axolote Demo Hack" bundle is found on disk (a real
# pokeemerald-expansion checkout with the demo patches pre-applied), the
# seeder binds it as the project base and re-applies every patch, so the
# folder is the demo in its entirety: full expansion source + custom
# content + playable ROM, browsable in the file explorer.

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional

from .db import Database

DEMO_NAME = "Axolote Demo Hack"

# The demo bundle layout (extractable anywhere):
#   AxoloteDemoHack/
#     Axolote Demo Hack.gba   <- playable ROM
#     README.txt
#     base/                   <- full pokeemerald-expansion checkout (patched)
_DEMO_DIR_NAMES = ("AxoloteDemoHack", "Axolote Demo Hack", "axolote-demo-hack")


def _exe_dir() -> str:
    """Directory of the running binary / script (works for the Nuitka
    onefile build too: sys.argv[0] is the extracted executable)."""
    try:
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:
        return os.getcwd()


def demo_base_candidates() -> List[str]:
    """Every location the shipped demo bundle might live, best guess first."""
    home = os.path.expanduser("~")
    cands: List[str] = []
    env = os.environ.get("POKEFORGE_DEMO_BASE")
    if env:
        cands.append(env)
    cands.append(os.path.join(home, "PokeForge", "AxoloteDemoHack", "base"))
    for root in (_exe_dir(), os.path.dirname(_exe_dir()), os.getcwd()):
        for name in _DEMO_DIR_NAMES:
            cands.append(os.path.join(root, name, "base"))
    cands.append(os.path.join(home, "AxoloteDemoHack", "base"))
    # sandbox / development default
    cands.append("/home/z/my-project/workspace/AxoloteDemoHack/base")
    return cands


def find_demo_base(db: Optional[Database] = None) -> Optional[str]:
    """Locate the demo bundle's expansion checkout. Accepts either the
    checkout itself or the bundle folder that contains `base/`."""
    from .services import projects as project_mgr

    def check(path: str) -> Optional[str]:
        if not path:
            return None
        path = os.path.abspath(os.path.expanduser(path))
        if project_mgr.is_expansion_checkout(path):
            return path
        inner = os.path.join(path, "base")
        if project_mgr.is_expansion_checkout(inner):
            return inner
        return None

    # 1. an explicit override always wins
    for cand in demo_base_candidates():
        hit = check(cand)
        if hit:
            if db is not None:
                try:
                    db.set_setting("demo_base_path", hit)
                except Exception:
                    pass
            return hit
    # 2. a path remembered from an earlier run
    if db is not None:
        try:
            remembered = db.get_setting("demo_base_path")
        except Exception:
            remembered = None
        if remembered:
            hit = check(remembered)
            if hit:
                return hit
    return None


def seed_demo_project(db: Database, name: str = DEMO_NAME,
                      base_path: Optional[str] = None,
                      bind: bool = True) -> Dict[str, Any]:
    """Create the demo project.

    bind=True (default) auto-binds the shipped demo bundle when one can be
    found (the normal app flow); tests pass bind=False to stay isolated.
    base_path, when given, is bound verbatim.
    """
    # Wipe any previous demo project with the same name
    for p in db.list_projects():
        if p["name"] == name:
            db.delete_project(p["id"])

    bound_note = ""
    if base_path is not None:
        base = base_path or None
    elif bind:
        base = find_demo_base(db)
    else:
        base = None
    project = db.create_project(
        name=name,
        description="Sample project showcasing PokeForge's custom-content workflow. "
                    "A real pokeemerald-expansion checkout is bound as the base; "
                    "run the smart build to compile a playable ROM with Stelluxe "
                    "and Embrix available right in the starter towns.",
        base_path=None,
        expansion_version=None,
    )
    pid = project["id"]
    # Defaults match current expansion master (SPECIES_CUSTOM_START = 1572,
    # ...); these are re-synced from the real checkout when one is bound.
    db.update_project(pid, {
        "next_species_id": 1573, "next_move_id": 950, "next_type_id": 21,
        "next_ability_id": 321, "next_item_id": 875, "next_status_id": 9,
    })

    db.create_entity("types", pid, {
        "constant_name": "TYPE_COSMIC", "type_id": 21, "name": "Cosmic",
        "description": "A type from beyond the stars. Strong against Psychic and Dragon.",
        "color_hex": "#9333EA", "icon_emoji": None,
        "offensive_matrix": json.dumps({
            "TYPE_PSYCHIC": 2, "TYPE_DRAGON": 2, "TYPE_STEEL": 0.5, "TYPE_DARK": 0.5,
        }),
        "defensive_matrix": json.dumps({
            "TYPE_DARK": 2, "TYPE_GHOST": 2, "TYPE_PSYCHIC": 0.5, "TYPE_FAIRY": 0.5,
        }),
    })

    db.create_entity("abilities", pid, {
        "constant_name": "ABILITY_STARCALLER", "ability_id": 321, "name": "Starcaller",
        "description": "Boosts the power of Cosmic-type moves by 50%.",
        "effect_flags": json.dumps(["type_boost"]),
        "battle_script": None,
    })

    db.create_entity("moves", pid, {
        "constant_name": "MOVE_NEBULA_STRIKE", "move_id": 950, "name": "Nebula Strike",
        "description": "The user fires a beam of cosmic energy. May lower the target's Sp. Def.",
        "effect": "EFFECT_HIT", "power": 90, "type": "TYPE_COSMIC",
        "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
        "pp": 10, "accuracy": 100, "priority": 0, "crit_stage": 0,
        "flags": json.dumps([]),
        "additional_effects": json.dumps({
            "moveEffect": "MOVE_EFFECT_STAT_MINUS", "spDef": 1, "chance": 20,
        }),
        "battle_script": None,
    })

    db.create_entity("items", pid, {
        "constant_name": "ITEM_STARDUST_ORB", "item_id": 875, "name": "Stardust Orb",
        "description": "A glowing orb from beyond the stars. Collectors pay well for it.",
        "pocket": "POCKET_ITEMS", "price": 4000, "effect": "ITEM_USE_BAG_MENU",
        "hold_effect": "HOLD_EFFECT_NONE", "fling_power": 30, "importance": 0,
        "category": "ITEM_CATEGORY_ITEMS", "is_tm": 0, "tm_move_constant": None,
    })

    db.create_entity("statuses", pid, {
        "constant_name": "STATUS_STARSTRUCK", "status_id": 9, "name": "Starstruck",
        "description": "The Pokemon is dazed by cosmic light. Evasion reduced each turn.",
        "category": "volatile", "is_volatile": 1,
        "battle_script": None, "icon_emoji": None,
        "color_hex": "#A855F7",
    })

    # Stelluxe — cosmic starfish; reuses Staryu's sprites so the base
    # compiles with zero new graphics assets.
    db.create_entity("species", pid, {
        "constant_name": "SPECIES_STELLUXE", "species_id": 1573,
        "species_name": "Stelluxe", "national_dex_num": None, "hoenn_dex_num": None,
        "category_name": "Nebula",
        "description": "Born from the heart of a dying star, Stelluxe drifts "
                       "through space absorbing cosmic energy. Its glow can be "
                       "seen from miles away.",
        "base_hp": 95, "base_attack": 60, "base_defense": 85, "base_speed": 105,
        "base_sp_attack": 130, "base_sp_defense": 110,
        "ev_yield_hp": 0, "ev_yield_attack": 0, "ev_yield_defense": 0,
        "ev_yield_speed": 0, "ev_yield_sp_attack": 3, "ev_yield_sp_defense": 0,
        "types": json.dumps(["TYPE_COSMIC", "TYPE_PSYCHIC"]),
        "catch_rate": 3, "exp_yield": 255, "gender_ratio": 255, "egg_cycles": 120,
        "friendship": 0, "growth_rate": "GROWTH_SLOW",
        "egg_groups": json.dumps(["EGG_GROUP_NO_EGGS_DISCOVERED"]),
        "abilities": json.dumps(["ABILITY_STARCALLER", "ABILITY_LEVITATE", "ABILITY_NONE"]),
        "body_color": "BODY_COLOR_PURPLE", "no_flip": 0, "height": 12, "weight": 450,
        "front_pic_symbol": "gMonFrontPic_Staryu", "back_pic_symbol": "gMonBackPic_Staryu",
        "icon_symbol": "gMonIcon_Staryu", "footprint_symbol": "gMonFootprint_Staryu",
        "palette_symbol": "gMonPalette_Staryu", "shiny_palette_symbol": "gMonShinyPalette_Staryu",
        "front_anim_id": "ANIM_TWIST_TWICE", "back_anim_id": "BACK_ANIM_DIP_RIGHT_SIDE",
        "front_pic_width": 40, "front_pic_height": 48,
        "back_pic_width": 56, "back_pic_height": 56,
        "cry_id": "CRY_MEW", "flags": json.dumps(["isMythical"]),
        "learnset_moves": [
            {"level": 1, "move_constant": "MOVE_CONFUSION"},
            {"level": 1, "move_constant": "MOVE_NEBULA_STRIKE"},
            {"level": 8, "move_constant": "MOVE_PSYBEAM"},
            {"level": 16, "move_constant": "MOVE_LIGHT_SCREEN"},
            {"level": 24, "move_constant": "MOVE_PSYCHIC"},
            {"level": 32, "move_constant": "MOVE_CALM_MIND"},
            {"level": 40, "move_constant": "MOVE_RECOVER"},
            {"level": 48, "move_constant": "MOVE_FUTURE_SIGHT"},
            {"level": 56, "move_constant": "MOVE_NEBULA_STRIKE"},
        ],
        "evolutions": [],
    })

    # Embrix — fire lizard starter companion; reuses Charmander's sprites.
    db.create_entity("species", pid, {
        "constant_name": "SPECIES_EMBRIX", "species_id": 1574,
        "species_name": "Embrix", "national_dex_num": None, "hoenn_dex_num": None,
        "category_name": "Ember",
        "description": "A small lizard whose tail-flame burns hotter when it is "
                       "happy. It follows the scent of adventure.",
        "base_hp": 45, "base_attack": 65, "base_defense": 40, "base_speed": 70,
        "base_sp_attack": 60, "base_sp_defense": 40,
        "ev_yield_hp": 0, "ev_yield_attack": 0, "ev_yield_defense": 0,
        "ev_yield_speed": 1, "ev_yield_sp_attack": 0, "ev_yield_sp_defense": 0,
        "types": json.dumps(["TYPE_FIRE"]),
        "catch_rate": 45, "exp_yield": 62, "gender_ratio": 31, "egg_cycles": 20,
        "friendship": 70, "growth_rate": "GROWTH_MEDIUM_SLOW",
        "egg_groups": json.dumps(["EGG_GROUP_MONSTER", "EGG_GROUP_DRAGON"]),
        "abilities": json.dumps(["ABILITY_BLAZE", "ABILITY_SOLAR_POWER", "ABILITY_NONE"]),
        "body_color": "BODY_COLOR_RED", "no_flip": 0, "height": 6, "weight": 85,
        "front_pic_symbol": "gMonFrontPic_Charmander", "back_pic_symbol": "gMonBackPic_Charmander",
        "icon_symbol": "gMonIcon_Charmander", "footprint_symbol": "gMonFootprint_Charmander",
        "palette_symbol": "gMonPalette_Charmander", "shiny_palette_symbol": "gMonShinyPalette_Charmander",
        "front_anim_id": "ANIM_V_JUMPS_SMALL", "back_anim_id": "BACK_ANIM_CONCAVE_ARC_SMALL",
        "front_pic_width": 48, "front_pic_height": 48,
        "back_pic_width": 48, "back_pic_height": 48,
        "cry_id": "CRY_CHARMANDER", "flags": json.dumps([]),
        "learnset_moves": [
            {"level": 1, "move_constant": "MOVE_SCRATCH"},
            {"level": 1, "move_constant": "MOVE_EMBER"},
            {"level": 7, "move_constant": "MOVE_GROWL"},
            {"level": 10, "move_constant": "MOVE_FLAME_WHEEL"},
            {"level": 16, "move_constant": "MOVE_BITE"},
            {"level": 22, "move_constant": "MOVE_FLAMETHROWER"},
        ],
        "evolutions": [
            {"method": "EVO_LEVEL", "param": "16", "target_species": "SPECIES_STELLUXE"},
        ],
    })

    encounters = [
        ("MAP_ROUTE101", "Route 101", "grass", "SPECIES_EMBRIX", 2, 4, 20, None, None),
        ("MAP_ROUTE101", "Route 101", "grass", "SPECIES_POOCHYENA", 2, 4, 20, None, None),
        ("MAP_ROUTE102", "Route 102", "grass", "SPECIES_EMBRIX", 6, 9, 10, None, None),
        ("MAP_ROUTE103", "Route 103", "water", "SPECIES_TENTACOOL", 10, 20, 30, None, None),
        ("MAP_ROUTE103", "Route 103", "fishing_old", "SPECIES_MAGIKARP", 5, 10, 70,
         "ITEM_STARDUST_ORB", None),
    ]
    for map_label, location, method, species, min_l, max_l, rate, held, form in encounters:
        db.create_entity("encounters", pid, {
            "map_label": map_label, "location": location, "method": method,
            "species_constant": species, "min_level": min_l, "max_level": max_l,
            "encounter_rate": rate, "held_item_constant": held, "form_id": form,
        })

    db.create_entity("trainers", pid, {
        "trainer_class": "TRAINER_CLASS_YOUNGSTER", "trainer_name": "Joey",
        "intro_text": "My Stelluxe is the best!",
        "defeat_text": "How did my legendary lose?",
        "rematch_defeat_text": None, "rematch_num": 0, "party_size": 1,
        "ai_flags": json.dumps(["AI_FLAG_CHECK_BAD_MOVE"]),
        "double_battle": 0, "items": json.dumps([]),
        "party": [
            {"species_constant": "SPECIES_STELLUXE", "level": 30, "iv": 15,
             "ability_constant": "ABILITY_STARCALLER", "held_item_constant": "ITEM_STARDUST_ORB",
             "gender": None, "nature_constant": "NATURE_MODEST", "is_shiny": True,
             "moves": ["MOVE_NEBULA_STRIKE", "MOVE_PSYCHIC", "MOVE_CALM_MIND", "MOVE_RECOVER"],
             "ball_constant": None, "form_id": None},
        ],
    })

    db.create_entity("trainers", pid, {
        "trainer_class": "TRAINER_CLASS_LEADER", "trainer_name": "Flannery",
        "intro_text": "I've been waiting for a challenger like you!",
        "defeat_text": "You are too strong...",
        "rematch_defeat_text": "I need to train more.", "rematch_num": 1, "party_size": 2,
        "ai_flags": json.dumps(["AI_FLAG_CHECK_BAD_MOVE", "AI_FLAG_CHECK_VIABILITY", "AI_FLAG_TRY_TO_FAINT"]),
        "double_battle": 0, "items": json.dumps(["ITEM_HYPER_POTION"]),
        "party": [
            {"species_constant": "SPECIES_EMBRIX", "level": 24, "iv": 20,
             "ability_constant": "ABILITY_BLAZE", "held_item_constant": None,
             "gender": "F", "nature_constant": "NATURE_ADAMANT", "is_shiny": False,
             "moves": ["MOVE_FLAMETHROWER", "MOVE_BITE", "MOVE_FLAME_WHEEL", "MOVE_GROWL"],
             "ball_constant": None, "form_id": None},
            {"species_constant": "SPECIES_TORKOAL", "level": 26, "iv": 20,
             "ability_constant": "ABILITY_WHITE_SMOKE", "held_item_constant": None,
             "gender": None, "nature_constant": "NATURE_BOLD", "is_shiny": False,
             "moves": ["MOVE_OVERHEAT", "MOVE_PROTECT", "MOVE_BODY_SLAM", "MOVE_ATTRACT"],
             "ball_constant": None, "form_id": None},
        ],
    })

    # ------------------------------------------------------------------
    # Bind the real pokeemerald-expansion base when one is available and
    # apply every demo patch through the standard apply engine, so the
    # folder holds the demo in its entirety (browsable in the OS file
    # explorer, ready for a real `make`).
    # ------------------------------------------------------------------
    if base:
        from .services import apply_engine, projects as project_mgr

        if project_mgr.is_expansion_checkout(base):
            version = project_mgr.detect_expansion_version(base)
            updates: Dict[str, Any] = {"base_path": base}
            if version:
                updates["expansion_version"] = version
            updates.update(project_mgr.detect_next_ids(base) or {})
            db.update_project(pid, updates)
            db.set_setting("demo_base_path", base)
            try:
                result = apply_engine.resync_all_files(db, pid)
                n_files = len(result.get("files") or [])
                bound_note = ("%d patched file(s) applied to %s"
                              % (n_files, base))
            except Exception as e:  # read-only folder, permissions, ...
                bound_note = "could not patch the checkout: %s" % e
        else:
            bound_note = "not a pokeemerald-expansion checkout: %s" % base

    project = db.get_project(pid)
    if bound_note:
        project["seed_note"] = bound_note
    return project
