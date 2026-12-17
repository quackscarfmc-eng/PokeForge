# PokeForge — data layer (SQLite): connections, settings, schema migration

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple

from .records import default_db_path
from .schema import SCHEMA_SQL, SCHEMA_VERSION


class DatabaseCore:
    """Connection management shared by every repository mixin: each thread
    transparently gets its own connection (WAL mode keeps them concurrent).
    Composed into pokeforge.db.Database together with the repository mixins."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or default_db_path()
        self._lock = threading.Lock()
        self._local = threading.local()
        self._registry: List[Tuple[int, sqlite3.Connection]] = []
        self._closed = False
        self._journaling = False  # suppresses journaling during undo replay
        self._deferred = False  # transaction manager: defer all commits
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        # bootstrap the schema once, on the creating thread's connection
        conn = self._new_conn()
        # Phase 3 integrity gate: an existing database missing a core table
        # (DROP TABLE / corruption / failed manual repair) must fail LOUDLY.
        # Running this BEFORE the CREATE TABLE IF NOT EXISTS bootstrap is what
        # makes the failure visible — the bootstrap would otherwise silently
        # resurrect the table empty and hide the data loss.
        self._integrity_gate(conn)
        conn.executescript(SCHEMA_SQL)
        self._migrate()
        conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()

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

    def _commit(self) -> None:
        """Commit helper honouring the transaction manager's deferred mode.

        While a transaction defers commits, repository methods' commits are
        no-ops; the transaction itself performs ONE atomic commit (or a
        rollback) after every queued database operation succeeded."""
        if not self._deferred:
            self.conn.commit()

    # tables every schema-v4+ database must have (both were introduced
    # together in schema v4; genuine pre-v4 legacy databases have neither)
    _V4_CORE_TABLES = ("transactions", "build_artifacts")

    def _integrity_gate(self, conn: sqlite3.Connection) -> None:
        """Fail before any migration runs when an existing PokeForge database
        is missing a table its schema version mandates.

        A dropped core table (corruption, tampering, a failed manual repair)
        must never be papered over: the schema bootstrap below uses
        CREATE TABLE IF NOT EXISTS, which would recreate it EMPTY and the
        data loss would be invisible. Raising here leaves the file untouched
        ("fail safely, explain the next action" — §8 Phase 3/§12)."""
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "projects" not in tables:
            return  # fresh (or foreign) file: the bootstrap below creates it
        present = [t for t in self._V4_CORE_TABLES if t in tables]
        if present and len(present) != len(self._V4_CORE_TABLES):
            missing = [t for t in self._V4_CORE_TABLES if t not in tables]
            raise sqlite3.OperationalError(
                "PokeForge database integrity check failed: table(s) %s are "
                "missing from an existing schema-v4+ database (dropped or "
                "corrupted?). The database was NOT modified. Restore it from "
                "a backup or a .pforge project archive instead of letting "
                "PokeForge recreate the table(s) empty." % ", ".join(missing))

    def _migrate(self) -> None:
        """Idempotent migrations for databases created by older versions."""
        cols = {r["name"] for r in self._query("PRAGMA table_info(projects)")}
        if "starter_area_distribution" not in cols:
            self.conn.execute(
                "ALTER TABLE projects ADD COLUMN starter_area_distribution "
                "INTEGER NOT NULL DEFAULT 1"
            )
            self._commit()
        move_cols = {r["name"] for r in self._query("PRAGMA table_info(moves)")}
        if "additional_effects" not in move_cols:
            self.conn.execute("ALTER TABLE moves ADD COLUMN additional_effects TEXT")
            self._commit()
        # smart builder: auto-fix audit trail on build checks
        bc_cols = {r["name"] for r in self._query("PRAGMA table_info(build_checks)")}
        for col, decl in (("fixes_json", "TEXT NOT NULL DEFAULT '[]'"),
                          ("build_mode", "TEXT NOT NULL DEFAULT ''"),
                          ("iterations", "INTEGER NOT NULL DEFAULT 0"),
                          # error-log system: path of the full untruncated
                          # per-build log file on disk (logs/builds/…)
                          ("log_file", "TEXT")):
            if col not in bc_cols:
                self.conn.execute(
                    "ALTER TABLE build_checks ADD COLUMN %s %s" % (col, decl)
                )
                self._commit()
        # roadmap P0-P4: project columns (emulator launcher F3.1, incremental
        # build control F0.3) - additive, safe on every old database
        for col, decl in (("emulator_path", "TEXT"),
                          ("last_build_ok", "INTEGER"),
                          ("last_build_at", "TEXT"),
                          ("last_build_duration_ms", "INTEGER")):
            if col not in cols:
                self.conn.execute("ALTER TABLE projects ADD COLUMN %s %s" % (col, decl))
        self._commit()
        # F1.1 sprite import: per-species icon palette index
        sp_cols = {r["name"] for r in self._query("PRAGMA table_info(species)")}
        if "icon_pal_index" not in sp_cols:
            self.conn.execute("ALTER TABLE species ADD COLUMN icon_pal_index INTEGER")
            self._commit()
        # schema v3 tables (build_events, effects_cache, forms, graphics_assets,
        # config_options, project_config_values, map_index, entity_journal) are
        # CREATE TABLE IF NOT EXISTS inside SCHEMA_SQL - re-run the script so a
        # database created by schema v2 gains them in place
        self.conn.executescript(SCHEMA_SQL)
        # schema v4: additive columns for pre-v4 databases (fresh databases
        # already declare these inside SCHEMA_SQL)
        cfg_cols = {r["name"] for r in self._query("PRAGMA table_info(config_options)")}
        for col, decl in (("is_conditional", "INTEGER NOT NULL DEFAULT 0"),
                          ("condition", "TEXT"),
                          ("unsupported", "INTEGER NOT NULL DEFAULT 0"),
                          ("unsupported_reason", "TEXT")):
            if col not in cfg_cols:
                self.conn.execute(
                    "ALTER TABLE config_options ADD COLUMN %s %s" % (col, decl))
                self._commit()
        fx_cols = {r["name"] for r in self._query("PRAGMA table_info(effects_cache)")}
        if "condition" not in fx_cols:
            self.conn.execute("ALTER TABLE effects_cache ADD COLUMN condition TEXT")
            self._commit()
        map_cols = {r["name"] for r in self._query("PRAGMA table_info(map_index)")}
        for col, decl in (("status", "TEXT NOT NULL DEFAULT 'ok'"),
                          ("error", "TEXT")):
            if col not in map_cols:
                self.conn.execute("ALTER TABLE map_index ADD COLUMN %s %s" % (col, decl))
                self._commit()
        form_cols = {r["name"] for r in self._query("PRAGMA table_info(forms)")}
        for col, decl in (("trigger_item", "TEXT"),
                           ("transformation_json", "TEXT")):
            if col not in form_cols:
                self.conn.execute("ALTER TABLE forms ADD COLUMN %s %s" % (col, decl))
                self._commit()
        self.conn.executescript(SCHEMA_SQL)
        # schema v5 (Phase 0 crash recovery + PF-101 + PF-105): additive
        # columns; fresh databases already declare these inside SCHEMA_SQL
        tx_cols = {r["name"] for r in self._query("PRAGMA table_info(transactions)")}
        for col, decl in (("resolved", "INTEGER NOT NULL DEFAULT 1"),
                          ("recovered_state", "TEXT"),
                          ("recovery_notes", "TEXT"),
                          ("resolved_at", "TEXT")):
            if col not in tx_cols:
                self.conn.execute(
                    "ALTER TABLE transactions ADD COLUMN %s %s" % (col, decl))
                self._commit()
        plan_cols = {r["name"] for r in self._query("PRAGMA table_info(change_plans)")}
        if "before_hashes_json" not in plan_cols:
            self.conn.execute(
                "ALTER TABLE change_plans ADD COLUMN before_hashes_json"
                " TEXT NOT NULL DEFAULT '{}'")
            self._commit()
        proj_cols = {r["name"] for r in self._query("PRAGMA table_info(projects)")}
        if "engine_lock_json" not in proj_cols:
            self.conn.execute("ALTER TABLE projects ADD COLUMN engine_lock_json TEXT")
            self._commit()
        self.conn.executescript(SCHEMA_SQL)
        self._commit()
        # keep the stored schema version in step with the code (the INSERT
        # OR IGNORE bootstrap never updates an existing row)
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        self._commit()

    def _query(self, sql: str, params: Any = ()) -> List[Dict[str, Any]]:
        cur = self.conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def _query_one(self, sql: str, params: Any = ()) -> Optional[Dict[str, Any]]:
        cur = self.conn.execute(sql, params)
        r = cur.fetchone()
        return dict(r) if r else None

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._query_one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._commit()
