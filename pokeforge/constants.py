# PokeForge — canonical reference data for pokeemerald-expansion
# Python port of src/lib/poke-constants.ts (quackscarfmc-eng/PokeForge)
# Source: rh-hideout/pokeemerald-expansion

from __future__ import annotations

from typing import Dict, List

# ---------------------------------------------------------------------------
# Elemental types (Gen 1-9) — order matches expansion's TYPE_* enum
# ---------------------------------------------------------------------------
POKEMON_TYPES: List[Dict[str, str]] = [
    {"constant": "TYPE_NORMAL", "name": "Normal", "color": "#A8A77A"},
    {"constant": "TYPE_FIGHTING", "name": "Fighting", "color": "#C22E28"},
    {"constant": "TYPE_FLYING", "name": "Flying", "color": "#A98FF3"},
    {"constant": "TYPE_POISON", "name": "Poison", "color": "#A33EA1"},
    {"constant": "TYPE_GROUND", "name": "Ground", "color": "#E2BF65"},
    {"constant": "TYPE_ROCK", "name": "Rock", "color": "#B6A136"},
    {"constant": "TYPE_BUG", "name": "Bug", "color": "#A6B91A"},
    {"constant": "TYPE_GHOST", "name": "Ghost", "color": "#735797"},
    {"constant": "TYPE_STEEL", "name": "Steel", "color": "#B7B7CE"},
    {"constant": "TYPE_FIRE", "name": "Fire", "color": "#EE8130"},
    {"constant": "TYPE_WATER", "name": "Water", "color": "#6390F0"},
    {"constant": "TYPE_GRASS", "name": "Grass", "color": "#7AC74C"},
    {"constant": "TYPE_ELECTRIC", "name": "Electric", "color": "#F7D02C"},
    {"constant": "TYPE_PSYCHIC", "name": "Psychic", "color": "#F95587"},
    {"constant": "TYPE_ICE", "name": "Ice", "color": "#96D9D6"},
    {"constant": "TYPE_DRAGON", "name": "Dragon", "color": "#6F35FC"},
    {"constant": "TYPE_DARK", "name": "Dark", "color": "#705746"},
    {"constant": "TYPE_FAIRY", "name": "Fairy", "color": "#D685AD"},
    {"constant": "TYPE_STELLAR", "name": "Stellar", "color": "#406580"},
    {"constant": "TYPE_MYSTERY", "name": "???", "color": "#68A090"},
]

_TYPES_BY_CONSTANT = {t["constant"]: t for t in POKEMON_TYPES}


def TYPE_NAME(constant: str) -> str:
    t = _TYPES_BY_CONSTANT.get(constant)
    if t:
        return t["name"]
    return constant.replace("TYPE_", "")


def TYPE_COLOR(constant: str) -> str:
    t = _TYPES_BY_CONSTANT.get(constant)
    return t["color"] if t else "#68A090"


# ---------------------------------------------------------------------------
# Growth rates
# ---------------------------------------------------------------------------
GROWTH_RATES = [
    "GROWTH_MEDIUM_FAST",
    "GROWTH_ERRATIC",
    "GROWTH_FLUCTUATING",
    "GROWTH_MEDIUM_SLOW",
    "GROWTH_SLOW",
    "GROWTH_FAST",
]

# ---------------------------------------------------------------------------
# Egg groups
# ---------------------------------------------------------------------------
EGG_GROUPS = [
    "EGG_GROUP_NONE",
    "EGG_GROUP_MONSTER",
    "EGG_GROUP_WATER_1",
    "EGG_GROUP_BUG",
    "EGG_GROUP_FLYING",
    "EGG_GROUP_FIELD",
    "EGG_GROUP_FAIRY",
    "EGG_GROUP_GRASS",
    "EGG_GROUP_HUMAN_LIKE",
    "EGG_GROUP_WATER_3",
    "EGG_GROUP_MINERAL",
    "EGG_GROUP_AMORPHOUS",
    "EGG_GROUP_WATER_2",
    "EGG_GROUP_DITTO",
    "EGG_GROUP_DRAGON",
    "EGG_GROUP_NO_EGGS_DISCOVERABLE",
]

# ---------------------------------------------------------------------------
# Body colors
# ---------------------------------------------------------------------------
BODY_COLORS = [
    "BODY_COLOR_RED",
    "BODY_COLOR_BLUE",
    "BODY_COLOR_YELLOW",
    "BODY_COLOR_GREEN",
    "BODY_COLOR_BLACK",
    "BODY_COLOR_BROWN",
    "BODY_COLOR_PURPLE",
    "BODY_COLOR_GRAY",
    "BODY_COLOR_WHITE",
    "BODY_COLOR_PINK",
]


# ---------------------------------------------------------------------------
# Built-in abilities (subset — custom ones are added per-project)
# ---------------------------------------------------------------------------
def _abil(constant: str, name: str) -> Dict[str, str]:
    return {"constant": constant, "name": name}


