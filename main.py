#!/usr/bin/env python3
# PokeForge — entry point
# Native desktop port of quackscarfmc-eng/PokeForge (Next.js web app)
# for editing custom Pokémon content in pokeemerald-expansion.
#
# Run from source:   python3 main.py
# Nuitka build:      ./build-linux.sh

import sys


def main() -> int:
    # error-log system FIRST: everything after this line (DB open, UI
    # construction, builds) is captured into the rotating app log
    from pokeforge.services import applog
    log_path = applog.setup()
    applog.install_excepthooks()
    applog.logger().info("PokeForge starting (log: %s)", log_path)

    try:
        import tkinter
    except ImportError:
        print("PokéForge needs Python's Tkinter to draw its UI.",
              "Install python3-tk (Debian/Ubuntu: sudo apt install python3-tk).",
              sep="\n", file=sys.stderr)
        return 1

    from pokeforge.db import Database
    from pokeforge.ui.app import PokeForgeApp

    db = Database()
    app = PokeForgeApp(db=db)
    app.mainloop()
    db.close()
    applog.logger().info("PokeForge closed cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
