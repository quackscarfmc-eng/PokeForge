# PokeForge — data layer (SQLite)
# Native desktop port of the Prisma/SQLite schema used by the web app.
# This is a NEW pythonic schema (snake_case); import_from_legacy_db() and
# import_bundle() bring data across from the original web app.

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

APP_NAME = "PokeForge"
APP_VERSION = "1.1.0"

SCHEMA_VERSION = 2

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
    next_species_id INTEGER NOT NULL DEFAULT 1524,
    next_move_id INTEGER NOT NULL DEFAULT 920,
    next_type_id INTEGER NOT NULL DEFAULT 20,
    next_ability_id INTEGER NOT NULL DEFAULT 300,
    next_item_id INTEGER NOT NULL DEFAULT 5001,
    next_status_id INTEGER NOT NULL DEFAULT 8,
    starter_area_distribution INTEGER NOT NULL DEFAULT 1,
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


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def default_db_path() -> str:
    env = os.environ.get("POKEFORGE_DB")
    if env:
        return env
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(xdg, "pokeforge", "pokeforge.db")


# ---------------------------------------------------------------------------
# Row conversion helpers
# ---------------------------------------------------------------------------


def row_decode(entity: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Decode JSON text columns and integer booleans into Python values."""
    out = dict(row)
    for col in JSON_COLUMNS.get(entity, []):
        if col in out and isinstance(out[col], str):
            try:
                out[col] = json.loads(out[col])
            except (ValueError, TypeError):
                out[col] = [] if col != "offensive_matrix" and col != "defensive_matrix" else {}
    for col in BOOL_COLUMNS.get(entity, []):
        if col in out and out[col] is not None:
            out[col] = bool(out[col])
    return out


def row_to_camel(entity: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a decoded snake_case row to the camelCase dict shape used by
    codegen (identical to the web app's entity shape)."""
    decoded = row_decode(entity, row)
    mapping = CAMEL_MAPS.get(entity)
    if not mapping:
        return decoded
    out: Dict[str, Any] = {}
    for k, v in decoded.items():
        out[mapping.get(k, k)] = v
    return out


def camel_to_row(entity: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a camelCase dict (web-app shape) to snake_case column values,
    JSON-encoding list/dict columns. Keys that don't map to a known column
    (e.g. nested 'learnsetMoves') are dropped. Entities without a field map
    are passed through (their data is already snake_case)."""
    mapping = CAMEL_MAPS.get(entity) or {}
    if not mapping:
        out = dict(data)
    else:
        reverse = {v: k for k, v in mapping.items()}
        valid_columns = set(mapping.keys()) | {"id", "project_id", "created_at",
                                               "updated_at"}
        out = {}
        for k, v in data.items():
            col = reverse.get(k, k)
            if col not in valid_columns:
                continue
            out[col] = v
    for col in JSON_COLUMNS.get(entity, []):
        if col in out and not isinstance(out[col], str):
            out[col] = json.dumps(out[col])
    for col in BOOL_COLUMNS.get(entity, []):
        if col in out and isinstance(out[col], bool):
            out[col] = 1 if out[col] else 0
    return out


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


class Database:
    """SQLite-backed repository for all PokeForge entities.

    Thread-safe by design: SQLite connections may only be used from the
    thread that created them, and the app runs builds/checks on worker
    threads while the UI keeps reading. Every thread therefore gets its
    own connection to the same file (WAL mode lets them run concurrently).
    All repository methods transparently use the calling thread's
    connection, so a Database instance created on the UI thread can be
    handed to a worker thread - the bug this fixes was:

        SQLite objects created in a thread can only be used in that
        same thread.
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or default_db_path()
        self._lock = threading.Lock()
        self._local = threading.local()
        self._registry: List[Tuple[int, sqlite3.Connection]] = []
        self._closed = False
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        # bootstrap the schema once, on the creating thread's connection
        conn = self._new_conn()
        conn.executescript(SCHEMA_SQL)
        self._migrate()
        conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()

    # -- connection management ------------------------------------------------

    @property
    def _is_memory(self) -> bool:
        return self.path in (":memory:", "")

    def _new_conn(self) -> sqlite3.Connection:
        """Open (and register) a connection for the CURRENT thread."""
        if self._is_memory:
            # One shared connection for :memory: (used by tests): there is no
            # file to reopen, so threads must share it.
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            with self._lock:
                self._local.conn = conn
                self._registry.append((threading.get_ident(), conn))
            return conn
        conn = sqlite3.connect(self.path)  # thread-local by default
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        with self._lock:
            self._local.conn = conn
            self._registry.append((threading.get_ident(), conn))
            self._prune_locked()
        return conn

    def _prune_locked(self) -> None:
        """Drop connections owned by threads that have exited (caller holds
        the lock). Their handles are simply released - GC closes them."""
        alive = {t.ident for t in threading.enumerate()}
        keep: List[Tuple[int, sqlite3.Connection]] = []
        for ident, conn in self._registry:
            if ident == threading.get_ident() or ident in alive:
                keep.append((ident, conn))
        self._registry = keep

    @property
    def conn(self) -> sqlite3.Connection:
        """The calling thread's connection (created on first use)."""
        if self._closed:
            raise sqlite3.ProgrammingError("database is closed")
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_conn()
        return conn

    def close(self) -> None:
        """Close every open connection. Only connections owned by live
        threads can be closed here; the rest are dropped for GC."""
        with self._lock:
            registry = list(self._registry)
            self._registry = []
            self._closed = True
        for _ident, conn in registry:
            try:
                conn.close()
            except sqlite3.ProgrammingError:
                # belongs to another (live) thread - let GC reclaim it
                pass

    def close_thread_connection(self) -> None:
        """Close the calling thread's connection (worker threads can call
        this when they finish to release file handles promptly).

        IMPORTANT: never replace self._local here - threading.local() is
        shared by all threads, so a replacement would silently detach every
        OTHER thread's cached connection. An orphaned connection that holds
        an open write transaction would then deadlock all writers until
        garbage collection. Only this thread's slot is cleared."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except sqlite3.ProgrammingError:
                pass
            self._local.conn = None  # clears ONLY this thread's slot
        with self._lock:
            ident = threading.get_ident()
            self._registry = [(i, c) for (i, c) in self._registry if i != ident]

    def _migrate(self) -> None:
        """Idempotent migrations for databases created by older versions."""
        cols = {r["name"] for r in self._query("PRAGMA table_info(projects)")}
        if "starter_area_distribution" not in cols:
            self.conn.execute(
                "ALTER TABLE projects ADD COLUMN starter_area_distribution "
                "INTEGER NOT NULL DEFAULT 1"
            )
            self.conn.commit()
        move_cols = {r["name"] for r in self._query("PRAGMA table_info(moves)")}
        if "additional_effects" not in move_cols:
            self.conn.execute("ALTER TABLE moves ADD COLUMN additional_effects TEXT")
            self.conn.commit()
        # smart builder: auto-fix audit trail on build checks
        bc_cols = {r["name"] for r in self._query("PRAGMA table_info(build_checks)")}
        for col, decl in (("fixes_json", "TEXT NOT NULL DEFAULT '[]'"),
                          ("build_mode", "TEXT NOT NULL DEFAULT ''"),
                          ("iterations", "INTEGER NOT NULL DEFAULT 0")):
            if col not in bc_cols:
                self.conn.execute(
                    "ALTER TABLE build_checks ADD COLUMN %s %s" % (col, decl)
                )
                self.conn.commit()

    # -- low-level helpers --------------------------------------------------

    def _query(self, sql: str, params: Any = ()) -> List[Dict[str, Any]]:
        cur = self.conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def _query_one(self, sql: str, params: Any = ()) -> Optional[Dict[str, Any]]:
        cur = self.conn.execute(sql, params)
        r = cur.fetchone()
        return dict(r) if r else None

    # -- settings -----------------------------------------------------------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._query_one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    # -- projects -----------------------------------------------------------

    def list_projects(self) -> List[Dict[str, Any]]:
        return self._query("SELECT * FROM projects ORDER BY updated_at DESC")

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def create_project(
        self,
        name: str,
        description: Optional[str] = None,
        base_path: Optional[str] = None,
        expansion_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        pid = new_id()
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO projects(id, name, description, base_path, expansion_version,"
            " created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
            (pid, name, description, base_path, expansion_version, ts, ts),
        )
        self.conn.commit()
        return self.get_project(pid)

    def update_project(self, project_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {
            "name", "description", "base_path", "expansion_version",
            "next_species_id", "next_move_id", "next_type_id", "next_ability_id",
            "next_item_id", "next_status_id", "starter_area_distribution",
        }
        sets, params = [], []
        for k, v in fields.items():
            if k in allowed and v is not None:
                sets.append("%s = ?" % k)
                params.append(v)
        if sets:
            sets.append("updated_at = ?")
            params.append(now_iso())
            params.append(project_id)
            self.conn.execute("UPDATE projects SET %s WHERE id = ?" % ", ".join(sets), params)
            self.conn.commit()
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        self.conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.conn.commit()

    def project_counts(self, project_id: str) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for key, table in [
            ("species", "species"), ("moves", "moves"), ("types", "types"),
            ("abilities", "abilities"), ("items", "items"), ("statuses", "statuses"),
            ("encounters", "encounters"), ("trainers", "trainers"),
            ("backups", "backups"), ("buildChecks", "build_checks"),
        ]:
            row = self._query_one(
                "SELECT COUNT(*) AS n FROM %s WHERE project_id = ?" % table, (project_id,)
            )
            counts[key] = row["n"] if row else 0
        return counts

    # -- generic entity CRUD --------------------------------------------------

    def list_entities(self, entity: str, project_id: str) -> List[Dict[str, Any]]:
        table = ENTITY_TABLES[entity]
        order = {
            "species": "species_id ASC",
            "moves": "move_id ASC",
            "types": "type_id ASC",
            "abilities": "ability_id ASC",
            "items": "item_id ASC",
            "statuses": "status_id ASC",
            "encounters": "map_label ASC, method ASC",
            "trainers": "created_at ASC",
        }.get(entity, "created_at ASC")
        rows = self._query(
            "SELECT * FROM %s WHERE project_id = ? ORDER BY %s" % (table, order),
            (project_id,),
        )
        out = []
        for r in rows:
            r = row_decode(entity, r)
            if entity == "species":
                r["learnset_moves"] = self._list_learnset(r["id"])
                r["evolutions"] = self._list_evolutions(r["id"])
            elif entity == "trainers":
                r["party"] = self._list_party(r["id"])
            out.append(r)
        return out

    def get_entity(self, entity: str, entity_id: str) -> Optional[Dict[str, Any]]:
        table = ENTITY_TABLES[entity]
        row = self._query_one("SELECT * FROM %s WHERE id = ?" % table, (entity_id,))
        if not row:
            return None
        row = row_decode(entity, row)
        if entity == "species":
            row["learnset_moves"] = self._list_learnset(row["id"])
            row["evolutions"] = self._list_evolutions(row["id"])
        elif entity == "trainers":
            row["party"] = self._list_party(row["id"])
        return row

    def find_by_constant(self, entity: str, constant: str,
                         project_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Find an entity by constant name. Scope by project when given
        (constants are unique per project, not globally)."""
        table = ENTITY_TABLES[entity]
        if project_id:
            return self._query_one(
                "SELECT * FROM %s WHERE constant_name = ? AND project_id = ?" % table,
                (constant, project_id),
            )
        return self._query_one(
            "SELECT * FROM %s WHERE constant_name = ?" % table, (constant,)
        )

    def create_entity(self, entity: str, project_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """data is snake_case column dict; nested learnset/evolutions/party for
        species/trainers are given as 'learnset_moves'/'evolutions'/'party' lists."""
        table = ENTITY_TABLES[entity]
        data = self._encode_values(entity, data)
        eid = data.get("id") or new_id()
        ts = now_iso()
        cols = [k for k in data.keys() if k not in ("id", "project_id", "created_at", "updated_at",
                                                    "learnset_moves", "evolutions", "party")]
        col_names = ["id", "project_id", "created_at", "updated_at"] + cols
        placeholders = ["?"] * len(col_names)
        values = [eid, project_id, ts, ts] + [data[c] for c in cols]
        self.conn.execute(
            "INSERT INTO %s(%s) VALUES(%s)" % (table, ", ".join(col_names), ", ".join(placeholders)),
            values,
        )
        if entity == "species":
            for m in data.get("learnset_moves") or []:
                self.conn.execute(
                    "INSERT INTO level_up_moves(id, species_id, level, move_constant, created_at)"
                    " VALUES(?,?,?,?,?)",
                    (new_id(), eid, int(m["level"]), m["move_constant"], ts),
                )
            for e in data.get("evolutions") or []:
                self.conn.execute(
                    "INSERT INTO evolutions(id, species_id, method, param, target_species, created_at)"
                    " VALUES(?,?,?,?,?,?)",
                    (new_id(), eid, e["method"], e["param"], e["target_species"], ts),
                )
        elif entity == "trainers":
            for i, p in enumerate(data.get("party") or []):
                self._insert_party_member(eid, p, i, ts)
        self.conn.commit()
        return self.get_entity(entity, eid)

    def update_entity(self, entity: str, entity_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        table = ENTITY_TABLES[entity]
        data = self._encode_values(entity, data)
        skip = {"id", "project_id", "created_at", "updated_at",
                "learnset_moves", "evolutions", "party"}
        sets, params = [], []
        for k, v in data.items():
            if k in skip:
                continue
            sets.append("%s = ?" % k)
            params.append(v)
        if sets:
            sets.append("updated_at = ?")
            params.append(now_iso())
            params.append(entity_id)
            self.conn.execute("UPDATE %s SET %s WHERE id = ?" % (table, ", ".join(sets)), params)
        ts = now_iso()
        if entity == "species":
            if data.get("learnset_moves") is not None:
                self.conn.execute("DELETE FROM level_up_moves WHERE species_id = ?", (entity_id,))
                for m in data["learnset_moves"]:
                    self.conn.execute(
                        "INSERT INTO level_up_moves(id, species_id, level, move_constant, created_at)"
                        " VALUES(?,?,?,?,?)",
                        (new_id(), entity_id, int(m["level"]), m["move_constant"], ts),
                    )
            if data.get("evolutions") is not None:
                self.conn.execute("DELETE FROM evolutions WHERE species_id = ?", (entity_id,))
                for e in data["evolutions"]:
                    self.conn.execute(
                        "INSERT INTO evolutions(id, species_id, method, param, target_species, created_at)"
                        " VALUES(?,?,?,?,?,?)",
                        (new_id(), entity_id, e["method"], e["param"], e["target_species"], ts),
                    )
        elif entity == "trainers" and data.get("party") is not None:
            self.conn.execute("DELETE FROM trainer_party WHERE trainer_id = ?", (entity_id,))
            for i, p in enumerate(data["party"]):
                self._insert_party_member(entity_id, p, i, ts)
        self.conn.commit()
        return self.get_entity(entity, entity_id)

    def delete_entity(self, entity: str, entity_id: str) -> None:
        table = ENTITY_TABLES[entity]
        self.conn.execute("DELETE FROM %s WHERE id = ?" % table, (entity_id,))
        self.conn.commit()

    def _encode_values(self, entity: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Defensively JSON-encode list/dict values in JSON columns and coerce
        booleans for int-bool columns, so callers may pass decoded values."""
        out = dict(data)
        for col in JSON_COLUMNS.get(entity, []):
            if col in out and out[col] is not None and not isinstance(out[col], str):
                out[col] = json.dumps(out[col])
        for col in BOOL_COLUMNS.get(entity, []):
            if col in out and isinstance(out[col], bool):
                out[col] = 1 if out[col] else 0
        if entity == "trainers":
            for col in ("ai_flags", "items"):
                if col in out and out[col] is not None and not isinstance(out[col], str):
                    out[col] = json.dumps(out[col])
        if entity == "trainer_party" and "moves" in out and out["moves"] is not None \
                and not isinstance(out["moves"], str):
            out["moves"] = json.dumps(out["moves"])
        return out

    def _insert_party_member(self, trainer_id: str, p: Dict[str, Any], position: int, ts: str) -> None:
        moves = p.get("moves") or []
        if not isinstance(moves, str):
            moves = json.dumps(moves)
        self.conn.execute(
            "INSERT INTO trainer_party(id, trainer_id, species_constant, level, iv,"
            " ability_constant, held_item_constant, gender, nature_constant, is_shiny,"
            " moves, ball_constant, form_id, position, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                new_id(), trainer_id, p.get("species_constant", ""), p.get("level", 50),
                p.get("iv", 0), p.get("ability_constant"), p.get("held_item_constant"),
                p.get("gender"), p.get("nature_constant"),
                1 if p.get("is_shiny") else 0, moves, p.get("ball_constant"),
                p.get("form_id"), position, ts,
            ),
        )

    def _list_learnset(self, species_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT level, move_constant FROM level_up_moves WHERE species_id = ?"
            " ORDER BY level ASC, created_at ASC",
            (species_id,),
        )
        return [{"level": r["level"], "move_constant": r["move_constant"]} for r in rows]

    def _list_evolutions(self, species_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT method, param, target_species FROM evolutions WHERE species_id = ?"
            " ORDER BY created_at ASC",
            (species_id,),
        )
        return [
            {"method": r["method"], "param": r["param"], "target_species": r["target_species"]}
            for r in rows
        ]

    def evolution_referrers(self, constant_name: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT e.*, s.constant_name AS source_constant, s.species_name AS source_name"
            " FROM evolutions e JOIN species s ON s.id = e.species_id"
            " WHERE e.target_species = ?",
            (constant_name,),
        )

    def _list_party(self, trainer_id: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM trainer_party WHERE trainer_id = ? ORDER BY position ASC",
            (trainer_id,),
        )
        out = []
        for r in rows:
            r = row_decode("trainer_party", r)
            out.append(r)
        return out

    # -- next-id helpers ------------------------------------------------------

    NEXT_ID_COLUMN = {
        "species": "next_species_id",
        "moves": "next_move_id",
        "types": "next_type_id",
        "abilities": "next_ability_id",
        "items": "next_item_id",
        "statuses": "next_status_id",
    }

    def next_id_for(self, entity: str, project_id: str) -> int:
        project = self.get_project(project_id)
        col = self.NEXT_ID_COLUMN[entity]
        return project[col] if project else 0

    def bump_next_id(self, entity: str, project_id: str, used_id: int) -> None:
        project = self.get_project(project_id)
        col = self.NEXT_ID_COLUMN[entity]
        if project and project[col] <= used_id:
            self.update_project(project_id, {col: used_id + 1})

    # -- backups ---------------------------------------------------------------

    def snapshot_project(self, project_id: str) -> Dict[str, Any]:
        return {
            "species": self.list_entities("species", project_id),
            "moves": self.list_entities("moves", project_id),
            "types": self.list_entities("types", project_id),
            "abilities": self.list_entities("abilities", project_id),
            "items": self.list_entities("items", project_id),
            "statuses": self.list_entities("statuses", project_id),
            "encounters": self.list_entities("encounters", project_id),
            "trainers": self.list_entities("trainers", project_id),
        }

    def create_backup(
        self,
        project_id: str,
        label: str,
        entity_type: Optional[str] = None,
        entity_constant: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        snapshot = self.snapshot_project(project_id)
        snapshot_json = json.dumps(snapshot)
        bid = new_id()
        self.conn.execute(
            "INSERT INTO backups(id, project_id, label, snapshot_json, entity_type,"
            " entity_constant, size_bytes, files_json, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                bid, project_id, label, snapshot_json, entity_type, entity_constant,
                len(snapshot_json), json.dumps(files or []), now_iso(),
            ),
        )
        self.conn.commit()
        return self._query_one("SELECT * FROM backups WHERE id = ?", (bid,))

    def list_backups(self, project_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT id, project_id, label, entity_type, entity_constant, size_bytes,"
            " files_json, created_at FROM backups WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        for r in rows:
            r["files"] = json.loads(r.pop("files_json") or "[]")
        return rows

    def get_backup(self, backup_id: str) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM backups WHERE id = ?", (backup_id,))

    def delete_backup(self, backup_id: str) -> None:
        self.conn.execute("DELETE FROM backups WHERE id = ?", (backup_id,))
        self.conn.commit()

    def restore_backup(self, backup_id: str) -> str:
        """Restore DB state from a backup. Returns the backup label."""
        backup = self.get_backup(backup_id)
        if not backup:
            raise KeyError("Backup not found")
        project_id = backup["project_id"]
        snapshot = json.loads(backup["snapshot_json"])

        # Auto-backup current state first so the restore can be undone.
        self.create_backup(project_id, 'Auto-backup before restoring "%s"' % backup["label"])

        for table in ["species", "moves", "types", "abilities", "items", "statuses",
                      "encounters", "trainers"]:
            self.conn.execute("DELETE FROM %s WHERE project_id = ?" % table, (project_id,))

        def reinsert(entity: str, records: List[Dict[str, Any]]) -> None:
            for rec in records:
                data = dict(rec)
                data.pop("id", None)
                data.pop("created_at", None)
                data.pop("updated_at", None)
                if entity == "species":
                    data["learnset_moves"] = data.pop("learnset_moves", []) or []
                    data["evolutions"] = data.pop("evolutions", []) or []
                if entity == "trainers":
                    data["party"] = data.pop("party", []) or []
                # Re-encode JSON columns back to text
                for col in JSON_COLUMNS.get(entity, []):
                    if col in data and not isinstance(data[col], str):
                        data[col] = json.dumps(data[col])
                for col in BOOL_COLUMNS.get(entity, []):
                    if col in data and isinstance(data[col], bool):
                        data[col] = 1 if data[col] else 0
                self.create_entity(entity, project_id, data)

        reinsert("species", snapshot.get("species", []))
        reinsert("moves", snapshot.get("moves", []))
        reinsert("types", snapshot.get("types", []))
        reinsert("abilities", snapshot.get("abilities", []))
        reinsert("items", snapshot.get("items", []))
        reinsert("statuses", snapshot.get("statuses", []))
        reinsert("encounters", snapshot.get("encounters", []))
        reinsert("trainers", snapshot.get("trainers", []))
        return backup["label"]

    # -- change plans ----------------------------------------------------------

    def save_plan(
        self,
        project_id: str,
        plan,  # codegen.ChangePlan
    ) -> str:
        plan_id = new_id()
        ts = now_iso()
        self.conn.execute(
            "INSERT INTO change_plans(id, project_id, mode, entity_type, entity_constant,"
            " status, steps_json, warnings_json, errors_json, generated_code, summary,"
            " is_blocked, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                plan_id, project_id, plan.mode, plan.entity_type, plan.entity_constant,
                "failed" if plan.is_blocked else "validated",
                json.dumps([s.__dict__ for s in plan.steps]),
                json.dumps(plan.warnings), json.dumps(plan.errors), plan.generated_code,
                "%s %s %s" % (plan.mode, plan.entity_type, plan.entity_constant),
                1 if plan.is_blocked else 0, ts, ts,
            ),
        )
        self.conn.commit()
        return plan_id

    def get_plan(self, plan_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM change_plans WHERE id = ?", (plan_id,))
        if row:
            row["steps"] = json.loads(row.pop("steps_json") or "[]")
            row["warnings"] = json.loads(row.pop("warnings_json") or "[]")
            row["errors"] = json.loads(row.pop("errors_json") or "[]")
        return row

    def list_plans(self, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM change_plans WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )

    def mark_plan_applied(self, plan_id: str) -> None:
        self.conn.execute(
            "UPDATE change_plans SET status = 'applied', applied_at = ?, updated_at = ?"
            " WHERE id = ?",
            (now_iso(), now_iso(), plan_id),
        )
        self.conn.commit()

    # -- build checks ------------------------------------------------------------

    def save_build_check(
        self,
        project_id: str,
        ok: bool,
        returncode: int,
        stdout: str,
        stderr: str,
        errors: List[Dict[str, Any]],
        warnings: List[str],
        duration_ms: int,
        triggered_by: str = "manual",
        fixes: Optional[List[Dict[str, Any]]] = None,
        build_mode: str = "",
        iterations: int = 0,
    ) -> Dict[str, Any]:
        cid = new_id()
        self.conn.execute(
            "INSERT INTO build_checks(id, project_id, ok, returncode, stdout, stderr,"
            " errors_json, warnings_json, duration_ms, triggered_by, created_at,"
            " fixes_json, build_mode, iterations)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid, project_id, 1 if ok else 0, returncode, stdout, stderr,
                json.dumps(errors), json.dumps(warnings), duration_ms, triggered_by,
                now_iso(), json.dumps(fixes or []), build_mode, iterations,
            ),
        )
        self.conn.commit()
        return self._query_one("SELECT * FROM build_checks WHERE id = ?", (cid,))

    def list_build_checks(self, project_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM build_checks WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        for r in rows:
            r["errors"] = json.loads(r.pop("errors_json") or "[]")
            r["warnings"] = json.loads(r.pop("warnings_json") or "[]")
            r["fixes"] = json.loads(r.pop("fixes_json") or "[]")
            r["build_mode"] = r.pop("build_mode") or ""
            r["iterations"] = r.pop("iterations") or 0
            r["ok"] = bool(r["ok"])
        return rows
