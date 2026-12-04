#!/usr/bin/env python3
"""Capture application screenshots against the real "Axolote Demo Hack"
project (bound to a real pokeemerald-expansion checkout with applied plans
and a passing build check)."""

import os
import shutil
import sys

DEMO_DB = "/home/z/my-project/workspace/sandbox-artifacts/demo.db"
WORK_DB = "/tmp/pokeforge-demo-gui.db"
SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

shutil.copy(DEMO_DB, WORK_DB)
for suffix in ("-wal", "-shm"):
    src = DEMO_DB + suffix
    if os.path.exists(src):
        shutil.copy(src, WORK_DB + suffix)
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


def main():
    from pokeforge.db import Database
    from pokeforge.ui.app import PokeForgeApp

    db = Database(WORK_DB)
    projects = db.list_projects()
    project = next(p for p in projects if p["name"] == "Axolote Demo Hack")
    db.close()
    print("project:", project["name"])
    print("base:", project["base_path"])
    print("version:", project["expansion_version"])

    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()
    app.set_project(project["id"])
    app.update()

    for view, name in [
        ("dashboard", "demo-01-dashboard"),
        ("species", "demo-02-species"),
        ("encounters", "demo-03-encounters"),
        ("trainers", "demo-04-trainers"),
        ("safety", "demo-05-build-safety"),
        ("files", "demo-06-project-files"),
        ("settings", "demo-07-settings"),
    ]:
        app.show_view(view)
        for _ in range(10):
            app.update()
            app.after(20)
        # select first row where present
        try:
            import tkinter as tk
            from tkinter import ttk

            def find_tree(w, d=0):
                if d > 8:
                    return None
                for c in w.winfo_children():
                    if isinstance(c, ttk.Treeview):
                        return c
                    f = find_tree(c, d + 1)
                    if f is not None:
                        return f
                return None

            tree = find_tree(app.content)
            if tree is not None and tree.get_children():
                first = tree.get_children()[0]
                tree.selection_set(first)
                tree.focus(first)
                app.update()
        except Exception:
            pass
        shot(app, name)

    # plan dialog preview on the species view
    try:
        app.show_view("species")
        app.update()
        for w in app.content.winfo_children():
            if hasattr(w, "on_plan") and hasattr(w, "selected_row"):
                if w.selected_row() is not None:
                    w.on_plan()
                    for _ in range(8):
                        app.update()
                        app.after(20)
                    shot(app, "demo-08-plan")
                break
    except Exception as e:
        print("plan dialog skipped:", e)

    app.destroy()
    print("done")


if __name__ == "__main__":
    main()
