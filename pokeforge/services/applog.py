# PokeForge — application error log system
#
# Better error logging (user request): every part of the app funnels its
# errors into ONE place on disk, survives restarts, and is easy to share:
#
#   * a rotating application log  <data>/logs/pokeforge.log  (1 MB x 5)
#   * one FULL build log per smart-build run  <data>/logs/builds/<id>.log
#     (the database only keeps the last 20 KB of make output; the build
#     log file keeps everything, untruncated)
#   * uncaught exceptions are captured from every thread and from Tk
#     callbacks (report_callback_exception) with full tracebacks
#   * the log file is viewable / openable from Settings and referenced by
#     the build progress window when a build stops
#
# The logging module is stdlib-only and thread-safe, so worker threads
# (builds, apply engine) can log freely.

from __future__ import annotations

import glob
import logging
import os
import subprocess
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from typing import List, Optional

APP_LOGGER_NAME = "pokeforge"
_MAX_BYTES = 1 * 1024 * 1024      # 1 MB per file
_BACKUP_COUNT = 5                  # pokeforge.log + pokeforge.log.1..5
_lock = threading.Lock()
_setup_done = False


def default_log_dir() -> str:
    """Directory that holds pokeforge.log and the per-build logs."""
    override = os.environ.get("POKEFORGE_LOG_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(xdg, "pokeforge", "logs")


def default_log_path() -> str:
    return os.path.join(default_log_dir(), "pokeforge.log")


def builds_log_dir() -> str:
    return os.path.join(default_log_dir(), "builds")


def setup(verbose: bool = False) -> str:
    """Install the rotating file handler on the app logger. Idempotent.

    Returns the log file path. Call once at startup (main.py does it
    before anything else); later calls are cheap no-ops unless `verbose`
    is newly requested.
    """
    global _setup_done
    with _lock:
        log_path = default_log_path()
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        os.makedirs(builds_log_dir(), exist_ok=True)
        log = logging.getLogger(APP_LOGGER_NAME)
        if not _setup_done:
            log.setLevel(logging.DEBUG)
            handler = RotatingFileHandler(
                log_path, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT,
                encoding="utf-8")
            handler.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"))
            log.addHandler(handler)
            log.propagate = False
            _setup_done = True
        if verbose and not any(
                isinstance(h, logging.StreamHandler) and not isinstance(
                    h, RotatingFileHandler) for h in log.handlers):
            con = logging.StreamHandler(sys.stderr)
            con.setFormatter(logging.Formatter(
                "%(levelname)-7s %(message)s"))
            log.addHandler(con)
        return log_path


def logger() -> logging.Logger:
    """The app logger (auto-set-up on first use so services can log even
    before main.py called setup())."""
    if not _setup_done:
        setup()
    return logging.getLogger(APP_LOGGER_NAME)


def log_exception(origin: str, exc: Optional[BaseException] = None) -> None:
    """Log an exception with its traceback. Safe to call from anywhere,
    including except blocks and Tk callbacks."""
    try:
        if exc is not None:
            logger().error("%s: %s: %s\n%s", origin, type(exc).__name__, exc,
                           "".join(traceback.format_exception(
                               type(exc), exc, exc.__traceback__)).rstrip())
        else:
            logger().error("%s: uncaught exception\n%s", origin,
                           traceback.format_exc().rstrip())
    except Exception:
        pass  # logging must never raise into the caller


def install_excepthooks() -> None:
    """Capture uncaught exceptions on the main thread AND on worker
    threads into the log (the Tk callback hook is installed separately by
    the app through report_callback_exception)."""
    def _sys_hook(exc_type, exc, tb):
        log_exception("uncaught (main thread)",
                      exc if isinstance(exc, BaseException) else None)
        sys.__excepthook__(exc_type, exc, tb)

    def _thread_hook(args):  # threading.ExceptHookArgs
        log_exception("uncaught (thread %s)" % args.thread.name
                      if args.thread else "uncaught (thread)", args.exc_value)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


# ---------------------------------------------------------------------------
# Per-build full logs
# ---------------------------------------------------------------------------


class BuildLog:
    """Full, untruncated log for ONE smart-build run.

    The database row truncates make output; this file keeps every line
    streamed from make plus every builder event, so a stopped build can
    always be diagnosed in full afterwards.

    Used as a context manager; closing is idempotent.
    """

    def __init__(self, project_name: str = ""):
        os.makedirs(builds_log_dir(), exist_ok=True)
        stamp = _timestamp()
        self.path = os.path.join(builds_log_dir(), "%s-smart-build.log" % stamp)
        n = 1
        while os.path.exists(self.path):
            self.path = os.path.join(
                builds_log_dir(), "%s-smart-build-%d.log" % (stamp, n))
            n += 1
        self._fh = open(self.path, "w", encoding="utf-8", errors="replace")
        self._lock = threading.Lock()
        self._fh.write("PokeForge smart build log\n")
        self._fh.write("project: %s\n" % (project_name or "?"))
        self._fh.write("started: %s\n" % stamp.replace("-", " ", 1))
        self._fh.write("app log: %s\n\n" % default_log_path())
        self._fh.flush()

    def write(self, line: str) -> None:
        """Append one line (any thread; newline added when missing)."""
        try:
            with self._lock:
                if self._fh is None:
                    return
                self._fh.write(line if line.endswith("\n") else line + "\n")
                self._fh.flush()
        except (OSError, ValueError):
            pass  # a closed/broken log must never break the build

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.close()
                except OSError:
                    pass
                self._fh = None

    def __enter__(self) -> "BuildLog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _timestamp() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def list_build_logs(limit: int = 20) -> List[str]:
    """Newest-first list of existing per-build log files."""
    files = glob.glob(os.path.join(builds_log_dir(), "*-smart-build*.log"))
    try:
        files.sort(key=os.path.getmtime, reverse=True)
    except OSError:
        pass
    return files[:limit]


def read_log(path: str, max_bytes: int = 512 * 1024) -> str:
    """Read (the tail of) a log file for in-app viewing."""
    try:
        size = os.path.getsize(path)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # drop the partial first line
            return f.read()
    except OSError:
        return ""


def read_recent_app_log(max_bytes: int = 512 * 1024) -> str:
    """The tail of the rotating application log."""
    return read_log(default_log_path(), max_bytes)


def open_in_file_manager(target: Optional[str] = None) -> bool:
    """Reveal a file/folder with the desktop file manager. Returns success."""
    target = target or default_log_dir()
    if not os.path.exists(target):
        return False
    for cmd in (["xdg-open"], ["gio", "open"], ["kde-open"]):
        try:
            proc = subprocess.Popen(cmd + [target],
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            del proc
            return True
        except OSError:
            continue
    return False
