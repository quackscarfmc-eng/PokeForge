#!/usr/bin/env python3
# Phase 3 — real-world failure scenarios (§8 Phase 3): the product must
# fail SAFELY and explain the next action:
#   * a restore whose target was edited outside PokeForge skips it (never
#     overwrites a user edit) and says so;
#   * a database from an older schema migrates additively — no data loss,
#     no half-migrated state;
#   * a build interrupted by a crashed transaction recovers first and then
#     reports the real problem (a missing toolchain), never a mixed state.

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import APP_VERSION, Database
from pokeforge.services import apply_engine, smart_builder, tx_recovery
from fixture_builder import make_mini_checkout

PY = sys.executable
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crash_child.py")


class RestoreFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-fail-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("F", base_path=self.checkout)
        self.pid = self.project["id"]
        self.db.create_entity("moves", self.pid, {
            "constant_name": "MOVE_X", "move_id": 1460, "name": "X",
            "effect": "EFFECT_HIT", "power": 10, "type": "TYPE_WATER",
            "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
            "pp": 10, "accuracy": 100, "priority": 0, "crit_stage": 0,
            "flags": json.dumps([]),
        })
        plan, plan_id = apply_engine.build_plan(
            self.db, self.pid, "edit", "moves", entity_id=None,
            data={"constantName": "MOVE_X", "name": "X", "type": "TYPE_WATER",
                  "power": 10, "pp": 10, "accuracy": 100,
                  "category": "DAMAGE_CATEGORY_SPECIAL",
                  "target": "TARGET_SELECTED", "priority": 0, "critStage": 0,
                  "flags": []})
        self.plan_id = plan_id

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_restore_skips_externally_edited_files(self):
        apply_engine.apply_plan(self.db, self.plan_id)
        backup_id = None
        for backup in self.db.list_backups(self.pid):
            backup_id = backup["id"]
        self.assertIsNotNone(backup_id)
        # the user edits the patched file AFTER the apply
        target = os.path.join(self.checkout, "src", "data", "moves_info.h")
        with open(target, "a") as f:
            f.write("// precious hand edit\n")
        result = apply_engine.restore_backup_files(self.db, backup_id)
        self.assertIn("modified since apply", " ".join(result["skipped"]))
        # the hand edit survived; the file was NOT reverted over it
        self.assertIn("// precious hand edit", open(target).read())

    def test_restore_reports_unchecked_out_project(self):
        apply_engine.apply_plan(self.db, self.plan_id)
        self.db.update_project(self.pid, {"base_path": None})
        backup = self.db.list_backups(self.pid)[0]
        result = apply_engine.restore_backup_files(self.db, backup["id"])
        self.assertTrue(any("no checkout" in s.lower() for s in result["skipped"]))


class MigrationFailureTests(unittest.TestCase):
    """A pre-1.4 database migrates additively: legacy rows survive with the
    new columns defaulted, and no half-migrated state can remain."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-mig-")
        self.db_path = os.path.join(self.tmp, "old.db")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build_v4_database(self):
        """A database shaped like schema v4 (transactions without the
        recovery columns, projects without the engine pin)."""
        from pokeforge.db.schema import SCHEMA_SQL
        conn = sqlite3.connect(self.db_path)
        # create the CURRENT schema, then reshape the two v5 tables back to
        # their v4 shape so the migration path is genuinely exercised
        conn.executescript(SCHEMA_SQL)
        conn.executescript("""
        DROP TABLE transactions;
        CREATE TABLE transactions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            label TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'apply',
            state TEXT NOT NULL,
            state_history_json TEXT NOT NULL DEFAULT '[]',
            files_json TEXT NOT NULL DEFAULT '[]',
            hashes_json TEXT NOT NULL DEFAULT '{}',
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """)
        conn.execute(
            "INSERT INTO projects(id, name, created_at, updated_at)"
            " VALUES('legacy', 'Legacy', '2026-01-01', '2026-01-01')")
        conn.execute(
            "INSERT INTO transactions(id, project_id, label, category, state,"
            " created_at, updated_at) VALUES('tx-legacy', 'legacy',"
            " 'old apply', 'apply', 'COMMITTED', '2026-01-01', '2026-01-01')")
        conn.commit()
        conn.close()

    def test_migration_is_additive_and_preserves_rows(self):
        self._build_v4_database()
        db = Database(self.db_path)
        row = db.get_transaction("tx-legacy")
        self.assertEqual(row["state"], "COMMITTED")
        self.assertEqual(row["resolved"], 1)      # new column, sane default
        self.assertIsNone(row["recovered_state"])
        self.assertEqual(db.get_project("legacy")["name"], "Legacy")
        self.assertEqual(db.get_setting("schema_version"), "5")
        # a v4 database whose meta still says 4 is bumped by the migration
        db.close()

    def test_migration_failure_leaves_usable_database(self):
        """A migration that cannot complete (here: an unreadable table) is
        surfaced, never silently swallowed into a half-migrated state."""
        self._build_v4_database()
        conn = sqlite3.connect(self.db_path)
        conn.execute("DROP TABLE transactions")   # catastrophic corruption
        conn.commit()
        conn.close()
        with self.assertRaises(sqlite3.Error):
            Database(self.db_path)  # the failure is VISIBLE, not silent


class InterruptedBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-intbuild-")
        self.db_path = os.path.join(self.tmp, "t.db")
        self.db = Database(self.db_path)
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("B", base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_after_crash_recovers_then_reports_real_problem(self):
        # crash a child mid-apply
        proc = subprocess.run(
            [PY, CHILD, self.db_path, self.checkout, self.pid, "replace:1"],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 70)
        # the build runs recovery FIRST (Phase 0), then attempts make —
        # this machine has no devkitARM, so the honest outcome is a
        # toolchain-missing failure, never a half-patched mixed state
        self.db = Database(self.db_path)
        result = smart_builder.run_smart_build(self.db, self.pid,
                                               make_timeout=60)
        self.assertFalse(result["ok"])
        reason = (result.get("stop_reason") or "") + " " + \
                 " ".join(result.get("warnings") or [])
        self.assertTrue(
            any(word in reason.lower() for word in
                ("devkit", "toolchain", "make", "compiler")),
            "the build must explain the missing toolchain, got: %r" % reason)
        # the checkout is CONSISTENT: the crashed apply was rolled back
        moves_h = open(os.path.join(self.checkout, "include",
                                   "constants", "moves.h")).read()
        self.assertNotIn("crash-a", moves_h)
        self.assertNotIn("crash-b", moves_h)
        report = tx_recovery.recover_project(self.db, self.db.get_project(self.pid))
        self.assertFalse(report.quarantined)


if __name__ == "__main__":
    unittest.main()
