# PokeForge — integrated project manager
# Creates PokeForge projects based on the latest pokeemerald-expansion source.
# Can clone rh-hideout/pokeemerald-expansion (latest master or a specific
# release tag), detect the expansion version of an existing checkout, and
# register either as the base of a new PokeForge project.

from __future__ import annotations

import os
import re
import subprocess
from typing import Callable, List, Optional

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
    """Register a PokeForge project whose base is an existing expansion checkout."""
    checkout_path = os.path.abspath(os.path.expanduser(checkout_path))
    if not is_expansion_checkout(checkout_path):
        raise ValueError(
            "Not a pokeemerald-expansion checkout (missing Makefile / src tree):\n%s" % checkout_path
        )
    version = detect_expansion_version(checkout_path)
    return db.create_project(
        name=name,
        description=description,
        base_path=checkout_path,
        expansion_version=version,
    )
