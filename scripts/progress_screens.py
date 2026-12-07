#!/usr/bin/env python3
"""Capture screenshots of the live build progress window.

Scenario (fully real wiring - only the `make` binary is faked):
  * a fresh "Axolote Demo Hack" project seeded into a temp DB with a mini
    expansion checkout,
  * the same three staged breakages as tests/test_smart_builder.py
    (missing generated file, upstream constant collision, unknown ability),
  * a SLOW streaming fake make (compile lines with delays) so the window can
    be photographed mid-build,
  * the real Safety view + real SmartBuilder + real BuildProgressDialog.

Outputs (in $POKEFORGE_SCREENSHOTS):
  demo-09-smart-progress-live.png   - mid-build: streaming make output,
                                      crawling progress bar, elapsed timer
  demo-10-smart-progress-done.png   - PASSED: 3 fixes applied, ROM verified
  demo-11-smart-progress-cancel.png - a second run cancelled mid-make
"""

import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))

SCREEN_DIR = os.environ.get("POKEFORGE_SCREENSHOTS", "/tmp/pokeforge-screens")
os.makedirs(SCREEN_DIR, exist_ok=True)

from test_logic import make_mini_checkout                     # noqa: E402
from pokeforge.db import Database                             # noqa: E402
from pokeforge.seed import seed_demo_project                  # noqa: E402
from pokeforge.services import apply_engine                   # noqa: E402
from pokeforge.services import smart_builder                  # noqa: E402

# The staged fake make from the unit tests, plus a slow compile stream so
# the live window has visible traffic to show.
SLOW_FAKE_MAKE = '''
import os, sys, time

base = sys.argv[1]

for i in range(14):
    sys.stdout.write("CC      src/%02d_pokemon.c" % i)
    sys.stdout.flush()
    time.sleep(0.09)

species_h = os.path.join(base, "include/constants/species.h")
custom_h = os.path.join(base, "src/data/pokemon/species_info/custom_pokeforge.h")

if not os.path.isfile(custom_h):
    sys.stderr.write(
        "src/pokemon.c:5:10: fatal error: pokemon/species_info/custom_pokeforge.h:"
        " No such file or directory\\n")
    sys.stderr.write("make: *** [Makefile:1: all] Error 1\\n")
    sys.exit(2)

if os.path.isfile(species_h):
    text = open(species_h).read()
    if text.count("SPECIES_BULBASAUR,") >= 1 and "PokeForge: SPECIES_BULBASAUR >>>" in text:
        sys.stderr.write(
            "include/constants/species.h:320:5: error: redefinition of enumerator"
            " 'SPECIES_BULBASAUR'\\n")
        sys.stderr.write("make: *** [Makefile:1: all] Error 1\\n")
        sys.exit(1)

if os.path.isfile(custom_h):
    text = open(custom_h).read()
    if "ABILITY_MYSTERY" in text:
        sys.stderr.write(
            "src/data/pokemon/species_info/custom_pokeforge.h:42:19: error:"
            " 'ABILITY_MYSTERY' undeclared (first use in this function)\\n")
        sys.stderr.write("make: *** [Makefile:1: all] Error 1\\n")
        sys.exit(1)

rom = os.path.join(base, "pokeemerald.gba")
with open(rom, "wb") as f:
    f.write(b"\\x96\\xe0" + b"\\x00" * 0x9e)
    f.write(b"POKEMON EMER" + b"BPEE")
    f.write(b"\\x00" * (32 * 1024 * 1024 - 0xb0))
sys.stdout.write("LD      pokeemerald.elf\\n")
sys.stdout.write("ROM     pokeemerald.gba (32.0 MB)\\n")
sys.exit(0)
'''


def shot(app, name):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        img.save(os.path.join(SCREEN_DIR, name + ".png"))
        print("  screenshot:", name)
    except Exception as e:
        print("  screenshot failed:", e)


def find_dialog(app):
    """Locate the BuildProgressDialog anywhere in the widget tree."""
    from pokeforge.ui.build_progress import BuildProgressDialog
    stack = [app]
    while stack:
        w = stack.pop()
        if isinstance(w, BuildProgressDialog):
            return w
        try:
            stack.extend(w.winfo_children())
        except Exception:
            pass
    return None


def pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def wait_for(app, dlg, needle, timeout=30):
    """Pump the app until the dialog console contains `needle`."""
    end = time.time() + timeout
    while time.time() < end:
        app.update()
        try:
            content = dlg.text.get("1.0", "end")
        except Exception:
            return False
        if needle in content:
            return True
        time.sleep(0.02)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="pokeforge-progress-")
    db_path = os.path.join(tmp, "demo.db")
    os.environ["POKEFORGE_DB"] = db_path

    db = Database(db_path)
    pid = seed_demo_project(db, "Axolote Demo Hack", bind=False)["id"]
    checkout = make_mini_checkout(os.path.join(tmp, "expansion"))
    db.update_project(pid, {"base_path": checkout})
    apply_engine.resync_all_files(db, pid)

    # --- staged breakages (same as the unit test) -------------------------
    row = db.find_by_constant("species", "SPECIES_EMBRIX", pid)
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_EMBRIX", mode="delete")
    db.update_entity("species", row["id"], {"constant_name": "SPECIES_BULBASAUR"})
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_BULBASAUR", mode="update")

    stelluxe = db.find_by_constant("species", "SPECIES_STELLUXE", pid)
    db.update_entity("species", stelluxe["id"], {"abilities": ["ABILITY_MYSTERY"]})
    apply_engine.reapply_entity(db, pid, "species", "SPECIES_STELLUXE", mode="update")

    custom = os.path.join(checkout,
                          "src/data/pokemon/species_info/custom_pokeforge.h")
    os.path.isfile(custom) and os.remove(custom)
    db.close()

    slow_make = os.path.join(tmp, "slow_make.py")
    with open(slow_make, "w") as f:
        f.write(SLOW_FAKE_MAKE)
    # _run_make invokes the command with cwd=checkout and no arguments, so
    # wrap the fake make in a shim that passes the working directory
    shim = os.path.join(tmp, "make_shim.py")
    with open(shim, "w") as f:
        f.write(
            "import os, subprocess, sys\n"
            "sys.exit(subprocess.call([sys.executable, %r, os.getcwd()]))\n"
            % slow_make)
    make_cmd = [sys.executable, shim]

    # --- harness: inject the fake make + fake toolchain locator ------------
    real_run = smart_builder.run_smart_build
    real_locate = smart_builder._locate_devkitarm
    smart_builder._locate_devkitarm = lambda db=None: "/usr/fake-devkitarm/bin"

    def patched_run(db_ref, project_id, **kw):
        kw.setdefault("make_command", make_cmd)
        return real_run(db_ref, project_id, **kw)

    from pokeforge.ui.views import safety_view
    safety_view.smart_builder_service.run_smart_build = patched_run

    from pokeforge.ui.app import PokeForgeApp
    app = PokeForgeApp()
    app.update_idletasks()
    app.geometry("1280x800+0+0")
    app.update()
    app.set_project(pid)
    app.show_view("safety")
    pump(app, 0.6)

    # --- run 1: full repair loop with live streaming ----------------------
    view = app.content.winfo_children()[0]
    view.on_smart_build()
    pump(app, 0.4)
    dlg = find_dialog(app)
    assert dlg is not None, "progress window did not open"

    # mid-build shot: wait until compile lines are streaming in pass 2
    ok = wait_for(app, dlg, "build pass 2", timeout=40)
    pump(app, 1.2)
    shot(app, "demo-09-smart-progress-live")

    # final state shot
    ok2 = wait_for(app, dlg, "Smart build PASSED", timeout=120)
    pump(app, 0.5)
    shot(app, "demo-10-smart-progress-done")
    if not (ok and ok2):
        print("DEBUG ok=%s ok2=%s" % (ok, ok2))
        print(dlg.text.get("1.0", "end")[-3000:])
        raise SystemExit(2)
    print("run 1 finished: ok=%s FIXED lines=%d" % (
        ok2, dlg.text.get("1.0", "end").count("FIXED")))
    pump(app, 0.4)
    dlg.destroy()

    # --- run 2: cancellation mid-make --------------------------------------
    # re-inject the missing-file breakage so run 2 needs two passes: pass 1
    # fails after streaming, the fixer regenerates, and pass 2 is long
    # enough to be cancelled deterministically mid-stream
    os.path.isfile(custom) and os.remove(custom)
    view.on_smart_build()
    pump(app, 0.3)
    dlg = find_dialog(app)
    assert dlg is not None
    reached2 = wait_for(app, dlg, "build pass 2", timeout=40)
    pump(app, 0.6)
    dlg._on_cancel_clicked()
    cancelled = wait_for(app, dlg, "Build cancelled", timeout=30)
    pump(app, 0.5)
    shot(app, "demo-11-smart-progress-cancel")
    assert reached2 and cancelled, "cancel did not reach the dialog"

    app.destroy()
    # restore the patched symbols for other scripts in the same process
    safety_view.smart_builder_service.run_smart_build = real_run
    smart_builder._locate_devkitarm = real_locate
    shutil.rmtree(tmp, ignore_errors=True)
    print("done")


if __name__ == "__main__":
    main()
