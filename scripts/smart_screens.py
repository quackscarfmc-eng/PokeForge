#!/usr/bin/env python3
"""Capture Safety Center screenshots showing the smart builder: a check
row with the auto-fix badge and the details dialog's Auto-fixes tab.

Runs a REAL smart build (simulated mode, so it stays fast) against a copy
of the demo project database with two seeded consistency breakages."""

import os
import shutil
import sys

DEMO_DB = "/home/z/my-project/workspace/AxoloteDemoHack/demo.db"
WORK_DB = "/tmp/pokeforge-smart-gui.db"
SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

shutil.copyfile(DEMO_DB, WORK_DB)
os.environ["POKEFORGE_DB"] = WORK_DB

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)


def shot(app, name):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        img.save(os.path.join(SCREEN_DIR, name + ".png"))
        print("  screenshot:", name)
    except Exception as e:
        print("  screenshot failed:", e)


def main():
    from pokeforge.db import Database
    from pokeforge.services import smart_builder

    db = Database(WORK_DB)
    project = db.list_projects()[0]
    pid = project["id"]

    # seed two breakages the smart builder must repair
    rows = db.list_entities("species", pid)
    db.update_entity("species", rows[1]["id"], {"species_id": rows[0]["species_id"]})
    db.update_entity("species", rows[0]["id"], {"types": ["TYPE_PLASMA"]})
    result = smart_builder.run_smart_build(db, pid, prefer_make=False)
    print("seeded smart build: ok=%s fixes=%s"
          % (result["ok"], [f["fixer"] for f in result["fixes"]]))
    assert result["ok"] and len(result["fixes"]) >= 2

    from pokeforge.ui.app import PokeForgeApp
    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()
    app.set_project(pid)
    app.show_view("safety")
    for _ in range(12):
        app.update()
        app.after(20)
    shot(app, "demo-05-safety-smart")

    # open the details dialog on the smart-build check and select the
    # Auto-fixes tab
    try:
        checks = db.list_build_checks(pid, limit=8)
        smart_check = next(c for c in checks
                           if c.get("triggered_by") == "smart-builder")
        view = app.content.winfo_children()[0]
        view._show_check_details(smart_check)
        for _ in range(10):
            app.update()
            app.after(20)
        # select the Auto-fixes tab of the details notebook
        from tkinter import ttk
        def find_notebooks(w, out, d=0):
            if d > 10:
                return
            for c in w.winfo_children():
                if isinstance(c, ttk.Notebook):
                    out.append(c)
                find_notebooks(c, out, d + 1)
        notebooks = []
        find_notebooks(app, notebooks)
        selected_fix_tab = False
        for nb in notebooks:
            for tab_id in nb.tabs():
                if "Auto-fixes" in nb.tab(tab_id, "text"):
                    nb.select(tab_id)
                    selected_fix_tab = True
                    break
            if selected_fix_tab:
                break
        assert selected_fix_tab, "Auto-fixes tab not found"
        for _ in range(10):
            app.update()
            app.after(20)
        # verify the dialog textually via the widget tree
        texts = []
        def collect(w, d=0):
            if d > 12:
                return
            for c in w.winfo_children():
                if "text" in c.keys() and c.cget("text"):
                    texts.append(str(c.cget("text")))
                collect(c, d + 1)
        collect(app)
        joined = " | ".join(texts)
        assert "Smart build" in joined or "auto-fix" in joined, \
            "smart-build badge missing from UI"
        for token in ("FIXED", "sim-duplicate-id", "Reassigned duplicate ids"):
            assert token in joined, "fix card missing %r" % token
        print("ui verification: badge + fix cards present")
        shot(app, "demo-08-smart-fixes")
    except Exception as e:
        print("details dialog failed:", e)
        raise

    app.destroy()
    print("done")


if __name__ == "__main__":
    main()
