#!/usr/bin/env python3
"""Screenshots for the toolchain setup feature (startup prompt + setup
window). Runs under Xvfb with POKEFORGE_NO_SCAN=1 so the doctor reports a
fresh, toolchain-less machine - exactly what a new user sees.

Usage: DISPLAY=:99 python3 scripts/toolchain_screens.py [out_dir]
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/pokeforge-screens"
os.makedirs(OUT, exist_ok=True)
os.environ.setdefault("POKEFORGE_DB", tempfile.mktemp(prefix="pf-shots-"))
os.environ["POKEFORGE_NO_SCAN"] = "1"           # pretend: no devkitPro anywhere
os.environ.pop("POKEFORGE_DEVKITPRO", None)
os.environ.pop("POKEFORGE_LOG_DIR", None)

from pokeforge.db import Database                                      # noqa: E402
from pokeforge.seed import seed_demo_project                           # noqa: E402
from pokeforge.services import applog                                  # noqa: E402
from pokeforge.services import toolchain as doctor                     # noqa: E402
from pokeforge.ui.app import PokeForgeApp                              # noqa: E402
from pokeforge.ui.toolchain_setup import (ToolchainSetupPrompt,         # noqa: E402
                                          ToolchainSetupWindow)

applog.setup()
db = Database()
if not db.list_projects():
    seed_demo_project(db)                     # avoid the blocking seed dialog
db.set_setting("toolchain_setup_dismissed", "1")   # we show our own prompt
app = PokeForgeApp(db=db)


def shot(name):
    app.update()
    time.sleep(0.15)
    app.update()
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        path = os.path.join(OUT, name + ".png")
        img.save(path)
        print("  screenshot:", path)
    except Exception as e:
        print("  screenshot failed:", e)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.02)


pump(0.6)

# 1. startup prompt (what a fresh machine sees after ~1 s)
report = doctor.detect(db=db, refresh=True)
doctor.save_report(db, report)
prompt = ToolchainSetupPrompt(app, report)
app.update()
shot("demo-14-toolchain-prompt")
prompt.destroy()
pump(0.2)

# 2. setup window: OS detection, component checklist, install plan, console
win = ToolchainSetupWindow.open(app)
end = time.time() + 20
while time.time() < end and not win._step_rows:
    app.update()
    time.sleep(0.02)
pump(0.5)
shot("demo-15-toolchain-setup")

win.destroy()
app.destroy()
print("done")