BUILTIN_ABILITIES: List[Dict[str, str]] = [
    _abil("ABILITY_NONE", "None"),
    _abil("ABILITY_STENCH", "Stench"),
    _abil("ABILITY_DRIZZLE", "Drizzle"),
    _abil("ABILITY_SPEED_BOOST", "Speed Boost"),
    _abil("ABILITY_BATTLE_ARMOR", "Battle Armor"),
    _abil("ABILITY_STURDY", "Sturdy"),
    _abil("ABILITY_DAMP", "Damp"),
    _abil("ABILITY_LIMBER", "Limber"),
    _abil("ABILITY_SAND_VEIL", "Sand Veil"),
    _abil("ABILITY_STATIC", "Static"),
    _abil("ABILITY_VOLT_ABSORB", "Volt Absorb"),
    _abil("ABILITY_WATER_ABSORB", "Water Absorb"),
    _abil("ABILITY_OBLIVIOUS", "Oblivious"),
    _abil("ABILITY_CLOUD_NINE", "Cloud Nine"),
    _abil("ABILITY_COMPOUND_EYES", "Compound Eyes"),
    _abil("ABILITY_INSOMNIA", "Insomnia"),
    _abil("ABILITY_COLOR_CHANGE", "Color Change"),
    _abil("ABILITY_IMMUNITY", "Immunity"),
    _abil("ABILITY_FLASH_FIRE", "Flash Fire"),
    _abil("ABILITY_SHIELD_DUST", "Shield Dust"),
    _abil("ABILITY_OWN_TEMPO", "Own Tempo"),
    _abil("ABILITY_SUCTION_CUPS", "Suction Cups"),
    _abil("ABILITY_INTIMIDATE", "Intimidate"),
    _abil("ABILITY_SHADOW_TAG", "Shadow Tag"),
    _abil("ABILITY_ROUGH_SKIN", "Rough Skin"),
    _abil("ABILITY_WONDER_GUARD", "Wonder Guard"),
    _abil("ABILITY_LEVITATE", "Levitate"),
    _abil("ABILITY_EFFECT_SPORE", "Effect Spore"),
    _abil("ABILITY_SYNCHRONIZE", "Synchronize"),
    _abil("ABILITY_CLEAR_BODY", "Clear Body"),
    _abil("ABILITY_NATURAL_CURE", "Natural Cure"),
    _abil("ABILITY_LIGHTNING_ROD", "Lightning Rod"),
    _abil("ABILITY_SERENE_GRACE", "Serene Grace"),
    _abil("ABILITY_SWIFT_SWIM", "Swift Swim"),
    _abil("ABILITY_CHLOROPHYLL", "Chlorophyll"),
    _abil("ABILITY_ILLUMINATE", "Illuminate"),
    _abil("ABILITY_TRACE", "Trace"),
    _abil("ABILITY_HUGE_POWER", "Huge Power"),
    _abil("ABILITY_POISON_POINT", "Poison Point"),
    _abil("ABILITY_INNER_FOCUS", "Inner Focus"),
    _abil("ABILITY_MAGMA_ARMOR", "Magma Armor"),
    _abil("ABILITY_WATER_VEIL", "Water Veil"),
    _abil("ABILITY_MAGNET_PULL", "Magnet Pull"),
    _abil("ABILITY_SOUNDPROOF", "Soundproof"),
    _abil("ABILITY_RAIN_DISH", "Rain Dish"),
    _abil("ABILITY_SAND_STREAM", "Sand Stream"),
    _abil("ABILITY_PRESSURE", "Pressure"),
    _abil("ABILITY_THICK_FAT", "Thick Fat"),
    _abil("ABILITY_EARLY_BIRD", "Early Bird"),
    _abil("ABILITY_FLAME_BODY", "Flame Body"),
    _abil("ABILITY_RUN_AWAY", "Run Away"),
    _abil("ABILITY_KEEN_EYE", "Keen Eye"),
    _abil("ABILITY_HYPER_CUTTER", "Hyper Cutter"),
    _abil("ABILITY_PICKUP", "Pickup"),
    _abil("ABILITY_TRUANT", "Truant"),
    _abil("ABILITY_HUSTLE", "Hustle"),
    _abil("ABILITY_CUTE_CHARM", "Cute Charm"),
    _abil("ABILITY_PLUS", "Plus"),
    _abil("ABILITY_MINUS", "Minus"),
    _abil("ABILITY_STICKY_HOLD", "Sticky Hold"),
    _abil("ABILITY_SHED_SKIN", "Shed Skin"),
    _abil("ABILITY_GUTS", "Guts"),
    _abil("ABILITY_MARVEL_SCALE", "Marvel Scale"),
    _abil("ABILITY_LIQUID_OOZE", "Liquid Ooze"),
    _abil("ABILITY_OVERGROW", "Overgrow"),
    _abil("ABILITY_BLAZE", "Blaze"),
    _abil("ABILITY_TORRENT", "Torrent"),
    _abil("ABILITY_SWARM", "Swarm"),
    _abil("ABILITY_ROCK_HEAD", "Rock Head"),
    _abil("ABILITY_DROUGHT", "Drought"),
    _abil("ABILITY_ARENA_TRAP", "Arena Trap"),
    _abil("ABILITY_VITAL_SPIRIT", "Vital Spirit"),
    _abil("ABILITY_WHITE_SMOKE", "White Smoke"),
    _abil("ABILITY_PURE_POWER", "Pure Power"),
    _abil("ABILITY_SHELL_ARMOR", "Shell Armor"),
    _abil("ABILITY_AIR_LOCK", "Air Lock"),
    _abil("ABILITY_TANGLED_FEET", "Tangled Feet"),
    _abil("ABILITY_MOTOR_DRIVE", "Motor Drive"),
    _abil("ABILITY_RIVALRY", "Rivalry"),
    _abil("ABILITY_STEADFAST", "Steadfast"),
    _abil("ABILITY_SNOW_CLOAK", "Snow Cloak"),
    _abil("ABILITY_GLUTTONY", "Gluttony"),
    _abil("ABILITY_ANGER_POINT", "Anger Point"),
    _abil("ABILITY_UNBURDEN", "Unburden"),
    _abil("ABILITY_HEATPROOF", "Heatproof"),
    _abil("ABILITY_SIMPLE", "Simple"),
    _abil("ABILITY_DRY_SKIN", "Dry Skin"),
    _abil("ABILITY_DOWNLOAD", "Download"),
    _abil("ABILITY_IRON_FIST", "Iron Fist"),
    _abil("ABILITY_POISON_HEAL", "Poison Heal"),
    _abil("ABILITY_ADAPTABILITY", "Adaptability"),
    _abil("ABILITY_SKILL_LINK", "Skill Link"),
    _abil("ABILITY_HYDRATION", "Hydration"),
    _abil("ABILITY_SOLAR_POWER", "Solar Power"),
    _abil("ABILITY_QUICK_FEET", "Quick Feet"),
    _abil("ABILITY_NORMALIZE", "Normalize"),
    _abil("ABILITY_SNIPER", "Sniper"),
    _abil("ABILITY_MAGIC_GUARD", "Magic Guard"),
    _abil("ABILITY_NO_GUARD", "No Guard"),
    _abil("ABILITY_STALL", "Stall"),
    _abil("ABILITY_TECHNICIAN", "Technician"),
    _abil("ABILITY_LEAF_GUARD", "Leaf Guard"),
    _abil("ABILITY_KLUTZ", "Klutz"),
    _abil("ABILITY_MOLD_BREAKER", "Mold Breaker"),
    _abil("ABILITY_SUPER_LUCK", "Super Luck"),
    _abil("ABILITY_AFTERMATH", "Aftermath"),
    _abil("ABILITY_ANTICIPATION", "Anticipation"),
    _abil("ABILITY_FOREWARN", "Forewarn"),
    _abil("ABILITY_UNAWARE", "Unaware"),
    _abil("ABILITY_TINTED_LENS", "Tinted Lens"),
    _abil("ABILITY_FILTER", "Filter"),
    _abil("ABILITY_SLOW_START", "Slow Start"),
    _abil("ABILITY_SCRAPPY", "Scrappy"),
    _abil("ABILITY_STORM_DRAIN", "Storm Drain"),
    _abil("ABILITY_ICE_BODY", "Ice Body"),
    _abil("ABILITY_FORECAST", "Forecast"),
    _abil("ABILITY_FLOWER_GIFT", "Flower Gift"),
    _abil("ABILITY_BAD_DREAMS", "Bad Dreams"),
    _abil("ABILITY_PICKPOCKET", "Pickpocket"),
    _abil("ABILITY_SHEER_FORCE", "Sheer Force"),
    _abil("ABILITY_CONTRARY", "Contrary"),
    _abil("ABILITY_UNNERVE", "Unnerve"),
    _abil("ABILITY_DEFIANT", "Defiant"),
    _abil("ABILITY_DEFEATIST", "Defeatist"),
    _abil("ABILITY_CURSED_BODY", "Cursed Body"),
    _abil("ABILITY_HEALER", "Healer"),
    _abil("ABILITY_FRIEND_GUARD", "Friend Guard"),
    _abil("ABILITY_WEAK_ARMOR", "Weak Armor"),
    _abil("ABILITY_HEAVY_METAL", "Heavy Metal"),
    _abil("ABILITY_LIGHT_METAL", "Light Metal"),
    _abil("ABILITY_MULTISCALE", "Multiscale"),
    _abil("ABILITY_TOXIC_BOOST", "Toxic Boost"),
    _abil("ABILITY_FLARE_BOOST", "Flare Boost"),
    _abil("ABILITY_HARVEST", "Harvest"),
    _abil("ABILITY_TELEPATHY", "Telepathy"),
    _abil("ABILITY_MOXIE", "Moxie"),
    _abil("ABILITY_JUSTIFIED", "Justified"),
    _abil("ABILITY_RATTLED", "Rattled"),
    _abil("ABILITY_MAGIC_BOUNCE", "Magic Bounce"),
    _abil("ABILITY_SAP_SIPPER", "Sap Sipper"),
    _abil("ABILITY_PRANKSTER", "Prankster"),
    _abil("ABILITY_SAND_FORCE", "Sand Force"),
    _abil("ABILITY_IRON_BARBS", "Iron Barbs"),
    _abil("ABILITY_ZEN_MODE", "Zen Mode"),
    _abil("ABILITY_VICTORY_STAR", "Victory Star"),
    _abil("ABILITY_TURBOBLAZE", "Turboblaze"),
    _abil("ABILITY_TERAVOLT", "Teravolt"),
    _abil("ABILITY_AROMA_VEIL", "Aroma Veil"),
    _abil("ABILITY_FLOWER_VEIL", "Flower Veil"),
    _abil("ABILITY_CHEEK_POUCH", "Cheek Pouch"),
    _abil("ABILITY_PROTEAN", "Protean"),
    _abil("ABILITY_FUR_COAT", "Fur Coat"),
    _abil("ABILITY_MAGICIAN", "Magician"),
    _abil("ABILITY_BULLETPROOF", "Bulletproof"),
    _abil("ABILITY_COMPETITIVE", "Competitive"),
    _abil("ABILITY_STRONG_JAW", "Strong Jaw"),
    _abil("ABILITY_REFRIGERATE", "Refrigerate"),
    _abil("ABILITY_SWEET_VEIL", "Sweet Veil"),
    _abil("ABILITY_STANCE_CHANGE", "Stance Change"),
    _abil("ABILITY_GALE_WINGS", "Gale Wings"),
    _abil("ABILITY_MEGA_LAUNCHER", "Mega Launcher"),
    _abil("ABILITY_GRASS_PELT", "Grass Pelt"),
    _abil("ABILITY_SYMBIOSIS", "Symbiosis"),
    _abil("ABILITY_TOUGH_CLAWS", "Tough Claws"),
    _abil("ABILITY_PIXILATE", "Pixilate"),
    _abil("ABILITY_GOOEY", "Gooey"),
    _abil("ABILITY_AERILATE", "Aerilate"),
    _abil("ABILITY_PARENTAL_BOND", "Parental Bond"),
    _abil("ABILITY_DARK_AURA", "Dark Aura"),
    _abil("ABILITY_FAIRY_AURA", "Fairy Aura"),
    _abil("ABILITY_AURA_BREAK", "Aura Break"),
    _abil("ABILITY_PRIMORDIAL_SEA", "Primordial Sea"),
    _abil("ABILITY_DESOLATE_LAND", "Desolate Land"),
    _abil("ABILITY_DELTA_STREAM", "Delta Stream"),
    _abil("ABILITY_STAMINA", "Stamina"),
    _abil("ABILITY_WIMP_OUT", "Wimp Out"),
    _abil("ABILITY_EMERGENCY_EXIT", "Emergency Exit"),
    _abil("ABILITY_WATER_COMPACTION", "Water Compaction"),
    _abil("ABILITY_MERCILESS", "Merciless"),
    _abil("ABILITY_SHIELDS_DOWN", "Shields Down"),
    _abil("ABILITY_STAKEOUT", "Stakeout"),
    _abil("ABILITY_WATER_BUBBLE", "Water Bubble"),
    _abil("ABILITY_STEELWORKER", "Steelworker"),
    _abil("ABILITY_BERSERK", "Berserk"),
    _abil("ABILITY_SLUSH_RUSH", "Slush Rush"),
    _abil("ABILITY_LONG_REACH", "Long Reach"),
    _abil("ABILITY_LIQUID_VOICE", "Liquid Voice"),
    _abil("ABILITY_TRIAGE", "Triage"),
    _abil("ABILITY_GALVANIZE", "Galvanize"),
    _abil("ABILITY_SURGE_SURFER", "Surge Surfer"),
    _abil("ABILITY_SCHOOLING", "Schooling"),
    _abil("ABILITY_DISGUISE", "Disguise"),
    _abil("ABILITY_BATTLE_BOND", "Battle Bond"),
    _abil("ABILITY_POWER_CONSTRUCT", "Power Construct"),
    _abil("ABILITY_CORROSION", "Corrosion"),
    _abil("ABILITY_COMATOSE", "Comatose"),
    _abil("ABILITY_QUEENLY_MAJESTY", "Queenly Majesty"),
    _abil("ABILITY_INNARDS_OUT", "Innards Out"),
    _abil("ABILITY_DANCER", "Dancer"),
    _abil("ABILITY_BATTERY", "Battery"),
    _abil("ABILITY_RKS_SYSTEM", "RKS System"),
    _abil("ABILITY_ELECTRIC_SURGE", "Electric Surge"),
    _abil("ABILITY_PSYCHIC_SURGE", "Psychic Surge"),
    _abil("ABILITY_MISTY_SURGE", "Misty Surge"),
    _abil("ABILITY_GRASSY_SURGE", "Grassy Surge"),
    _abil("ABILITY_FULL_METAL_BODY", "Full Metal Body"),
    _abil("ABILITY_SHADOW_SHIELD", "Shadow Shield"),
    _abil("ABILITY_PRISM_ARMOR", "Prism Armor"),
    _abil("ABILITY_NEUROFORCE", "Neuroforce"),
    _abil("ABILITY_INTREPID_SWORD", "Intrepid Sword"),
    _abil("ABILITY_DAUNTLESS_SHIELD", "Dauntless Shield"),
    _abil("ABILITY_LIBERO", "Libero"),
    _abil("ABILITY_BALL_FETCH", "Ball Fetch"),
    _abil("ABILITY_COTTON_DOWN", "Cotton Down"),
    _abil("ABILITY_PROPELLER_TAIL", "Propeller Tail"),
    _abil("ABILITY_MIRROR_ARMOR", "Mirror Armor"),
    _abil("ABILITY_GULP_MISSILE", "Gulp Missile"),
    _abil("ABILITY_STALWART", "Stalwart"),
    _abil("ABILITY_STEAM_ENGINE", "Steam Engine"),
    _abil("ABILITY_PUNK_ROCK", "Punk Rock"),
    _abil("ABILITY_SAND_SPIT", "Sand Spit"),
    _abil("ABILITY_ICE_SCALES", "Ice Scales"),
    _abil("ABILITY_RIPEN", "Ripen"),
    _abil("ABILITY_PASTEL_VEIL", "Pastel Veil"),
    _abil("ABILITY_HUNGER_SWITCH", "Hunger Switch"),
    _abil("ABILITY_QUICK_DRAW", "Quick Draw"),
    _abil("ABILITY_UNSEEN_FIST", "Unseen Fist"),
    _abil("ABILITY_CURIOUS_MEDICINE", "Curious Medicine"),
    _abil("ABILITY_TRANSISTOR", "Transistor"),
    _abil("ABILITY_DRAGS_MAUL", "Dragon's Maw"),
    _abil("ABILITY_CHILLING_NEIGH", "Chilling Neigh"),
    _abil("ABILITY_GRIM_NEIGH", "Grim Neigh"),
    _abil("ABILITY_AS_ONE_ICE_RIDER", "As One (Ice Rider)"),
    _abil("ABILITY_AS_ONE_SHADOW_RIDER", "As One (Shadow Rider)"),
    _abil("ABILITY_LINGERING_AROMA", "Lingering Aroma"),
    _abil("ABILITY_SEED_SOWER", "Seed Sower"),
    _abil("ABILITY_THERMAL_EXCHANGE", "Thermal Exchange"),
    _abil("ABILITY_ANGER_SHELL", "Anger Shell"),
    _abil("ABILITY_PURIFYING_SALT", "Purifying Salt"),
    _abil("ABILITY_WELL_BAKED_BODY", "Well-Baked Body"),
    _abil("ABILITY_WIND_RIDER", "Wind Rider"),
    _abil("ABILITY_GUARD_DOG", "Guard Dog"),
    _abil("ABILITY_ROCKY_PAYLOAD", "Rocky Payload"),
    _abil("ABILITY_ZERO_TO_HERO", "Zero to Hero"),
    _abil("ABILITY_COMMANDER", "Commander"),
    _abil("ABILITY_ELECTROMORPHOSIS", "Electromorphosis"),
    _abil("ABILITY_SUPERSWEET_SYRUP", "Supersweet Syrup"),
    _abil("ABILITY_HOSPITALITY", "Hospitality"),
    _abil("ABILITY_TOXIC_CHAIN", "Toxic Chain"),
    _abil("ABILITY_ARMOR_TAIL", "Armor Tail"),
    _abil("ABILITY_EARTH_EATER", "Earth Eater"),
    _abil("ABILITY_MYCELIUM_MIGHT", "Mycelium Might"),
    _abil("ABILITY_MIGHTY_MENU", "Mighty Menu"),
    _abil("ABILITY_COSTAR", "Costar"),
    _abil("ABILITY_TOXIC_DEBRIS", "Toxic Debris"),
    _abil("ABILITY_SUPREME_OVERLORD", "Supreme Overlord"),
    _abil("ABILITY_CUD_CHEW", "Cud Chew"),
    _abil("ABILITY_SHARPNESS", "Sharpness"),
    _abil("ABILITY_GUARDIAN_OF_ALOLA", "Guardian of Alola"),
    _abil("ABILITY_URSINE_FURY", "Ursine Fury"),
]

