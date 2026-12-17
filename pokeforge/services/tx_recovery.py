# PokeForge — crash recovery for file transactions (Phase 0 / §9.3)
#
# Runs at application startup and before any project write:
#
#   for tx in find_unresolved_transactions(project):
#       manifest = load_and_verify_manifest(tx)        # SHA-256 every blob
#       if the DB_COMMITTED marker was durably reached:
#           ensure every target matches its after hash  # roll forward
#       else:
#           restore every before image idempotently     # roll back
#       verify + finalise + archive
#   quarantine anything that cannot be resolved safely
#
# Recovery is IDEMPOTENT (running it twice changes nothing) and never
# deletes an unresolved transaction directory: a transaction whose live
# target matches neither the recorded before nor after hash is quarantined
# with a three-way recovery choice instead of guessing.

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from . import atomic_io, tx_journal
from .tx_journal import (ABORTED, COMMITTED, DB_COMMITTED, JournalError,
                         QUARANTINED, TxJournal)

CONFLICT_CHOICES = ("keep-current", "restore-before", "reapply-after")


class RecoveryReport:
    """Structured result of one recovery scan (rendered by the UI Recovery
    Centre, `pokeforge recover` and tests)."""

    def __init__(self, base_path: Optional[str] = None):
        self.base_path = base_path
        self.rolled_back: List[Dict[str, Any]] = []
        self.rolled_forward: List[Dict[str, Any]] = []
        self.quarantined: List[Dict[str, Any]] = []
        self.finalised: List[Dict[str, Any]] = []     # rows without a dir
        self.engine_drift: Optional[Dict[str, Any]] = None

    @property
    def has_findings(self) -> bool:
        return bool(self.rolled_back or self.rolled_forward
                    or self.quarantined or self.finalised or self.engine_drift)

    def summary_lines(self) -> List[str]:
        lines: List[str] = []
        if self.rolled_back:
            lines.append("rolled back (database marker never reached): %s"
                         % ", ".join(e["id"] for e in self.rolled_back))
        if self.rolled_forward:
            lines.append("rolled forward (committed before the crash): %s"
                         % ", ".join(e["id"] for e in self.rolled_forward))
        if self.finalised:
            lines.append("finalised from journal rows: %s"
                         % ", ".join(e["id"] for e in self.finalised))
        if self.quarantined:
            for q in self.quarantined:
                lines.append("QUARANTINED %s: %s" % (q["id"], q["reason"]))
                for c in q.get("conflicts", []):
                    lines.append("    conflict at %s (matches neither the "
                                 "recorded before nor after hash)" % c)
        if self.engine_drift and self.engine_drift.get("changed"):
            lines.append("engine source changed outside PokeForge: %s"
                         % ", ".join(self.engine_drift["changed"][:10]))
        return lines

    def to_dict(self) -> Dict[str, Any]:
        return {
            "base_path": self.base_path,
            "rolled_back": self.rolled_back,
            "rolled_forward": self.rolled_forward,
            "quarantined": self.quarantined,
            "finalised": self.finalised,
            "engine_drift": self.engine_drift,
        }


def _live_digest(base_path: str, rel: str) -> Optional[str]:
    return tx_journal.sha256_file(os.path.join(base_path, rel))


def _digest_of(blob_bytes: bytes) -> str:
    return tx_journal.sha256_bytes(blob_bytes)


def _write_bytes(base_path: str, rel: str, data: bytes) -> None:
    target = os.path.join(base_path, rel)
    os.makedirs(os.path.dirname(target) or base_path, exist_ok=True)
    atomic_io.atomic_write(target, data)


