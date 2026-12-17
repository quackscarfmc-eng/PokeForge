# PokeForge — engine pinning (PF-101: engine.lock.json)
#
# A branch name is NOT a reproducible dependency. A project created today
# from `master` may resolve to different source on a later machine. Every
# project therefore records an immutable pin the moment it is created or
# attached:
#
#   {
#     "schema": 1,
#     "repo_url": "https://github.com/rh-hideout/pokeemerald-expansion",
#     "commit_sha": "<40-hex> | null",
#     "submodules": {"path": "<sha>", ...},
#     "profile_id": "expansion-master-2026-12",
#     "profile_label": "...",
#     "generator_version": "1.4.0",
#     "anchor_fingerprint": "<sha256 over the structural anchor files>",
#     "pinned_at": "2026-12-16T...",
#     "toolchain": {...}          # optional toolchain lock (PF-103)
#   }
#
# When the checkout is a Git repository the exact upstream commit SHA and
# submodule SHAs are recorded. When it is not (a downloaded zip, a copied
# folder), a content fingerprint over the structural anchor files provides
# drift detection instead — never a guess, always an explicit pin.
#
# Project UPDATES are explicit migrations: `plan_migration()` diffs the
# current fingerprint against the pin (the user sees exactly which anchors
# changed) and the caller must create a backup snapshot before
# `commit_lock()` records the new pin. Nothing ever "silent pull"s.

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Dict, List, Optional

from ..db import APP_VERSION
from . import tx_journal

LOCK_SCHEMA = 1


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _run_git(args: List[str], cwd: str, timeout: int = 20) -> Optional[str]:
    try:
        r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True,
                            text=True, timeout=timeout)
        if r.returncode == 0:
            return r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def resolve_commit_sha(base_path: str) -> Optional[str]:
    """The exact upstream commit SHA of the checkout (None when the folder
    is not a Git repository — the fingerprint then carries the pin)."""
    out = _run_git(["rev-parse", "HEAD"], base_path)
    if out and len(out) >= 7:
        return out
    return None


def resolve_submodules(base_path: str) -> Dict[str, str]:
    """Submodule path -> pinned SHA (empty when there are none / no git)."""
    out = _run_git(["submodule", "status"], base_path)
    subs: Dict[str, str] = {}
    if not out:
        return subs
    for line in out.splitlines():
        # " <sha> <path> (<describe>)" — the leading char is a space
        # (in sync), '+' (checked-out SHA differs) or '-' (not initialised)
        parts = line.strip().split()
        if len(parts) >= 2:
            subs[parts[1]] = parts[0].lstrip("+-")
    return subs


def anchor_files() -> List[str]:
    """The structural files whose identity defines the engine layout:
    every file referenced by any compatibility requirement (profiles.py)
    plus the build entrypoint."""
    from ..compat.profiles import FEATURES
    seen: List[str] = []
    for reqs in FEATURES.values():
        for req in reqs:
            for rel in req.rel.split("|"):
                if rel not in seen:
                    seen.append(rel)
    for extra in ("Makefile", "include/config", "data/maps"):
        if extra not in seen:
            seen.append(extra)
    return sorted(seen)


def fingerprint_checkout(base_path: str) -> Optional[str]:
    """A deterministic SHA-256 over (relative path, content hash) of every
    structural anchor file. Detects any upstream/user edit that touches a
    file PokeForge's patchers rely on."""
    if not base_path or not os.path.isdir(base_path):
        return None
    lines: List[str] = []
    for rel in anchor_files():
        full = os.path.join(base_path, rel)
        if os.path.isfile(full):
            digest = tx_journal.sha256_file(full) or "missing"
        elif os.path.isdir(full):
            digest = "dir"
        else:
            digest = "missing"
        lines.append("%s %s" % (rel, digest))
    return tx_journal.sha256_bytes("\n".join(lines).encode("utf-8"))