_BUILTIN_ABILITY_CONSTANTS = [a["constant"] for a in BUILTIN_ABILITIES]


def builtin_ability_name(constant: str) -> str:
    for a in BUILTIN_ABILITIES:
        if a["constant"] == constant:
            return a["name"]
    return constant.replace("ABILITY_", "").replace("_", " ")


# ---------------------------------------------------------------------------
# Move effects (battle_move_effects.h — common subset)
# ---------------------------------------------------------------------------
def _eff(constant: str, name: str) -> Dict[str, str]:
    return {"constant": constant, "name": name}


MOVE_EFFECTS: List[Dict[str, str]] = [
    _eff("EFFECT_HIT", "Hit"),
    _eff("EFFECT_SLEEP", "Sleep"),
    _eff("EFFECT_POISON_HIT", "Poison Hit"),
    _eff("EFFECT_ABSORB", "Absorb"),
    _eff("EFFECT_BURN_HIT", "Burn Hit"),
    _eff("EFFECT_FREEZE_HIT", "Freeze Hit"),
    _eff("EFFECT_PARALYZE_HIT", "Paralyze Hit"),
    _eff("EFFECT_EXPLOSION", "Explosion"),
    _eff("EFFECT_DREAM_EATER", "Dream Eater"),
    _eff("EFFECT_MIRROR_MOVE", "Mirror Move"),
    _eff("EFFECT_ATTACK_UP", "Attack Up"),
    _eff("EFFECT_DEFENSE_UP", "Defense Up"),
    _eff("EFFECT_SPEED_UP", "Speed Up"),
    _eff("EFFECT_SP_ATK_UP", "Sp. Atk Up"),
    _eff("EFFECT_SP_DEF_UP", "Sp. Def Up"),
    _eff("EFFECT_ACCURACY_UP", "Accuracy Up"),
    _eff("EFFECT_EVASION_UP", "Evasion Up"),
    _eff("EFFECT_ATTACK_DOWN", "Attack Down"),
    _eff("EFFECT_DEFENSE_DOWN", "Defense Down"),
    _eff("EFFECT_SPEED_DOWN", "Speed Down"),
    _eff("EFFECT_SP_ATK_DOWN", "Sp. Atk Down"),
    _eff("EFFECT_SP_DEF_DOWN", "Sp. Def Down"),
    _eff("EFFECT_ACCURACY_DOWN", "Accuracy Down"),
    _eff("EFFECT_EVASION_DOWN", "Evasion Down"),
    _eff("EFFECT_RECHARGE", "Recharge"),
    _eff("EFFECT_COUNTER", "Counter"),
    _eff("EFFECT_OHKO", "OHKO"),
    _eff("EFFECT_FURY_CUTTER", "Fury Cutter"),
    _eff("EFFECT_SUPER_FANG", "Super Fang"),
    _eff("EFFECT_RECOIL", "Recoil"),
    _eff("EFFECT_CONFUSE_HIT", "Confuse Hit"),
    _eff("EFFECT_TWO_TURNS_ATTACK", "Two-Turn Attack"),
    _eff("EFFECT_FLINCH_HIT", "Flinch Hit"),
    _eff("EFFECT_RESTORE_HP", "Restore HP"),
    _eff("EFFECT_STATUS2", "Status 2"),
    _eff("EFFECT_PAY_DAY", "Pay Day"),
    _eff("EFFECT_BIDE", "Bide"),
    _eff("EFFECT_RAMPAGE", "Rampage"),
    _eff("EFFECT_ROAR", "Roar"),
    _eff("EFFECT_MULTI_HIT", "Multi Hit"),
    _eff("EFFECT_CONVERSION", "Conversion"),
    _eff("EFFECT_FLAME_WHEEL", "Flame Wheel"),
    _eff("EFFECT_THRASH", "Thrash"),
    _eff("EFFECT_KNOCK_OFF", "Knock Off"),
    _eff("EFFECT_PRIORITY", "Priority"),
    _eff("EFFECT_STEALTH_ROCK", "Stealth Rock"),
    _eff("EFFECT_SPIKES", "Spikes"),
    _eff("EFFECT_TOXIC_SPIKES", "Toxic Spikes"),
    _eff("EFFECT_STICKY_WEB", "Sticky Web"),
    _eff("EFFECT_TRICK_ROOM", "Trick Room"),
    _eff("EFFECT_TAILWIND", "Tailwind"),
    _eff("EFFECT_REFLECT", "Reflect"),
    _eff("EFFECT_LIGHT_SCREEN", "Light Screen"),
    _eff("EFFECT_AURORA_VEIL", "Aurora Veil"),
    _eff("EFFECT_SAFEGUARD", "Safeguard"),
    _eff("EFFECT_MIST", "Mist"),
    _eff("EFFECT_HEAL_BLOCK", "Heal Block"),
    _eff("EFFECT_EMBARGO", "Embargo"),
    _eff("EFFECT_TAUNT", "Taunt"),
    _eff("EFFECT_ENCORE", "Encore"),
    _eff("EFFECT_TORMENT", "Torment"),
    _eff("EFFECT_GRAVITY", "Gravity"),
    _eff("EFFECT_MAGNET_RISE", "Magnet Rise"),
    _eff("EFFECT_AQUA_RING", "Aqua Ring"),
    _eff("EFFECT_SUBSTITUTE", "Substitute"),
    _eff("EFFECT_PROTECT", "Protect"),
    _eff("EFFECT_HEALING_WISH", "Healing Wish"),
    _eff("EFFECT_LUNAR_DANCE", "Lunar Dance"),
    _eff("EFFECT_DEFOG", "Defog"),
    _eff("EFFECT_HAZE", "Haze"),
    _eff("EFFECT_CLEAR_SMOG", "Clear Smog"),
    _eff("EFFECT_DESTINY_BOND", "Destiny Bond"),
    _eff("EFFECT_CURSE", "Curse"),
    _eff("EFFECT_BATON_PASS", "Baton Pass"),
    _eff("EFFECT_PARTING_SHOT", "Parting Shot"),
    _eff("EFFECT_VOLT_SWITCH", "Volt Switch"),
    _eff("EFFECT_U_TURN", "U-Turn"),
    _eff("EFFECT_FLING", "Fling"),
    _eff("EFFECT_NATURE_POWER", "Nature Power"),
    _eff("EFFECT_ROUND", "Round"),
    _eff("EFFECT_ECHOED_VOICE", "Echoed Voice"),
    _eff("EFFECT_ELECTRO_BALL", "Electro Ball"),
    _eff("EFFECT_GYRO_BALL", "Gyro Ball"),
    _eff("EFFECT_PSYSHOCK", "Psyshock"),
    _eff("EFFECT_FOUL_PLAY", "Foul Play"),
    _eff("EFFECT_BODY_PRESS", "Body Press"),
    _eff("EFFECT_POLLEN_PUFF", "Pollen Puff"),
    _eff("EFFECT_PURE_POWER", "Pure Power"),
    _eff("EFFECT_TERA_BLAST", "Tera Blast"),
    _eff("EFFECT_RAGE_FIST", "Rage Fist"),
    _eff("EFFECT_LAST_RESPECTS", "Last Respects"),
    _eff("EFFECT_COMEUPPANCE", "Comeuppance"),
    _eff("EFFECT_SHED_TAIL", "Shed Tail"),
    _eff("EFFECT_CHILLY_RECEPTION", "Chilly Reception"),
    _eff("EFFECT_SALT_CURE", "Salt Cure"),
    _eff("EFFECT_GLAIVE_RUSH", "Glaive Rush"),
    _eff("EFFECT_AXE_KICK", "Axe Kick"),
    _eff("EFFECT_MAKE_IT_RAIN", "Make It Rain"),
    _eff("EFFECT_RUINATION", "Ruination"),
    _eff("EFFECT_FICKLE_BEAM", "Fickle Beam"),
    _eff("EFFECT_BLOOD_MOON", "Blood Moon"),
]

