#!/usr/bin/env python3
"""Capture screenshots of the roadmap features (P0-P4) against the real
"Axolote Demo Hack" project: Sprite Studio, Config Center, Guide, the
hardened Build & Safety view and the error-to-source jump."""

import os
import shutil
import sys

DEMO_DB = "/home/z/my-project/workspace/sandbox-artifacts/demo.db"
WORK_DB = "/tmp/pokeforge-roadmap-gui.db"
SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

if os.path.exists(DEMO_DB):
    shutil.copy(DEMO_DB, WORK_DB)
    for suffix in ("-wal", "-shm"):
        src = DEMO_DB + suffix
        if os.path.exists(src):
            shutil.copy(src, WORK_DB + suffix)
else:
    # no demo db yet: seed a fresh one against the real checkout
    WORK_DB = "/tmp/pokeforge-roadmap-seed.db"
    if os.path.exists(WORK_DB):
        os.remove(WORK_DB)
    os.environ["POKEFORGE_DB"] = WORK_DB
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from pokeforge.db import Database
    from pokeforge.seed import seed_demo_project
    db = Database(WORK_DB)
    seed_demo_project(db, "Axolote Demo Hack", bind=True)
    db.close()

os.environ["POKEFORGE_DB"] = WORK_DB
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def shot(app, name):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        img.save(os.path.join(SCREEN_DIR, name + ".png"))
        print("  screenshot:", name)
    except Exception as e:
        print("  screenshot failed:", e)


def find_tree(w, d=0):
    import tkinter as tk
    from tkinter import ttk
    if d > 8:
        return None
    for c in w.winfo_children():
        if isinstance(c, ttk.Treeview):
            return c
        f = find_tree(c, d + 1)
        if f is not None:
            return f
    return None


def main():
    from pokeforge.db import Database
    from pokeforge.ui.app import PokeForgeApp

    db = Database(WORK_DB)
    projects = db.list_projects()
    project = None
    for p in projects:
        if p["name"] == "Axolote Demo Hack":
            project = p
            break
    project = project or (projects[0] if projects else None)
    if project is None:
        from pokeforge.seed import seed_demo_project
        project = seed_demo_project(db, "Axolote Demo Hack", bind=True)
    db.close()
    print("project:", project["name"], "| base:", project.get("base_path"))

    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()
    app.set_project(project["id"])
    app.update()

    for view, name in [
        ("safety", "roadmap-01-build-safety"),
        ("sprites", "roadmap-02-sprite-studio"),
        ("config", "roadmap-03-config-center"),
        ("guide", "roadmap-04-guide"),
        ("encounters", "roadmap-05-encounters-map-picker"),
        ("trainers", "roadmap-06-trainers-ai-presets"),
    ]:
        try:
            app.show_view(view)
            for _ in range(10):
                app.update()
                app.after(20)
            tree = find_tree(app.content)
            if tree is not None and tree.get_children():
                first = tree.get_children()[0]
                tree.selection_set(first)
                tree.focus(first)
                app.update()
            shot(app, name)
        except Exception as e:
            import traceback
            print("ERROR in view %s: %s" % (view, e))
            traceback.print_exc()

    # F0.1: error-to-source jump (click a diagnostic -> files view at line)
    try:
        app.reveal_file_line("include/constants/species.h", 40)
        for _ in range(10):
            app.update()
            app.after(20)
        shot(app, "roadmap-07-error-to-source-jump")
    except Exception as e:
        print("ERROR reveal:", e)

    app.destroy()


if __name__ == "__main__":
    main()
