# PokeForge — patch preview with semantic context (§11 high-value feature)
#
# For each apply the user can see, BEFORE anything is written:
#   * every changed file with a unified before/after diff
#   * the entities affected (direct + dependent, e.g. a species apply also
#     reshapes starter-area encounters and the starter bag)
#   * the source anchors each insertion lands on (from the plan steps)
#   * user edits that the apply would overwrite: existing PokeForge marker
#     blocks are regenerated, so in-place edits inside them are lost
#   * drift since the plan was created (PF-105 conflict data)
#
# The preview runs the REAL patch pipeline in staging-only mode: content is
# computed exactly as the apply would compute it, staged into a transaction
# that is then discarded — nothing is ever written to the checkout.

from __future__ import annotations

import difflib
import json
import os
from typing import Any, Dict, List, Optional

from . import transactions
from .apply_engine import (_Patcher, _compat_features, _patch_files_for_plan,
                           WILD_ENCOUNTERS_JSON, STARTER_CHOOSE_C)


def _dependent_entities(files: List[str], entity_type: str) -> List[str]:
    deps: List[str] = []
    rels = {rel.replace("\\", "/") for rel in files}
    if WILD_ENCOUNTERS_JSON in rels and entity_type != "encounters":
        deps.append("wild encounters (starter-area distribution)")
    if STARTER_CHOOSE_C in rels:
        deps.append("starter bag (starter selection)")
    return deps


def _block_edits_warning(rel: str, before: Optional[str],
                         after: Optional[str], constant: str) -> Optional[str]:
    """Warn when an existing PokeForge marker block will be regenerated:
    in-place edits inside it are overwritten by the apply."""
    if not before or not after:
        return None
    begin = "// >>> PokeForge: %s >>>" % constant
    if begin not in before:
        return None  # no previous block: nothing is being overwritten
    if before == after:
        return None
    return ("existing PokeForge block for %s is regenerated — edits made "
             "inside the block will be overwritten" % constant)


def preview_plan(db, plan_id: str) -> Dict[str, Any]:
    """Compute the full semantic preview of one saved plan (dry-run)."""
    plan = db.get_plan(plan_id)
    if not plan:
        raise KeyError("Plan not found")
    project = db.get_project(plan["project_id"])
    base_path = (project or {}).get("base_path")
    preview: Dict[str, Any] = {
        "plan_id": plan_id,
        "entity_type": plan["entity_type"],
        "entity_constant": plan["entity_constant"],
        "mode": plan["mode"],
        "files": [],
        "entities_affected": [plan["entity_constant"]],
        "anchors": [{"file": s["target_file"], "action": s["action"],
                     "reason": s["reason"], "risk": s["risk_level"]}
                    for s in plan.get("steps", [])],
        "overwrite_warnings": [],
        "drifted_files": [],
        "blocked": bool(plan.get("is_blocked")),
        "errors": plan.get("errors") or [],
        "warnings": plan.get("warnings") or [],
        "needs_checkout": not (base_path and os.path.isdir(base_path)),
    }
    if preview["blocked"] or preview["needs_checkout"]:
        return preview

    # PF-105 drift data: has any target changed since the plan was created?
    before_hashes = plan.get("before_hashes") or {}
    if before_hashes:
        from . import tx_journal
        for rel, expected in before_hashes.items():
            full = os.path.join(base_path, rel)
            current = (tx_journal.sha256_file(full)
                       if os.path.isfile(full) else None)
            if current != expected:
                preview["drifted_files"].append(rel)

    # run the real staging pipeline against a THROWAWAY transaction
    tx = transactions.Transaction(db, plan["project_id"], base_path,
                                  "preview %s %s" % (plan["mode"],
                                                     plan["entity_constant"]),
                                  category="preview")
    try:
        try:
            for feature in _compat_features(plan["entity_type"], project or {}):
                from ..compat import ensure_supported
                ensure_supported(base_path, feature)
            staged = _patch_files_for_plan(db, plan, base_path, project or {},
                                           tx=tx)
        except Exception as e:
            preview["warnings"].append("preview failed: %s" % e)
            return preview
        finally:
            tx.discard()  # nothing was written; close the journal cleanly

        files = staged.get("files") or []
        preview["entities_affected"].extend(
            _dependent_entities([f["path"] for f in files],
                                plan["entity_type"]))
        preview["entities_affected"] = list(dict.fromkeys(
            preview["entities_affected"]))

        for f in files:
            before = f.get("before")
            after = f.get("after")
            entry: Dict[str, Any] = {
                "path": f["path"],
                "action": "delete" if after is None else
                          ("create" if before is None else "modify"),
                "diff": _unified_diff(before, after, f["path"]),
            }
            warning = _block_edits_warning(f["path"], before, after,
                                           plan["entity_constant"])
            if warning:
                entry["overwrite"] = warning
                preview["overwrite_warnings"].append("%s: %s" % (f["path"], warning))
            preview["files"].append(entry)
    finally:
        if tx.state in (transactions.PREPARING, transactions.VALIDATING):
            tx.discard()
    return preview


def _unified_diff(before: Optional[str], after: Optional[str],
                  path: str) -> str:
    if before is None and after is None:
        return ""
    if before is None:
        return "\n".join("+ %s" % line for line in after.splitlines())[:4000]
    if after is None:
        return "\n".join("- %s" % line for line in before.splitlines())[:4000]
    diff = difflib.unified_diff(
        before.splitlines(), after.splitlines(),
        fromfile="a/" + path, tofile="b/" + path, lineterm="")
    text = "\n".join(list(diff))
    if len(text) > 12000:
        text = text[:12000] + "\n... (diff truncated for display)"
    return text


def preview_to_text(preview: Dict[str, Any]) -> str:
    """Human-readable rendering (used by the CLI apply --dry-run)."""
    lines = ["Patch preview — %s %s %s"
             % (preview["mode"], preview["entity_type"],
                preview["entity_constant"])]
    if preview["blocked"]:
        lines.append("BLOCKED by validation errors:")
        lines.extend("  - %s" % e for e in preview["errors"])
        return "\n".join(lines)
    if preview["needs_checkout"]:
        lines.append("No expansion checkout bound — file preview unavailable.")
        return "\n".join(lines)
    lines.append("Entities affected: %s"
                 % ", ".join(preview["entities_affected"]))
    if preview["drifted_files"]:
        lines.append("SOURCE DRIFTED since this plan was created: %s"
                     % ", ".join(preview["drifted_files"]))
    for entry in preview["files"]:
        lines.append("")
        lines.append("-- %s (%s)" % (entry["path"], entry["action"]))
        if entry.get("overwrite"):
            lines.append("   !! %s" % entry["overwrite"])
        lines.append(entry["diff"])
    for warning in preview["warnings"]:
        lines.append("warning: %s" % warning)
    return "\n".join(lines)
