# PokeForge — atomic file I/O primitives (PF-002)
#
# Every write to the expansion checkout goes through here: content is
# written to a temporary file ON THE SAME FILESYSTEM, fsynced, and then
# atomically swapped into place with os.replace(). A crash mid-write can
# therefore never leave a truncated or half-written source file behind —
# the target either keeps its old content or has the complete new content.
#
# Deletes are two-phase (rename to a sidecar, then remove) so an
# interrupted delete leaves a recoverable sidecar instead of data loss.

from __future__ import annotations

import hashlib
import os
import secrets
import tempfile
from typing import Union

Data = Union[str, bytes]

_TMP_PREFIX = ".pf-tmp-"
_DELETED_PREFIX = ".pf-deleted-"


class AtomicIOError(OSError):
    """Raised when an atomic operation cannot be completed."""


def _encode(content: Data) -> bytes:
    if isinstance(content, str):
        return content.encode("utf-8", "surrogateescape")
    return content


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def read_text(path: str) -> str:
    return read_bytes(path).decode("utf-8", "surrogateescape")


def write_bytes_synced(path: str, data: bytes) -> None:
    """Write + flush + fsync a complete file at `path` (no replace)."""
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def fsync_dir(path: str) -> None:
    """Public wrapper: best-effort directory fsync so directory entries
    (renames, creations) are durable."""
    _fsync_dir(path)


def _fsync_dir(path: str) -> None:
    """Best-effort directory fsync so the rename itself is durable."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path: str, content: Data, *, fsync: bool = True) -> None:
    """Atomically replace `path` with `content`.

    The temporary file is created in the SAME directory (same filesystem,
    required for os.replace), fsynced, and only then swapped in. Either the
    old or the new complete content is on disk at every instant."""
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise AtomicIOError("target directory does not exist: %s" % directory)
    data = _encode(content)
    fd, tmp = tempfile.mkstemp(prefix=_TMP_PREFIX, dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            if fsync:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
        if fsync:
            _fsync_dir(directory)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_delete(path: str) -> None:
    """Two-phase delete: rename to a sidecar first, then remove it. An
    interrupted delete leaves the sidecar (recoverable), never data loss."""
    if not os.path.exists(path):
        return
    sidecar = os.path.join(os.path.dirname(os.path.abspath(path)),
                           _DELETED_PREFIX + secrets.token_hex(6))
    os.replace(path, sidecar)
    try:
        os.remove(sidecar)
        _fsync_dir(os.path.dirname(os.path.abspath(path)))
    except OSError:
        # the sidecar survives: the file is logically deleted and can be
        # recovered from the sidecar name by the user or a later sweep
        pass


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha1_text(content: str) -> str:
    return sha1_bytes(_encode(content))


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return "missing"
    return h.hexdigest()


def cleanup_stale_temps(directory: str, max_age_s: float = 86400.0) -> int:
    """Remove abandoned temp/sidecar files older than max_age_s (one day).
    Called on project open and before transactions; returns the count."""
    import time

    removed = 0
    now = time.time()
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    for name in names:
        if not (name.startswith(_TMP_PREFIX) or name.startswith(_DELETED_PREFIX)):
            continue
        full = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(full) > max_age_s:
                os.remove(full)
                removed += 1
        except OSError:
            continue
    return removed