# ---------------------------------------------------------------------------
# Move categories
# ---------------------------------------------------------------------------
MOVE_CATEGORIES = [
    {"constant": "CATEGORY_PHYSICAL", "name": "Physical"},
    {"constant": "CATEGORY_SPECIAL", "name": "Special"},
    {"constant": "CATEGORY_STATUS", "name": "Status"},
]

# ---------------------------------------------------------------------------
# Move targets
# ---------------------------------------------------------------------------
MOVE_TARGETS = [
    {"constant": "MOVE_TARGET_SELECTED", "name": "Selected"},
    {"constant": "MOVE_TARGET_DEPENDS", "name": "Depends"},
    {"constant": "MOVE_TARGET_RANDOM", "name": "Random"},
    {"constant": "MOVE_TARGET_BOTH", "name": "Both Opponents"},
    {"constant": "MOVE_TARGET_USER", "name": "User"},
    {"constant": "MOVE_TARGET_FOES_AND_ALLY", "name": "Foes & Ally"},
    {"constant": "MOVE_TARGET_OPPONENTS_FIELD", "name": "Opponent's Field"},
    {"constant": "MOVE_TARGET_USER_OR_ALLY", "name": "User or Ally"},
    {"constant": "MOVE_TARGET_ALLY", "name": "Ally"},
    {"constant": "MOVE_TARGET_ALL_BATTLERS", "name": "All Battlers"},
    {"constant": "MOVE_TARGET_ALL", "name": "Everyone"},
]

