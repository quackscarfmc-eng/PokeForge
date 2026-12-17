#!/usr/bin/env python3
"""Child process for the Phase 0 hard-kill crash tests (§8 Phase 0 / §12).

Runs a multi-file transaction (two modified files + one created file + a
deferred database operation) and terminates the process ABRUPTLY —
os._exit(), no cleanup, no finally blocks, no atexit: the in-memory undo
data is lost exactly as with a SIGKILL — at the boundary named on the
command line. The parent test then reopens the database, runs recovery and
asserts the checkout + database match one complete committed or rolled-
back state.

Usage:  python3 crash_child.py <db> <checkout> <project_id> <boundary>
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TARGET_A = "include/constants/moves.h"
TARGET_B = "src/data/moves_info.h"
TARGET_C = "src/data/pokemon/species_info/created_by_crash.h"
DB_PROBE = "crash_probe"


def main() -> int:
    db_path, checkout, project_id, boundary = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    from pokeforge.db import Database
    from pokeforge.services import atomic_io, transactions

    db = Database(db_path)
    tx = transactions.Transaction(db, project_id, checkout,
                                  "crash test tx", category="test")
    tx.stage_write(TARGET_A,
                   atomic_io.read_text(os.path.join(checkout, TARGET_A)) + "// crash-a\n")
    tx.stage_write(TARGET_B,
                   atomic_io.read_text(os.path.join(checkout, TARGET_B)) + "// crash-b\n")
    tx.stage_write(TARGET_C, "created by crash child\n", required=False)
    tx.add_db_op(db.set_setting, DB_PROBE, "1")
    transactions.HARD_KILL_POINTS.add(boundary)
    tx.commit()          # never returns when the kill point fires
    return 0             # pragma: no cover — only reached for "committed"


if __name__ == "__main__":
    sys.exit(main())
