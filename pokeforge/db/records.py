# PokeForge — data layer (SQLite): row codecs and id/time helpers

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from .schema import BOOL_COLUMNS, CAMEL_MAPS, JSON_COLUMNS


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
