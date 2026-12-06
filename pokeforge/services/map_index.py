# PokeForge — map index (roadmap F2.2)
#
# Parses data/maps/<Map>/map.json (id, name, region_map_section) into the
# map_index table so the encounter editor gets a searchable, validated map
# picker instead of free-text labels, and so unknown map labels warn before
# the build instead of silently not merging.

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

MAPS_DIR = "data/maps"


def refresh_index(db, project_id: str, base_path: Optional[str]) -> int:
    """Index every map.json in the checkout. Returns the map count."""
    if not base_path:
        db.replace_map_index(project_id, [])
        return 0
    maps_dir = os.path.join(base_path, MAPS_DIR)
    rows: List[Dict[str, Any]] = []
    if os.path.isdir(maps_dir):
        for name in sorted(os.listdir(maps_dir)):
            map_json = os.path.join(maps_dir, name, "map.json")
            if not os.path.isfile(map_json):
                continue
            label = "MAP_" + name.upper()
            display = name
            section = ""
            try:
                with open(map_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                label = data.get("id") or label
                display = data.get("name") or name
                section = data.get("region_map_section") or ""
            except (ValueError, OSError):
                pass
            rows.append({
                "map_label": label,
                "map_name": display,
                "section": section,
                "source_path": "data/maps/%s/map.json" % name,
            })
    return db.replace_map_index(project_id, rows)


def list_maps(db, project_id: str) -> List[Dict[str, Any]]:
    return db.list_maps(project_id)


def is_known(db, project_id: str, map_label: str) -> bool:
    if not map_label:
        return False
    return db.is_known_map(project_id, map_label)


def map_display(db, project_id: str, map_label: str) -> str:
    for row in db.list_maps(project_id):
        if row["map_label"] == map_label:
            return "%s (%s)" % (row.get("map_name") or map_label, map_label)
    return map_label


def unknown_labels(db, project_id: str, labels: List[str]) -> List[str]:
    known = {r["map_label"] for r in db.list_maps(project_id)}
    return [l for l in labels if l not in known]
