# PokeForge — map index (roadmap F2.2, diagnostics rework PF-018)
#
# Parses data/maps/<Map>/map.json (id, name, region_map_section) into the
# map_index table so the encounter editor gets a searchable, validated map
# picker instead of free-text labels, and so unknown map labels warn before
# the build instead of silently not merging.
#
# PF-018: the index now DISTINGUISHES outcomes per map folder:
#   status="ok"         parsed cleanly (label, name, section extracted)
#   status="malformed"  map.json exists but is not valid JSON / wrong shape
#   status="missing"    a map folder without map.json
#   status="incomplete" parsed but lacks an id or display name
# refresh_index() returns a diagnostics summary the UI can show; every
# parsed map carries its status and error, so the encounter editor can
# refuse unknown labels and the smart build can warn before make.

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

MAPS_DIR = "data/maps"


def refresh_index(db, project_id: str, base_path: Optional[str]) -> Dict[str, Any]:
    """Index every map.json in the checkout.

    Returns a diagnostics summary:
      {count, ok, malformed, missing, incomplete, problems: [{path, status, error}]}
    """
    rows: List[Dict[str, Any]] = []
    problems: List[Dict[str, Any]] = []
    if not base_path or not os.path.isdir(base_path):
        db.replace_map_index(project_id, [])
        return {"count": 0, "ok": 0, "malformed": 0, "missing": 0,
                "incomplete": 0, "problems": []}
    maps_dir = os.path.join(base_path, MAPS_DIR)
    if not os.path.isdir(maps_dir):
        return {"count": 0, "ok": 0, "malformed": 0, "missing": 0,
                "incomplete": 0, "problems": [
                    {"path": MAPS_DIR, "status": "missing",
                     "error": "no data/maps directory in this checkout"}]}
    for name in sorted(os.listdir(maps_dir)):
        full_dir = os.path.join(maps_dir, name)
        if not os.path.isdir(full_dir):
            continue
        map_json = os.path.join(full_dir, "map.json")
        rel_path = "data/maps/%s/map.json" % name
        if not os.path.isfile(map_json):
            rows.append({"map_label": "MAP_" + name.upper(), "map_name": name,
                         "section": "", "source_path": "data/maps/%s" % name,
                         "status": "missing",
                         "error": "map folder has no map.json"})
            problems.append({"path": rel_path, "status": "missing",
                             "error": "map folder has no map.json"})
            continue
        fallback_label = "MAP_" + name.upper()
        label, display, section = fallback_label, name, ""
        status, error = "ok", ""
        try:
            with open(map_json, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("map.json is not a JSON object")
            label = data.get("id") or fallback_label
            display = data.get("name") or name
            section = data.get("region_map_section") or ""
            if not data.get("id"):
                status, error = "incomplete", "map.json has no id"
                problems.append({"path": rel_path, "status": status,
                                 "error": error})
            elif not data.get("name"):
                status = "incomplete"
                error = "map.json has no name"
                problems.append({"path": rel_path, "status": status,
                                 "error": error})
        except ValueError as e:
            status, error = "malformed", "invalid JSON: %s" % e
            problems.append({"path": rel_path, "status": status, "error": error})
        rows.append({
            "map_label": str(label),
            "map_name": str(display),
            "section": str(section),
            "source_path": rel_path,
            "status": status,
            "error": error,
        })
    db.replace_map_index(project_id, rows)
    ok = sum(1 for r in rows if r["status"] == "ok")
    malformed = sum(1 for r in rows if r["status"] == "malformed")
    missing = sum(1 for r in rows if r["status"] == "missing")
    incomplete = sum(1 for r in rows if r["status"] == "incomplete")
    return {"count": len(rows), "ok": ok, "malformed": malformed,
            "missing": missing, "incomplete": incomplete, "problems": problems}


def list_maps(db, project_id: str) -> List[Dict[str, Any]]:
    return db.list_maps(project_id)


def is_known(db, project_id: str, map_label: str) -> bool:
    if not map_label:
        return False
    return db.is_known_map(project_id, map_label)


def is_usable(db, project_id: str, map_label: str) -> bool:
    """True only for maps that parsed cleanly (ok status)."""
    if not map_label:
        return False
    for row in db.list_maps(project_id):
        if row["map_label"] == map_label:
            return (row.get("status") or "ok") == "ok"
    return False


def map_display(db, project_id: str, map_label: str) -> str:
    for row in db.list_maps(project_id):
        if row["map_label"] == map_label:
            return "%s (%s)" % (row.get("map_name") or map_label, map_label)
    return map_label


def unknown_labels(db, project_id: str, labels: List[str]) -> List[str]:
    known = {r["map_label"] for r in db.list_maps(project_id)}
    return [l for l in labels if l not in known]


def index_summary(db, project_id: str) -> Dict[str, int]:
    rows = db.list_maps(project_id)
    return {
        "count": len(rows),
        "ok": sum(1 for r in rows if (r.get("status") or "ok") == "ok"),
        "malformed": sum(1 for r in rows if r.get("status") == "malformed"),
        "missing": sum(1 for r in rows if r.get("status") == "missing"),
        "incomplete": sum(1 for r in rows if r.get("status") == "incomplete"),
    }