# ---------------------------------------------------------------------------
# Move flags
# ---------------------------------------------------------------------------
MOVE_FLAGS = [
    {"constant": "MOVE_FLAG_MAKES_CONTACT", "name": "Makes Contact"},
    {"constant": "MOVE_FLAG_PROTECT_AFFECTED", "name": "Affected by Protect"},
    {"constant": "MOVE_FLAG_MAGIC_COAT_AFFECTED", "name": "Magic Coat Affected"},
    {"constant": "MOVE_FLAG_SNATCH_AFFECTED", "name": "Snatch Affected"},
    {"constant": "MOVE_FLAG_MIRROR_MOVE_AFFECTED", "name": "Mirror Move Affected"},
    {"constant": "MOVE_FLAG_KINGS_ROCK_AFFECTED", "name": "King's Rock Affected"},
    {"constant": "MOVE_FLAG_HIGH_CRIT", "name": "High Crit"},
    {"constant": "MOVE_FLAG_HP_RECOVERY", "name": "HP Recovery"},
    {"constant": "MOVE_FLAG_DANCE", "name": "Dance"},
    {"constant": "MOVE_FLAG_ATTACKING_STAT_AFFECTED", "name": "Stat Affected by Atk"},
    {"constant": "MOVE_FLAG_BYPASSES_SUBSTITUTE", "name": "Bypasses Substitute"},
    {"constant": "MOVE_FLAG_RECHARGE", "name": "Recharge"},
    {"constant": "MOVE_FLAG_TWO_TURN_MOVE", "name": "Two-Turn Move"},
    {"constant": "MOVE_FLAG_TRIES_TO_FROZEN_TARGET", "name": "Hits Frozen Target"},
    {"constant": "MOVE_FLAG_WILL_FAIL_WITH_NO_TARGET", "name": "Fails No Target"},
    {"constant": "MOVE_FLAG_KEEP_FRESH_MOVES", "name": "Keep Fresh Moves"},
    {"constant": "MOVE_FLAG_BYPASSES_PROTECT", "name": "Bypasses Protect"},
    {"constant": "MOVE_FLAG_CANNOT_USE_MOVE", "name": "Cannot Use Move"},
    {"constant": "MOVE_FLAG_COUNTER_ON_HIT", "name": "Counter on Hit"},
    {"constant": "MOVE_FLAG_NEEDS_MOVE_TARGET", "name": "Needs Move Target"},
    {"constant": "MOVE_FLAG_SUCKER_PUNCH", "name": "Sucker Punch"},
    {"constant": "MOVE_FLAG_TRIAGE_MOVE", "name": "Triage Move"},
    {"constant": "MOVE_FLAG_CANNOT_USE_IF_ASLEEP", "name": "Cannot Use If Asleep"},
    {"constant": "MOVE_FLAG_CANNOT_USE_IF_FROZEN", "name": "Cannot Use If Frozen"},
    {"constant": "MOVE_FLAG_BYPASSES_SAFEGUARD", "name": "Bypasses Safeguard"},
    {"constant": "MOVE_FLAG_BYPASSES_MAGIC_BOUNCE", "name": "Bypasses Magic Bounce"},
]

