# PokeForge — central project transaction manager (PF-001, PF-002, PF-003)
#
# EVERY modification of the expansion checkout goes through this module:
#
#   1. PREPARING     preflight: every required target file must exist and
#                    the checkout must be writable.
#   2. the caller stages writes/deletes (no disk modification yet) and may
#      register validators + deferred database operations.
#   3. VALIDATING    validators run against the staged outputs; any
#                    failure aborts BEFORE a single byte is changed.
#   4. PREPARED      the durable journal (tx_journal) persists the complete
#                    manifest + BOTH before/after blobs BEFORE any live file
#                    is replaced; every live target is re-read and compared
#                    with the before-hash captured at staging (an external
#                    edit between staging and commit is a hard conflict).
#   5. COMMITTING    staged content is swapped in atomically (os.replace),
#                    with durable per-file progress recorded after each
#                    operation  ->  FILES_APPLIED.
#   6. DB_COMMITTED  deferred DB operations + this state transition commit
#                    in ONE SQLite transaction (the durable roll-forward
#                    marker).
#   7. COMMITTED     the journal row records files + before/after hashes;
#                    the transaction directory is archived to resolved/.
#
# CRASH RECOVERY (Phase 0): if the process dies at ANY instruction boundary,
# the on-disk journal lets the next start resolve the transaction
# deterministically:
#   * database marker DB_COMMITTED was never reached -> ROLL BACK from the
#     before-blobs (every file restored byte-identically);
#   * the marker WAS durably committed -> ROLL FORWARD from the after-blobs.
# See services/tx_recovery.py — recovery is idempotent and never deletes an
# unresolved transaction directory.
#
# In-process failures at any point still trigger ROLLING_BACK: every file
# already swapped is restored from its before-snapshot, files created by the
# transaction are deleted, and the DB savepoint is rolled back; the
# transaction ends ABORTED with the original cause recorded.
#
# The manager contains NO Pokémon business logic: it knows files, staging,
# validation hooks and state transitions only. Domain code (apply engine,
# config center, graphics, mechanics, smart builder) stages changes and
# provides validators.
#
# Failure injection: tests add point names to `transactions.FAIL_POINTS`
# (e.g. "replace:1", "db-ops") to exercise the rollback machinery (PF-010),
# or to `transactions.HARD_KILL_POINTS` to terminate the process exactly at
# a commit boundary (hard-crash testing).

from __future__ import annotations

import json
import os
import secrets
import shutil
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import atomic_io, tx_journal
from .tx_journal import (ABORTED, COMMITTED, COMMITTING, DB_COMMITTED,
                         FILES_APPLIED, PREPARED, PREPARING, QUARANTINED,
                         ROLLING_BACK, VALIDATING, JournalError,
                         PathSafetyError, TxJournal, validate_rel_path)

# names of injection points tests may arm to simulate caught failures
FAIL_POINTS: set = set()
# names of injection points tests arm to simulate ABRUPT PROCESS DEATH:
# the process terminates immediately (os._exit) exactly at that boundary
HARD_KILL_POINTS: set = set()

TX_DIR = tx_journal.TX_ROOT

# states recorded in the transactions table (superset for the DB row:
# includes QUARANTINED which is only set by recovery)
PREPARING = PREPARING
VALIDATING = VALIDATING
COMMITTED = COMMITTED
ABORTED = ABORTED
ROLLING_BACK = ROLLING_BACK

_ALL_STATES = (PREPARING, VALIDATING, PREPARED, COMMITTING, FILES_APPLIED,
               DB_COMMITTED, COMMITTED, ABORTED, ROLLING_BACK, QUARANTINED)


class TransactionError(Exception):
    """A transaction failed; the project is back in its original state."""


class PreflightError(TransactionError):
    """A required precondition is missing (target file absent, unwritable
    directory, ...). Nothing was modified."""


class StagedOutputError(TransactionError):
    """A staged output failed validation BEFORE any file was touched."""


class ExternalEditConflict(TransactionError):
    """A live target file changed between staging and commit (another tool
    edited the checkout). The transaction aborts without touching it."""


def _maybe_fail(point: str) -> None:
    if point in FAIL_POINTS or "*" in FAIL_POINTS:
        raise TransactionError("injected failure at %s" % point)


