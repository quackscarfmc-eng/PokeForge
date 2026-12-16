# PokeForge — data layer (SQLite)
#
# Native desktop port of the Prisma/SQLite schema used by the web app.
# This is a NEW pythonic schema (snake_case); import_from_legacy_db() and
# import_bundle() bring data across from the original web app.
#
# The historical db.py god class is decomposed into focused mixins; Database
# below composes them, so every `from pokeforge.db import X` keeps working.

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .schema import (APP_NAME, APP_VERSION, BOOL_COLUMNS, CAMEL_MAPS,
                     ENTITY_TABLES, JSON_COLUMNS, SCHEMA_SQL, SCHEMA_VERSION,
                     SNAPSHOT_TABLES)
from .records import (camel_to_row, default_db_path, new_id, now_iso,
                      row_decode, row_to_camel)
from .core import DatabaseCore
from .projects import ProjectsMixin
from .entities import EntitiesMixin
from .journal import JournalMixin
from .backups import BackupsMixin
from .plans import PlansMixin
from .builds import BuildsMixin
from .catalog import CatalogMixin
from .tx import TxAuditMixin, MechanicsMixin

__all__ = [
    "Database", "APP_NAME", "APP_VERSION", "SCHEMA_VERSION", "SCHEMA_SQL",
    "ENTITY_TABLES", "JSON_COLUMNS", "BOOL_COLUMNS", "CAMEL_MAPS",
    "SNAPSHOT_TABLES", "now_iso", "new_id", "default_db_path", "row_decode",
    "row_to_camel", "camel_to_row",
]


class Database(DatabaseCore, ProjectsMixin, EntitiesMixin, JournalMixin,
               BackupsMixin, PlansMixin, BuildsMixin, CatalogMixin,
               TxAuditMixin, MechanicsMixin):
    """SQLite-backed repository for all PokeForge entities.

    Thread-safe by design: SQLite connections may only be used from the
    thread that created them, and the app runs builds/checks on worker
    threads while the UI keeps reading. Every thread therefore gets its
    own connection to the same file (WAL mode lets them run concurrently).
    All repository methods transparently use the calling thread's
    connection, so a Database instance created on the UI thread can be
    handed to a worker thread.
    """
