# Allow `python3 -m pokeforge` and console-script entry points.
# With arguments, the CLI runs (PF-110); with none, the desktop GUI.

import sys


def main() -> int:
    if len(sys.argv) > 1:
        from .cli import main as cli_main
        return cli_main()

    try:
        import tkinter
    except ImportError:
        print("PokéForge needs Python's Tkinter to draw its UI.",
              "Install python3-tk (Debian/Ubuntu: sudo apt install python3-tk).",
              sep="\n", file=sys.stderr)
        return 1

    from .db import Database
    from .ui.app import PokeForgeApp

    try:
        db = Database()
        app = PokeForgeApp(db=db)
    except tkinter.TclError as e:
        print("PokéForge could not open a display (%s)." % e, file=sys.stderr)
        if not __import__("os").environ.get("DISPLAY"):
            print("No $DISPLAY is set. Start the app from a desktop session,",
                  "or run the CLI instead:  pokeforge --help", sep="\n",
                  file=sys.stderr)
        return 1
    app.mainloop()
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