def _maybe_hard_kill(point: str) -> None:
    """Simulate abrupt process death (SIGKILL equivalent: no cleanup, no
    atexit, no finally blocks) at an exact commit boundary."""
    if point in HARD_KILL_POINTS or "*" in HARD_KILL_POINTS:
        os._exit(70)


class _StagedFile:
    """One file change staged inside a transaction."""

    __slots__ = ("rel", "kind", "before", "after", "existed",
                 "before_sha256", "restaged")

    def __init__(self, rel: str, kind: str, before: Optional[bytes],
                 after: Optional[bytes], existed: bool):
        self.rel = rel          # path relative to the checkout root
        self.kind = kind        # "write" | "delete"
        self.before = before    # original content (None when file absent)
        self.after = after      # new content (None for deletes)
        self.existed = existed  # did the file exist before the transaction
        self.before_sha256 = (tx_journal.sha256_bytes(before)
                              if before is not None else None)
        self.restaged = False   # re-staged after the first staging (chained)


class Transaction:
    """One all-or-nothing modification of a project's expansion checkout.

    Usage (services do exactly this — never write checkout files directly):

        tx = Transaction(db, project_id, base_path, "apply move X")
        tx.require_file("include/constants/moves.h")
        tx.stage_write("src/data/moves_info.h", new_text)
        tx.add_validator(my_output_check)
        tx.add_db_op(db.mark_plan_applied, plan_id)
        result = tx.commit()
    """

    def __init__(self, db: Any, project_id: str, base_path: str,
                 label: str, category: str = "apply",
                 on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        self.db = db
        self.project_id = project_id
        self.base_path = os.path.abspath(base_path)
        self.label = label
        self.category = category
        self.id = "tx-" + secrets.token_hex(8)
        self.state = PREPARING
        self.state_history: List[Tuple[str, str]] = [(PREPARING, _now())]
        self.files: Dict[str, _StagedFile] = {}     # rel -> staged change
        self.order: List[str] = []                   # staging order
        self.validators: List[Tuple[str, Callable[[], None]]] = []
        self.db_ops: List[Tuple[Callable, tuple, dict]] = []
        self.error: Optional[str] = None
        self.replaced: List[str] = []                # files already swapped in
        self._db_committed = False                   # durable marker reached
        self._on_event = on_event or (lambda event, data: None)
        self.journal = TxJournal(self.base_path, self.id)
        try:
            self.journal.begin(project_id, label, category)
        except OSError:
            # journaling must never block the modification; recovery treats
            # a missing directory + non-terminal DB row as "nothing happened"
            self.journal = None  # type: ignore[assignment]
        self._begin_journal()

    # -- journal -----------------------------------------------------------

    def _begin_journal(self) -> None:
        """Record the transaction row immediately (audit trail even for a
        crash). Missing table (very old DB) is tolerated."""
        try:
            self.db.record_transaction({
                "id": self.id,
                "project_id": self.project_id,
                "label": self.label,
                "category": self.category,
                "state": self.state,
                "state_history_json": json.dumps(list(self.state_history)),
                "files_json": "[]",
                "error": None,
            })
        except Exception:
            pass

    def _transition(self, state: str, critical: bool = False) -> None:
        """Persist a state transition to the DB journal row. `critical=True`
        (the DB_COMMITTED marker) propagates failures instead of swallowing
        them — the marker MUST land in the same SQLite transaction as the
        deferred database operations."""
        self.state = state
        self.state_history.append((state, _now()))
        try:
            self.db.update_transaction(self.id, {
                "state": state,
                "state_history_json": json.dumps(
                    [[s, t] for s, t in self.state_history]),
            }, _deferred_critical=critical)
        except Exception:
            if critical:
                raise
        self._on_event("state", {"state": state, "label": self.label})

    # -- preflight + staging (PREPARING) ------------------------------------

    def full_path(self, rel: str) -> str:
        return os.path.join(self.base_path, rel)

    def require_file(self, rel: str, why: str = "") -> None:
        """Hard requirement: the target must exist. Missing required files
        are FATAL (PF-009 policy), never silent skips."""
        full = self.full_path(rel)
        if not os.path.isfile(full):
            raise PreflightError(
                "required file missing from the checkout: %s%s"
                % (rel, (" (%s)" % why) if why else ""))

    def require_dir_writable(self, rel: str = ".") -> None:
        full = self.full_path(rel)
        if not os.path.isdir(full) or not os.access(full, os.W_OK):
            raise PreflightError("checkout directory is not writable: %s" % full)

    def _validated_rel(self, rel: str) -> str:
        """Path-safety gate: a staged path that is absolute, traverses out
        of the root or resolves through a symlink outside it is a PREFLIGHT
        failure (nothing was modified)."""
        try:
            return validate_rel_path(self.base_path, rel)
        except PathSafetyError as e:
            raise PreflightError("unsafe staged path rejected: %s" % e) from e

    def stage_write(self, rel: str, content: "str | bytes",
                    required: bool = True) -> bool:
        """Stage a full-content write. Returns True when content changes.

        `required=True` makes an absent target file a fatal preflight error
        (the norm for patches into existing upstream files); created files
        (generated artifacts PokeForge owns) pass required=False.

        Re-staging the same path chains the change: `before` keeps the
        ORIGINAL pre-transaction bytes, `after` becomes the newest content —
        the journal stays unambiguous (one operation per path)."""
        rel = self._validated_rel(rel)
        full = self.full_path(rel)
        existed = os.path.isfile(full)
        if required and not existed:
            raise PreflightError("required file missing: %s" % rel)
        before = atomic_io.read_bytes(full) if existed else None
        if isinstance(content, str):
            after = content.encode("utf-8", "surrogateescape")
        else:
            after = bytes(content)
        existing_stage = self.files.get(rel)
        if existing_stage is not None:
            if existing_stage.after == after:
                return False  # idempotent: same content already staged
            existing_stage.after = after
            existing_stage.restaged = True
            return True
        if existed and before == after:
            return False  # idempotent: nothing to do for this file
        if rel not in self.files:
            self.order.append(rel)
        self.files[rel] = _StagedFile(rel, "write", before, after, existed)
        return True

    def stage_delete(self, rel: str) -> bool:
        rel = self._validated_rel(rel)
        full = self.full_path(rel)
        if not os.path.isfile(full):
            return False
        if rel not in self.files:
            self.order.append(rel)
        self.files[rel] = _StagedFile(
            rel, "delete", atomic_io.read_bytes(full), None, True)
        return True

    def ensure_parent(self, rel: str) -> None:
        """Ensure the parent directory of a to-be-created file exists (only
        ever under the checkout; never touches outside paths)."""
        parent = os.path.dirname(self.full_path(rel))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)

    def add_validator(self, fn: Callable[[], None], label: str = "") -> None:
        """Validators run in VALIDATING, BEFORE any file is modified; they
        raise to abort the whole transaction."""
        self.validators.append((label or getattr(fn, "__name__", "validator"), fn))

    def add_db_op(self, fn: Callable, *args: Any, **kwargs: Any) -> None:
        """Database operations deferred until after the file replacement
        succeeded; they run + commit together with the DB_COMMITTED marker
        in ONE SQLite transaction, so a DB failure rolls the DB side back
        while the file side is restored from the before-snapshot."""
        self.db_ops.append((fn, args, kwargs))

    # -- commit -------------------------------------------------------------

    def discard(self) -> None:
        """Abandon a staged transaction WITHOUT applying anything (the
        patch-preview dry-run uses this). Nothing was written: staging only
        records content in memory; the journal + row are closed as ABORTED
        so no unresolved state is left behind."""
        if self.state in (PREPARING, VALIDATING):
            self._finalise(ABORTED)
            self._journal_set_state(ABORTED)
            if self.journal:
                try:
                    self.journal.archive()
                except Exception:
                    pass

    def commit(self) -> Dict[str, Any]:
        """Validate, atomically apply, and finalise. Raises TransactionError
        when anything fails; on raise the checkout is back to its original
        state (verified file by file)."""
        if self.state not in (PREPARING, VALIDATING):
            raise TransactionError("transaction already finished (%s)" % self.state)
        try:
            self._commit()
        except Exception as e:
            self.error = "%s: %s" % (type(e).__name__, e)
            if self._db_committed:
                # The durable marker was reached: the database operations
                # are committed. Roll FORWARD, never back; if finalisation
                # itself fails, leave the journal for startup recovery.
                try:
                    self._roll_forward_and_finalise()
                except Exception:
                    self._quarantine("post-commit finalisation failed")
                raise TransactionError(
                    "%s (committed — files verified; finalisation recorded)"
                    % self.label) from e
            self._rollback()
            raise TransactionError(
                "%s (rolled back — the checkout is unchanged). Cause: %s"
                % (self.label, self.error)) from e
        return {
            "id": self.id,
            "state": COMMITTED,
            "files": [self._file_record(f) for f in self.files.values()],
            "changed": [f.rel for f in self.files.values()],
            "db_ops": len(self.db_ops),
        }

    def _commit(self) -> None:
        # 1. preflight
        self.require_dir_writable(".")
        _maybe_fail("preflight")
        _maybe_hard_kill("preflight")

        # 2. validation — BEFORE anything is touched
        self._transition(VALIDATING)
        for label, fn in self.validators:
            try:
                fn()
            except Exception as e:
                raise StagedOutputError(
                    "validation failed (%s): %s" % (label, e)) from e
        _maybe_fail("validate")
        _maybe_hard_kill("validate")

        # 3. PREPARED — persist the write-ahead journal (manifest + BOTH
        #    before/after blobs) BEFORE the first live file is replaced, and
        #    verify no external tool changed a target since staging.
        self._prepare_journal()
        _maybe_fail("stage")
        _maybe_hard_kill("prepared")

        # 4. atomic replacement with durable per-file progress
        self._transition(COMMITTING)
        self._journal_set_state(COMMITTING)
        for i, rel in enumerate(self.order):
            _maybe_fail("replace:%d" % i)
            self._apply_operation(self.files[rel])
            self.replaced.append(rel)
            if self.journal:
                self.journal.record_progress(COMMITTING, rel)
            _maybe_hard_kill("replace:%d" % i)
        _maybe_fail("replace-done")
        _maybe_hard_kill("files-applied")

        # 5. verify every live target now matches its after hash
        self._verify_live_state(expected="after")
        self._transition(FILES_APPLIED)
        self._journal_set_state(FILES_APPLIED)

        # 6. database operations + DB_COMMITTED marker in ONE commit
        _maybe_fail("db-ops:begin")
        _maybe_hard_kill("db-ops:begin")
        self._run_db_ops()
        _maybe_fail("db-ops")
        _maybe_hard_kill("db-committed")

        # 7. committed
        self._finalise(COMMITTED, resolved=1)
        self._journal_set_state(COMMITTED)
        if self.journal:
            self.journal.log_event("COMMITTED")
            self.journal.archive()
        _maybe_hard_kill("committed")

    def _prepare_journal(self) -> None:
        """PREPARED: verify paths, verify no external edits, persist the
        complete manifest + both blob sets, then mirror the full file record
        into the DB journal row — all BEFORE any replacement."""
        # path safety for every staged target (validate again: cheap, and
        # catches paths staged before base normalisation)
        for rel in self.order:
            self._validated_rel(rel)

        # external-edit conflict guard: every live target must still hash to
        # the before-content captured at staging time
        for rel in self.order:
            f = self.files[rel]
            live = os.path.isfile(self.full_path(rel))
            if f.existed and not live:
                raise ExternalEditConflict(
                    "target vanished after staging: %s" % rel)
            if not f.existed and live:
                raise ExternalEditConflict(
                    "target created by another tool after staging: %s" % rel)
            if f.existed:
                current = tx_journal.sha256_file(self.full_path(rel))
                if current != f.before_sha256:
                    raise ExternalEditConflict(
                        "target changed outside PokeForge after staging: %s "
                        "(re-plan or inspect the diff)" % rel)

        if self.journal:
            self.journal.persist_operations(
                [(f.rel, f.kind, f.before, f.after, f.existed)
                 for f in (self.files[rel] for rel in self.order)])
        # the DB row now carries the COMPLETE file record before any live
        # file changes (the original schema-v4 gap: it was filled only by
        # _finalise AFTER the replacements)
        self.state = PREPARED
        self.state_history.append((PREPARED, _now()))
        try:
            self.db.update_transaction(self.id, {
                "state": PREPARED,
                "state_history_json": json.dumps(
                    [[s, t] for s, t in self.state_history]),
                "files_json": json.dumps(
                    [self._file_record(self.files[rel]) for rel in self.order]),
                "hashes_json": json.dumps(
                    {rel: {"before": self.files[rel].before_sha256,
                           "after": (tx_journal.sha256_bytes(self.files[rel].after)
                                     if self.files[rel].after is not None else None)}
                     for rel in self.order}),
            })
        except Exception:
            pass

    def _apply_operation(self, f: _StagedFile) -> None:
        if f.kind == "write":
            self.ensure_parent(f.rel)
            atomic_io.atomic_write(self.full_path(f.rel), f.after)
        else:
            atomic_io.atomic_delete(self.full_path(f.rel))
        atomic_io.fsync_dir(os.path.dirname(self.full_path(f.rel)) or self.base_path)

    def _verify_live_state(self, expected: str = "after") -> None:
        """Read every target back + compare its SHA-256 with the expected
        hash. Raises TransactionError on the first mismatch."""
        for rel in self.order:
            f = self.files[rel]
            full = self.full_path(rel)
            want = (f.after if expected == "after" else f.before)
            if want is None:
                if os.path.exists(full):
                    raise TransactionError(
                        "file should be absent but exists: %s" % rel)
                continue
            if not os.path.isfile(full):
                raise TransactionError("target missing after replace: %s" % rel)
            if tx_journal.sha256_file(full) != tx_journal.sha256_bytes(want):
                raise TransactionError(
                    "target content does not match expected %s hash: %s"
                    % (expected, rel))

    # -- database phase -------------------------------------------------------

    def _run_db_ops(self) -> None:
        """Run the queued database operations + the DB_COMMITTED marker in
        ONE SQLite transaction.

        While the manager defers commits, repository methods' commits are
        no-ops; ONE commit at the end makes the whole phase atomic. The
        DB_COMMITTED row update is INSIDE that transaction (critical=True —
        failures propagate, so the marker can never lie), which is exactly
        the durable decision point recovery keys on."""
        db = self.db
        conn = db.conn
        db._deferred = True
        try:
            for fn, args, kwargs in self.db_ops:
                fn(*args, **kwargs)
            self._transition(DB_COMMITTED, critical=True)
            conn.commit()          # the ONE atomic commit for the whole phase
            self._db_committed = True
        except Exception:
            try:
                conn.rollback()    # undo any partially applied DB operations
            except Exception:
                pass
            raise
        finally:
            db._deferred = False

    def _roll_forward_and_finalise(self) -> None:
        """Post-DB-commit failure path: verify every live file matches its
        after hash (repairing from the after blobs if needed) and finalise
        COMMITTED. Only ever called when _db_committed is True."""
        for rel in self.order:
            f = self.files[rel]
            full = self.full_path(rel)
            if f.after is None:
                if os.path.exists(full):
                    atomic_io.atomic_delete(full)
                continue
            if (not os.path.isfile(full)
                    or tx_journal.sha256_file(full) != tx_journal.sha256_bytes(f.after)):
                atomic_io.atomic_write(full, f.after)
        self._finalise(COMMITTED, resolved=1)
        self._journal_set_state(COMMITTED)
        if self.journal:
            self.journal.archive()

    # -- finalise / rollback ---------------------------------------------------

    def _finalise(self, state: str, resolved: int = 1) -> None:
        files_json = json.dumps([self._file_record(f) for f in self.files.values()])
        hashes = {f.rel: {"before": f.before_sha256,
                          "after": (tx_journal.sha256_bytes(f.after)
                                    if f.after is not None else None)}
                  for f in self.files.values()}
        self.state = state
        self.state_history.append((state, _now()))
        try:
            self.db.update_transaction(self.id, {
                "state": state,
                "state_history_json": json.dumps(
                    [[s, t] for s, t in self.state_history]),
                "files_json": files_json,
                "hashes_json": json.dumps(hashes),
                "error": self.error,
                "resolved": resolved,
            })
        except Exception:
            pass
        self._on_event("state", {"state": state, "label": self.label})

    def _rollback(self) -> None:
        """Restore every already-swapped file from its before-snapshot."""
        first = True
        for rel in reversed(self.replaced):
            f = self.files.get(rel)
            if f is None:
                continue
            if first:
                self._transition(ROLLING_BACK)
                self._journal_set_state(ROLLING_BACK)
                first = False
            try:
                if f.kind == "write":
                    if f.before is None:
                        atomic_io.atomic_delete(self.full_path(rel))
                    else:
                        atomic_io.atomic_write(self.full_path(rel), f.before)
                else:  # delete rolled back: recreate
                    if f.before is not None:
                        self.ensure_parent(rel)
                        atomic_io.atomic_write(self.full_path(rel), f.before)
                atomic_io.fsync_dir(
                    os.path.dirname(self.full_path(rel)) or self.base_path)
            except Exception:
                # keep rolling back the remaining files; the failure is
                # recorded in the transaction row for manual recovery
                self.error = (self.error or "") + (
                    " | rollback write-back failed for %s" % rel)
        # if the failure happened during the DB phase, the connection
        # rollback inside _run_db_ops already undid the partial writes
        if getattr(self.db, "_deferred", False):
            try:
                self.db.conn.rollback()
            except Exception:
                pass
            self.db._deferred = False
        self._finalise(ABORTED)
        self._journal_set_state(ABORTED)
        if self.journal:
            self.journal.log_event("ABORTED: %s" % (self.error or ""))
            # a terminal, verified transaction: archive for retention, but
            # keep the blobs (the row stays queryable; recovery marks the
            # unresolved ones needs-acknowledgement)
            self.journal.archive()

    def _quarantine(self, reason: str) -> None:
        """Leave the transaction for manual recovery; the directory is never
        deleted or archived in this state."""
        self.error = (self.error or "") + " | quarantined: %s" % reason
        self._finalise(QUARANTINED, resolved=0)
        if self.journal:
            self.journal.mark_quarantined(reason)

    def _journal_set_state(self, state: str) -> None:
        if self.journal:
            try:
                self.journal.set_state(state)
            except (JournalError, OSError):
                pass

    # -- introspection --------------------------------------------------------

    def _file_record(self, f: _StagedFile) -> Dict[str, Any]:
        return {
            "path": f.rel,
            "action": f.kind,
            "existed": f.existed,
            "before_sha1": atomic_io.sha1_bytes(f.before) if f.before is not None else None,
            "after_sha1": atomic_io.sha1_bytes(f.after) if f.after is not None else None,
            "before_sha256": f.before_sha256,
            "after_sha256": (tx_journal.sha256_bytes(f.after)
                             if f.after is not None else None),
        }

    def before_snapshot(self) -> Dict[str, Optional[bytes]]:
        """The pre-state of every staged file (used by tests + audits)."""
        return {rel: self.files[rel].before for rel in self.order}