# ---------------------------------------------------------------------------
# Evolution methods
# ---------------------------------------------------------------------------
EVO_METHODS = [
    {"constant": "EVO_NONE", "name": "None"},
    {"constant": "EVO_LEVEL", "name": "By Level"},
    {"constant": "EVO_ITEM", "name": "By Item"},
    {"constant": "EVO_TRADE", "name": "By Trade"},
    {"constant": "EVO_FRIENDSHIP", "name": "By Friendship"},
    {"constant": "EVO_FRIENDSHIP_DAY", "name": "By Friendship (Day)"},
    {"constant": "EVO_FRIENDSHIP_NIGHT", "name": "By Friendship (Night)"},
    {"constant": "EVO_LEVEL_MALE", "name": "By Level (Male)"},
    {"constant": "EVO_LEVEL_FEMALE", "name": "By Level (Female)"},
    {"constant": "EVO_ITEM_HOLD_DAY", "name": "Hold Item (Day)"},
    {"constant": "EVO_ITEM_HOLD_NIGHT", "name": "Hold Item (Night)"},
    {"constant": "EVO_MOVE", "name": "Knows Move"},
    {"constant": "EVO_LOCATION", "name": "By Location"},
    {"constant": "EVO_SPECIFIC_MON_IN_PARTY", "name": "Mon in Party"},
    {"constant": "EVO_LEVEL_DARK_TYPE_IN_PARTY", "name": "Level + Dark in Party"},
    {"constant": "EVO_GAME_TARGET", "name": "Game Target"},
    {"constant": "EVO_CRIT_HIT", "name": "Crit Hit 3×"},
    {"constant": "EVO_USE_MOVE", "name": "Use Move 20×"},
    {"constant": "EVO_RECOIL_DAMAGE", "name": "Recoil Damage"},
    {"constant": "EVO_USE_ITEM", "name": "Use Item"},
    {"constant": "EVO_DAYCARE", "name": "Daycare Level"},
    {"constant": "EVO_MEGA_EVOLUTION", "name": "Mega Evolution"},
    {"constant": "EVO_GIGANTAMAX", "name": "Gigantamax"},
    {"constant": "EVO_PRIMAL_REVERSION", "name": "Primal Reversion"},
    {"constant": "EVO_MOVE_TWO_HEARTS", "name": "Move Two Hearts"},
    {"constant": "EVO_SCRIPT", "name": "Script"},
]

# ---------------------------------------------------------------------------
# Front / back animation IDs (subset)
# ---------------------------------------------------------------------------
FRONT_ANIM_IDS = [
    "ANIM_V_JOLT",
    "ANIM_V_SHAKE",
    "ANIM_V_SLIDE_WOBBLE",
    "ANIM_V_SLIDE_HORIZONTAL",
    "ANIM_V_TWIST",
    "ANIM_V_STRETCH_VERTICAL",
    "ANIM_V_STRETCH_HORIZONTAL",
    "ANIM_V_FLASH",
    "ANIM_V_SING",
    "ANIM_V_NONE",
]

BACK_ANIM_IDS = [
    "BACK_ANIM_NONE",
    "BACK_ANIM_H_SLIDE",
    "BACK_ANIM_H_SLIDE_WOBBLE",
    "BACK_ANIM_H_VIBRATE",
    "BACK_ANIM_H_DIP",
    "BACK_ANIM_V_STRETCH",
    "BACK_ANIM_V_SHRINK",
    "BACK_ANIM_CONCAVE_ARC_SMALL",
    "BACK_ANIM_CONCAVE_ARC_LARGE",
    "BACK_ANIM_CONVEX_ARC_SMALL",
    "BACK_ANIM_CONVEX_ARC_LARGE",
]

# ---------------------------------------------------------------------------
# Cry IDs (subset — expansion uses cry_ids.h)
# ---------------------------------------------------------------------------
CRY_IDS = [
    "CRY_BULBASAUR",
    "CRY_IVYSAUR",
    "CRY_VENUSAUR",
    "CRY_CHARMANDER",
    "CRY_CHARMELEON",
    "CRY_CHARIZARD",
    "CRY_SQUIRTLE",
    "CRY_WARTORTLE",
    "CRY_BLASTOISE",
    "CRY_CATERPIE",
    "CRY_METAPOD",
    "CRY_BUTTERFREE",
    "CRY_PIKACHU",
    "CRY_RAICHU",
    "CRY_EEVEE",
    "CRY_SNORLAX",
    "CRY_MEWTWO",
    "CRY_MEW",
    "CRY_RAYQUAZA",
    "CRY_NONE",
]

# ---------------------------------------------------------------------------
# Item pockets & effects (subset)
# ---------------------------------------------------------------------------
ITEM_POCKETS = [
    {"constant": "POCKET_ITEMS", "name": "Items"},
    {"constant": "POCKET_BALLS", "name": "Poké Balls"},
    {"constant": "POCKET_TM_HM", "name": "TMs/HMs"},
    {"constant": "POCKET_BERRIES", "name": "Berries"},
    {"constant": "POCKET_KEY_ITEMS", "name": "Key Items"},
    {"constant": "POCKET_MAIL", "name": "Mail"},
    {"constant": "POCKET_BATTLE_ITEMS", "name": "Battle Items"},
    {"constant": "POCKET_FUEL", "name": "Fuel"},
]

ITEM_EFFECTS = [
    "ITEM_EFFECT_NONE",
    "ITEM_EFFECT_POKEBALL",
    "ITEM_EFFECT_RESTORE_HP",
    "ITEM_EFFECT_CURE_STATUS",
    "ITEM_EFFECT_EVOLUTION",
    "ITEM_EFFECT_TM",
    "ITEM_EFFECT_HOLD",
    "ITEM_EFFECT_BERRY",
    "ITEM_EFFECT_KEY",
    "ITEM_EFFECT_FORM_CHANGE",
]

HOLD_EFFECTS = [
    "HOLD_EFFECT_NONE",
    "HOLD_EFFECT_RESTORE_HP",
    "HOLD_EFFECT_CURE_STATUS",
    "HOLD_EFFECT_BOOST_STAT",
    "HOLD_EFFECT_TYPE_BOOST",
    "HOLD_EFFECT_EXP_BOOST",
    "HOLD_EFFECT_LEFTOVERS",
    "HOLD_EFFECT_FLINCH",
    "HOLD_EFFECT_PROTECT",
    "HOLD_EFFECT_MEGA_STONE",
    "HOLD_EFFECT_Z_CRYSTAL",
    "HOLD_EFFECT_TERA_ORB",
]

ITEM_CATEGORIES = [
    "ITEM_CATEGORY_ITEMS",
    "ITEM_CATEGORY_POKEBALLS",
    "ITEM_CATEGORY_TMS",
    "ITEM_CATEGORY_HMS",
    "ITEM_CATEGORY_BERRIES",
    "ITEM_CATEGORY_KEY_ITEMS",
    "ITEM_CATEGORY_FORM_CHANGE",
    "ITEM_CATEGORY_MEGA_STONES",
    "ITEMCATEGORY_Z_CRYSTALS",
]

# ---------------------------------------------------------------------------
# Gender ratio helpers
# ---------------------------------------------------------------------------
GENDER_RATIOS = [
    {"constant": 0, "name": "100% Male (0)"},
    {"constant": 31, "name": "87.5% Male"},
    {"constant": 63, "name": "75% Male"},
    {"constant": 89, "name": "65% Male"},
    {"constant": 127, "name": "50% / 50%"},
    {"constant": 165, "name": "35% Male"},
    {"constant": 191, "name": "25% Male"},
    {"constant": 223, "name": "12.5% Male"},
    {"constant": 254, "name": "100% Female"},
    {"constant": 255, "name": "Genderless"},
]

