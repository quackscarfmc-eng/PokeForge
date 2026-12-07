# PokeForge — toolchain setup prompt + live setup window
#
# "Prompt the user to install the necessary toolchains and dependencies,
# automatically detect the OS and install accordingly":
#
#   * ToolchainSetupPrompt - the startup prompt. Shown (non-blocking, once
#     per session) when the toolchain doctor finds the machine NOT ready:
#     explains what is missing on THIS operating system and offers to
#     install everything automatically.
#   * ToolchainSetupWindow - the actual installer UI. Detects the OS /
#     distro / package manager, lists every component (make, git, python3,
#     host gcc, devkitARM) with its status, builds the OS-specific install
#     plan and runs it step by step with live streamed output, cancel
#     support and per-run logging (same console UX as the smart build).
#
# Threading model mirrors build_progress.py: the install runs on a worker
# thread, events flow through a queue.Queue and are rendered on the UI
# thread by an after() poller. No Tkinter call ever happens on the worker.

from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Any, Dict, List, Optional

from ..services import applog
from ..services import toolchain as doctor
from ..services import toolchain_install as installer
from ..services.toolchain_install import COMPONENT_LABELS, StepResolutionError
from .theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE,
                    SURFACE_2, WARNING)

_LINE_STYLES = {
    "stage": (PRIMARY, ("DejaVu Sans", 9, "bold")),
    "ok":    (SUCCESS, ("DejaVu Sans", 9, "bold")),
    "err":   (DANGER,  ("DejaVu Sans", 9)),
    "warn":  (WARNING, ("DejaVu Sans", 9)),
    "out":   ("#9aa3b5", ("DejaVu Sans Mono", 8)),
    "note":  (MUTED,   ("DejaVu Sans", 9)),
    "head":  (FG,      ("DejaVu Sans", 10, "bold")),
}

_STEP_STATUS = {
    "pending": ("pending", MUTED),
    "running": ("running...", PRIMARY),
    "done":    ("done", SUCCESS),
    "fail":    ("FAILED", DANGER),
    "skip":    ("already installed", SUCCESS),
    "manual":  ("manual step", WARNING),
}


# ---------------------------------------------------------------------------
# Startup prompt
# ---------------------------------------------------------------------------