def build_lock(base_path: str, repo_url: str = "",
               profile: Optional[Dict[str, Any]] = None,
               toolchain: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Assemble a fresh engine pin for a checkout (called at project
    creation, attach and explicit migration — never implicitly)."""
    from ..compat import profile_for_checkout
    profile = profile or profile_for_checkout(base_path)
    from ..db import now_iso
    return {
        "schema": LOCK_SCHEMA,
        "repo_url": repo_url or "https://github.com/rh-hideout/pokeemerald-expansion",
        "commit_sha": resolve_commit_sha(base_path),
        "submodules": resolve_submodules(base_path),
        "profile_id": (profile or {}).get("id"),
        "profile_label": (profile or {}).get("label"),
        "generator_version": APP_VERSION,
        "anchor_fingerprint": fingerprint_checkout(base_path),
        # per-file hashes make drift reports precise (which anchor moved)
        "anchor_hashes": {rel: _hash_for(base_path, rel)
                          for rel in anchor_files()},
        "pinned_at": now_iso(),
        "toolchain": toolchain or {},
    }


def record_lock(db: Any, project_id: str, base_path: str,
                repo_url: str = "") -> Dict[str, Any]:
    """Pin a project's engine revision into its projects row (PF-101)."""
    lock = build_lock(base_path, repo_url=repo_url)
    db.update_project(project_id, {"engine_lock_json": json.dumps(lock)})
    return lock


def get_lock(project: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The recorded pin, or None for projects created before PF-101."""
    raw = (project or {}).get("engine_lock_json")
    if not raw:
        return None
    try:
        lock = json.loads(raw)
        return lock if isinstance(lock, dict) and lock.get("schema") == LOCK_SCHEMA else None
    except ValueError:
        return None


def check_drift(db: Any, project: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Has the expansion source changed outside PokeForge since the pin?

    Returns {ok, changed: [anchor files], fingerprint, pinned}. A changed
    anchor means generated patches may no longer land safely: the Recovery
    Centre shows the drift and applies re-verify hashes before patching."""
    lock = get_lock(project)
    base_path = (project or {}).get("base_path")
    out: Dict[str, Any] = {"ok": True, "changed": [], "fingerprint": None,
                           "pinned": lock is not None}
    if not lock or not base_path or not os.path.isdir(base_path):
        return out
    out["fingerprint"] = fingerprint_checkout(base_path)
    if out["fingerprint"] != lock.get("anchor_fingerprint"):
        out["changed"] = _fingerprint_diff(base_path, lock)
        out["ok"] = False
    return out


def refresh_anchors(db: Any, project: Optional[Dict[str, Any]],
                    reason: str = "apply") -> None:
    """Record a KNOWN anchor transition performed by PokeForge itself.

    Drift detection compares the live anchors against the pin — and patching
    anchor files (include/constants/species.h, moves.h, …) is the product's
    whole purpose. Without this, every project would show "engine source
    changed outside PokeForge" after its first apply, drowning the real
    signal. The apply engine therefore teaches the pin the new state after
    every VERIFIED transaction (the tx layer already confirmed every target
    hash before commit); genuinely external edits keep flagging drift."""
    lock = get_lock(project)
    base_path = (project or {}).get("base_path")
    if not lock or not base_path or not os.path.isdir(base_path):
        return
    lock["anchor_hashes"] = {rel: _hash_for(base_path, rel)
                            for rel in anchor_files()}
    lock["anchor_fingerprint"] = fingerprint_checkout(base_path)
    from ..db import now_iso
    lock["last_known_transition"] = now_iso()
    lock["last_transition_reason"] = reason
    try:
        db.update_project(project["id"],
                          {"engine_lock_json": json.dumps(lock)})
    except Exception:
        pass  # never let bookkeeping break an applied change


def _fingerprint_diff(base_path: str, lock: Dict[str, Any]) -> List[str]:
    """Which anchor files changed since the pin (best-effort: recomputed
    per file; the pin stores the old fingerprint, not per-file hashes, so
    changed files are detected by comparing against the same anchor set
    recorded at pin time — stored as anchor_hashes in the lock when
    available)."""
    hashes = lock.get("anchor_hashes") or {}
    changed: List[str] = []
    for rel in anchor_files():
        full = os.path.join(base_path, rel)
        if os.path.isfile(full):
            current = tx_journal.sha256_file(full) or "missing"
        elif os.path.isdir(full):
            current = "dir"
        else:
            current = "missing"
        old = hashes.get(rel)
        if old is not None and old != current:
            changed.append(rel)
    return changed


def plan_migration(db: Any, project: Dict[str, Any], new_base_path: str,
                   repo_url: str = "") -> Dict[str, Any]:
    """Explicit engine migration: the diff between the current pin and the
    new checkout, presented to the user BEFORE anything is applied. The
    caller must create a backup snapshot, then call commit_migration()."""
    old_lock = get_lock(project) or {}
    new_lock = build_lock(new_base_path, repo_url=repo_url)
    return {
        "from": old_lock,
        "to": new_lock,
        "changes": _locks_diff(old_lock, new_lock, project.get("base_path"),
                              new_base_path),
        "requires_backup": True,
        "summary": "engine migration %s -> %s" % (
            old_lock.get("commit_sha") or old_lock.get("anchor_fingerprint", "unpinned")[:12],
            new_lock.get("commit_sha") or new_lock.get("anchor_fingerprint", "?")[:12]),
    }


def _locks_diff(old: Dict[str, Any], new: Dict[str, Any],
                old_base: Optional[str], new_base: Optional[str]) -> List[Dict[str, str]]:
    changes: List[Dict[str, str]] = []
    if old.get("commit_sha") != new.get("commit_sha"):
        changes.append({
            "what": "commit",
            "from": old.get("commit_sha") or "(no git)",
            "to": new.get("commit_sha") or "(no git)"})
    if old.get("profile_id") != new.get("profile_id"):
        changes.append({
            "what": "compatibility profile",
            "from": str(old.get("profile_id")),
            "to": str(new.get("profile_id"))})
    if old.get("submodules") != new.get("submodules"):
        changes.append({
            "what": "submodules",
            "from": json.dumps(old.get("submodules") or {}),
            "to": json.dumps(new.get("submodules") or {})})
    if old_base and new_base and old.get("anchor_fingerprint") != new.get("anchor_fingerprint"):
        changed = _fingerprint_diff(new_base, {
            **new,
            "anchor_hashes": {
                rel: _hash_for(old_base, rel) for rel in anchor_files()
            },
        })
        for rel in changed:
            changes.append({"what": "anchor file", "from": rel, "to": "changed"})
    return changes


def _hash_for(base_path: str, rel: str) -> Optional[str]:
    full = os.path.join(base_path, rel)
    if os.path.isfile(full):
        return tx_journal.sha256_file(full)
    if os.path.isdir(full):
        return "dir"
    return "missing"


def commit_migration(db: Any, project_id: str, new_base_path: str,
                     repo_url: str = "") -> Dict[str, Any]:
    """Record the new pin (only after the user approved the migration diff
    and a backup snapshot was created by the caller)."""
    return record_lock(db, project_id, new_base_path, repo_url=repo_url)
