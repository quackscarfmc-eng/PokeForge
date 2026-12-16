#!/usr/bin/env python3
# GUI smoke test: boots the app under Xvfb, walks through every view,
# and captures screenshots. Run: xvfb-run -a -s "-screen 0 1280x800x24" \
#                                     python3 tests/test_gui_smoke.py

import os
import sys
import tempfile

os.environ.setdefault("POKEFORGE_DB", tempfile.mktemp(prefix="pokeforge-gui-", suffix=".db"))

SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def shot(app, name):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        img.save(os.path.join(SCREEN_DIR, name + ".png"))
        print("  screenshot:", name)
    except Exception as e:
        print("  screenshot failed:", e)


def _find_treeview(widget, depth=0):
    """Recursively find the first ttk.Treeview in the view."""
    if depth > 8:
        return None
    import tkinter as tk
    from tkinter import ttk
    for child in widget.winfo_children():
        if isinstance(child, ttk.Treeview):
            return child
        found = _find_treeview(child, depth + 1)
        if found is not None:
            return found
    return None


def main():
    errors = []

    from pokeforge.db import Database
    from pokeforge.seed import seed_demo_project
    from pokeforge.ui.app import PokeForgeApp

    db = Database(os.environ["POKEFORGE_DB"])
    project = seed_demo_project(db, "GUI Smoke Demo", bind=False)
    db.close()

    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()

    # no project selected initially -> project picker
    app.update()
    shot(app, "00-project-picker")

    # open the demo project
    app.set_project(project["id"])
    app.update()

    views = [
        "dashboard", "species", "moves", "types", "abilities", "items", "statuses",
        "encounters", "trainers", "evolutions", "comparer", "calculator", "safety",
        "files", "sprites", "mechanics", "deps", "compare", "config", "guide",
        "export", "settings",
    ]
    for i, view in enumerate(views):
        try:
            app.show_view(view)
            # let the view settle
            for _ in range(8):
                app.update()
                app.after(20)
            # select first row in entity views to exercise the detail pane
            tree = _find_treeview(app.content)
            if tree is not None and tree.get_children():
                first = tree.get_children()[0]
                tree.selection_set(first)
                tree.focus(first)
                app.update()
            shot(app, "%02d-%s" % (i + 1, view))
        except Exception as e:
            import traceback
            errors.append((view, traceback.format_exc()))
            print("ERROR in view %s: %s" % (view, e))

    # command palette
    try:
        app.open_command_palette()
        app.update()
        shot(app, "16-command-palette")
        for w in app.winfo_children():
            if isinstance(w, __import__("tkinter").Toplevel):
                w.destroy()
    except Exception as e:
        errors.append(("palette", str(e)))

    # open the species editor dialog (non-blocking: build it directly)
    try:
        app.show_view("species")
        app.update()
        for w in app.content.winfo_children():
            if hasattr(w, "make_editor") and hasattr(w, "default_data"):
                dlg = w.make_editor(w, None, w.default_data())
                app.update()
                shot(app, "17-species-editor")
                dlg.destroy()
                break
    except Exception as e:
        errors.append(("editor", str(e)))
        print("ERROR editor:", e)

    app.destroy()

    if errors:
        print("\nFAILURES:")
        for name, err in errors:
            print("==", name, "==")
            print(err)
        sys.exit(1)
    print("\nGUI smoke test passed — screenshots in", SCREEN_DIR)


if __name__ == "__main__":
    main()