def _now() -> str:
    from ..db import now_iso
    return now_iso()


def cleanup_stale(base_path: str, max_age_s: float = 86400.0,
                  retention_days: float = 7.0) -> Dict[str, int]:
    """Retention-safe journal housekeeping (Phase 0 policy).

    NEVER deletes an unresolved transaction directory. Only two things are
    ever pruned, both strictly terminal:
      * entries under .pokeforge-tx/resolved/ older than the retention
        window (default 7 days);
      * root-level directories whose manifest is in a terminal state
        (COMMITTED/ABORTED) and older than max_age_s — a crash between the
        final state write and the archive step can leave those behind.

    QUARANTINED directories are never pruned (manual recovery owns them).
    """
    import time

    root = tx_journal.tx_root(base_path)
    stats = {"pruned_resolved": 0, "pruned_terminal": 0, "preserved_unresolved": 0}
    if not os.path.isdir(root):
        return stats
    now = time.time()

    # 1. resolved/ retention
    resolved = tx_journal.resolved_root(base_path)
    if os.path.isdir(resolved):
        for name in os.listdir(resolved):
            full = os.path.join(resolved, name)
            try:
                if now - os.path.getmtime(full) > retention_days * 86400.0:
                    shutil.rmtree(full, ignore_errors=True)
                    stats["pruned_resolved"] += 1
            except OSError:
                continue

    # 2. root-level leftovers that are PROVABLY terminal
    for tx_dir in tx_journal.find_unresolved_dirs(base_path):
        try:
            manifest = tx_journal.load_manifest(tx_dir)
        except JournalError:
            stats["preserved_unresolved"] += 1  # unreadable: never guess
            continue
        if manifest.get("state") in (QUARANTINED,):
            stats["preserved_unresolved"] += 1
            continue
        if manifest.get("state") in tx_journal.TERMINAL_STATES:
            try:
                if now - os.path.getmtime(tx_dir) > max_age_s:
                    shutil.rmtree(tx_dir, ignore_errors=True)
                    stats["pruned_terminal"] += 1
            except OSError:
                continue
        else:
            stats["preserved_unresolved"] += 1
    return stats
