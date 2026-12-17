# PokeForge — data layer (SQLite)
# Native desktop port of the Prisma/SQLite schema used by the web app.
# This is a NEW pythonic schema (snake_case); import_from_legacy_db() and
# import_bundle() bring data across from the original web app.

# Pure schema/field-map data: no imports needed.

APP_NAME = "PokeForge"
APP_VERSION = "1.4.0"

SCHEMA_VERSION = 5

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    base_path TEXT,
    expansion_version TEXT,
    emulator_path TEXT,
    last_build_ok INTEGER,
    last_build_at TEXT,
    last_build_duration_ms INTEGER,
    next_species_id INTEGER NOT NULL DEFAULT 1524,
    next_move_id INTEGER NOT NULL DEFAULT 920,
    next_type_id INTEGER NOT NULL DEFAULT 20,
    next_ability_id INTEGER NOT NULL DEFAULT 300,
    next_item_id INTEGER NOT NULL DEFAULT 5001,
    next_status_id INTEGER NOT NULL DEFAULT 8,
    starter_area_distribution INTEGER NOT NULL DEFAULT 1,
    -- schema v5 (PF-101): the pinned engine revision lock recorded at
    -- project creation (repo URL, commit SHA, submodule SHAs, profile,
    -- generator version, toolchain lock) — see services/engine_lock.py
    engine_lock_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS species (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    species_id INTEGER NOT NULL,
    species_name TEXT NOT NULL,
    national_dex_num INTEGER,
    hoenn_dex_num INTEGER,
    category_name TEXT,
    description TEXT,
    base_hp INTEGER NOT NULL DEFAULT 50,
    base_attack INTEGER NOT NULL DEFAULT 50,
    base_defense INTEGER NOT NULL DEFAULT 50,
    base_speed INTEGER NOT NULL DEFAULT 50,
    base_sp_attack INTEGER NOT NULL DEFAULT 50,
    base_sp_defense INTEGER NOT NULL DEFAULT 50,
    ev_yield_hp INTEGER NOT NULL DEFAULT 0,
    ev_yield_attack INTEGER NOT NULL DEFAULT 0,
    ev_yield_defense INTEGER NOT NULL DEFAULT 0,
    ev_yield_speed INTEGER NOT NULL DEFAULT 0,
    ev_yield_sp_attack INTEGER NOT NULL DEFAULT 0,
    ev_yield_sp_defense INTEGER NOT NULL DEFAULT 0,
    types TEXT NOT NULL DEFAULT '[]',
    catch_rate INTEGER NOT NULL DEFAULT 45,
    exp_yield INTEGER NOT NULL DEFAULT 100,
    gender_ratio INTEGER NOT NULL DEFAULT 127,
    egg_cycles INTEGER NOT NULL DEFAULT 20,
    friendship INTEGER NOT NULL DEFAULT 70,
    growth_rate TEXT NOT NULL DEFAULT 'GROWTH_MEDIUM_FAST',
    egg_groups TEXT NOT NULL DEFAULT '[]',
    abilities TEXT NOT NULL DEFAULT '[]',
    body_color TEXT NOT NULL DEFAULT 'BODY_COLOR_RED',
    no_flip INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 10,
    weight INTEGER NOT NULL DEFAULT 250,
    front_pic_symbol TEXT,
    back_pic_symbol TEXT,
    icon_symbol TEXT,
    footprint_symbol TEXT,
    palette_symbol TEXT,
    shiny_palette_symbol TEXT,
    front_anim_id TEXT NOT NULL DEFAULT 'ANIM_V_JOLT',
    back_anim_id TEXT NOT NULL DEFAULT 'BACK_ANIM_CONCAVE_ARC_SMALL',
    front_pic_width INTEGER NOT NULL DEFAULT 64,
    front_pic_height INTEGER NOT NULL DEFAULT 64,
    back_pic_width INTEGER NOT NULL DEFAULT 64,
    back_pic_height INTEGER NOT NULL DEFAULT 64,
    cry_id TEXT NOT NULL DEFAULT 'CRY_BULBASAUR',
    icon_pal_index INTEGER,
    sprite_front_data_url TEXT,
    flags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_species_project ON species(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_species_project_constant ON species(project_id, constant_name);

CREATE TABLE IF NOT EXISTS level_up_moves (
    id TEXT PRIMARY KEY,
    species_id TEXT NOT NULL REFERENCES species(id) ON DELETE CASCADE,
    level INTEGER NOT NULL,
    move_constant TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lum_species ON level_up_moves(species_id);

CREATE TABLE IF NOT EXISTS evolutions (
    id TEXT PRIMARY KEY,
    species_id TEXT NOT NULL REFERENCES species(id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    param TEXT NOT NULL,
    target_species TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evo_species ON evolutions(species_id);
CREATE INDEX IF NOT EXISTS idx_evo_target ON evolutions(target_species);

CREATE TABLE IF NOT EXISTS moves (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    move_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    effect TEXT NOT NULL DEFAULT 'EFFECT_HIT',
    power INTEGER NOT NULL DEFAULT 40,
    type TEXT NOT NULL DEFAULT 'TYPE_NORMAL',
    category TEXT NOT NULL DEFAULT 'CATEGORY_PHYSICAL',
    target TEXT NOT NULL DEFAULT 'MOVE_TARGET_SELECTED',
    pp INTEGER NOT NULL DEFAULT 35,
    accuracy INTEGER NOT NULL DEFAULT 100,
    priority INTEGER NOT NULL DEFAULT 0,
    crit_stage INTEGER NOT NULL DEFAULT 0,
    flags TEXT NOT NULL DEFAULT '[]',
    additional_effects TEXT,
    battle_script TEXT,
    contest_type TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_moves_project ON moves(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_moves_project_constant ON moves(project_id, constant_name);

CREATE TABLE IF NOT EXISTS types (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    type_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    color_hex TEXT NOT NULL DEFAULT '#8B5CF6',
    icon_emoji TEXT,
    offensive_matrix TEXT NOT NULL DEFAULT '{}',
    defensive_matrix TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_types_project ON types(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_types_project_constant ON types(project_id, constant_name);

CREATE TABLE IF NOT EXISTS abilities (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    ability_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    effect_flags TEXT NOT NULL DEFAULT '[]',
    battle_script TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abilities_project ON abilities(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_abilities_project_constant ON abilities(project_id, constant_name);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    pocket TEXT NOT NULL DEFAULT 'POCKET_ITEMS',
    price INTEGER NOT NULL DEFAULT 0,
    effect TEXT NOT NULL DEFAULT 'ITEM_EFFECT_NONE',
    hold_effect TEXT NOT NULL DEFAULT 'HOLD_EFFECT_NONE',
    fling_power INTEGER NOT NULL DEFAULT 0,
    importance INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'ITEM_CATEGORY_ITEMS',
    is_tm INTEGER NOT NULL DEFAULT 0,
    tm_move_constant TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_project ON items(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_items_project_constant ON items(project_id, constant_name);

CREATE TABLE IF NOT EXISTS statuses (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    constant_name TEXT NOT NULL,
    status_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    category TEXT NOT NULL DEFAULT 'volatile',
    is_volatile INTEGER NOT NULL DEFAULT 1,
    battle_script TEXT,
    icon_emoji TEXT,
    color_hex TEXT NOT NULL DEFAULT '#A855F7',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_statuses_project ON statuses(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_statuses_project_constant ON statuses(project_id, constant_name);

CREATE TABLE IF NOT EXISTS encounters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    map_label TEXT NOT NULL,
    location TEXT NOT NULL,
    method TEXT NOT NULL,
    species_constant TEXT NOT NULL,
    min_level INTEGER NOT NULL DEFAULT 2,
    max_level INTEGER NOT NULL DEFAULT 5,
    encounter_rate INTEGER NOT NULL DEFAULT 20,
    held_item_constant TEXT,
    form_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_encounters_project ON encounters(project_id);
CREATE INDEX IF NOT EXISTS idx_encounters_map ON encounters(map_label);

CREATE TABLE IF NOT EXISTS trainers (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trainer_class TEXT NOT NULL,
    trainer_name TEXT NOT NULL,
    intro_text TEXT,
    defeat_text TEXT,
    rematch_defeat_text TEXT,
    rematch_num INTEGER NOT NULL DEFAULT 0,
    party_size INTEGER NOT NULL DEFAULT 1,
    ai_flags TEXT NOT NULL DEFAULT '["AI_FLAG_CHECK_BAD_MOVE"]',
    double_battle INTEGER NOT NULL DEFAULT 0,
    items TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trainers_project ON trainers(project_id);

CREATE TABLE IF NOT EXISTS trainer_party (
    id TEXT PRIMARY KEY,
    trainer_id TEXT NOT NULL REFERENCES trainers(id) ON DELETE CASCADE,
    species_constant TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 50,
    iv INTEGER NOT NULL DEFAULT 0,
    ability_constant TEXT,
    held_item_constant TEXT,
    gender TEXT,
    nature_constant TEXT,
    is_shiny INTEGER NOT NULL DEFAULT 0,
    moves TEXT NOT NULL DEFAULT '[]',
    ball_constant TEXT,
    form_id INTEGER,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_party_trainer ON trainer_party(trainer_id);

CREATE TABLE IF NOT EXISTS change_plans (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    mode TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_constant TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    steps_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    errors_json TEXT NOT NULL DEFAULT '[]',
    generated_code TEXT,
    summary TEXT,
    is_blocked INTEGER NOT NULL DEFAULT 0,
    -- PF-105 source conflict guard: SHA-256 of every target file when the
    -- plan was created; apply re-verifies + refuses on external drift
    before_hashes_json TEXT NOT NULL DEFAULT '{}',
    applied_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plans_project ON change_plans(project_id);

CREATE TABLE IF NOT EXISTS backups (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    entity_type TEXT,
    entity_constant TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    files_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_backups_project ON backups(project_id);

CREATE TABLE IF NOT EXISTS build_checks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    ok INTEGER NOT NULL,
    returncode INTEGER NOT NULL,
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    errors_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    triggered_by TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_buildchecks_project ON build_checks(project_id);

-- Roadmap P0-P4 additions (schema v3) -------------------------------------

-- F0.5 build journal: every streamed build event, for the log viewer
CREATE TABLE IF NOT EXISTS build_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    check_id TEXT NOT NULL REFERENCES build_checks(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    stream TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_buildevents_check ON build_events(check_id);

-- F1.4 effect catalog: parsed from the checkout's effect headers
CREATE TABLE IF NOT EXISTS effects_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    constant TEXT NOT NULL,
    description TEXT,
    source_file TEXT,
    source_line INTEGER,
    condition TEXT,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_effectscache ON effects_cache(project_id, kind);

-- F1.3 form system (Mega Evolution / regional variants)
CREATE TABLE IF NOT EXISTS forms (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    species_constant TEXT NOT NULL,
    form_index INTEGER NOT NULL,
    constant TEXT NOT NULL,
    form_name TEXT,
    stats_json TEXT NOT NULL DEFAULT '{}',
    types_json TEXT NOT NULL DEFAULT '[]',
    abilities_json TEXT NOT NULL DEFAULT '[]',
    graphics_prefix TEXT,
    template TEXT,
    trigger_item TEXT,
    transformation_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_forms_project ON forms(project_id);

-- F1.1/F1.5 sprite + icon import tracking (overwrite safety)
CREATE TABLE IF NOT EXISTS graphics_assets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    entity_kind TEXT NOT NULL,
    entity_constant TEXT NOT NULL,
    slot TEXT NOT NULL,
    source_path TEXT,
    palette_json TEXT,
    checksum TEXT,
    imported_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gfxassets ON graphics_assets(project_id, entity_constant);

-- F2.1 config center: registry of include/config options + per-project values
CREATE TABLE IF NOT EXISTS config_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    header TEXT NOT NULL,
    name TEXT NOT NULL,
    default_value TEXT,
    description TEXT,
    is_conditional INTEGER NOT NULL DEFAULT 0,
    condition TEXT,
    unsupported INTEGER NOT NULL DEFAULT 0,
    unsupported_reason TEXT,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_configopts ON config_options(project_id, header);

CREATE TABLE IF NOT EXISTS project_config_values (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    header TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_configvals ON project_config_values(project_id, header, name);

-- F2.2 map index: parsed from data/maps/*/map.json
CREATE TABLE IF NOT EXISTS map_index (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    map_label TEXT NOT NULL,
    map_name TEXT,
    section TEXT,
    source_path TEXT,
    status TEXT NOT NULL DEFAULT 'ok',
    error TEXT,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mapindex ON map_index(project_id);

-- F4.2 entity journal: every create/update/delete, reviewable + revertible
CREATE TABLE IF NOT EXISTS entity_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    entity TEXT NOT NULL,
    entity_id TEXT,
    entity_constant TEXT,
    action TEXT NOT NULL,
    fields_json TEXT NOT NULL DEFAULT '{}',
    before_json TEXT,
    summary TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_journal_project ON entity_journal(project_id);

-- Schema v4 (reliability + mechanics + build artifacts) -------------------

-- PF-001..003: journal of every project transaction (state transitions,
-- touched files, before/after hashes, rollback outcomes)
CREATE TABLE IF NOT EXISTS transactions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    label TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'apply',
    state TEXT NOT NULL,
    state_history_json TEXT NOT NULL DEFAULT '[]',
    files_json TEXT NOT NULL DEFAULT '[]',
    hashes_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    -- schema v5 (Phase 0 crash recovery): what startup recovery did with
    -- an unresolved transaction; `resolved` stays 0 until the user
    -- acknowledges the recovery report in the Recovery Centre
    resolved INTEGER NOT NULL DEFAULT 1,
    recovered_state TEXT,
    recovery_notes TEXT,
    resolved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transactions_project ON transactions(project_id, created_at);

-- PF-008/PF-028: the EXACT ROM a successful build produced (the emulator
-- launches this artifact, never a newest-.gba guess)
CREATE TABLE IF NOT EXISTS build_artifacts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    build_check_id TEXT,
    rom_path TEXT NOT NULL,
    rom_sha1 TEXT,
    rom_size INTEGER,
    fingerprint TEXT,
    manifest_json TEXT,
    validation_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_artifacts_project ON build_artifacts(project_id, created_at);

-- P2 (PF-020..025): visual battle-mechanics graphs for moves, abilities,
-- statuses, items and custom battle conditions
CREATE TABLE IF NOT EXISTS mechanics (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    entity_constant TEXT NOT NULL,
    graph_json TEXT NOT NULL DEFAULT '{"nodes": [], "edges": {}}',
    generated_script TEXT,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mechanics_entity ON mechanics(project_id, kind, entity_constant);
CREATE INDEX IF NOT EXISTS idx_mechanics_project ON mechanics(project_id);
"""

# ---------------------------------------------------------------------------
# Field maps: snake_case (DB) -> camelCase (codegen / legacy web format)
# ---------------------------------------------------------------------------

SPECIES_CAMEL = {
    "constant_name": "constantName",
    "species_id": "speciesId",
    "species_name": "speciesName",
    "national_dex_num": "nationalDexNum",
    "hoenn_dex_num": "hoennDexNum",
    "category_name": "categoryName",
    "description": "description",
    "base_hp": "baseHP",
    "base_attack": "baseAttack",
    "base_defense": "baseDefense",
    "base_speed": "baseSpeed",
    "base_sp_attack": "baseSpAttack",
    "base_sp_defense": "baseSpDefense",
    "ev_yield_hp": "evYieldHP",
    "ev_yield_attack": "evYieldAttack",
    "ev_yield_defense": "evYieldDefense",
    "ev_yield_speed": "evYieldSpeed",
    "ev_yield_sp_attack": "evYieldSpAttack",
    "ev_yield_sp_defense": "evYieldSpDefense",
    "types": "types",
    "catch_rate": "catchRate",
    "exp_yield": "expYield",
    "gender_ratio": "genderRatio",
    "egg_cycles": "eggCycles",
    "friendship": "friendship",
    "growth_rate": "growthRate",
    "egg_groups": "eggGroups",
    "abilities": "abilities",
    "body_color": "bodyColor",
    "no_flip": "noFlip",
    "height": "height",
    "weight": "weight",
    "front_pic_symbol": "frontPicSymbol",
    "back_pic_symbol": "backPicSymbol",
    "icon_symbol": "iconSymbol",
    "footprint_symbol": "footprintSymbol",
    "palette_symbol": "paletteSymbol",
    "shiny_palette_symbol": "shinyPaletteSymbol",
    "front_anim_id": "frontAnimId",
    "back_anim_id": "backAnimId",
    "front_pic_width": "frontPicWidth",
    "front_pic_height": "frontPicHeight",
    "back_pic_width": "backPicWidth",
    "back_pic_height": "backPicHeight",
    "cry_id": "cryId",
    "sprite_front_data_url": "spriteFrontDataUrl",
    "icon_pal_index": "iconPalIndex",
    "flags": "flags",
}

JSON_COLUMNS = {
    "species": ["types", "egg_groups", "abilities", "flags"],
    "moves": ["flags", "additional_effects"],
    "types": ["offensive_matrix", "defensive_matrix"],
    "abilities": ["effect_flags"],
    "trainers": ["ai_flags", "items"],
    "trainer_party": ["moves"],
}

BOOL_COLUMNS = {
    "species": ["no_flip"],
    "items": ["is_tm"],
    "statuses": ["is_volatile"],
    "trainers": ["double_battle"],
    "trainer_party": ["is_shiny"],
}

CAMEL_MAPS = {
    "species": SPECIES_CAMEL,
    "moves": {
        "constant_name": "constantName", "move_id": "moveId", "name": "name",
        "description": "description", "effect": "effect", "power": "power",
        "type": "type", "category": "category", "target": "target", "pp": "pp",
        "accuracy": "accuracy", "priority": "priority", "crit_stage": "critStage",
        "flags": "flags", "additional_effects": "additionalEffects",
        "battle_script": "battleScript", "contest_type": "contestType",
    },
    "types": {
        "constant_name": "constantName", "type_id": "typeId", "name": "name",
        "description": "description", "color_hex": "colorHex", "icon_emoji": "iconEmoji",
        "offensive_matrix": "offensiveMatrix", "defensive_matrix": "defensiveMatrix",
    },
    "abilities": {
        "constant_name": "constantName", "ability_id": "abilityId", "name": "name",
        "description": "description", "effect_flags": "effectFlags",
        "battle_script": "battleScript",
    },
    "items": {
        "constant_name": "constantName", "item_id": "itemId", "name": "name",
        "description": "description", "pocket": "pocket", "price": "price",
        "effect": "effect", "hold_effect": "holdEffect", "fling_power": "flingPower",
        "importance": "importance", "category": "category", "is_tm": "isTM",
        "tm_move_constant": "tmMoveConstant",
    },
    "statuses": {
        "constant_name": "constantName", "status_id": "statusId", "name": "name",
        "description": "description", "category": "category", "is_volatile": "isVolatile",
        "battle_script": "battleScript", "icon_emoji": "iconEmoji", "color_hex": "colorHex",
    },
}

# every project-owned table that full snapshots (PF-004) must cover
SNAPSHOT_TABLES = (
    "species", "moves", "types", "abilities", "items", "statuses",
    "encounters", "trainers", "forms", "graphics_assets",
    "project_config_values", "mechanics",
)

ENTITY_TABLES = {
    "species": "species",
    "moves": "moves",
    "types": "types",
    "abilities": "abilities",
    "items": "items",
    "statuses": "statuses",
    "encounters": "encounters",
    "trainers": "trainers",
}