def recover_transaction(db: Any, base_path: str, tx_dir: str,
                        journal: Optional[TxJournal] = None) -> Dict[str, Any]:
    """Resolve ONE unresolved transaction directory.

    Decision rule (§9.2): the DB_COMMITTED database marker is authoritative.
    Before it — roll back from the before-blobs. After it — roll forward
    from the after-blobs. Anything ambiguous is quarantined with a three-way
    choice; recovery never overwrites a file that matches neither hash."""
    base_path = os.path.abspath(base_path)
    manifest = None
    try:
        manifest = tx_journal.load_manifest(tx_dir)
    except JournalError as e:
        _quarantine_dir(db, base_path, tx_dir, "manifest unreadable: %s" % e)
        return {"id": os.path.basename(tx_dir), "action": "quarantined",
                "reason": "manifest unreadable: %s" % e}

    tx_id = manifest.get("id") or os.path.basename(tx_dir)
    journal = journal or TxJournal(base_path, tx_id)

    # already terminal on disk (a previous recovery pass ran): nothing to do
    if manifest.get("state") in tx_journal.TERMINAL_STATES:
        return {"id": tx_id, "action": "already-terminal",
                "state": manifest.get("state")}

    # 1. verify every referenced blob is intact before trusting the journal
    problems = journal.verify_blobs(manifest)
    if problems:
        _quarantine_dir(db, base_path, tx_dir,
                        "blob verification failed: %s" % "; ".join(problems[:5]),
                        manifest=manifest)
        return {"id": tx_id, "action": "quarantined",
                "reason": "blob verification failed",
                "conflicts": problems}

    # 2. the database row decides the direction
    row = _safe_get_transaction(db, tx_id)
    db_state = (row or {}).get("state") or manifest.get("state")
    roll_forward = db_state in (DB_COMMITTED, COMMITTED)

    conflicts: List[str] = []
    applied: List[str] = []
    restored: List[str] = []
    resolutions = manifest.get("conflict_resolutions") or {}

    for op in manifest.get("operations", []):
        rel = op["path"]
        action = op.get("action", "write")
        choice = resolutions.get(rel)
        before_sha = op.get("before_sha256")
        after_sha = op.get("after_sha256")
        live = _live_digest(base_path, rel)

        if roll_forward:
            want = after_sha if action == "write" else None
            if _matches(live, want):
                applied.append(rel)
                continue
            if choice == "keep-current":
                applied.append(rel)
                continue
            if choice == "restore-before" and before_sha is not None:
                _write_bytes(base_path, rel, journal.blob_bytes(op["before_blob"]))
                restored.append(rel)
                continue
            # live == before (replace never happened) -> reapply after
            if _matches(live, before_sha) or (action == "write" and not _file_exists(base_path, rel)):
                if after_sha is not None:
                    _write_bytes(base_path, rel, journal.blob_bytes(op["after_blob"]))
                else:
                    _remove_file(base_path, rel)
                applied.append(rel)
                continue
            conflicts.append(rel)
        else:
            want = before_sha
            if _matches(live, want):
                restored.append(rel)
                continue
            if choice == "keep-current":
                restored.append(rel)
                continue
            if choice == "reapply-after" and after_sha is not None:
                _write_bytes(base_path, rel, journal.blob_bytes(op["after_blob"]))
                applied.append(rel)
                continue
            # live == after (the replacement happened, DB marker never did)
            if _matches(live, after_sha) or (action == "delete" and not _file_exists(base_path, rel)):
                if before_sha is not None:
                    _write_bytes(base_path, rel, journal.blob_bytes(op["before_blob"]))
                else:
                    _remove_file(base_path, rel)  # tx-created file: rollback deletes
                restored.append(rel)
                continue
            conflicts.append(rel)

    if conflicts:
        _quarantine_dir(db, base_path, tx_dir,
                        "target content matches neither the recorded before "
                        "nor after hash", manifest=manifest,
                        conflicts=conflicts)
        return {"id": tx_id, "action": "quarantined",
                "reason": "content matches neither before nor after hash",
                "conflicts": conflicts}

    # 3. finalise + archive; the row stays unacknowledged until the user
    #    confirms it in the Recovery Centre
    final_state = COMMITTED if roll_forward else ABORTED
    action = "rolled-forward" if roll_forward else "rolled-back"
    try:
        db.update_transaction(tx_id, {
            "state": final_state,
            "resolved": 0,
            "error": "recovered by startup scan (%s)" % action,
        })
        db.set_transaction_recovery(
            tx_id, "recovered-%s" % action,
            "files restored: %s" % (", ".join(restored) or "none"))
    except Exception:
        pass
    try:
        journal.set_state(final_state)
        journal.log_event("RECOVERED: %s (restored=%d, reapplied=%d)"
                          % (action, len(restored), len(applied)))
        journal.archive()
    except (JournalError, OSError):
        pass
    return {"id": tx_id, "action": action, "restored": restored,
            "reapplied": applied, "state": final_state}


def _matches(live: Optional[str], want: Optional[str]) -> bool:
    if want is None:
        return live is None
    return live == want


def _file_exists(base_path: str, rel: str) -> bool:
    return os.path.exists(os.path.join(base_path, rel))


def _remove_file(base_path: str, rel: str) -> None:
    try:
        atomic_io.atomic_delete(os.path.join(base_path, rel))
    except OSError:
        pass


def _safe_get_transaction(db: Any, tx_id: str) -> Optional[Dict[str, Any]]:
    try:
        return db.get_transaction(tx_id)
    except Exception:
        return None


def _quarantine_dir(db: Any, base_path: str, tx_dir: str, reason: str,
                    manifest: Optional[Dict[str, Any]] = None,
                    conflicts: Optional[List[str]] = None) -> None:
    """Quarantine keeps EVERYTHING: the directory stays at the journal root
    (never archived, never pruned), the DB row records the reason, and the
    report carries the conflict paths for the three-way recovery UI."""
    tx_id = os.path.basename(tx_dir)
    if manifest is None:
        try:
            manifest = tx_journal.load_manifest(tx_dir)
        except JournalError:
            manifest = {}
    try:
        journal = TxJournal(base_path, manifest.get("id") or tx_id)
        journal.mark_quarantined(reason)
    except Exception:
        pass
    try:
        db.update_transaction(tx_id, {"state": QUARANTINED, "resolved": 0,
                                      "error": reason})
        db.set_transaction_recovery(
            tx_id, "quarantined", reason + (
                " | conflicts: %s" % ", ".join(conflicts) if conflicts else ""))
    except Exception:
        pass


