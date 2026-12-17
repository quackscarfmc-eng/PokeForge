# PokeForge — durable transaction journal primitives (Phase 0 / PF-002b)
#
# The write-ahead journal that makes source changes crash-recoverable.
# BEFORE the transaction manager replaces the first live file it persists:
#
#   * the ORIGINAL bytes of every target  ->  before/<sha256>.blob
#   * the REPLACEMENT bytes of every write -> after/<sha256>.blob
#   * a complete, versioned manifest       ->  manifest.json
#   * per-step apply progress             ->  progress.json
#   * human-readable lifecycle events     ->  recovery.log
#
# A process that dies at ANY instruction boundary therefore leaves enough
# information on disk to reconstruct either end state deterministically:
# roll BACK from the before-blobs (the database commit marker was never
# reached) or roll FORWARD from the after-blobs (it was).
#
# On-disk layout under the project checkout root:
#
#   .pokeforge-tx/
#       tx-<id>/                    UNRESOLVED while present at this level —
#           manifest.json           never deleted by stale-temp cleanup
#           before/<sha256>.blob
#           after/<sha256>.blob
#           progress.json
#           recovery.log
#       resolved/                   terminal, verified transactions, pruned
#                                   only by the retention policy
#
# Integrity uses SHA-256 for every new manifest (PF-Phase 0 policy). SHA-1
# remains only in legacy DB metadata rows for display.

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from . import atomic_io

TX_ROOT = ".pokeforge-tx"
RESOLVED_SUBDIR = "resolved"

MANIFEST_SCHEMA = 1

# states that can appear in manifest.json / the DB journal row
PREPARING = "PREPARING"
VALIDATING = "VALIDATING"
PREPARED = "PREPARED"
COMMITTING = "COMMITTING"
FILES_APPLIED = "FILES_APPLIED"
DB_COMMITTED = "DB_COMMITTED"
COMMITTED = "COMMITTED"
ROLLING_BACK = "ROLLING_BACK"
ABORTED = "ABORTED"
QUARANTINED = "QUARANTINED"

ALL_STATES = (PREPARING, VALIDATING, PREPARED, COMMITTING, FILES_APPLIED,
              DB_COMMITTED, COMMITTED, ROLLING_BACK, ABORTED, QUARANTINED)

# states after which the database commit marker is durable -> roll forward
ROLLED_FORWARD_STATES = (DB_COMMITTED, COMMITTED)
# everything before that -> roll back
ROLLED_BACK_STATES = (PREPARING, VALIDATING, PREPARED, COMMITTING, FILES_APPLIED)

TERMINAL_STATES = (COMMITTED, ABORTED)


class JournalError(Exception):
    """The journal on disk is unreadable, incomplete or corrupted."""


