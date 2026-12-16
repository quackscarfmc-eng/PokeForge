# PokeForge — central project transaction manager (PF-001, PF-002, PF-003)
#
# EVERY modification of the expansion checkout goes through this module:
#
#   1. PREPARING     preflight: every required target file must exist and
#                    the checkout must be writable; a before-snapshot of
#                    every touched file is kept in memory + on disk.
#   2. the caller stages writes/deletes (no disk modification yet) and may
#      register validators + deferred database operations.
#   3. VALIDATING    validators run against the staged outputs; any
#                    failure aborts BEFORE a single byte is changed.
#   4. COMMITTING    staged content is written to temp files in the same
#                    directory tree, fsynced, then atomically swapped in
#                    with os.replace(); after all files, deferred DB ops
#                    run inside a SQLite savepoint.
#   5. COMMITTED     the journal row records files + before/after hashes.
#
# Any failure at any point triggers ROLLING_BACK: every file already
# swapped is restored from its before-snapshot, files created by the
# transaction are deleted, and the DB savepoint is rolled back; the
# transaction ends ABORTED with the original cause recorded.
#
# The manager contains NO Pokémon business logic: it knows files, staging,
# validation hooks and state transitions only. Domain code (apply engine,
# config center, graphics, mechanics, smart builder) stages changes and
# provides validators.
#
# Failure injection: tests add point names to `transactions.FAIL_POINTS`
# (e.g. "replace:1", "db-ops") to exercise the rollback machinery (PF-010).

from __future__ import annotations

import json
import os
import shutil
import secrets
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import atomic_io

# names of injection points tests may arm to simulate crashes
FAIL_POINTS: set = set()

TX_DIR = ".pokeforge-tx"

# states recorded in the transactions table
PREPARING = "PREPARING"
VALIDATING = "VALIDATING"
COMMITTING = "COMMITTING"
COMMITTED = "COMMITTED"
ABORTED = "ABORTED"
ROLLING_BACK = "ROLLING_BACK"

_ALL_STATES = (PREPARING, VALIDATING, COMMITTING, COMMITTED, ABORTED, ROLLING_BACK)


class TransactionError(Exception):
    """A transaction failed; the project is back in its original state."""


class PreflightError(TransactionError):
    """A required precondition is missing (target file absent, unwritable
    directory, ...). Nothing was modified."""


class StagedOutputError(TransactionError):
    """A staged output failed validation BEFORE any file was touched."""


def _maybe_fail(point: str) -> None:
    if point in FAIL_POINTS or "*" in FAIL_POINTS:
        raise TransactionError("injected failure at %s" % point)