# ---------------------------------------------------------------------------
# Species flags
# ---------------------------------------------------------------------------
SPECIES_FLAGS = [
    {"constant": "isMythical", "name": "Mythical"},
    {"constant": "isSubLegendary", "name": "Sub-Legendary"},
    {"constant": "isRestrictedLegendary", "name": "Restricted Legendary"},
    {"constant": "isAlolanForm", "name": "Alolan Form"},
    {"constant": "isGalarianForm", "name": "Galarian Form"},
    {"constant": "isHisuianForm", "name": "Hisuian Form"},
    {"constant": "isPaldeanForm", "name": "Paldean Form"},
    {"constant": "isUltraBeast", "name": "Ultra Beast"},
    {"constant": "isParadox", "name": "Paradox"},
    {"constant": "isMegaEvolution", "name": "Mega Evolution"},
    {"constant": "isPrimalReversion", "name": "Primal Reversion"},
    {"constant": "isTotem", "name": "Totem"},
    {"constant": "isTeraForm", "name": "Tera Form"},
    {"constant": "isGigantamax", "name": "Gigantamax"},
    {"constant": "cannotBeTraded", "name": "Cannot Be Traded"},
    {"constant": "forceChildrenToInheritEmptiness", "name": "Force Empty Inherit"},
    {"constant": "perfectIVCount", "name": "Perfect IV Count"},
    {"constant": "genderDifference", "name": "Has Gender Difference"},
]

# ---------------------------------------------------------------------------
# Effectiveness multipliers (for type chart)
# ---------------------------------------------------------------------------
EFFECTIVENESS_OPTIONS = [
    {"value": 0, "label": "0× (No effect)"},
    {"value": 0.25, "label": "0.25×"},
    {"value": 0.5, "label": "0.5× (Not very effective)"},
    {"value": 1, "label": "1× (Normal)"},
    {"value": 2, "label": "2× (Super effective)"},
    {"value": 4, "label": "4× (Devastating)"},
]

# ---------------------------------------------------------------------------
# Status condition categories
# ---------------------------------------------------------------------------
STATUS_CATEGORIES = [
    {"constant": "non_volatile", "name": "Non-Volatile"},
    {"constant": "volatile", "name": "Volatile"},
    {"constant": "field", "name": "Field Condition"},
]

BUILTIN_STATUSES = [
    {"constant": "STATUS_SLEEP", "name": "Sleep"},
    {"constant": "STATUS_POISON", "name": "Poison"},
    {"constant": "STATUS_BURN", "name": "Burn"},
    {"constant": "STATUS_FREEZE", "name": "Freeze"},
    {"constant": "STATUS_PARALYSIS", "name": "Paralysis"},
    {"constant": "STATUS_TOXIC_POISON", "name": "Badly Poison (Toxic)"},
    {"constant": "STATUS_FROZEN", "name": "Frozen"},
]

# ---------------------------------------------------------------------------
# Pokémon base stat metadata
# ---------------------------------------------------------------------------
STAT_META = [
    {"key": "baseHP", "label": "HP", "color": "#DF2147", "max": 255},
    {"key": "baseAttack", "label": "Attack", "color": "#EE8130", "max": 190},
    {"key": "baseDefense", "label": "Defense", "color": "#F7D02C", "max": 230},
    {"key": "baseSpAttack", "label": "Sp. Atk", "color": "#6F35FC", "max": 194},
    {"key": "baseSpDefense", "label": "Sp. Def", "color": "#7AC74C", "max": 230},
    {"key": "baseSpeed", "label": "Speed", "color": "#6390F0", "max": 180},
]

# ---------------------------------------------------------------------------
# Type-effectiveness chart (canonical Gen 9, attacker -> defender)
# Used to validate custom types and pre-fill type charts
# ---------------------------------------------------------------------------
CANONICAL_TYPE_CHART: Dict[str, Dict[str, float]] = {
    "TYPE_NORMAL": {"TYPE_ROCK": 0.5, "TYPE_GHOST": 0, "TYPE_STEEL": 0.5},
    "TYPE_FIGHTING": {"TYPE_NORMAL": 2, "TYPE_FLYING": 0.5, "TYPE_POISON": 0.5, "TYPE_ROCK": 2, "TYPE_BUG": 0.5, "TYPE_GHOST": 0, "TYPE_STEEL": 2, "TYPE_PSYCHIC": 0.5, "TYPE_ICE": 2, "TYPE_DARK": 2, "TYPE_FAIRY": 0.5},
    "TYPE_FLYING": {"TYPE_FIGHTING": 2, "TYPE_ROCK": 0.5, "TYPE_BUG": 2, "TYPE_STEEL": 0.5, "TYPE_GRASS": 2, "TYPE_ELECTRIC": 0.5},
    "TYPE_POISON": {"TYPE_POISON": 0.5, "TYPE_GROUND": 0.5, "TYPE_ROCK": 0.5, "TYPE_GHOST": 0.5, "TYPE_STEEL": 0, "TYPE_GRASS": 2, "TYPE_FAIRY": 2},
    "TYPE_GROUND": {"TYPE_FLYING": 0, "TYPE_POISON": 2, "TYPE_ROCK": 2, "TYPE_BUG": 0.5, "TYPE_STEEL": 2, "TYPE_FIRE": 2, "TYPE_GRASS": 0.5, "TYPE_ELECTRIC": 2},
    "TYPE_ROCK": {"TYPE_FIGHTING": 0.5, "TYPE_FLYING": 2, "TYPE_GROUND": 0.5, "TYPE_BUG": 2, "TYPE_STEEL": 0.5, "TYPE_FIRE": 2, "TYPE_ICE": 2},
    "TYPE_BUG": {"TYPE_FIGHTING": 0.5, "TYPE_FLYING": 0.5, "TYPE_POISON": 0.5, "TYPE_GHOST": 0.5, "TYPE_STEEL": 0.5, "TYPE_FIRE": 0.5, "TYPE_GRASS": 2, "TYPE_PSYCHIC": 2, "TYPE_DARK": 2, "TYPE_FAIRY": 0.5},
    "TYPE_GHOST": {"TYPE_NORMAL": 0, "TYPE_GHOST": 2, "TYPE_PSYCHIC": 2, "TYPE_DARK": 0.5},
    "TYPE_STEEL": {"TYPE_ROCK": 2, "TYPE_STEEL": 0.5, "TYPE_FIRE": 0.5, "TYPE_WATER": 0.5, "TYPE_GRASS": 0.5, "TYPE_ELECTRIC": 0.5, "TYPE_ICE": 2, "TYPE_FAIRY": 2},
    "TYPE_FIRE": {"TYPE_ROCK": 0.5, "TYPE_BUG": 2, "TYPE_STEEL": 2, "TYPE_FIRE": 0.5, "TYPE_WATER": 0.5, "TYPE_GRASS": 2, "TYPE_ICE": 2},
    "TYPE_WATER": {"TYPE_GROUND": 2, "TYPE_ROCK": 2, "TYPE_WATER": 0.5, "TYPE_GRASS": 0.5, "TYPE_FIRE": 2},
    "TYPE_GRASS": {"TYPE_FLYING": 0.5, "TYPE_POISON": 0.5, "TYPE_GROUND": 2, "TYPE_ROCK": 2, "TYPE_BUG": 0.5, "TYPE_STEEL": 0.5, "TYPE_FIRE": 0.5, "TYPE_WATER": 2, "TYPE_GRASS": 0.5},
    "TYPE_ELECTRIC": {"TYPE_GROUND": 0, "TYPE_FLYING": 2, "TYPE_GRASS": 0.5, "TYPE_ELECTRIC": 0.5, "TYPE_WATER": 2},
    "TYPE_PSYCHIC": {"TYPE_FIGHTING": 2, "TYPE_POISON": 2, "TYPE_DARK": 0, "TYPE_STEEL": 0.5, "TYPE_PSYCHIC": 0.5},
    "TYPE_ICE": {"TYPE_FIRE": 0.5, "TYPE_WATER": 0.5, "TYPE_GRASS": 2, "TYPE_ICE": 0.5, "TYPE_GROUND": 2, "TYPE_FLYING": 2, "TYPE_DRAGON": 2, "TYPE_STEEL": 0.5},
    "TYPE_DRAGON": {"TYPE_STEEL": 0.5, "TYPE_FAIRY": 0, "TYPE_DRAGON": 2},
    "TYPE_DARK": {"TYPE_FIGHTING": 0.5, "TYPE_GHOST": 2, "TYPE_PSYCHIC": 2, "TYPE_DARK": 0.5, "TYPE_FAIRY": 0.5},
    "TYPE_FAIRY": {"TYPE_POISON": 0.5, "TYPE_STEEL": 0.5, "TYPE_FIRE": 0.5, "TYPE_FIGHTING": 2, "TYPE_DRAGON": 2, "TYPE_DARK": 2},
}

