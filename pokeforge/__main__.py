# Allow `python3 -m pokeforge` and console-script entry points.

import sys


def main() -> int:
    try:
        import tkinter
    except ImportError:
        print("PokéForge needs Python's Tkinter to draw its UI.",
              "Install python3-tk (Debian/Ubuntu: sudo apt install python3-tk).",
              sep="\n", file=sys.stderr)
        return 1

    from .db import Database
    from .ui.app import PokeForgeApp

    db = Database()
    app = PokeForgeApp(db=db)
    app.mainloop()
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