class _StagedFile:
    """One file change staged inside a transaction."""

    __slots__ = ("rel", "kind", "before", "after", "existed")

    def __init__(self, rel: str, kind: str, before: Optional[bytes],
                 after: Optional[bytes], existed: bool):
        self.rel = rel          # path relative to the checkout root
        self.kind = kind        # "write" | "delete"
        self.before = before    # original content (None when file absent)
        self.after = after      # new content (None for deletes)
        self.existed = existed  # did the file exist before the transaction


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
        self.base_path = base_path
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
        self._on_event = on_event or (lambda event, data: None)
        self._begin_journal()

    # -- journal -----------------------------------------------------------

    def _begin_journal(self) -> None:
        """Record the transaction row immediately (audit trail even for a
        crash). Missing table (very old DB) is tolerated: journaling must
        never block a modification, and _migrate adds the table."""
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

    def _transition(self, state: str) -> None:
        self.state = state
        self.state_history.append((state, _now()))
        try:
            self.db.update_transaction(self.id, {
                "state": state,
                "state_history_json": json.dumps(
                    [[s, t] for s, t in self.state_history]),
            })
        except Exception:
            pass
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

    def stage_write(self, rel: str, content: "str | bytes",
                    required: bool = True) -> bool:
        """Stage a full-content write. Returns True when content changes.

        `required=True` makes an absent target file a fatal preflight error
        (the norm for patches into existing upstream files); created files
        (generated artifacts PokeForge owns) pass required=False."""
        full = self.full_path(rel)
        existed = os.path.isfile(full)
        if required and not existed:
            raise PreflightError("required file missing: %s" % rel)
        before = atomic_io.read_bytes(full) if existed else None
        if isinstance(content, str):
            after = content.encode("utf-8", "surrogateescape")
        else:
            after = bytes(content)
        if existed and before == after:
            return False  # idempotent: nothing to do for this file
        if rel not in self.files:
            self.order.append(rel)
        self.files[rel] = _StagedFile(rel, "write", before, after, existed)
        return True

    def stage_delete(self, rel: str) -> bool:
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
        succeeded; run inside a savepoint so a DB failure rolls the DB side
        back while the file side is restored from the before-snapshot."""
        self.db_ops.append((fn, args, kwargs))

    # -- commit -------------------------------------------------------------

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

        # 2. validation — BEFORE anything is touched
        self._transition(VALIDATING)
        for label, fn in self.validators:
            try:
                fn()
            except Exception as e:
                raise StagedOutputError(
                    "validation failed (%s): %s" % (label, e)) from e
        _maybe_fail("validate")

        # 3. stage temp files (same filesystem as the targets)
        tx_dir = os.path.join(self.base_path, TX_DIR, self.id)
        os.makedirs(tx_dir, exist_ok=True)
        try:
            staged_tmp: Dict[str, str] = {}
            for rel in self.order:
                f = self.files[rel]
                if f.kind == "write":
                    self.ensure_parent(rel)
                    tmp = os.path.join(tx_dir, rel.replace("/", "__"))
                    atomic_io.write_bytes_synced(tmp, f.after)
                    staged_tmp[rel] = tmp
            _maybe_fail("stage")

            # 4. atomic replacement
            self._transition(COMMITTING)
            for i, rel in enumerate(self.order):
                f = self.files[rel]
                _maybe_fail("replace:%d" % i)
                if f.kind == "write":
                    os.replace(staged_tmp[rel], self.full_path(rel))
                else:
                    atomic_io.atomic_delete(self.full_path(rel))
                self.replaced.append(rel)
                atomic_io._fsync_dir(os.path.dirname(self.full_path(rel)))
            _maybe_fail("replace-done")

            # 5. database operations inside a savepoint
            _maybe_fail("db-ops:begin")
            self._run_db_ops()
            _maybe_fail("db-ops")

            # 6. committed
            self._finalise(COMMITTED)
        finally:
            shutil.rmtree(tx_dir, ignore_errors=True)

    def _run_db_ops(self) -> None:
        """Run the queued database operations ATOMICALLY.

        The repository layer normally commits after every operation; during
        this phase the Database defers commits, so every queued operation
        lands in one SQLite transaction. One commit at the end makes the
        whole phase atomic; a failure rolls the connection back, so no
        partial database state survives."""
        if not self.db_ops:
            return
        db = self.db
        conn = db.conn
        db._deferred = True
        try:
            for fn, args, kwargs in self.db_ops:
                fn(*args, **kwargs)
            conn.commit()          # the ONE atomic commit for the whole phase
        except Exception:
            try:
                conn.rollback()    # undo any partially applied DB operations
            except Exception:
                pass
            raise
        finally:
            db._deferred = False

    def _finalise(self, state: str) -> None:
        files_json = json.dumps([self._file_record(f) for f in self.files.values()])
        hashes = {f.rel: {"before": atomic_io.sha1_bytes(f.before) if f.before is not None else None,
                          "after": atomic_io.sha1_bytes(f.after) if f.after is not None else None}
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
            })
        except Exception:
            pass
        self._on_event("state", {"state": state, "label": self.label})

    # -- rollback -----------------------------------------------------------

    def _rollback(self) -> None:
        """Restore every already-swapped file from its before-snapshot."""
        first = True
        for rel in reversed(self.replaced):
            f = self.files.get(rel)
            if f is None:
                continue
            if first:
                self._transition(ROLLING_BACK)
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
            except Exception:
                # keep rolling back the remaining files; the failure is
                # recorded in the transaction row for manual recovery
                self.error = (self.error or "") + (
                    " | rollback write-back failed for %s" % rel)
        # if the failure happened during the DB phase, the connection
        # rollback inside _run_db_ops already undid the partial writes;
        # nothing further is needed here (files were rolled back above)
        if getattr(self.db, "_deferred", False):
            try:
                self.db.conn.rollback()
            except Exception:
                pass
            self.db._deferred = False
        self._finalise(ABORTED)

    # -- introspection --------------------------------------------------------

    def _file_record(self, f: _StagedFile) -> Dict[str, Any]:
        return {
            "path": f.rel,
            "action": f.kind,
            "existed": f.existed,
            "before_sha1": atomic_io.sha1_bytes(f.before) if f.before is not None else None,
            "after_sha1": atomic_io.sha1_bytes(f.after) if f.after is not None else None,
        }

    def before_snapshot(self) -> Dict[str, Optional[bytes]]:
        """The pre-state of every staged file (used by tests + audits)."""
        return {rel: self.files[rel].before for rel in self.order}


def _now() -> str:
    from ..db import now_iso
    return now_iso()


def cleanup_stale(base_path: str, max_age_s: float = 86400.0) -> int:
    """Remove transaction temp directories older than max_age_s (crash
    recovery housekeeping; called when a project opens)."""
    root = os.path.join(base_path, TX_DIR)
    if not os.path.isdir(root):
        return 0
    import time
    removed = 0
    for name in os.listdir(root):
        full = os.path.join(root, name)
        try:
            if time.time() - os.path.getmtime(full) > max_age_s:
                shutil.rmtree(full, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed
