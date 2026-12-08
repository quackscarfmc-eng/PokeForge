# PokeForge — OS-aware toolchain & dependency installer
# (split from toolchain_install.py; see that module for the runner)

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import applog
from . import toolchain as doctor
from .dkp import (_DKP_PACMAN_BIN_DIRS, StepResolutionError,
                  _dkp_pacman_argv, latest_release_asset, resolve_argv_value)
from .install_plan import (COMPONENT_LABELS, DKP_INSTALLER_RELEASES,
                           DKP_PACMAN_RELEASES, DEVKITPRO_WIKI, Plan, Step,
                           build_install_plan, plan_copy_text)
from .osdetect import (arch, data_dir, downloads_dir, linux_distro,
                       os_description, os_family, package_manager,
                       toolchain_logs_dir)

# The runner needs nothing else from the plan layer; everything above is
# re-exported so the historical `toolchain_install.X` surface keeps working.

__all__ = [
    "InstallRunner", "Step", "Plan", "StepResolutionError",
    "build_install_plan", "plan_copy_text", "component_ok",
    "resolve_elevation", "COMPONENT_LABELS", "DEVKITPRO_WIKI",
    "DKP_PACMAN_RELEASES", "DKP_INSTALLER_RELEASES",
    "os_family", "arch", "linux_distro", "package_manager",
    "os_description", "data_dir", "downloads_dir", "toolchain_logs_dir",
]


# ---------------------------------------------------------------------------
# Component refresh (cheap targeted checks between steps)
# ---------------------------------------------------------------------------


def component_ok(key: str, db: Optional[Any] = None) -> Tuple[bool, str]:
    """Is component `key` usable right now? (detail = path / reason)"""
    if key == "devkitarm":
        root = doctor.locate_devkitpro(db=db, refresh=True)
        return (bool(root), root or "not found")
    if key == "make":
        p = shutil.which("make") or doctor.locate_make()
        return (bool(p), p or "not found")
    if key == "git":
        p = shutil.which("git")
        return (bool(p), p or "not found")
    if key == "python3":
        p = shutil.which("python3") or shutil.which("python")
        return (bool(p), p or "not found")
    if key == "gcc":
        p = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
        return (bool(p), p or "not found")
    return (False, "unknown component")


# ---------------------------------------------------------------------------
# Elevation resolution
# ---------------------------------------------------------------------------

