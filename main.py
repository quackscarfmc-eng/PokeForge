#!/usr/bin/env python3
# PokeForge — entry point
# Native desktop port of quackscarfmc-eng/PokeForge (Next.js web app)
# for editing custom Pokémon content in pokeemerald-expansion.
#
# Run from source:   python3 main.py
# Nuitka build:      ./build-linux.sh

import sys


def main() -> int:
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
