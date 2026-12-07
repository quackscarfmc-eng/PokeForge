#!/usr/bin/env python3
"""Screenshots of the new error-log system + toolchain settings UI.

Captures (into $POKEFORGE_SCREENSHOTS):
  demo-12-toolchain-settings.png - Settings with the Toolchain (devkitPro)
                                   card: status line, path entry, buttons
  demo-13-app-log-viewer.png     - the in-app application log viewer
  demo-14-build-log-in-details.png - Build & Safety: the latest check's
                                   details dialog showing the full-log row

Uses the real workspace demo project (real checkout, real toolchain
discovery) so the toolchain status line shows a real detection result.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

from pokeforge.db import Database                       # noqa: E402
from pokeforge.services import applog                   # noqa: E402
from pokeforge.services import toolchain                # noqa: E402
from pokeforge.ui.app import PokeForgeApp               # noqa: E402

DB_PATH = "/home/z/my-project/workspace/AxoloteDemoHack/e2e-fix.db"


def shot(widget, name):
    try:
        import tkinter as tk
        # use the widget's own tk to grab; fall back to PIL ImageGrab
        img = tk.Image  # noqa: F841  (not used directly)
    except Exception:
        pass
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        img.save(os.path.join(SCREEN_DIR, name + ".png"))
        print("  screenshot:", name)
    except Exception as e:
        print("  screenshot failed:", e)


def pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.03)


def main():
    applog.setup()
    # make the log interesting before shooting it
    applog.logger().info("screenshot session: demonstrating the app log")
    applog.logger().warning("example warning: wild encounter table on MAP_ROUTE101 is full")
    applog.logger().error("example error: smart build STOPPED: no automatic fix "
                          "applies (demo entry)")

    for k in ("DEVKITPRO", "DEVKITARM", "POKEFORGE_DEVKITPRO"):
        os.environ.pop(k, None)

    db = Database(DB_PATH)
    project = db.list_projects()[0]
    app = PokeForgeApp(db=db)
    app.set_project(project["id"])
    pump(app, 0.8)

    # -- 1. Settings with the toolchain card
    app.show_view("settings")
    pump(app, 1.2)
    # scroll the settings canvas so the toolchain card is visible
    for w in app.winfo_children():
        pass
    shot(app, "demo-12-toolchain-settings")

    # -- 2. the in-app application log viewer (opened from Settings)
    try:
        settings = None
        for w in app.winfo_children():
            if w.winfo_class() == "Frame":
                settings = w
        # find the View app log button by walking the settings view
        def walk(w, found):
            for c in w.winfo_children():
                if c.winfo_class() == "TButton" and "View app log" in str(
                        c.cget("text")):
                    found.append(c)
                walk(c, found)
        found = []
        walk(app, found)
        if found:
            found[0].invoke()
            pump(app, 0.8)
            shot(app, "demo-13-app-log-viewer")
            for w in app.winfo_children():
                if w.winfo_toplevel() is not app and w.winfo_class() == "Toplevel":
                    w.destroy()
    except Exception as e:
        print("  log viewer shot failed:", e)

    # -- 3. Build & Safety + latest check details (full-log row)
    app.show_view("safety")
    pump(app, 1.0)
    try:
        safety = None

        def find_safety(w):
            nonlocal safety
            for c in w.winfo_children():
                cls = c.winfo_class()
                if cls == "Frame" and getattr(c, "checks_frame", None) is not None:
                    safety = c
                find_safety(c)
        find_safety(app)
        if safety is not None:
            checks = db.list_build_checks(project["id"], limit=1)
            if checks:
                safety._show_check_details(checks[0])
                pump(app, 0.8)
                shot(app, "demo-14-build-log-in-details")
    except Exception as e:
        print("  details shot failed:", e)

    pump(app, 0.4)
    app.destroy()
    db.close()
    print("done - screenshots in", SCREEN_DIR)


if __name__ == "__main__":
    main()