class ToolchainSetupPrompt(tk.Toplevel):
    """Small dialog: "your machine cannot compile ROMs yet - install now?"."""

    def __init__(self, app, report: Dict[str, Any]):
        super().__init__(app)
        self.app = app
        self.report = report
        self.title("Build toolchain needed")
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(app)

        missing = report.get("missing") or []
        missing_text = ", ".join(COMPONENT_LABELS.get(m, m) for m in missing) \
            or "build tools"
        os_line = installer.os_description()

        frame = tk.Frame(self, bg=SURFACE, padx=22, pady=16)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="Toolchain required for ROM builds", bg=SURFACE,
                 fg=FG, font=("DejaVu Sans", 12, "bold")).pack(anchor="w")
        body = ("PokeForge compiles real, playable ROMs with devkitARM and "
                "GNU make. On this machine those are not ready yet.\n\n"
                "Detected system: %s\nMissing: %s\n\nInstall everything now? "
                "PokeForge will run the correct installer for your operating "
                "system automatically (administrator rights may be requested "
                "once). You can also copy the commands and run them yourself."
                % (os_line, missing_text))
        tk.Label(frame, text=body, bg=SURFACE, fg=MUTED, wraplength=420,
                 justify="left", font=("DejaVu Sans", 9)).pack(
            anchor="w", pady=(8, 14))

        btns = tk.Frame(frame, bg=SURFACE)
        btns.pack(fill="x")
        ttk.Button(btns, text="Install now", style="Primary.TButton",
                   command=self._install).pack(side="left")
        ttk.Button(btns, text="Don't ask again",
                   command=self._dismiss_forever).pack(side="right")
        ttk.Button(btns, text="Not now", command=self.destroy).pack(
            side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry("+%d+%d" % (app.winfo_rootx() + 240,
                                  app.winfo_rooty() + 200))

    def _install(self):
        self.destroy()
        ToolchainSetupWindow.open(self.app)

    def _dismiss_forever(self):
        try:
            self.app.db.set_setting("toolchain_setup_dismissed", "1")
            self.app.toast("Setup prompt disabled - reopen it any time from "
                           "Settings -> Toolchain", "info")
        except Exception:
            pass
        self.destroy()


# ---------------------------------------------------------------------------
# Setup window
# ---------------------------------------------------------------------------


class ToolchainSetupWindow(tk.Toplevel):
    """Live, OS-aware toolchain installer (steps + streaming console)."""

    @classmethod
    def open(cls, app) -> "ToolchainSetupWindow":
        existing = getattr(app, "_toolchain_setup_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return existing
        win = cls(app)
        app._toolchain_setup_win = win
        return win

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Setup & dependencies")
        self.configure(bg=BG)
        self.geometry("880x620")
        self.minsize(700, 480)
        self.transient(app)

        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self._cancel_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._running = False
        self._last_plan: Optional[installer.Plan] = None
        self._step_rows: Dict[str, Dict[str, Any]] = {}
        self._step_states: Dict[str, str] = {}

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll)
        # first detection happens on the worker so a slow filesystem scan
        # never blocks the UI
        threading.Thread(target=self._detect_worker, daemon=True,
                         name="pf-toolchain-detect").start()

    # ---------------------------------------------------------------- layout

    def _build(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(head, text="Setup & dependencies", bg=BG, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        tk.Label(head, text="PokeForge detects your operating system and "
                            "installs the toolchain a real ROM build needs "
                            "(make, git, python3, devkitARM).",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 9),
                 wraplength=700, justify="left").pack(anchor="w")
        self.os_var = tk.StringVar(value="Detecting your system...")
        tk.Label(head, textvariable=self.os_var, bg=BG, fg=PRIMARY,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w", pady=(2, 0))

        # components card
        self.comp_card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                                  highlightbackground=BORDER)
        self.comp_card.pack(fill="x", padx=16, pady=(6, 6))
        tk.Label(self.comp_card, text="Components", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(
            anchor="w", padx=12, pady=(8, 2))
        self.comp_frame = tk.Frame(self.comp_card, bg=SURFACE)
        self.comp_frame.pack(fill="x", padx=12, pady=(0, 8))

        # steps card
        self.step_card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                                  highlightbackground=BORDER)
        self.step_card.pack(fill="x", padx=16, pady=(0, 6))
        tk.Label(self.step_card, text="Install plan for your system",
                 bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(
            anchor="w", padx=12, pady=(8, 2))
        self.step_frame = tk.Frame(self.step_card, bg=SURFACE)
        self.step_frame.pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(self.step_frame,
                 text="(waiting for detection...)", bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(anchor="w")

        # script fallback hint (admin rights)
        self.script_frame = tk.Frame(self, bg="#3a2a12",
                                     highlightthickness=1,
                                     highlightbackground=WARNING)
        self.script_var = tk.StringVar(value="")
        self._script_copy = ""

        # console
        self.console_wrap = tk.Frame(self, bg=BG)
        self.console_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        self.text = tk.Text(self.console_wrap, bg="#101318", fg="#d8dee9",
                            font=("DejaVu Sans Mono", 8), relief="flat",
                            wrap="none", state="disabled", undo=False)
        ysb = ttk.Scrollbar(self.console_wrap, orient="vertical",
                            command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        self.console_wrap.grid_rowconfigure(0, weight=1)
        self.console_wrap.grid_columnconfigure(0, weight=1)
        for tag, (fg, font) in _LINE_STYLES.items():
            self.text.tag_configure(tag, foreground=fg, font=font)

        self.banner_var = tk.StringVar(value="")
        self.banner = tk.Label(self, textvariable=self.banner_var, bg=BG,
                               fg=MUTED, font=("DejaVu Sans", 9, "bold"),
                               wraplength=760, justify="left")

        # buttons
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", padx=16, pady=(0, 12))
        self.install_btn = ttk.Button(btns, text="Install missing "
                                                 "automatically",
                                      style="Primary.TButton",
                                      command=self.start_install)
        self.install_btn.pack(side="left")
        self.copy_btn = ttk.Button(btns, text="Copy commands",
                                   command=self._copy_commands)
        self.copy_btn.pack(side="left", padx=(8, 0))
        self.guide_btn = ttk.Button(btns, text="Open install guide",
                                    command=self._open_guide)
        self.guide_btn.pack(side="left", padx=(8, 0))
        self.redetect_btn = ttk.Button(btns, text="Re-detect",
                                       command=self._redetect)
        self.redetect_btn.pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Close", command=self._on_close).pack(
            side="right")

    # ------------------------------------------------------------ detection

    def _detect_worker(self):
        """Worker: detect + build plan (no Tk calls here)."""
        try:
            report = doctor.detect(db=self.app.db, refresh=True)
            doctor.save_report(self.app.db, report)
            plan = installer.build_install_plan(report=report, db=self.app.db)
            self._queue.put(("_detected", {"report": report, "plan": plan}))
        except Exception as e:
            applog.log_exception("toolchain setup: detection", e)
            self._queue.put(("_detect_error", {"error": str(e)}))

    def _apply_detection(self, report: Dict[str, Any],
                         plan: installer.Plan):
        self._last_plan = plan
        self.os_var.set("%s   -   package manager: %s"
                        % (plan.os_desc, plan.pkg or "not found"))
        self._render_components(report)
        self._render_steps(plan)
        self.banner_var.set("" if report.get("ready") else
                            "Not ready yet - install the missing pieces "
                            "below, then press Re-detect.")
        self.banner.configure(
            fg=SUCCESS if report.get("ready") else WARNING)
        self.banner.pack(fill="x", padx=16, pady=(0, 2))
        self._append("Detected: %s" % plan.os_desc, "head")
        if report.get("ready"):
            self._append("Everything needed for real ROM builds is "
                         "installed.", "ok")
        else:
            for p in report.get("problems") or []:
                self._append("problem: %s" % p, "warn")
            for n in plan.notes:
                self._append("note: %s" % n, "note")

    def _render_components(self, report: Dict[str, Any]):
        for w in self.comp_frame.winfo_children():
            w.destroy()
        components = report.get("components") or {}
        if not components:
            tk.Label(self.comp_frame, text="(no components reported)",
                     bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(anchor="w")
            return
        for key in ("devkitarm", "make", "git", "python3", "gcc"):
            info = components.get(key)
            if not info:
                continue
            row = tk.Frame(self.comp_frame, bg=SURFACE)
            row.pack(fill="x", pady=1)
            ok = bool(info.get("ok"))
            dot = "\u25cf" if ok else "\u25cb"
            tk.Label(row, text=dot, bg=SURFACE,
                     fg=SUCCESS if ok else DANGER,
                     font=("DejaVu Sans", 9)).pack(side="left")
            tk.Label(row, text="%s  " % COMPONENT_LABELS.get(key, key),
                     bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 9)).pack(side="left")
            detail = info.get("detail") or ""
            tk.Label(row, text=(detail[:70] if ok else "missing"),
                     bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(side="left", padx=(6, 0))

    def _render_steps(self, plan: installer.Plan):
        for w in self.step_frame.winfo_children():
            w.destroy()
        self._step_rows = {}
        if not plan.steps:
            tk.Label(self.step_frame,
                     text="Nothing to install - your system is ready.",
                     bg=SURFACE, fg=SUCCESS,
                     font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
            return
        for i, step in enumerate(plan.steps, 1):
            row = tk.Frame(self.step_frame, bg=SURFACE)
            row.pack(fill="x", pady=1)
            prev = self._step_states.get(step.key, "pending")
            status_var = tk.StringVar(value=_STEP_STATUS[prev][0])
            status_lbl = tk.Label(row, textvariable=status_var, width=17,
                                  anchor="w", bg=SURFACE,
                                  fg=_STEP_STATUS[prev][1],
                                  font=("DejaVu Sans", 8, "bold"))
            status_lbl.pack(side="left")
            title = ("[manual] " if step.guided else "") + step.title
            tk.Label(row, text="%d. %s" % (i, title), bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 9)).pack(side="left")
            if step.needs_root:
                tk.Label(row, text="admin", bg=SURFACE, fg=WARNING,
                         font=("DejaVu Sans", 7, "bold")).pack(
                    side="left", padx=(6, 0))
            self._step_rows[step.key] = {
                "var": status_var, "label": status_lbl, "step": step}

    def _set_step_status(self, key: str, state: str):
        row = self._step_rows.get(key)
        if not row:
            return
        self._step_states[key] = state
        text, color = _STEP_STATUS.get(state, _STEP_STATUS["pending"])
        row["var"].set(text)
        try:
            row["label"].configure(fg=color)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ installer

    def start_install(self):
        if self._running:
            return
        if self._last_plan is None:
            self.app.toast("Still detecting - try again in a second", "info")
            return
        auto = self._last_plan.auto_steps()
        if not auto and not self._last_plan.guided_steps():
            self.app.toast("Nothing to install - everything is ready",
                           "success")
            return
        self._running = True
        self._cancel_event.clear()
        self.install_btn.configure(state="disabled", text="Installing...")
        self._hide_script_hint()
        self._append("--- install started (%d step(s)) ---"
                     % len(self._last_plan.steps), "stage")
        self._step_states.clear()
        for key in self._step_rows:
            self._set_step_status(key, "pending")

        plan = self._last_plan
        cancel_event = self._cancel_event

        def worker():
            runner = installer.InstallRunner(
                db=self.app.db, on_event=self._emit, cancel_event=cancel_event)
            try:
                result = runner.run_plan(plan)
            except Exception as e:
                applog.log_exception("toolchain setup: install worker", e)
                self._emit("plan-done", ok=False, cancelled=False,
                           failed=["internal"], manual=[], skipped=[],
                           script_path=None, log_path="", ready=False,
                           report=None)
                return
            del result  # events already carried everything to the UI

        self._worker = threading.Thread(target=worker, daemon=True,
                                        name="pf-toolchain-install")
        self._worker.start()

    def _emit(self, kind: str, **data):
        """Thread-safe event sink (called from the install worker)."""
        self._queue.put((kind, data))

    def _cancel_install(self):
        self._cancel_event.set()
        self._append("cancel requested - stopping...", "warn")

    # --------------------------------------------------------------- events

    def _poll(self):
        try:
            drained = 0
            while drained < 300:
                try:
                    kind, data = self._queue.get_nowait()
                except queue.Empty:
                    break
                drained += 1
                try:
                    self._handle(kind, data)
                except tk.TclError:
                    return  # window destroyed mid-drain
                except Exception as e:
                    # one bad event must never kill the poller: log it and
                    # keep draining the queue
                    applog.log_exception("toolchain setup: event %s" % kind, e)
        finally:
            try:
                if self.winfo_exists():
                    self.after(80, self._poll)
            except tk.TclError:
                pass

    def _handle(self, kind: str, data: Dict[str, Any]):
        if kind == "_detected":
            self._apply_detection(data["report"], data["plan"])
        elif kind == "_detect_error":
            self.os_var.set("Detection failed: %s" % data.get("error", ""))
            self._append("Detection failed: %s" % data.get("error", ""), "err")
        elif kind == "plan-start":
            self._append("System: %s" % data.get("os_desc", ""), "head")
        elif kind == "step-start":
            self._set_step_status(data.get("key", ""), "running")
            mode = data.get("mode", "")
            self._append("$ %s" % " ".join(str(a) for a in
                                           data.get("argv", [])), "stage")
            if mode in ("sudo", "pkexec"):
                self._append("(requesting administrator rights: %s)" % mode,
                             "note")
        elif kind == "out":
            line = data.get("line", "")
            if not line.strip():
                return
            self._append(line, self._line_tag(line))
        elif kind == "step-fallback":
            self._append("RETRY %s: %s failed (%s)" % (
                data.get("title", ""), data.get("failed", "primary"),
                data.get("error", "")), "warn")
            if data.get("next_title"):
                self._append("  trying fallback: %s" % data["next_title"],
                             "note")
        elif kind == "step-done":
            self._set_step_status(data.get("key", ""), "done")
            via = data.get("via") or ""
            self._append("OK %s%s" % (data.get("title", ""),
                                      " (via %s)" % via if via else ""), "ok")
        elif kind == "step-fail":
            self._set_step_status(data.get("key", ""), "fail")
            self._append("FAILED %s: %s" % (data.get("title", ""),
                                            data.get("error", "")), "err")
            tail = data.get("output_tail") or ""
            for line in tail.splitlines()[-8:]:
                self._append("  %s" % line, "err")
            self._append("Fix the problem and run Install again - finished "
                         "steps are skipped automatically.", "note")
        elif kind == "step-skip":
            self._set_step_status(data.get("key", ""), "skip")
            self._append("skip %s (%s)" % (data.get("title", ""),
                                           data.get("reason", "")), "note")
        elif kind == "step-manual":
            self._set_step_status(data.get("key", ""), "manual")
            detail = data.get("detail") or data.get("copy_text") or ""
            url = data.get("url") or ""
            self._append("MANUAL %s" % data.get("title", ""), "warn")
            if detail:
                self._append("  %s" % detail, "warn")
            if url:
                self._append("  guide: %s" % url, "note")
        elif kind == "script-fallback":
            self._show_script_hint(data.get("script", ""),
                                   data.get("copy_text", ""))
        elif kind == "plan-done":
            self._finish(data)

    @staticmethod
    def _line_tag(line: str) -> str:
        low = line.lower()
        if "error" in low or "failed" in low or "fatal" in low:
            return "err"
        if "warning" in low or "e: " in low[:5] or "w: " in low[:5]:
            return "warn"
        return "out"

    def _finish(self, result: Dict[str, Any]):
        self._running = False
        self.install_btn.configure(state="normal",
                                   text="Install missing automatically")
        log_path = result.get("log_path") or ""
        if result.get("cancelled"):
            self._append("install cancelled", "warn")
            self.banner_var.set("Install cancelled - run it again any time.")
            self.banner.configure(fg=WARNING)
        elif result.get("ready"):
            self._append("TOOLCHAIN READY - Smart Build can now compile a "
                         "real ROM.", "ok")
            self.banner_var.set("Toolchain ready - Smart Build can now "
                                "compile real ROMs. No restart needed.")
            self.banner.configure(fg=SUCCESS)
            self.app.toast("Toolchain ready - ROM builds enabled", "success")
        elif result.get("ok"):
            self._append("install finished - re-detecting...", "note")
            self._redetect()
            return
        else:
            self._append("install stopped with %d failed step(s)"
                         % len(result.get("failed") or []), "err")
            self.banner_var.set("Install failed - see the console above and "
                                "the log: %s" % (log_path or "n/a"))
            self.banner.configure(fg=DANGER)
            self.app.toast("Toolchain install failed - see the setup window",
                           "error")
        if result.get("manual"):
            self._append("manual step(s) left: %s"
                         % ", ".join(result["manual"]), "warn")
        if log_path:
            self._append("full install log: %s" % log_path, "note")
        # refresh the component list with the final state
        try:
            report = result.get("report") or doctor.detect(db=self.app.db,
                                                           refresh=True)
            doctor.save_report(self.app.db, report)
            if self._last_plan is not None:
                self._render_components(report)
        except Exception as e:
            applog.log_exception("toolchain setup: final refresh", e)

    # -------------------------------------------------------- script hint

    def _show_script_hint(self, script: str, copy_text: str):
        self._script_copy = copy_text or ("sudo bash %s" % script)
        self.script_var.set("Administrator rights are needed. PokeForge "
                            "prepared: %s\nRun it in any terminal (sudo will "
                            "ask for your password), then press Re-detect."
                            % (script or "the commands below"))
        for w in self.script_frame.winfo_children():
            w.destroy()
        tk.Label(self.script_frame, textvariable=self.script_var,
                 bg="#3a2a12", fg=FG, font=("DejaVu Sans", 9),
                 wraplength=760, justify="left").pack(
            anchor="w", padx=12, pady=(8, 4))
        btns = tk.Frame(self.script_frame, bg="#3a2a12")
        btns.pack(fill="x", padx=12, pady=(0, 8))
        ttk.Button(btns, text="Copy command",
                   command=self._copy_script).pack(side="left")
        if script and applog.open_in_file_manager(script):
            ttk.Button(btns, text="Reveal script",
                       command=lambda: applog.open_in_file_manager(script)
                       ).pack(side="left", padx=(8, 0))
        self.script_frame.pack(fill="x", padx=16, pady=(0, 6),
                               before=self.console_wrap)
        self._append("admin script ready: %s" % script, "warn")

    def _hide_script_hint(self):
        self.script_frame.pack_forget()

    def _copy_script(self):
        self._copy(self._script_copy)

    # ------------------------------------------------------------ helpers

    def _redetect(self):
        if self._running:
            return
        self.os_var.set("Re-detecting...")
        threading.Thread(target=self._detect_worker, daemon=True,
                         name="pf-toolchain-detect").start()

    def _copy_commands(self):
        if self._last_plan is None:
            self.app.toast("Still detecting - try again in a second", "info")
            return
        self._copy(installer.plan_copy_text(self._last_plan))

    def _copy(self, text: str):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.copy_btn.configure(text="Copied!")
            self.after(1500, lambda: self.copy_btn.configure(
                text="Copy commands"))
        except tk.TclError:
            pass

    def _open_guide(self):
        try:
            webbrowser.open(installer.DEVKITPRO_WIKI)
        except Exception as e:
            self.app.toast("Could not open the browser: %s" % e, "error")

    def _append(self, text: str, tag: str = "out"):
        self.text.configure(state="normal")
        if float(self.text.index("end-1c").split(".")[0]) > 5000:
            self.text.delete("1.0", "1250.0")
        self.text.insert("end", text + "\n", tag)
        self.text.configure(state="disabled")
        self.text.see("end")

    def _on_close(self):
        if self._running:
            self._cancel_install()
        self.destroy()
