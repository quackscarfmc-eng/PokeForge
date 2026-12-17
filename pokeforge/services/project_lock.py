# PokeForge — single-writer project lock (Phase 0)
#
# Two PokeForge processes must never patch the same expansion checkout
# simultaneously. The lock is a small JSON file at the checkout root
# (.pokeforge-lock) created with O_CREAT|O_EXCL semantics:
#
#   * the GUI holds the lock for the whole session a project is open;
#   * CLI commands (apply / build / recover / export) acquire it for their
#     duration;
#   * a re-entrant in-process refcount means the GUI's session lock and an
#     apply inside that GUI never conflict;
#   * a stale lock (the owning process is gone) is taken over safely;
#   * a live foreign lock raises ProjectLockHeld with a readable message.
#
# The lock file records pid, hostname, start time and an app version so the
# holder can always be identified. It never contains secrets.

from __future__ import annotations

import contextlib
import json
import os
import socket
import time
from typing import Dict, Optional

LOCK_NAME = ".pokeforge-lock"

# in-process re-entrancy: {realpath: {"count": int, "acquired": bool}}
_LOCAL_HOLDS: Dict[str, Dict] = {}


class ProjectLockError(RuntimeError):
    """The project checkout is locked by another live PokeForge process."""


class ProjectLock:
    """Advisory single-writer lock for one project checkout directory."""

    def __init__(self, base_path: str):
        self.base_path = os.path.abspath(base_path)
        self.path = os.path.join(self.base_path, LOCK_NAME)

    # -- inspection ---------------------------------------------------------

    def holder(self) -> Optional[Dict]:
        """The current holder recorded in the lock file, if any."""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def is_stale(self) -> bool:
        info = self.holder()
        if not info:
            return False
        pid = info.get("pid")
        host = info.get("host", "")
        if host and host != socket.gethostname():
            # a lock from another machine (shared filesystem): only age
            # makes it stale
            age = time.time() - float(info.get("started", time.time()))
            return age > 86400.0
        if pid is not None and not _pid_alive(int(pid)):
            return True
        return False

    # -- acquire / release ---------------------------------------------------

    def acquire(self, timeout: float = 0.0, purpose: str = "") -> None:
        """Acquire the lock, raising ProjectLockHeld when a live foreign
        process owns it. Re-entrant within this process."""
        key = self.base_path
        local = _LOCAL_HOLDS.setdefault(key, {"count": 0, "acquired": False})
        if local["acquired"]:
            local["count"] += 1
            return
        deadline = time.time() + timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self.is_stale():
                    # the holder is gone: take over the orphaned lock
                    try:
                        os.remove(self.path)
                        continue
                    except OSError:
                        pass
                if time.time() >= deadline:
                    info = self.holder() or {}
                    raise ProjectLockError(
                        "This project checkout is in use by another PokeForge "
                        "process (pid %s on %s started %s). Close it first, or "
                        "remove %s if you are certain it is not running."
                        % (info.get("pid"), info.get("host"),
                           info.get("started"), self.path))
                time.sleep(0.1)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({
                    "pid": os.getpid(),
                    "host": socket.gethostname(),
                    "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "purpose": purpose or "session",
                    "app": "PokeForge",
                }, indent=1))
            local["acquired"] = True
            local["count"] = 1
            return

    def release(self, force: bool = False) -> None:
        """Release one hold (no-op when this process holds it re-entrantly
        more than once)."""
        key = self.base_path
        local = _LOCAL_HOLDS.get(key)
        if not local or not local["acquired"]:
            if force:
                _try_remove(self.path)
            return
        local["count"] -= 1
        if local["count"] <= 0:
            local["acquired"] = False
            local["count"] = 0
            _try_remove(self.path)

    def held_by_us(self) -> bool:
        local = _LOCAL_HOLDS.get(self.base_path)
        return bool(local and local["acquired"])

    # -- context manager -------------------------------------------------------

    def __enter__(self) -> "ProjectLock":
        self.acquire(purpose="operation")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def hold(base_path: str, timeout: float = 0.0, purpose: str = "operation"):
    """Context manager: hold the single-writer lock for a checkout."""
    lock = ProjectLock(base_path)
    lock.acquire(timeout=timeout, purpose=purpose)
    return _ReleaseOnExit(lock)


class _ReleaseOnExit:
    def __init__(self, lock: ProjectLock):
        self.lock = lock

    def __enter__(self) -> ProjectLock:
        return self.lock

    def __exit__(self, exc_type, exc, tb) -> None:
        self.lock.release()


def session_hold(base_path: str, purpose: str = "gui-session"):
    """Acquire the session lock when a project opens in the GUI. Raises
    ProjectLockError when another live instance holds the checkout; callers
    surface the message and continue without write access."""
    lock = ProjectLock(base_path)
    lock.acquire(timeout=2.0, purpose=purpose)
    return lock


def release_session(base_path: str) -> None:
    lock = ProjectLock(base_path)
    try:
        lock.release(force=True)
    except OSError:
        pass


def _try_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    """Cross-platform best-effort liveness check for a pid."""
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True   # exists but owned by another user
    except OSError:
        return False
    except Exception:
        return False


@contextlib.contextmanager
def exclusive(base_path: str, timeout: float = 0.0, purpose: str = "operation"):
    """Convenience: `with project_lock.exclusive(base): ... write ...`"""
    lock = ProjectLock(base_path)
    lock.acquire(timeout=timeout, purpose=purpose)
    try:
        yield lock
    finally:
        lock.release()