_TERMINALS = (
    ("x-terminal-emulator", ["-e"]),
    ("gnome-terminal", ["--"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("mate-terminal", ["-e"]),
    ("tilix", ["-e"]),
    ("alacritty", ["-e"]),
    ("kitty", ["-e"]),
    ("foot", []),
)


def resolve_elevation(needs_root: bool, argv: List[str],
                      forced: Optional[str] = None) -> Tuple[str, List[str], Optional[str]]:
    """Pick how to run `argv`.

    Returns (mode, final_argv, script_path):
      mode 'none'      - run as-is
      mode 'sudo'      - passwordless sudo available
      mode 'pkexec'    - GUI polkit prompt
      mode 'terminal'  - root steps written to a script and launched in the
                         user's terminal (sudo inside asks for the password)
      mode 'script'    - script written, but no terminal found: the UI
                         offers copy / open
    """
    if not needs_root:
        return "none", list(argv), None
    if forced:
        if forced in ("script", "terminal"):
            return forced, list(argv), _write_root_script([argv])
        return forced, list(argv), None
    if os.environ.get("POKEFORGE_NO_SUDO"):
        return "script", list(argv), _write_root_script([argv])
    if shutil.which("sudo"):
        try:
            proc = subprocess.run(["sudo", "-n", "true"], capture_output=True,
                                  timeout=10)
            if proc.returncode == 0:
                return "sudo", ["sudo"] + _env_wrapper(argv), None
        except (OSError, subprocess.TimeoutExpired):
            pass
    if shutil.which("pkexec"):
        return "pkexec", ["pkexec"] + _env_wrapper(argv), None
    script = _write_root_script([argv])
    for term, flag in _TERMINALS:
        path = shutil.which(term)
        if path:
            return "terminal", [path] + flag + ["bash", script], script
    return "script", list(argv), script


def _env_wrapper(argv: List[str]) -> List[str]:
    """DEBIAN_FRONTEND=noninteractive for apt so installs never block on a
    TUI prompt inside a GUI-launched process."""
    if argv and os.path.basename(argv[0]).startswith(("apt-get", "apt", "dpkg")):
        return ["env", "DEBIAN_FRONTEND=noninteractive"] + argv
    return list(argv)


def _write_root_script(steps: List[List[str]]) -> str:
    """A bash script running every root step with sudo; kept next to the
    logs so the user can inspect/run it."""
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(d, "install-root-%s.sh" % stamp)
    lines = ["#!/usr/bin/env bash",
             "# PokeForge - toolchain steps that need administrator rights.",
             "# You will be asked for your password by sudo.",
             "set -e", ""]
    for argv in steps:
        text = " ".join(argv)
        if text.startswith("apt-get"):
            text = ("DEBIAN_FRONTEND=noninteractive " + text)
        lines.append("sudo %s" % text)
    lines.append("")
    lines.append('echo "Done - return to PokeForge and press Re-detect."')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.chmod(path, 0o755)
    return path


# ---------------------------------------------------------------------------
# The runner
# ---------------------------------------------------------------------------


class InstallRunner:
    """Executes a Plan step by step with streamed output.

    Callbacks (all optional, called from the worker thread that calls
    run_plan):
      on_event(kind, **data) with kinds:
        plan-start, step-start, out, step-done, step-fail, step-skip,
        step-manual, script-fallback, plan-done
    """

    def __init__(self, db: Optional[Any] = None,
                 on_event: Optional[Callable[..., None]] = None,
                 cancel_event: Optional[threading.Event] = None,
                 elevation: Optional[str] = None):
        self.db = db
        self.on_event = on_event or (lambda *a, **k: None)
        self.cancel_event = cancel_event or threading.Event()
        self.elevation = elevation          # test override
        self.log_path = ""
        self._log_fh = None
        self.proc: Optional[subprocess.Popen] = None

    # ---- logging -------------------------------------------------------

    def _open_log(self, plan: Plan) -> None:
        os.makedirs(toolchain_logs_dir(), exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.log_path = os.path.join(toolchain_logs_dir(),
                                     "install-%s.log" % stamp)
        self._log_fh = open(self.log_path, "w", encoding="utf-8",
                            errors="replace")
        self._log_line("PokeForge toolchain install log")
        self._log_line("system: %s (family=%s pkg=%s)"
                       % (plan.os_desc, plan.family, plan.pkg))
        self._log_line("started: %s" % stamp.replace("-", " ", 1))
        self._log_line("")

    def _log_line(self, text: str) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.write(text if text.endswith("\n") else text + "\n")
                self._log_fh.flush()
            except (OSError, ValueError):
                pass

    def _close_log(self) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None

    # ---- execution -----------------------------------------------------

    def run_plan(self, plan: Plan) -> Dict[str, Any]:
        """Run the plan; returns a summary dict."""
        result: Dict[str, Any] = {
            "ok": True, "cancelled": False, "failed": [], "manual": [],
            "skipped": [], "script_path": None, "log_path": "",
            "ready": False, "report": None,
        }
        self._open_log(plan)
        applog.logger().info("toolchain install: plan start (%s, %d steps)",
                             plan.os_desc, len(plan.steps))
        self.on_event("plan-start", os_desc=plan.os_desc, steps=len(plan.steps))
        try:
            for step in plan.steps:
                if self.cancel_event.is_set():
                    result["cancelled"] = True
                    break
                # skip steps whose (real) components are already satisfied;
                # keys starting with "_" are internal markers, never gates
                real = [c for c in step.provides if not c.startswith("_")]
                if real and all(component_ok(c, db=self.db)[0] for c in real):
                    result["skipped"].append(step.key)
                    self.on_event("step-skip", key=step.key,
                                  title=step.title, reason="already installed")
                    self._log_line("[skip] %s (already installed)" % step.key)
                    continue
                if step.guided:
                    result["manual"].append(step.key)
                    self.on_event("step-manual", key=step.key, title=step.title,
                                  url=step.url, copy_text=step.copy_text,
                                  detail=step.detail)
                    self._log_line("[manual] %s -> %s" % (step.key,
                                                          step.url or ""))
                    continue
                ok = self._run_step(step, result)
                if not ok:
                    result["ok"] = False
                    result["failed"].append(step.key)
                    break  # later steps depend on earlier ones
        finally:
            self._close_log()
        # final re-detect so the UI can flip to "ready"
        try:
            report = doctor.detect(db=self.db, refresh=True)
            doctor.save_report(self.db, report) if self.db is not None else None
            result["report"] = report
            result["ready"] = bool(report.get("ready"))
        except Exception as e:  # never break the summary on doctor errors
            applog.log_exception("toolchain install: final detect", e)
        result["log_path"] = self.log_path
        applog.logger().info(
            "toolchain install: done ok=%s cancelled=%s failed=%s manual=%s",
            result["ok"], result["cancelled"], result["failed"],
            result["manual"])
        self.on_event("plan-done", **result)
        return result

    def _run_step(self, step: Step, result: Dict[str, Any]) -> bool:
        """Run one step through its ordered attempt list: the primary argv
        first, then every fallback. The step fails only when ALL attempts
        failed; an attempt whose argv cannot be resolved (offline lookup,
        missing binary) is skipped like an unavailable mirror."""
        attempts: List[Tuple[str, Dict[str, Any]]] = [("primary", {
            "title": step.title, "argv": step.argv,
            "copy_text": step.copy_text, "needs_root": step.needs_root,
        })]
        for i, fb in enumerate(step.fallbacks or [], 1):
            attempts.append(("fallback %d: %s" % (i, fb.get("title", "?")),
                             fb))
        failures: List[str] = []
        last_tail = ""
        executed = False
        for idx, (label, spec) in enumerate(attempts):
            if self.cancel_event.is_set():
                result["cancelled"] = True
                self.on_event("step-fail", key=step.key, title=step.title,
                              error="cancelled by user", output_tail="")
                return False
            try:
                argv = resolve_argv_value(spec.get("argv"))
            except StepResolutionError as e:
                failures.append("%s could not be prepared: %s" % (label, e))
                self._log_line("[unavailable] %s (%s)" % (label, e))
                continue
            status, error, tail = self._execute_attempt(step, spec, argv,
                                                        result, attempt=idx)
            executed = True
            last_tail = "\n".join(tail[-8:]) if tail else ""
            if status == "ok":
                via = "" if idx == 0 else label
                self._log_line("[ok] %s%s" % (step.key,
                                              " (via %s)" % via if via
                                              else ""))
                self.on_event("step-done", key=step.key, title=step.title,
                              via=via)
                return True
            if status == "manual":
                return True
            if status == "cancelled":
                result["cancelled"] = True
                self.on_event("step-fail", key=step.key, title=step.title,
                              error="cancelled by user",
                              output_tail=last_tail)
                return False
            failures.append("%s failed: %s" % (label, error))
            nxt = attempts[idx + 1] if idx + 1 < len(attempts) else None
            if nxt:
                self._log_line("[fallback] %s: %s - trying %s"
                               % (step.key, failures[-1], nxt[0]))
                self.on_event("step-fallback", key=step.key,
                              title=step.title, error=error,
                              failed=label,
                              next_title=nxt[1].get("title", ""))
        # nothing could even be prepared (offline release lookup, missing
        # binaries): hand the whole step to the user - not a plan failure
        if not executed:
            detail = "; ".join(failures) or "could not prepare the step"
            self.on_event("step-manual", key=step.key, title=step.title,
                          url=step.url, copy_text=step.copy_text,
                          detail="could not prepare the step: %s" % detail)
            result["manual"].append(step.key)
            self._log_line("[manual] %s (%s)" % (step.key, detail))
            return True
        # every executed attempt failed
        if len(attempts) == 1:
            raw = failures[-1]
            error = raw.split(": ", 1)[1] if ": " in raw else raw
        else:
            error = "%d attempt(s) failed - last: %s" % (len(failures),
                                                         failures[-1])
        self._log_line("[failed] %s (%s)" % (step.key, error))
        self.on_event("step-fail", key=step.key, title=step.title,
                      error=error, output_tail=last_tail)
        if step.url:
            # every mirror failed - hand the user the official guide
            self.on_event("step-manual", key=step.key, title=step.title,
                          url=step.url, copy_text=step.copy_text,
                          detail="All automatic attempts failed - the "
                                 "official guide describes the manual "
                                 "route.")
            result["manual"].append(step.key)
        return False

    def _execute_attempt(self, step: Step, spec: Dict[str, Any],
                         argv: List[str], result: Dict[str, Any],
                         attempt: int = 0) -> Tuple[str, str, List[str]]:
        """Run one attempt with elevation + streamed output.

        Returns (status, error, output_tail); status is one of
        'ok', 'fail', 'manual', 'cancelled'.
        """
        needs_root = bool(spec.get("needs_root", step.needs_root))
        mode, final_argv, script = resolve_elevation(
            needs_root, argv, forced=self.elevation)
        if script:
            result["script_path"] = script
        self.on_event("step-start", key=step.key, title=step.title,
                      mode=mode, argv=final_argv, attempt=attempt)
        self._log_line("[run:%s] %s" % (mode, " ".join(final_argv)))
        applog.logger().info("toolchain install step %s attempt=%d mode=%s "
                             "argv=%s", step.key, attempt, mode,
                             " ".join(final_argv))

        if mode == "script":
            # nothing executed here; surface the script for the user
            self.on_event("script-fallback", key=step.key, title=step.title,
                          script=script,
                          copy_text="sudo bash %s" % (script or ""))
            self.on_event("step-manual", key=step.key, title=step.title,
                          url="", copy_text="sudo bash %s" % (script or ""),
                          detail="Administrator rights could not be "
                                 "requested from the GUI. Run the script "
                                 "below in a terminal, then press "
                                 "Re-detect.")
            result["manual"].append(step.key)
            return "manual", "", []

        env = self._env_for(list(argv))
        try:
            self.proc = subprocess.Popen(
                final_argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, env=env,
                start_new_session=(os.name != "nt"))
        except OSError as e:
            self._log_line("[error] %s" % e)
            return "fail", str(e), []

        # cancel watchdog: a silent step (no output for minutes) must still
        # be cancellable - the watcher terminates the process when the event
        # is set, which unblocks the readline loop below
        proc = self.proc
        watcher = threading.Thread(target=self._watch_cancel, args=(proc,),
                                   daemon=True, name="pf-install-cancel")
        watcher.start()

        tail: List[str] = []
        code: Optional[int] = None
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                tail.append(line)
                if len(tail) > 40:
                    tail.pop(0)
                self._log_line(line)
                self.on_event("out", key=step.key, line=line)
                if self.cancel_event.is_set():
                    self._terminate_proc(proc)
            code = proc.wait(timeout=900)
        except (subprocess.TimeoutExpired, OSError) as e:
            self._terminate_proc(proc)
            return "fail", str(e), tail
        finally:
            self.proc = None
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except (OSError, ValueError):
                pass

        if self.cancel_event.is_set():
            return "cancelled", "cancelled by user", tail

        if code != 0:
            self._log_line("[exit %d]" % code)
            return "fail", "exit code %d" % code, tail

        return "ok", "", tail

    def _watch_cancel(self, proc: subprocess.Popen) -> None:
        """Terminate `proc` when the cancel event fires (checked every
        0.2 s, independent of process output)."""
        while not self.cancel_event.wait(0.2):
            if proc.poll() is not None:
                return
        if proc.poll() is None:
            self._terminate_proc(proc)

    def _env_for(self, argv: List[str]) -> Dict[str, str]:
        env = dict(os.environ)
        if argv and os.path.basename(argv[0]) == "dkp-pacman":
            head = _DKP_PACMAN_BIN_DIRS[0]
            if os.path.isdir(head):
                env["PATH"] = head + os.pathsep + env.get("PATH", "")
            elif os.path.isfile(os.path.join(head, "pacman")):
                env["PATH"] = head + os.pathsep + env.get("PATH", "")
            # the .deb/.pkg installs the binary as dkp-pacman; older layouts
            # only ship pacman - prefer whichever exists
            if not shutil.which("dkp-pacman", path=env["PATH"]) and \
                    os.path.isfile(os.path.join(head, "pacman")):
                argv[0] = os.path.join(head, "pacman")
        return env

    def _terminate_proc(self, proc: subprocess.Popen) -> None:
        if proc is None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        except OSError:
            pass
