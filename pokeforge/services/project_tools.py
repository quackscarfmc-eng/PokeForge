# PokeForge — project comparison & migration (PF-030)
#
# compare_projects(): a per-table diff between two projects (which
#                     constants exist only in A / only in B / differ), for
#                     review before any copy.
# migrate_entities(): copy selected entity kinds from one project to
#                     another, remapping ids, keeping nested children
#                     (learnsets, evolutions, parties), skipping or
#                     renaming constants that collide, and returning an
#                     auditable migration report.
#
# Migration NEVER touches the checkout: applying the migrated content is
# the normal plan -> apply flow with its transactional guarantees.

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..db import Database

KINDS = ("species", "moves", "types", "abilities", "items", "statuses",
         "encounters", "trainers")


def _fingerprint(row: Dict[str, Any]) -> str:
    """Content identity of a row, ignoring ids/timestamps/ownership."""
    import hashlib
    import json
    clean = {k: v for k, v in row.items()
             if k not in ("id", "project_id", "created_at", "updated_at")}
    blob = json.dumps(clean, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def compare_projects(db: Database, project_a: str,
                     project_b: str) -> Dict[str, Any]:
    """Table-by-table comparison of two projects."""
    report: Dict[str, Any] = {"project_a": project_a, "project_b": project_b,
                             "tables": {}}
    for kind in KINDS:
        rows_a = {r["constant_name"]: r for r in db.list_entities(kind, project_a)}
        rows_b = {r["constant_name"]: r for r in db.list_entities(kind, project_b)}
        only_a = sorted(set(rows_a) - set(rows_b))
        only_b = sorted(set(rows_b) - set(rows_a))
        both = sorted(set(rows_a) & set(rows_b))
        differ = [c for c in both
                  if _fingerprint(rows_a[c]) != _fingerprint(rows_b[c])]
        report["tables"][kind] = {
            "only_a": only_a,
            "only_b": only_b,
            "in_both": len(both),
            "differ": differ,
        }
    # forms + config + mechanics
    for table, key in (("forms", "constant"),):
        fa = {f[key]: f for f in db.list_forms(project_a)}
        fb = {f[key]: f for f in db.list_forms(project_b)}
        report["tables"]["forms"] = {
            "only_a": sorted(set(fa) - set(fb)),
            "only_b": sorted(set(fb) - set(fa)),
            "in_both": len(set(fa) & set(fb)),
            "differ": [c for c in set(fa) & set(fb)
                       if _fingerprint(fa[c]) != _fingerprint(fb[c])],
        }
    va = {("%s|%s" % (r["header"], r["name"])): r["value"]
          for r in db.list_config_values(project_a)}
    vb = {("%s|%s" % (r["header"], r["name"])): r["value"]
          for r in db.list_config_values(project_b)}
    report["config"] = {
        "only_a": sorted(set(va) - set(vb)),
        "only_b": sorted(set(vb) - set(va)),
        "differ": sorted(k for k in set(va) & set(vb) if va[k] != vb[k]),
    }
    ma = {("%s|%s" % (r["kind"], r["entity_constant"])): r
          for r in db.list_mechanics(project_a)}
    mb = {("%s|%s" % (r["kind"], r["entity_constant"])): r
          for r in db.list_mechanics(project_b)}
    report["mechanics"] = {
        "only_a": sorted(set(ma) - set(mb)),
        "only_b": sorted(set(mb) - set(ma)),
        "differ": sorted(k for k in set(ma) & set(mb)
                         if _fingerprint(ma[k]) != _fingerprint(mb[k])),
    }
    return report


def migration_report(db: Database, source: str, dest: str,
                      kinds: Optional[List[str]] = None,
                      on_conflict: str = "skip") -> Dict[str, Any]:
    """DRY-RUN of migrate_entities(): what WOULD be copied/skipped/renamed.
    on_conflict in 'skip' | 'rename'."""
    kinds = kinds or list(KINDS)
    plan: List[Dict[str, Any]] = []
    for kind in kinds:
        existing = {r["constant_name"] for r in db.list_entities(kind, dest)}
        for row in db.list_entities(kind, source):
            const = row["constant_name"]
            entry = {"kind": kind, "constant": const, "action": "copy"}
            if const in existing:
                if on_conflict == "rename":
                    new = const + "_MIG"
                    i = 1
                    while new in existing:
                        new = "%s_MIG%d" % (const, i)
                        i += 1
                    entry["action"] = "copy-renamed"
                    entry["new_constant"] = new
                else:
                    entry["action"] = "skip"
            plan.append(entry)
    return {"source": source, "dest": dest, "on_conflict": on_conflict,
            "plan": plan,
            "counts": {a: sum(1 for e in plan if e["action"] == a)
                       for a in ("copy", "copy-renamed", "skip")}}


def migrate_entities(db: Database, source: str, dest: str,
                     kinds: Optional[List[str]] = None,
                     on_conflict: str = "skip") -> Dict[str, Any]:
    """Copy entities from one project to another.

    - collisions: 'skip' keeps the destination row; 'rename' copies under a
      _MIG suffix
    - nested children (learnsets, evolutions, parties) come along
    - ids are remapped; nothing is deleted; the destination checkout is NOT
      touched (apply migrated content with the normal plan flow)
    Returns the executed plan with per-row outcomes."""
    plan = migration_report(db, source, dest, kinds, on_conflict)
    executed: List[Dict[str, Any]] = []
    next_id_bump: Dict[str, Tuple[str, int]] = {}
    for entry, kind in ((e, e["kind"]) for e in plan["plan"]):
        row = db.find_by_constant(kind, entry["constant"], source)
        if not row:
            executed.append(dict(entry, result="source-row-missing"))
            continue
        data = {k: v for k, v in row.items()
                if k not in ("id", "project_id", "created_at", "updated_at")}
        if entry["action"] == "skip":
            executed.append(dict(entry, result="skipped"))
            continue
        if entry["action"] == "copy-renamed":
            data["constant_name"] = entry["new_constant"]
        new = db.create_entity(kind, dest, data)
        # bump the destination's next-id counters so a new entity never
        # reuses the migrated id
        col = db.NEXT_ID_COLUMN.get(kind)
        if col:
            next_id_bump[kind] = (col, max(
                next_id_bump.get(kind, (col, 0))[1],
                int(data.get(_ID_COLUMN.get(kind, ""), 0) or 0) + 1))
        executed.append(dict(entry, result="copied", new_id=new["id"]))
    for kind, (col, value) in next_id_bump.items():
        project = db.get_project(dest) or {}
        if value > (project.get(col) or 0):
            db.update_project(dest, {col: value})
    return {"plan": executed,
            "counts": {r: sum(1 for e in executed if e["result"] == r)
                       for r in ("copied", "skipped", "source-row-missing")},
            "on_conflict": on_conflict}


_ID_COLUMN = {"species": "species_id", "moves": "move_id", "types": "type_id",
              "abilities": "ability_id", "items": "item_id",
              "statuses": "status_id"}


def compare_summary_lines(report: Dict[str, Any]) -> List[str]:
    """Human-readable comparison for the UI."""
    lines = []
    for kind, info in report["tables"].items():
        if info["only_a"] or info["only_b"] or info["differ"]:
            lines.append("%s: %d only in A, %d only in B, %d differ, %d identical"
                         % (kind, len(info["only_a"]), len(info["only_b"]),
                            len(info["differ"]), info["in_both"] - len(info["differ"])))
        else:
            lines.append("%s: identical (%d)" % (kind, info["in_both"]))
    cfg = report["config"]
    lines.append("config: %d only in A, %d only in B, %d differ"
                 % (len(cfg["only_a"]), len(cfg["only_b"]), len(cfg["differ"])))
    mech = report["mechanics"]
    lines.append("mechanics: %d only in A, %d only in B, %d differ"
                 % (len(mech["only_a"]), len(mech["only_b"]), len(mech["differ"])))
    return lines
