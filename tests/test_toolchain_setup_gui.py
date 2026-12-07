#!/usr/bin/env python3
# GUI smoke test for the toolchain setup UI (startup prompt + setup window).
# Run: xvfb-run -a -s "-screen 0 1280x800x24" python3 tests/test_toolchain_setup_gui.py

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tkinter as tk                                                    # noqa: E402

from pokeforge.db import Database                                      # noqa: E402
from pokeforge.services import toolchain_install as inst               # noqa: E402
from pokeforge.services.toolchain_install import Plan, Step            # noqa: E402


class AppStub(tk.Tk):
    """Minimal app surface the setup UI needs (widget + db + toast)."""

    def __init__(self, db):
        super().__init__()
        self.withdraw()
        self.db = db
        self.toasts = []

    def toast(self, message, kind="info"):
        self.toasts.append((message, kind))


def _fake_plan():
    plan = Plan("linux", "apt", "Test OS (x86_64)")
    plan.add(Step("quick", "Quick check step",
                  argv=[sys.executable, "-c", "print('setup-alpha')"]))
    plan.add(Step("manual-thing", "Manual thing", guided=True,
                  url="https://example.org/guide"))
    plan.add(Step("needsadmin", "Admin step",
                  argv=[sys.executable, "-c", "print('admin')"],
                  needs_root=True))
    return plan


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="pf-setup-gui-")
    os.environ["POKEFORGE_LOG_DIR"] = os.path.join(tmp, "logs")
    os.environ["POKEFORGE_NO_SCAN"] = "1"
    failures = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            failures.append(name)

    # force a not-ready report so the prompt path is exercised
    old_dkp = os.environ.get("POKEFORGE_DEVKITPRO")
    os.environ.pop("POKEFORGE_DEVKITPRO", None)

    from pokeforge.services import toolchain as doctor
    from pokeforge.ui.toolchain_setup import (ToolchainSetupPrompt,
                                              ToolchainSetupWindow)

    db = Database(os.path.join(tmp, "t.db"))
    app = AppStub(db)
    report = doctor.detect(db=db, refresh=True)
    report["ready"] = False
    report["missing"] = ["devkitarm"]

    # 1. startup prompt renders and routes "Install now" to the window
    prompt = ToolchainSetupPrompt(app, report)
    app.update()
    check("prompt shows missing component", "devkitARM" in
          prompt.winfo_children()[0].winfo_children()[1].cget("text"))
    prompt.destroy()
    app.update()

    # 2. setup window: detection renders components + plan
    inst.build_install_plan = lambda **kw: _fake_plan()  # noqa: E731
    win = ToolchainSetupWindow.open(app)
    deadline = time.time() + 20
    while time.time() < deadline and (win._last_plan is None
                                      or not win._step_rows):
        app.update()
        time.sleep(0.02)
    check("plan rendered", set(win._step_rows) ==
          {"quick", "manual-thing", "needsadmin"})
    check("os line set", "Test OS" in win.os_var.get())
    check("singleton", ToolchainSetupWindow.open(app) is win)

    # 3. run the install: quick step runs, guided becomes manual, admin
    #    step falls back to the script (no sudo in the sandbox)
    win.start_install()
    deadline = time.time() + 30
    while time.time() < deadline and win._running:
        app.update()
        time.sleep(0.02)
    app.update()
    time.sleep(0.2)
    app.update()

    status = {k: v["var"].get() for k, v in win._step_rows.items()}
    check("quick step done", status.get("quick") == "done")
    check("guided step manual", status.get("manual-thing") == "manual step")
    check("admin step manual (script fallback)",
          status.get("needsadmin") == "manual step")
    console = win.text.get("1.0", "end")
    check("console streamed output", "setup-alpha" in console)
    check("console mentions admin script", "admin script ready" in console)
    check("script hint visible", bool(win._script_copy)
          and win._script_copy.startswith("sudo bash "))

    # 4. copy text + guide link helpers
    win._copy_commands()
    check("copy button feedback", win.copy_btn.cget("text") == "Copied!")

    # 5. per-run install log written under logs/toolchain/
    logs = []
    tdir = os.path.join(os.environ["POKEFORGE_LOG_DIR"], "toolchain")
    if os.path.isdir(tdir):
        logs = [f for f in os.listdir(tdir) if f.startswith("install-")]
    check("install log on disk", bool(logs))

    win.destroy()
    app.update()
    app.destroy()

    os.environ.pop("POKEFORGE_NO_SCAN", None)
    if old_dkp:
        os.environ["POKEFORGE_DEVKITPRO"] = old_dkp
    shutil.rmtree(tmp, ignore_errors=True)

    print("---")
    if failures:
        print("FAILED: %d check(s): %s" % (len(failures), failures))
        return 1
    print("ALL GUI CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
