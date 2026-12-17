#!/usr/bin/env python3
# GUI test for the 1.4.0 reliability views: the Recovery Centre, the Setup
# Center and the Compatibility matrix, plus the startup recovery flow
# (a crashed transaction is resolved when a project opens and the report
# surfaces in the Recovery Centre).
#
# Run under Xvfb:  Xvfb :99 & DISPLAY=:99 python3 tests/test_reliability_gui.py

import os
import subprocess
import sys
import tempfile

os.environ.setdefault("POKEFORGE_DB",
                      tempfile.mktemp(prefix="pokeforge-rel-", suffix=".db"))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fixture_builder import make_mini_checkout

PY = sys.executable
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crash_child.py")


def main():
    errors = []

    # automated run: record dialogs instead of blocking on them
    from tkinter import messagebox
    dialogs = []

    def _record(name):
        def _dialog(*args, **kwargs):
            dialogs.append((name, " ".join(str(a) for a in args)))
            return True
        return _dialog

    for name in ("showinfo", "showwarning", "showerror", "askyesno",
                 "askokcancel", "askquestion"):
        setattr(messagebox, name, _record(name))

    from pokeforge.db import Database
    from pokeforge.ui.app import PokeForgeApp

    tmp = tempfile.mkdtemp(prefix="pokeforge-relgui-")
    db = Database(os.environ["POKEFORGE_DB"])
    checkout = make_mini_checkout(os.path.join(tmp, "expansion"))
    project = db.create_project("Reliability Demo", base_path=checkout)
    pid = project["id"]
    db.close()

    # crash a child exactly between two file replacements: the next project
    # open must recover it and the Recovery Centre must show the report
    proc = subprocess.run(
        [PY, CHILD, os.environ["POKEFORGE_DB"], checkout, pid, "replace:0"],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 70, "child did not crash: %s" % proc.returncode

    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()

    app.set_project(pid)
    app.update()
    # let the scheduled startup recovery run
    for _ in range(30):
        app.update()
        app.after(20)

    # 1. the recovery centre lists the resolved transaction
    try:
        app.show_view("recovery")
        for _ in range(10):
            app.update()
            app.after(20)
        pending = __import__("pokeforge.services.tx_recovery",
                             fromlist=["pending_recoveries"]).pending_recoveries
        entries = pending(app.db, pid)
        assert entries, "startup recovery did not leave a report entry"
        assert entries[0]["state"] == "ABORTED"
        assert entries[0]["kind"] in ("needs-ack", "unresolved")
        # the startup recovery report surfaced as a dialog (non-blocking
        # recorder here — a real user sees the message box)
        assert any("Recovery report" in title for (_n, title) in dialogs), dialogs
        # the journal history panel exists (a Treeview somewhere in the view)
        def _has_treeview(w, depth=0):
            if depth > 6:
                return False
            return any(c.winfo_class() == "Treeview" or _has_treeview(c, depth + 1)
                       for c in w.winfo_children())
        assert _has_treeview(app.content)
    except Exception:
        import traceback
        errors.append(("recovery-center", traceback.format_exc()))

    # 2. the setup center shows engine/toolchain/emulator states
    try:
        app.show_view("setup")
        for _ in range(10):
            app.update()
            app.after(20)
        from pokeforge.services import setup_manager
        status = setup_manager.setup_status(app.db, app.project)
        assert status["engine"]["state"] == "Installed"
        assert status["toolchain"]["components"]
        assert any(c["key"] == "devkitarm" for c in status["toolchain"]["components"])
    except Exception:
        import traceback
        errors.append(("setup-center", traceback.format_exc()))

    # 3. the compatibility view renders the capability matrix
    try:
        app.show_view("compat")
        for _ in range(10):
            app.update()
            app.after(20)
        from pokeforge.compat import matrix_for_checkout
        matrix = matrix_for_checkout(checkout)
        states = {e["feature"]: e["state"] for e in matrix}
        assert states["species"] == "supported"
        assert states["maps"] == "read_only"
    except Exception:
        import traceback
        errors.append(("compat-view", traceback.format_exc()))

    # 4. acknowledging the recovery clears the pending list
    try:
        from pokeforge.services import tx_recovery
        app.show_view("recovery")
        for _ in range(5):
            app.update()
        for entry in list(tx_recovery.pending_recoveries(app.db, pid)):
            tx_recovery.acknowledge(app.db, entry["id"])
        assert tx_recovery.pending_recoveries(app.db, pid) == []
    except Exception:
        import traceback
        errors.append(("acknowledge", traceback.format_exc()))

    # 5. the session lock is held while the project is open and released on
    #    window close
    try:
        from pokeforge.services import project_lock
        lock = project_lock.ProjectLock(checkout)
        assert lock.held_by_us(), "the GUI must hold the session lock"
        app._on_close()
        assert not lock.held_by_us()
        try:
            app.destroy()
        except Exception:
            pass  # _on_close already destroyed it
    except Exception:
        import traceback
        errors.append(("session-lock", traceback.format_exc()))

    if errors:
        for where, tb in errors:
            print("FAIL in %s:\n%s" % (where, tb))
        return 1
    print("Reliability GUI test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
