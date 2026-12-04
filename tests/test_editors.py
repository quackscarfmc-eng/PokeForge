#!/usr/bin/env python3
# End-to-end editor tests: drive the actual editor dialogs (no display
# interaction needed beyond Tk) and save through the EntityView pipeline.
# Run: xvfb-run python3 tests/test_editors.py  (or any X server)

import os
import sys
import tempfile

os.environ.setdefault("POKEFORGE_DB", tempfile.mktemp(prefix="pokeforge-ed-", suffix=".db"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def main():
    from tkinter import ttk

    from pokeforge.db import Database
    from pokeforge.seed import seed_demo_project
    from pokeforge.ui.app import PokeForgeApp

    db = Database(os.environ["POKEFORGE_DB"])
    project = seed_demo_project(db, "Editor E2E", bind=False)

    app = PokeForgeApp()
    # reuse the app's own connection for verification
    db = app.db
    app.set_project(project["id"])
    app.update()
    pid = app.current_project_id
    assert pid

    # ---- Species editor: create a new species through the real dialog ----
    app.show_view("species")
    app.update()
    view = app.content.winfo_children()[0]
    assert hasattr(view, "make_editor"), "species view missing editor"

    dlg = view.make_editor(view, None, view.default_data())
    app.update()
    # simulate user edits
    dlg.vars["constantName"].set("SPECIES_EDITOR_MON")
    dlg.vars["speciesName"].set("Editomon")
    dlg.vars["baseHP"].set(88)
    dlg.type_vars[0].set("TYPE_ELECTRIC")
    dlg.ability_vars[0].set("ABILITY_STATIC")
    dlg.learnset.append({"level": 5, "moveConstant": "MOVE_THUNDER_SHOCK"})
    dlg.evolutions.append({"method": "EVO_LEVEL", "param": "30",
                           "targetSpecies": "SPECIES_STELLUXE"})
    data = dlg.collect()
    assert data["constantName"] == "SPECIES_EDITOR_MON"
    assert data["types"][0] == "TYPE_ELECTRIC"
    assert data["learnsetMoves"][0]["moveConstant"] == "MOVE_THUNDER_SHOCK"
    saved = view.save_entity(None, data)
    assert saved and saved["constant_name"] == "SPECIES_EDITOR_MON", "species save failed"
    got = db.get_entity("species", saved["id"])
    assert got["base_hp"] == 88
    assert got["types"] == ["TYPE_ELECTRIC"]
    assert [m["move_constant"] for m in got["learnset_moves"]] == ["MOVE_THUNDER_SHOCK"]
    assert got["evolutions"][0]["target_species"] == "SPECIES_STELLUXE"
    dlg.destroy()
    print("species editor e2e: OK")

    # ---- dry-run plan through the view ----
    app.show_view("species")
    app.update()
    view = app.content.winfo_children()[0]
    view.selected_id = saved["id"]
    from pokeforge.services import apply_engine
    row = db.get_entity("species", saved["id"])
    from pokeforge.db import row_to_camel
    plan, plan_id = apply_engine.build_plan(db, pid, "edit", "species",
                                            entity_id=saved["id"],
                                            data=view._camel_for_plan(row))
    assert not plan.is_blocked, "plan blocked: %s" % plan.errors
    print("dry-run plan e2e: OK")

    # ---- Trainer editor ----
    app.show_view("trainers")
    app.update()
    tview = app.content.winfo_children()[0]
    dlg = tview.make_editor(tview, None, tview.default_data())
    app.update()
    dlg.vars["trainer_name"].set("Editortr")
    dlg.vars["trainer_class"].set("TRAINER_CLASS_RIVAL")
    dlg.party.append({
        "species_constant": "SPECIES_EDITOR_MON", "level": 40, "iv": 20,
        "ability_constant": "ABILITY_STATIC", "held_item_constant": None,
        "gender": "M", "nature_constant": "NATURE_ADAMANT", "is_shiny": False,
        "moves": ["MOVE_THUNDER_SHOCK"], "ball_constant": None, "form_id": None,
    })
    data = dlg.collect()
    assert data["trainer_name"] == "Editortr"
    assert data["party"][0]["species_constant"] == "SPECIES_EDITOR_MON"
    saved_t = tview.save_entity(None, data)
    assert saved_t and saved_t["trainer_name"] == "Editortr"
    got_t = db.get_entity("trainers", saved_t["id"])
    assert got_t["party"][0]["level"] == 40
    assert got_t["party"][0]["moves"] == ["MOVE_THUNDER_SHOCK"]
    dlg.destroy()
    print("trainer editor e2e: OK")

    # ---- Move editor (SimpleEditor) ----
    app.show_view("moves")
    app.update()
    mview = app.content.winfo_children()[0]
    # MovesView routes through make_editor_with_flags in the real UI
    dlg = mview.make_editor_with_flags(mview, None, mview.default_data())
    app.update()
    dlg.vars["constantName"][0].set("MOVE_EDITOR_ZAP")
    dlg.vars["name"][0].set("Editor Zap")
    data = dlg.collect()
    saved_m = mview.save_entity(None, data)
    assert saved_m and saved_m["constant_name"] == "MOVE_EDITOR_ZAP"
    print("move editor e2e: OK")

    # ---- Calculator + comparer render with the new data ----
    for v in ("calculator", "comparer", "evolutions", "dashboard"):
        app.show_view(v)
        app.update()
    print("secondary views render: OK")

    app.destroy()
    db.close()
    print("\nAll editor e2e tests passed.")

if __name__ == "__main__":
    main()
