# PokeForge — live build progress window
#
# A modeless Toplevel that follows a running build check / smart build in
# real time:
#
#   * current stage + overall progress bar + elapsed time,
#   * a streaming console with colour-coded lines (make output, gcc errors,
#     applied fixes, notes),
#   * Cancel (kills the make process tree through a threading.Event) and
#     Copy-log buttons.
#
# Threading model: the build runs on a worker thread; engine events are
# pushed into a queue.Queue by BuildProgressDialog.emit() and drained on the
# UI thread by an `after()` poller. No Tkinter call ever happens on the
# worker thread, and no SQLite call happens on the UI thread while the
# worker owns the build.

from __future__ import annotations

import queue
import time
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, Optional

from .theme import (BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE,
                    SURFACE_2, WARNING)

# log line cap — long makes can produce tens of thousands of lines
MAX_LOG_LINES = 5000

# tag -> (foreground, font prefix)
_LINE_STYLES = {
    "stage":  (PRIMARY, ("DejaVu Sans", 9, "bold")),
    "ok":     (SUCCESS, ("DejaVu Sans", 9, "bold")),
    "err":    (DANGER,  ("DejaVu Sans", 9)),
    "fix":    (SUCCESS, ("DejaVu Sans", 9)),
    "fixnote": (WARNING, ("DejaVu Sans", 9)),
    "warn":   (WARNING, ("DejaVu Sans", 9)),
    "out":    ("#9aa3b5", ("DejaVu Sans Mono", 8)),
    "note":   (MUTED,   ("DejaVu Sans", 9)),
    "head":   (FG,      ("DejaVu Sans", 10, "bold")),
}