# ---------------------------------------------------------------------------
# Trainer classes (subset)
# ---------------------------------------------------------------------------
TRAINER_CLASSES = [
    "TRAINER_CLASS_YOUNGSTER",
    "TRAINER_CLASS_LASS",
    "TRAINER_CLASS_CAMPER",
    "TRAINER_CLASS_PICNICKER",
    "TRAINER_CLASS_BUG_CATCHER",
    "TRAINER_CLASS_SCHOOL_KID",
    "TRAINER_CLASS_AQUA_GRUNT",
    "TRAINER_CLASS_MAGMA_GRUNT",
    "TRAINER_CLASS_RIVAL",
    "TRAINER_CLASS_GYM_LEADER",
    "TRAINER_CLASS_ELITE_FOUR",
    "TRAINER_CLASS_CHAMPION",
    "TRAINER_CLASS_TEAM_AQUA_LEADER",
    "TRAINER_CLASS_TEAM_MAGMA_LEADER",
    "TRAINER_CLASS_PSYCHIC",
    "TRAINER_CLASS_HEX_MANIAC",
    "TRAINER_CLASS_NINJA_BOY",
    "TRAINER_CLASS_BATTLE_GIRL",
    "TRAINER_CLASS_BREEDER",
    "TRAINER_CLASS_EXPERT",
    "TRAINER_CLASS_POKEFAN",
    "TRAINER_CLASS_COLLECTOR",
    "TRAINER_CLASS_RUIN_MANIAC",
    "TRAINER_CLASS_TRIATHLETE",
    "TRAINER_CLASS_RICH_BOY",
    "TRAINER_CLASS_LADY",
    "TRAINER_CLASS_BEAUTY",
    "TRAINER_CLASS_AROMA_LADY",
    "TRAINER_CLASS_GUITARIST",
    "TRAINER_CLASS_BIRD_KEEPER",
    "TRAINER_CLASS_FISHERMAN",
    "TRAINER_CLASS_SWIMMER_M",
    "TRAINER_CLASS_SWIMMER_F",
    "TRAINER_CLASS_SAILOR",
    "TRAINER_CLASS_HIKER",
    "TRAINER_CLASS_KINDLER",
    "TRAINER_CLASS_TEAM_ROCKET",
]

# ---------------------------------------------------------------------------
# AI flags
# ---------------------------------------------------------------------------
AI_FLAGS = [
    {"constant": "AI_FLAG_CHECK_BAD_MOVE", "name": "Check Bad Move"},
    {"constant": "AI_FLAG_CHECK_VIABILITY", "name": "Check Viability"},
    {"constant": "AI_FLAG_TRY_TO_FAINT", "name": "Try to Faint"},
    {"constant": "AI_FLAG_SET_UP_FIRST_TURN", "name": "Set Up First Turn"},
    {"constant": "AI_FLAG_RISKY", "name": "Risky"},
    {"constant": "AI_FLAG_PREFER_BATON_PASS", "name": "Prefer Baton Pass"},
    {"constant": "AI_FLAG_DOUBLE_BATTLE", "name": "Double Battle"},
    {"constant": "AI_FLAG_HP_AWARE", "name": "HP Aware"},
    {"constant": "AI_FLAG_NEGATE_UNAWARE", "name": "Negate Unaware"},
    {"constant": "AI_FLAG_WILL_SUICIDE", "name": "Will Suicide"},
    {"constant": "AI_FLAG_HIT_COUNTER", "name": "Hit Counter"},
    {"constant": "AI_FLAG_OBSERVE_ABILITY", "name": "Observe Ability"},
    {"constant": "AI_FLAG_POWERFUL_STATUS", "name": "Powerful Status"},
    {"constant": "AI_FLAG_SMART_SWITCHING", "name": "Smart Switching"},
    {"constant": "AI_FLAG_OMNISCIENT", "name": "Omniscient"},
]

# ---------------------------------------------------------------------------
# Natures
# ---------------------------------------------------------------------------
NATURES = [
    "NATURE_HARDY", "NATURE_LONELY", "NATURE_BRAVE", "NATURE_ADAMANT", "NATURE_NAUGHTY",
    "NATURE_BOLD", "NATURE_DOCILE", "NATURE_RELAXED", "NATURE_IMPISH", "NATURE_LAX",
    "NATURE_TIMID", "NATURE_HASTY", "NATURE_SERIOUS", "NATURE_JOLLY", "NATURE_NAIVE",
    "NATURE_MODEST", "NATURE_MILD", "NATURE_QUIET", "NATURE_BASHFUL", "NATURE_RASH",
    "NATURE_CALM", "NATURE_GENTLE", "NATURE_SASSY", "NATURE_CAREFUL", "NATURE_QUIRKY",
]

# ---------------------------------------------------------------------------
# Pokeballs
# ---------------------------------------------------------------------------
POKEBALLS = [
    "ITEM_POKE_BALL",
    "ITEM_GREAT_BALL",
    "ITEM_ULTRA_BALL",
    "ITEM_MASTER_BALL",
    "ITEM_PREMIER_BALL",
    "ITEM_REPEAT_BALL",
    "ITEM_TIMER_BALL",
    "ITEM_NEST_BALL",
    "ITEM_NET_BALL",
    "ITEM_DIVE_BALL",
    "ITEM_LUXURY_BALL",
    "ITEM_HEAL_BALL",
    "ITEM_QUICK_BALL",
    "ITEM_DUSK_BALL",
    "ITEM_CHERISH_BALL",
]

# ---------------------------------------------------------------------------
# Encounter methods (wild_encounters.json)
# ---------------------------------------------------------------------------
ENCOUNTER_METHODS = [
    "grass",
    "water",
    "rock_smash",
    "fishing_old",
    "fishing_good",
    "fishing_super",
]