def recover_project(db: Any, project: Dict[str, Any],
                    on_event: Optional[Callable[[str], None]] = None) -> RecoveryReport:
    """Scan a project's checkout for unresolved transactions + engine drift.

    Called at application startup, when a project opens, before any apply
    (via the project lock holder), and by `pokeforge recover`."""
    report = RecoveryReport()
    base_path = (project or {}).get("base_path")
    if not base_path or not os.path.isdir(base_path):
        return report
    base_path = os.path.abspath(base_path)
    report.base_path = base_path

    for tx_dir in tx_journal.find_unresolved_dirs(base_path):
        if on_event:
            on_event("recovering %s" % os.path.basename(tx_dir))
        result = recover_transaction(db, base_path, tx_dir)
        action = result.get("action")
        if action == "quarantined":
            report.quarantined.append(result)
        elif action == "rolled-back":
            report.rolled_back.append(result)
        elif action == "rolled-forward":
            report.rolled_forward.append(result)

    # rows left non-terminal whose directory is gone (crash before the
    # journal was created, or an already-archived terminal dir): finalise
    # them from the DB state alone — nothing on disk needs repair
    for row in db.list_unresolved_transactions(project["id"]):
        state = row["state"]
        if state in (DB_COMMITTED, COMMITTED):
            try:
                db.update_transaction(row["id"], {"state": COMMITTED})
                db.set_transaction_recovery(row["id"], "recovered-rolled-forward",
                                            "finalised from journal row")
            except Exception:
                pass
            report.finalised.append({"id": row["id"], "action": "rolled-forward",
                                     "label": row["label"]})
        elif state == QUARANTINED:
            report.quarantined.append({"id": row["id"],
                                        "reason": row.get("recovery_notes")
                                        or "quarantined",
                                        "action": "quarantined"})
        else:
            # nothing was ever persisted to the journal -> nothing happened
            try:
                db.update_transaction(row["id"], {"state": ABORTED,
                                                  "error": "recovered by startup scan (rolled-back)"})
                db.set_transaction_recovery(row["id"], "recovered-rolled-back",
                                            "no journal was persisted")
            except Exception:
                pass
            report.rolled_back.append({"id": row["id"], "action": "rolled-back",
                                       "label": row["label"]})

    # engine drift: did the expansion source change outside PokeForge?
    try:
        from . import engine_lock
        report.engine_drift = engine_lock.check_drift(db, project)
    except Exception:
        pass
    return report


def pending_recoveries(db: Any, project_id: str) -> List[Dict[str, Any]]:
    """Transactions the Recovery Centre still shows: unresolved rows +
    automatic recoveries awaiting acknowledgement."""
    out: List[Dict[str, Any]] = []
    for row in db.list_unresolved_transactions(project_id):
        out.append(dict(row, kind="unresolved"))
    for row in db.list_unacknowledged_recoveries(project_id):
        if row["state"] == QUARANTINED or not any(
                e["id"] == row["id"] for e in out):
            kind = "quarantined" if row["state"] == QUARANTINED else "needs-ack"
            out.append(dict(row, kind=kind))
    return out


def acknowledge(db: Any, tx_id: str, notes: str = "") -> None:
    """User confirmed a recovery report entry."""
    db.mark_transaction_resolved(tx_id, notes)


def resolve_conflict(db: Any, base_path: str, tx_dir: str, rel: str,
                      choice: str) -> Dict[str, Any]:
    """Apply a three-way recovery choice for ONE conflicting path, then
    re-run the transaction recovery (which now sees the resolution):
      keep-current   — the live file wins; the journal accepts it
      restore-before — the original pre-transaction bytes win
      reapply-after  — the intended transaction output wins
    """
    if choice not in CONFLICT_CHOICES:
        raise ValueError("choice must be one of %s" % (CONFLICT_CHOICES,))
    base_path = os.path.abspath(base_path)
    manifest = tx_journal.load_manifest(tx_dir)
    journal = TxJournal(base_path, manifest.get("id") or os.path.basename(tx_dir))
    op = next((o for o in manifest.get("operations", [])
               if o["path"] == rel), None)
    if op is None:
        raise KeyError("path %r is not part of transaction %s"
                       % (rel, manifest.get("id")))
    if choice in ("restore-before", "reapply-after"):
        side = "before_blob" if choice == "restore-before" else "after_blob"
        if op.get(side):
            _write_bytes(base_path, rel, journal.blob_bytes(op[side]))
        else:
            _remove_file(base_path, rel)
    # record the resolution so recovery treats the path as settled
    resolutions = manifest.get("conflict_resolutions") or {}
    resolutions[rel] = choice
    manifest["conflict_resolutions"] = resolutions
    journal.set_state(manifest.get("state") or "COMMITTING",
                      extra={"conflict_resolutions": resolutions})
    return recover_transaction(db, base_path, tx_dir, journal)