class PathSafetyError(JournalError):
    """A staged path escapes the project root (absolute, '..' traversal or
    symlink escape). The transaction refuses to touch it."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> Optional[str]:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def validate_rel_path(base_path: str, rel: str) -> str:
    """Validate + normalise a staged path. The path must be relative, stay
    inside the canonical project root after normalisation, and must not be a
    symlink escape (a symlinked component resolving outside the root is
    rejected). Returns the normalised relative path."""
    if not rel or not isinstance(rel, str):
        raise PathSafetyError("empty staged path")
    if os.path.isabs(rel) or rel.startswith("\\") or (len(rel) > 1 and rel[1] == ":"):
        raise PathSafetyError("staged path must be relative, got: %r" % rel)
    norm = os.path.normpath(rel)
    if norm.startswith("..") or norm == "." or "/../" in ("/" + norm + "/"):
        raise PathSafetyError("staged path escapes the project root: %r" % rel)
    if norm.startswith(TX_ROOT + os.sep) or norm == TX_ROOT:
        raise PathSafetyError("staged path targets the transaction journal itself: %r" % rel)
    # symlink escape: resolve the real location of the full target and of the
    # root; the target must stay inside the (real) root
    real_base = os.path.realpath(base_path)
    real_target = os.path.realpath(os.path.join(base_path, norm))
    try:
        if os.path.commonpath([real_base, real_target]) != real_base:
            raise PathSafetyError(
                "staged path resolves outside the project root (symlink?): %r" % rel)
    except ValueError:  # different drives (Windows) — definitely outside
        raise PathSafetyError("staged path resolves outside the project root: %r" % rel)
    return norm.replace(os.sep, "/")


def tx_root(base_path: str) -> str:
    return os.path.join(base_path, TX_ROOT)


def resolved_root(base_path: str) -> str:
    return os.path.join(base_path, TX_ROOT, RESOLVED_SUBDIR)


def tx_dir_for(base_path: str, tx_id: str) -> str:
    return os.path.join(base_path, TX_ROOT, tx_id)


def find_unresolved_dirs(base_path: str) -> List[str]:
    """Every transaction directory still at the journal root level. These
    are UNRESOLVED (or already terminal but not yet archived) and are never
    touched by stale-temp cleanup."""
    root = tx_root(base_path)
    if not os.path.isdir(root):
        return []
    out: List[str] = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if name == RESOLVED_SUBDIR or not os.path.isdir(full):
            continue
        out.append(full)
    return out


def manifest_path(tx_dir: str) -> str:
    return os.path.join(tx_dir, "manifest.json")


def progress_path(tx_dir: str) -> str:
    return os.path.join(tx_dir, "progress.json")


def recovery_log_path(tx_dir: str) -> str:
    return os.path.join(tx_dir, "recovery.log")


def load_manifest(tx_dir: str) -> Dict[str, Any]:
    """Read + structurally validate a manifest. Raises JournalError on any
    corruption (recovery then quarantines instead of guessing)."""
    path = manifest_path(tx_dir)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise JournalError("cannot read manifest %s: %s" % (path, e))
    if not isinstance(data, dict):
        raise JournalError("manifest is not a JSON object: %s" % path)
    if data.get("schema") != MANIFEST_SCHEMA:
        raise JournalError("unsupported manifest schema %r in %s"
                           % (data.get("schema"), path))
    for key in ("id", "base_path", "state", "operations"):
        if key not in data:
            raise JournalError("manifest missing %r in %s" % (key, path))
    if not isinstance(data["operations"], list):
        raise JournalError("manifest operations is not a list in %s" % path)
    for op in data["operations"]:
        if not isinstance(op, dict) or "path" not in op or "action" not in op:
            raise JournalError("malformed operation entry in %s" % path)
        if op.get("action") not in ("write", "delete"):
            raise JournalError("unknown action %r in %s" % (op.get("action"), path))
    if data["state"] not in ALL_STATES:
        raise JournalError("unknown state %r in %s" % (data["state"], path))
    return data


class TxJournal:
    """The durable journal of ONE transaction. The transaction manager drives
    it; this class knows nothing about Pokémon or the database."""

    def __init__(self, base_path: str, tx_id: str):
        self.base_path = os.path.abspath(base_path)
        self.tx_id = tx_id
        self.dir = tx_dir_for(self.base_path, tx_id)
        self.before_dir = os.path.join(self.dir, "before")
        self.after_dir = os.path.join(self.dir, "after")

    # -- lifecycle ----------------------------------------------------------

    def begin(self, project_id: str, label: str, category: str) -> None:
        """Create the transaction directory + the initial PREPARING manifest.
        Called when the transaction object is constructed, BEFORE any file is
        staged; from PREPARED on, the manifest is the authoritative recovery
        record."""
        os.makedirs(self.before_dir, exist_ok=True)
        os.makedirs(self.after_dir, exist_ok=True)
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "id": self.tx_id,
            "project_id": project_id,
            "label": label,
            "category": category,
            "base_path": self.base_path,
            "state": PREPARING,
            "created_at": _now_iso(),
            "operations": [],
        }
        self._write_json_synced(manifest_path(self.dir), manifest)
        self._write_json_synced(progress_path(self.dir),
                                {"state": PREPARING, "done": [], "updated_at": _now_iso()})
        self.log_event("transaction created (%s)" % label)

    def persist_operations(self, staged_files: List[Tuple[str, str, Optional[bytes],
                                                          Optional[bytes], bool]]) -> Dict[str, Any]:
        """PREPARED: write every before/after blob, then the complete
        manifest, then fsync the whole chain. `staged_files` is a list of
        (rel, kind, before_bytes, after_bytes, existed) tuples; the paths must
        already be validated. Blobs are content-addressed so two operations
        with identical content share one blob.

        This is the point of no ambiguity: after it returns, either end
        state of the whole transaction is reconstructible from disk."""
        operations: List[Dict[str, Any]] = []
        for rel, kind, before, after, existed in staged_files:
            op: Dict[str, Any] = {
                "path": rel,
                "action": kind,
                "existed": existed,
                "before_sha256": None,
                "after_sha256": None,
                "before_blob": None,
                "after_blob": None,
            }
            if before is not None:
                digest = sha256_bytes(before)
                blob = self._write_blob(self.before_dir, digest, before)
                op["before_sha256"] = digest
                op["before_blob"] = blob
            if kind == "write" and after is not None:
                digest = sha256_bytes(after)
                blob = self._write_blob(self.after_dir, digest, after)
                op["after_sha256"] = digest
                op["after_blob"] = blob
            operations.append(op)
        manifest = self.load()
        manifest["operations"] = operations
        manifest["state"] = PREPARED
        manifest["prepared_at"] = _now_iso()
        self._write_json_synced(manifest_path(self.dir), manifest)
        self.log_event("PREPARED: %d operation(s) + before/after blobs persisted"
                       % len(operations))
        return manifest

    def set_state(self, state: str, extra: Optional[Dict[str, Any]] = None) -> None:
        """Durably record a state transition in the manifest + progress."""
        manifest = self.load()
        manifest["state"] = state
        if extra:
            manifest.update(extra)
        self._write_json_synced(manifest_path(self.dir), manifest)
        progress = self._read_progress()
        progress["state"] = state
        progress["updated_at"] = _now_iso()
        self._write_json_synced(progress_path(self.dir), progress)

    def record_progress(self, state: str, done_rel: str) -> None:
        """Persist per-file apply progress (called after each replacement)."""
        progress = self._read_progress()
        progress["state"] = state
        if done_rel not in progress["done"]:
            progress["done"].append(done_rel)
        progress["updated_at"] = _now_iso()
        self._write_json_synced(progress_path(self.dir), progress)

    def mark_quarantined(self, reason: str) -> None:
        """The transaction cannot be resolved automatically. The directory
        STAYS at the journal root (never archived, never pruned) until the
        user resolves it manually."""
        try:
            manifest = self.load()
            manifest["state"] = QUARANTINED
            manifest["quarantine_reason"] = reason
            manifest["quarantined_at"] = _now_iso()
            self._write_json_synced(manifest_path(self.dir), manifest)
            self.log_event("QUARANTINED: %s" % reason)
        except JournalError:
            # manifest unreadable: write a quarantine marker next to it
            try:
                with open(os.path.join(self.dir, "QUARANTINED"), "w",
                          encoding="utf-8") as f:
                    f.write(reason + "\n")
            except OSError:
                pass

    def archive(self) -> bool:
        """Move a TERMINAL, verified transaction into resolved/. Only
        resolved/ entries are ever pruned by the retention policy."""
        if not os.path.isdir(self.dir):
            return False
        os.makedirs(resolved_root(self.base_path), exist_ok=True)
        dest = os.path.join(resolved_root(self.base_path), self.tx_id)
        if os.path.exists(dest):
            return True  # already archived (idempotent)
        try:
            os.replace(self.dir, dest)
        except OSError:
            import shutil
            shutil.move(self.dir, dest)
        return True

    # -- reading -------------------------------------------------------------

    def load(self) -> Dict[str, Any]:
        return load_manifest(self.dir)

    def blob_bytes(self, rel_blob: str) -> bytes:
        """Read a blob's content and verify its name hash matches (a blob
        whose content does not match its content-address is corruption)."""
        name = os.path.splitext(os.path.basename(rel_blob))[0]
        path = os.path.join(self.dir, rel_blob.replace("/", os.sep))
        data = atomic_io.read_bytes(path)
        if sha256_bytes(data) != name:
            raise JournalError("blob content does not match its digest: %s" % rel_blob)
        return data

    def verify_blobs(self, manifest: Optional[Dict[str, Any]] = None) -> List[str]:
        """Verify every referenced blob exists + matches its digest. Returns
        the list of problems (empty = healthy)."""
        problems: List[str] = []
        manifest = manifest or self.load()
        for op in manifest.get("operations", []):
            for side in ("before_blob", "after_blob"):
                blob = op.get(side)
                if not blob:
                    continue
                try:
                    self.blob_bytes(blob)
                except (JournalError, OSError) as e:
                    problems.append("%s: %s" % (op["path"], e))
        return problems

    def log_event(self, message: str) -> None:
        """Append a human-readable event to recovery.log (best-effort)."""
        try:
            with open(recovery_log_path(self.dir), "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (_now_iso(), message))
        except OSError:
            pass

    # -- helpers ------------------------------------------------------------

    def _write_blob(self, directory: str, digest: str, data: bytes) -> str:
        os.makedirs(directory, exist_ok=True)
        rel = os.path.join(os.path.basename(directory), digest + ".blob")
        path = os.path.join(self.dir, rel)
        if not os.path.exists(path) or atomic_io.read_bytes(path) != data:
            atomic_io.write_bytes_synced(path, data)
        return rel.replace(os.sep, "/")

    def _read_progress(self) -> Dict[str, Any]:
        try:
            with open(progress_path(self.dir), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("done", [])
                return data
        except (OSError, ValueError):
            pass
        return {"state": PREPARING, "done": [], "updated_at": _now_iso()}

    def _write_json_synced(self, path: str, data: Dict[str, Any]) -> None:
        """Write + fsync the file, then fsync its directory so the entry
        itself survives a power loss."""
        atomic_io.write_bytes_synced(
            path, json.dumps(data, indent=1, sort_keys=True).encode("utf-8"))
        atomic_io.fsync_dir(os.path.dirname(path))


def _now_iso() -> str:
    from ..db import now_iso
    return now_iso()