class BuildProgressDialog(tk.Toplevel):
    """Live progress console for build check / smart build runs."""

    def __init__(self, parent, title: str = "Build progress",
                 subtitle: str = "", on_cancel=None, on_complete=None):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG)
        self.geometry("820x560")
        self.minsize(640, 420)
        self.transient(parent)

        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self._on_cancel = on_cancel
        self._on_complete = on_complete
        self._cancelled = False
        self._finished = False
        self._completed = False
        self._start = time.time()
        self._pct = 0.0
        self._phase_end = 100.0     # crawl cap while streaming make output
        self._user_scrolled = False
        self._ysb_target = None

        self._build_widgets(subtitle)
        self.protocol("WM_DELETE_WINDOW", self._on_close_window)
        self.after(80, self._poll)
        self.after(200, self._tick_clock)

    # ------------------------------------------------------------------ layout

    def _build_widgets(self, subtitle: str):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(head, text="Live build progress", bg=BG, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        self.subtitle_var = tk.StringVar(value=subtitle or "")
        tk.Label(head, textvariable=self.subtitle_var, bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(anchor="w")

        # status row: phase label ... elapsed
        status = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                          highlightbackground=BORDER)
        status.pack(fill="x", padx=16, pady=(4, 8))
        self.phase_var = tk.StringVar(value="Starting...")
        tk.Label(status, textvariable=self.phase_var, bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 10, "bold")).pack(
            side="left", padx=12, pady=8)
        self.elapsed_var = tk.StringVar(value="0:00")
        tk.Label(status, textvariable=self.elapsed_var, bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 10)).pack(side="right", padx=12, pady=8)

        self.bar = ttk.Progressbar(self, style="Horizontal.TProgressbar",
                                   maximum=100.0, value=0.0)
        self.bar.pack(fill="x", padx=16, pady=(0, 8))

        # streaming console
        console_wrap = tk.Frame(self, bg=BG)
        console_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self.text = tk.Text(console_wrap, bg="#101318", fg="#d8dee9",
                            font=("DejaVu Sans Mono", 8), relief="flat",
                            wrap="none", state="disabled", undo=False)
        ysb = ttk.Scrollbar(console_wrap, orient="vertical",
                            command=self.text.yview)
        xsb = ttk.Scrollbar(console_wrap, orient="horizontal",
                            command=self.text.xview)
        self._ysb_target = ysb
        self.text.configure(yscrollcommand=self._on_text_scroll,
                            xscrollcommand=xsb.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        console_wrap.grid_rowconfigure(0, weight=1)
        console_wrap.grid_columnconfigure(0, weight=1)
        for tag, (fg, font) in _LINE_STYLES.items():
            self.text.tag_configure(tag, foreground=fg, font=font)

        # buttons
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", padx=16, pady=(0, 14))
        self.copy_btn = ttk.Button(btns, text="Copy log",
                                   command=self._copy_log)
        self.copy_btn.pack(side="left")
        self.cancel_btn = ttk.Button(btns, text="Cancel build",
                                     style="Danger.TButton",
                                     command=self._on_cancel_clicked)
        self.cancel_btn.pack(side="right")

    # ------------------------------------------------------------------ API

    def emit(self, event: str, **data) -> None:
        """Thread-safe event sink - called from the build worker thread.
        NEVER touch Tkinter from the worker: everything goes through this
        queue and is rendered by the UI-thread poller."""
        self._queue.put((event, data))

    def log_line(self, text: str, tag: str = "out") -> None:
        """Thread-safe raw log line (also usable before/after events)."""
        self._queue.put(("_line", {"text": text, "tag": tag}))

    # ------------------------------------------------------------------ events

    def _poll(self) -> None:
        try:
            drained = 0
            while drained < 400:  # keep the UI responsive under heavy streams
                try:
                    event, data = self._queue.get_nowait()
                except queue.Empty:
                    break
                drained += 1
                try:
                    self._handle(event, data)
                except tk.TclError:
                    return  # window destroyed mid-drain
        finally:
            if not self._finished:
                try:
                    self.after(80, self._poll)
                except tk.TclError:
                    pass

    def _handle(self, event: str, data: Dict[str, Any]) -> None:
        if event == "_line":
            self._append(data.get("text", ""), data.get("tag", "out"))
            return
        if event == "_complete":
            self._complete(data)
            return
        if event == "start":
            self.subtitle_var.set(
                "Project: %s" % data.get("project", ""))
            self._append("Build started", "head")
        elif event == "mode":
            mode = data.get("mode", "")
            label = ("real make (pokeemerald-expansion)" if mode == "make"
                     else "simulated consistency check")
            self._append("Mode: %s" % label, "note")
            if mode == "make":
                self._append("make output will stream below", "note")
        elif event == "stage":
            self._set_phase(data.get("label", ""), data.get("pct"))
        elif event == "build-start":
            it = data.get("iteration", 1)
            self._append("--- build pass %d (%s) ---"
                         % (it, data.get("mode", "")), "stage")
        elif event == "make-output":
            line = data.get("line", "")
            if not line.strip():
                return
            tag = "err" if self._looks_like_error(line) else "out"
            self._append(line, tag)
            # crawl the bar toward the current phase cap so long compiles
            # visibly move
            if self.bar["value"] < self._phase_end - 0.5:
                self._set_bar(min(self._phase_end, self.bar["value"] + 0.05))
        elif event == "build-done":
            ok = data.get("ok")
            if data.get("cancelled"):
                self._append("build pass %d cancelled" % data.get("iteration", 1),
                             "warn")
            elif ok:
                self._append("build pass %d linked OK (%.1fs)"
                             % (data.get("iteration", 1),
                                (data.get("duration_ms") or 0) / 1000.0), "ok")
            else:
                self._append("build pass %d finished with %d error(s)"
                             % (data.get("iteration", 1), data.get("errors", 0)),
                             "err")
        elif event == "fix-start":
            self._append("fixing: %s..." % data.get("fixer", ""), "note")
        elif event == "fix":
            fix = data.get("fix") or {}
            mark = "FIXED " if fix.get("changed") else "NOTED "
            tag = "fix" if fix.get("changed") else "fixnote"
            self._append("%s%s - %s" % (mark, fix.get("fixer", ""),
                                        fix.get("title", "")), tag)
            if fix.get("detail"):
                self._append("       %s" % fix["detail"], "note")
            if fix.get("guidance"):
                self._append("       hint: %s" % fix["guidance"], "warn")
        elif event == "note":
            self._append(str(data.get("text", "")), "note")
        elif event == "error":
            self._append("ERROR: %s" % data.get("text", ""), "err")
        elif event == "done":
            self._finish(data)

    # ------------------------------------------------------------------ final

    def _complete(self, data: Dict[str, Any]) -> None:
        """The worker finished (success or crash). Runs on the UI thread via
        the poller - the only place the view gets its completion callback."""
        if self._completed:
            return
        self._completed = True
        if data.get("error"):
            self.fail(str(data["error"]))
        if self._on_complete is not None:
            try:
                self._on_complete(data)
            except Exception:
                pass

    def _finish(self, result: Dict[str, Any]) -> None:
        if self._finished:
            return
        self._finished = True
        if result.get("cancelled"):
            self._set_phase("Cancelled by user", 100)
            self._append("Build cancelled - partial fixes may have been "
                         "applied; re-run when ready.", "warn")
            color, text = WARNING, "CANCELLED"
        elif result.get("ok"):
            n = len([f for f in result.get("fixes") or [] if f.get("changed")])
            self._set_phase("Passed - %d auto-fix(es) applied" % n, 100)
            self._append("Smart build PASSED after %d iteration(s), "
                         "%d auto-fix(es)" % (result.get("iterations", 1), n),
                         "ok")
            rom = result.get("rom") or {}
            if rom.get("found"):
                self._append("ROM: %s (%.1f MB, title %r, code %r)"
                             % (rom.get("path", ""),
                                (rom.get("size") or 0) / 1048576.0,
                                rom.get("title", ""), rom.get("code", "")),
                             "ok")
                if rom.get("output_path"):
                    self._append("Published: %s" % rom["output_path"], "ok")
            color, text = SUCCESS, "PASSED"
        else:
            reason = result.get("stop_reason") or "build failed"
            self._set_phase("Stopped: %s" % reason, 100)
            for e in (result.get("errors") or [])[:12]:
                if isinstance(e, dict):
                    self._append("%s:%s: %s" % (e.get("file", ""),
                                                e.get("line") or "", e.get("message", "")),
                                 "err")
                else:
                    self._append(str(e), "err")
            color, text = DANGER, "FAILED"
        # error-log system: point at the full untruncated log on disk
        log_file = result.get("log_file")
        if log_file:
            self._append("full build log saved to: %s" % log_file, "note")
        self._append("total time %.1fs" % (time.time() - self._start), "note")
        self.subtitle_var.set(
            (self.subtitle_var.get() + "  -  %s" % text).strip(" -"))
        self.configure(bg=BG)
        if color == SUCCESS:
            self.bar.configure(style="Success.Horizontal.TProgressbar", value=100)
        elif color == WARNING:
            self.bar.configure(style="Warning.Horizontal.TProgressbar", value=100)
        else:
            self.bar.configure(value=100)
        self.cancel_btn.configure(text="Close", style="TButton",
                                  command=self.destroy)
        self.title("%s - %s" % (text.title(), self.title()))

    def fail(self, message: str) -> None:
        """The worker crashed before producing a result."""
        self._append("Build could not run: %s" % message, "err")
        self._finish({"ok": False, "cancelled": False,
                      "stop_reason": "internal error: %s" % message,
                      "fixes": [], "errors": [], "iterations": 0})

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _looks_like_error(line: str) -> bool:
        low = line.lower()
        return ("error:" in low or "error " in low or "undefined reference" in low
                or "*** " in line[:12] or "no rule to make target" in low
                or "fatal error" in low or "killed" in low
                or "cannot find" in low)

    def _set_phase(self, label: str, pct: Optional[float] = None) -> None:
        self.phase_var.set(label or "Working...")
        if pct is not None:
            self._set_bar(float(pct))
            self._phase_end = max(float(pct), self._phase_end)

    def _set_bar(self, value: float) -> None:
        self._pct = max(self._pct, min(100.0, value))
        self.bar.configure(value=self._pct)

    def _append(self, text: str, tag: str = "out") -> None:
        self.text.configure(state="normal")
        # cap the log so hour-long builds cannot exhaust memory
        if float(self.text.index("end-1c").split(".")[0]) > MAX_LOG_LINES:
            self.text.delete("1.0", "%d.0" % (MAX_LOG_LINES // 4))
        self.text.insert("end", text + "\n", tag)
        self.text.configure(state="disabled")
        if not self._user_scrolled:
            self.text.see("end")

    def _on_text_scroll(self, first: str, last: str) -> None:
        # remember whether the user scrolled away from the bottom
        self._user_scrolled = float(last) < 1.0
        # forward to the real scrollbar
        if hasattr(self, "_ysb_target") and self._ysb_target is not None:
            self._ysb_target.set(first, last)

    def _tick_clock(self) -> None:
        if not self._finished:
            secs = int(time.time() - self._start)
            self.elapsed_var.set("%d:%02d" % (secs // 60, secs % 60))
            try:
                self.after(200, self._tick_clock)
            except tk.TclError:
                pass

    # ------------------------------------------------------------------ buttons

    def _on_cancel_clicked(self) -> None:
        if self._finished:
            self.destroy()
            return
        if self._cancelled:
            return
        self._cancelled = True
        self._append("cancel requested - terminating build...", "warn")
        self.cancel_btn.configure(state="disabled")
        self._set_phase("Cancelling...")
        if self._on_cancel is not None:
            try:
                self._on_cancel()
            except Exception:
                pass

    def _on_close_window(self) -> None:
        if self._finished:
            self.destroy()
            return
        from tkinter import messagebox
        if messagebox.askyesno(
                "Cancel build?",
                "The build is still running.\nClose this window and cancel "
                "the build?", parent=self):
            self._on_cancel_clicked()
            # the worker will emit done -> dialog closes via finish(); also
            # arm a fallback close in case the worker already exited
            self.after(3000, self._maybe_force_close)

    def _maybe_force_close(self) -> None:
        if self._finished:
            self.destroy()

    def _copy_log(self) -> None:
        try:
            log = self.text.get("1.0", "end-1c")
            self.clipboard_clear()
            self.clipboard_append(log)
            self.copy_btn.configure(text="Copied!")
            self.after(1500, lambda: self.copy_btn.configure(text="Copy log"))
        except tk.TclError:
            pass
