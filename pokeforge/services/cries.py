# PokeForge — cry reference helper (roadmap F1.6)
#
# Parses include/constants/cries.h (the PokemonCry enum) so the species
# editor's cry_id becomes a validated picker instead of a free text field.
# Audio generation itself stays out of scope; unknown CRY_ constants warn
# at validation time instead of breaking the build.

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

CRIES_HEADER = "include/constants/cries.h"
_ENUM_RE = re.compile(r"enum\s+\w*\s*\{(.*?)\}", re.DOTALL)
_ENTRY_RE = re.compile(r"^\s*(CRY_[A-Z0-9_]+)\s*(?:=\s*([^,]+))?,", re.MULTILINE)


def list_cries(base_path: Optional[str]) -> List[str]:
    if not base_path:
        return []
    path = os.path.join(base_path, CRIES_HEADER)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    names: List[str] = []
    for block in _ENUM_RE.finditer(text):
        body = block.group(1)
        # strip conditional blocks' directives so entries inside #if are kept
        for m in _ENTRY_RE.finditer(body):
            if m.group(1) not in names:
                names.append(m.group(1))
    return names


def refresh_cries(db, base_path: Optional[str], project_id: str) -> int:
    """Store cries in the effects_cache under kind='cry' for the picker."""
    rows = [{"constant": c, "value": i, "description": None,
             "source_file": "cries.h", "source_line": 0}
            for i, c in enumerate(list_cries(base_path))]
    return db.replace_effects(project_id, "cry", rows)


def cry_known(base_path: Optional[str], constant: str) -> bool:
    return constant in list_cries(base_path)
