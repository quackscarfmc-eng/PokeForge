# PokeForge — integrated project manager
# Creates PokeForge projects based on the latest pokeemerald-expansion source.
# Can clone rh-hideout/pokeemerald-expansion (latest master or a specific
# release tag), detect the expansion version of an existing checkout, and
# register either as the base of a new PokeForge project.

from __future__ import annotations

import os
import re
import subprocess
from typing import Any, Callable, Dict, List, Optional

EXPANSION_REPO_URL = "https://github.com/rh-hideout/pokeemerald-expansion"
EXPANSION_DEFAULT_REF = "master"

# Files that must exist for a folder to look like a pokeemerald(-expansion) checkout
_CHECKOUT_MARKERS = [
    "Makefile",
    os.path.join("include", "constants", "species.h"),
    os.path.join("include", "constants", "items.h"),
    os.path.join("src", "data", "pokemon"),
]


def run_git(args: List[str], cwd: Optional[str] = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def is_expansion_checkout(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    return all(os.path.exists(os.path.join(path, m)) for m in _CHECKOUT_MARKERS)


def detect_expansion_version(path: str) -> Optional[str]:
    """Best-effort detection of the expansion version of a checkout."""
    if not path or not os.path.isdir(path):
        return None
    # 1. git describe --tags
    try:
        r = run_git(["describe", "--tags", "--abbrev=0"], cwd=path, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    # 2. git tag --points-at HEAD
    try:
        r = run_git(["tag", "--points-at", "HEAD"], cwd=path, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0]
    except (subprocess.TimeoutExpired, OSError):
        pass
    # 3. fall back to short commit
    try:
        r = run_git(["rev-parse", "--short", "HEAD"], cwd=path, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return "commit " + r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def _version_key(tag: str):
    nums = re.findall(r"\d+", tag)
    return [int(n) for n in nums] or [0]


def list_remote_tags(limit: int = 30) -> List[str]:
    """List release tags of the upstream repo (newest first). Requires network."""
    r = run_git(["ls-remote", "--tags", "--refs", EXPANSION_REPO_URL], timeout=30)
    if r.returncode != 0:
        raise RuntimeError(
            "Could not list remote tags (network required): %s"
            % (r.stderr.strip() or "git ls-remote failed")
        )
    tags = [line.split("refs/tags/")[-1].strip() for line in r.stdout.splitlines() if "refs/tags/" in line]
    tags = [t for t in tags if not t.endswith("^{}")]
    # Skip non-release-looking tags (e.g. 'expanded' betas keep version numbers though)
    tagged = [t for t in tags if re.search(r"\d+\.\d+", t)]
    tagged.sort(key=_version_key, reverse=True)
    return tagged[:limit]


def clone_expansion(
    dest: str,
    ref: str = EXPANSION_DEFAULT_REF,
    depth: int = 1,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """Clone pokeemerald-expansion into dest. ref may be a branch ('master')
    or a release tag (e.g. '1.15.2'). Returns the destination path.

    Note: tags are cloned with a full-ish fetch of that tag only.
    """
    dest = os.path.abspath(os.path.expanduser(dest))
    if os.path.exists(dest) and os.listdir(dest):
        raise FileExistsError("Destination is not empty: %s" % dest)
    os.makedirs(dest, exist_ok=True)

    if ref == EXPANSION_DEFAULT_REF:
        cmd = ["git", "clone", "--depth", str(depth), "--branch", ref, EXPANSION_REPO_URL, dest]
    elif re.fullmatch(r"[\w.\-]+", ref):
        # branch or tag
        cmd = ["git", "clone", "--depth", str(depth), "--branch", ref, EXPANSION_REPO_URL, dest]
    else:
        raise ValueError("Invalid ref: %r" % ref)

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.strip()
        if line and progress_cb:
            # git writes progress to stderr merged into stdout
            progress_cb(line)
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("git clone failed (exit %d)" % proc.returncode)
    return dest


def create_project_for_checkout(db, name: str, checkout_path: str, description: Optional[str] = None):
    """Register a PokeForge project whose base is an existing expansion checkout.

    PF-101: the exact engine revision is PINNED at creation time (commit SHA,
    submodule SHAs, compatibility profile, generator version + a content
    fingerprint of every structural anchor). A branch name is never a
    reproducible dependency; later upstream movement is detected as drift.
    """
    checkout_path = os.path.abspath(os.path.expanduser(checkout_path))
    if not is_expansion_checkout(checkout_path):
        raise ValueError(
            "Not a pokeemerald-expansion checkout (missing Makefile / src tree):\n%s" % checkout_path
        )
    version = detect_expansion_version(checkout_path)
    project = db.create_project(
        name=name,
        description=description,
        base_path=checkout_path,
        expansion_version=version,
    )
    # align next-id counters with the actual checkout
    ids = detect_next_ids(checkout_path)
    if ids:
        db.update_project(project["id"], ids)
    # PF-101: pin the engine revision (immutable SHA where git is available)
    from . import engine_lock
    engine_lock.record_lock(db, project["id"], checkout_path)
    return db.get_project(project["id"])


def bind_checkout(db, project_id: str, checkout_path: str) -> Dict[str, Any]:
    """Attach an existing expansion checkout to an EXISTING project.

    This is the one sanctioned bind path (Settings, the demo script, the
    project wizard): it validates the checkout, aligns the next-id counters
    and — PF-101 — records the immutable engine pin, so a project bound
    through any UI flow is as reproducible as one created against a pinned
    baseline. Raw `update_project(base_path=...)` (legacy/pre-1.4 flows)
    deliberately does NOT pin; those projects surface as "unpinned" until
    the user binds through this path or migrates explicitly.
    """
    checkout_path = os.path.abspath(os.path.expanduser(checkout_path))
    if not is_expansion_checkout(checkout_path):
        raise ValueError(
            "Not a pokeemerald-expansion checkout (missing Makefile / src tree):\n%s" % checkout_path
        )
    version = detect_expansion_version(checkout_path)
    updates: Dict[str, Any] = {"base_path": checkout_path}
    if version:
        updates["expansion_version"] = version
    updates.update(detect_next_ids(checkout_path) or {})
    db.update_project(project_id, updates)
    from . import engine_lock
    engine_lock.record_lock(db, project_id, checkout_path)
    return db.get_project(project_id)


# ---------------------------------------------------------------------------
# Next-id detection from a real checkout (current expansion layout)
# ---------------------------------------------------------------------------


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _parse_enum_values(text: str, stop_at: str = None) -> dict:
    """Track C enum member values: explicit ints, aliases to earlier members
    and implicit increments. Stops after `stop_at` when given."""
    values: dict = {}
    prev = -1
    pat = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*(?:=\s*([A-Za-z0-9_]+))?\s*,(?:\s*//.*)?$")
    for line in text.splitlines():
        if line.strip().startswith(("//", "#")):
            continue
        m = pat.match(line)
        if not m:
            continue
        name, val = m.group(1), m.group(2)
        if val is None:
            prev += 1
        elif val.isdigit():
            prev = int(val)
        else:
            prev = values.get(val, prev + 1)
        values[name] = prev
        if stop_at and name == stop_at:
            break
    return values


def detect_next_ids(base_path: str) -> dict:
    """Parse the checkout's constant headers to find the next free numeric
    ids for custom species / moves / types / abilities / items.

    Returns a dict of {next_species_id, next_move_id, next_type_id,
    next_ability_id, next_item_id} (only keys that could be detected).
    """
    out: dict = {}
    if not base_path or not os.path.isdir(base_path):
        return out

    def header(rel):
        try:
            return _read(os.path.join(base_path, *rel))
        except OSError:
            return None

    # species: value of SPECIES_CUSTOM_START inside the enum
    text = header(["include", "constants", "species.h"])
    if text:
        values = _parse_enum_values(text, stop_at="SPECIES_CUSTOM_END")
        custom_start = values.get("SPECIES_CUSTOM_START")
        if isinstance(custom_start, int):
            out["next_species_id"] = custom_start + 1

    # moves: value the MOVES_COUNT_DYNAMAX marker resolves to
    text = header(["include", "constants", "moves.h"])
    if text:
        values = _parse_enum_values(text, stop_at="MOVES_COUNT_DYNAMAX")
        count = values.get("MOVES_COUNT_DYNAMAX")
        if isinstance(count, int) and count > 0:
            out["next_move_id"] = count

    # types: enum Type in include/constants/pokemon.h
    text = header(["include", "constants", "pokemon.h"])
    if text:
        values = _parse_enum_values(text, stop_at="NUMBER_OF_MON_TYPES")
        stellar = values.get("TYPE_STELLAR")
        if isinstance(stellar, int):
            out["next_type_id"] = stellar + 1

    # abilities: value of the ABILITIES_COUNT_GEN9 marker
    text = header(["include", "constants", "abilities.h"])
    if text:
        values = _parse_enum_values(text, stop_at="ABILITIES_COUNT_GEN9")
        count = values.get("ABILITIES_COUNT_GEN9")
        if isinstance(count, int) and count > 0:
            out["next_ability_id"] = count

    # items: value of the ITEMS_COUNT marker
    text = header(["include", "constants", "items.h"])
    if text:
        values = _parse_enum_values(text, stop_at="ITEMS_COUNT")
        count = values.get("ITEMS_COUNT")
        if isinstance(count, int) and count > 0:
            out["next_item_id"] = count

    return out
