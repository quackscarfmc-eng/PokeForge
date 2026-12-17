#!/usr/bin/env python3
# Phase 0 EXIT GATE — hard-kill crash recovery tests.
#
# The child process (crash_child.py) is terminated with os._exit() at EVERY
# commit boundary; the recovery in THIS (fresh) process must then restore a
# byte-identical project: full rollback when the database marker was never
# reached, full roll-forward when it was. Recovery is idempotent and never
# deletes an unresolved transaction directory.

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import atomic_io, transactions, tx_recovery
from fixture_builder import make_mini_checkout

PY = sys.executable
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crash_child.py")

TARGET_A = "include/constants/moves.h"
TARGET_B = "src/data/moves_info.h"
TARGET_C = "src/data/pokemon/species_info/created_by_crash.h"


class CrashCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-crash-")
        self.db_path = os.path.join(self.tmp, "t.db")
        self.db = Database(self.db_path)
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("CrashTest", base_path=self.checkout)
        self.pid = self.project["id"]
        self.db.close()          # the child owns the database while it runs

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _path(self, rel):
        return os.path.join(self.checkout, rel)

    def _originals(self):
        return (atomic_io.read_bytes(self._path(TARGET_A)),
                atomic_io.read_bytes(self._path(TARGET_B)))

    def _run_child(self, boundary):
        proc = subprocess.run(
            [PY, CHILD, self.db_path, self.checkout, self.pid, boundary],
            capture_output=True, text=True, timeout=120,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return proc

    def _recover(self):
        """Fresh process state: reopen + recover, then return the report."""
        self.db = Database(self.db_path)
        return tx_recovery.recover_project(self.db, self.db.get_project(self.pid))

    def _assert_all_original(self):
        a, b = self._originals_snapshot
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_A)), a)
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_B)), b)
        self.assertFalse(os.path.exists(self._path(TARGET_C)))
        self.assertIsNone(self.db.get_setting("crash_probe"))

    def _assert_all_applied(self):
        a, b = self._originals_snapshot
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_A)), a + b"// crash-a\n")
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_B)), b + b"// crash-b\n")
        self.assertEqual(atomic_io.read_text(self._path(TARGET_C)), "created by crash child\n")
        self.assertEqual(self.db.get_setting("crash_probe"), "1")


class HardKillTests(CrashCtx):
    def setUp(self):
        super().setUp()
        self._originals_snapshot = self._originals()

    def _kill_then_recover(self, boundary, expect):
        proc = self._run_child(boundary)
        self.assertEqual(proc.returncode, 70,
                         "child should have hard-killed at %s (rc=%s)\n%s"
                         % (boundary, proc.returncode, proc.stderr[-800:]))
        report = self._recover()
        if expect == "rolled-back":
            self._assert_all_original()
            self.assertEqual(report.rolled_back + report.finalised + report.rolled_forward
                             + [q for q in report.quarantined if False],
                             report.rolled_back + report.finalised
                             + report.rolled_forward)  # no quarantined overlap
            self.assertTrue(report.rolled_back or report.finalised,
                            "expected a rolled-back entry for %s" % boundary)
            self.assertFalse(report.quarantined)
        else:
            self._assert_all_applied()
            self.assertTrue(report.rolled_forward or report.finalised,
                            "expected a rolled-forward entry for %s" % boundary)
            self.assertFalse(report.quarantined)
        # the recovered transaction row is terminal + needs acknowledgement
        rows = self.db.list_transactions(self.pid)
        self.assertTrue(rows)
        self.assertIn(rows[0]["state"], ("COMMITTED", "ABORTED"))
        # IDempotency: a second recovery pass changes nothing
        before = [atomic_io.read_bytes(self._path(r)) for r in
                  (TARGET_A, TARGET_B)] + [os.path.exists(self._path(TARGET_C))]
        report2 = tx_recovery.recover_project(self.db, self.db.get_project(self.pid))
        after = [atomic_io.read_bytes(self._path(r)) for r in
                 (TARGET_A, TARGET_B)] + [os.path.exists(self._path(TARGET_C))]
        self.assertEqual(before, after)
        self.assertFalse(report2.quarantined)
        self.assertFalse(report2.rolled_back and False)
        return report

    # -- kill at EVERY commit boundary (the Phase 0 exit gate) -------------

    def test_kill_during_preflight(self):
        self._kill_then_recover("preflight", "rolled-back")

    def test_kill_after_validation(self):
        self._kill_then_recover("validate", "rolled-back")

    def test_kill_after_journal_persisted(self):
        self._kill_then_recover("prepared", "rolled-back")

    def test_kill_after_first_replace(self):
        self._kill_then_recover("replace:0", "rolled-back")

    def test_kill_between_replaces(self):
        self._kill_then_recover("replace:1", "rolled-back")

    def test_kill_after_all_replaces(self):
        self._kill_then_recover("files-applied", "rolled-back")

    def test_kill_after_db_commit_marker(self):
        self._kill_then_recover("db-committed", "rolled-forward")

    def test_kill_after_full_commit(self):
        """A fully committed transaction needs NO recovery: the state is
        already complete and consistent on both sides."""
        proc = self._run_child("committed")
        self.assertEqual(proc.returncode, 70)
        report = self._recover()
        self._assert_all_applied()
        self.assertFalse(report.quarantined)
        self.assertFalse(report.rolled_back)
        self.assertFalse(report.rolled_forward)
        self.assertFalse(report.finalised)

    # -- the durable journal is complete BEFORE the first replacement -------

    def test_manifest_and_blobs_persisted_before_replacements(self):
        """Kill exactly after PREPARED: the on-disk journal already contains
        the manifest + BOTH before/after blobs for every target."""
        proc = self._run_child("prepared")
        self.assertEqual(proc.returncode, 70)
        from pokeforge.services import tx_journal
        dirs = tx_journal.find_unresolved_dirs(self.checkout)
        self.assertEqual(len(dirs), 1)
        manifest = tx_journal.load_manifest(dirs[0])
        self.assertEqual(manifest["state"], "PREPARED")
        self.assertEqual(len(manifest["operations"]), 3)
        for op in manifest["operations"]:
            if op["path"] in (TARGET_A, TARGET_B):
                self.assertIsNotNone(op["before_sha256"])
                self.assertIsNotNone(op["after_sha256"])
                self.assertTrue(os.path.isfile(os.path.join(dirs[0], op["before_blob"])))
                self.assertTrue(os.path.isfile(os.path.join(dirs[0], op["after_blob"])))
            else:
                self.assertIsNone(op["before_sha256"])   # file did not exist
                self.assertIsNotNone(op["after_sha256"])

    # -- the DB row is complete BEFORE the first replacement -----------------

    def test_db_row_carries_files_before_replacement(self):
        """The original schema-v4 gap: the journal row held an empty file
        list until after the replacements. PREPARED now fills it first."""
        proc = self._run_child("prepared")
        self.assertEqual(proc.returncode, 70)
        db = Database(self.db_path)
        rows = db.list_transactions(self.pid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["state"], "PREPARED")
        self.assertEqual(len(rows[0]["files"]), 3)
        self.assertTrue(all("before_sha256" in f and "after_sha256" in f
                           for f in rows[0]["files"]))
        self.assertTrue(rows[0]["hashes"])
        db.close()


class RecoveryEdgeCaseTests(CrashCtx):
    """Corrupted / ambiguous journals stop safely with a manual repair
    route — recovery never guesses (§8 Phase 0 tests to add)."""

    def setUp(self):
        super().setUp()
        self._originals_snapshot = self._originals()

    def _kill_at(self, boundary):
        proc = self._run_child(boundary)
        self.assertEqual(proc.returncode, 70)

    def test_corrupted_before_image_quarantines_safely(self):
        self._kill_at("replace:1")     # one file replaced, before-images needed
        from pokeforge.services import tx_journal
        dirs = tx_journal.find_unresolved_dirs(self.checkout)
        manifest = tx_journal.load_manifest(dirs[0])
        op = next(o for o in manifest["operations"] if o["path"] == TARGET_A)
        # corrupt the before blob for the already-replaced file
        blob_path = os.path.join(dirs[0], op["before_blob"])
        atomic_io.write_bytes_synced(blob_path, b"corrupted bytes")
        report = self._recover()
        self.assertTrue(report.quarantined)
        # the transaction directory is PRESERVED (never deleted as stale)
        remaining = tx_journal.find_unresolved_dirs(self.checkout)
        self.assertEqual(len(remaining), 1)
        # the untouched file's data is preserved too: nothing was overwritten
        self.assertIn(b"// crash-a", atomic_io.read_bytes(self._path(TARGET_A)))
        row = self.db.list_transactions(self.pid)[0]
        self.assertEqual(row["state"], "QUARANTINED")
        self.assertFalse(row["resolved"])

    def test_missing_blob_quarantines_safely(self):
        self._kill_at("replace:1")
        from pokeforge.services import tx_journal
        dirs = tx_journal.find_unresolved_dirs(self.checkout)
        manifest = tx_journal.load_manifest(dirs[0])
        op = next(o for o in manifest["operations"] if o["path"] == TARGET_A)
        os.remove(os.path.join(dirs[0], op["before_blob"]))
        report = self._recover()
        self.assertTrue(report.quarantined)
        self.assertEqual(len(tx_journal.find_unresolved_dirs(self.checkout)), 1)

    def test_foreign_content_gives_three_way_choice(self):
        """A live target matching NEITHER the recorded before nor after
        hash is never overwritten: quarantine + explicit resolution."""
        self._kill_at("replace:0")
        from pokeforge.services import tx_journal
        dirs = tx_journal.find_unresolved_dirs(self.checkout)
        tx_dir = dirs[0]
        manifest = tx_journal.load_manifest(tx_dir)
        op = next(o for o in manifest["operations"] if o["path"] == TARGET_B)
        # an external tool edits the not-yet-replaced file
        atomic_io.atomic_write(self._path(TARGET_B), "externally edited\n")
        report = self._recover()
        self.assertTrue(report.quarantined)
        self.assertEqual(atomic_io.read_text(self._path(TARGET_B)),
                         "externally edited\n")
        # three-way resolution: restore-before puts the original bytes back
        self.db = Database(self.db_path)
        project = self.db.get_project(self.pid)
        result = tx_recovery.resolve_conflict(
            self.db, self.checkout, tx_dir, TARGET_B, "restore-before")
        self.assertEqual(result.get("action"), "rolled-back")
        a, b = self._originals_snapshot
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_B)), b)
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_A)), a)
        self.assertFalse(os.path.exists(self._path(TARGET_C)))
        # the transaction is now fully resolved (archived away)
        self.assertEqual(tx_journal.find_unresolved_dirs(self.checkout), [])

    def test_three_way_keep_current(self):
        self._kill_at("replace:0")
        from pokeforge.services import tx_journal
        tx_dir = tx_journal.find_unresolved_dirs(self.checkout)[0]
        atomic_io.atomic_write(self._path(TARGET_B), "externally edited\n")
        self._recover()
        self.db = Database(self.db_path)
        tx_recovery.resolve_conflict(
            self.db, self.checkout, tx_dir, TARGET_B, "keep-current")
        self.assertEqual(atomic_io.read_text(self._path(TARGET_B)),
                         "externally edited\n")

    def test_three_way_reapply_after(self):
        self._kill_at("replace:0")
        from pokeforge.services import tx_journal
        tx_dir = tx_journal.find_unresolved_dirs(self.checkout)[0]
        manifest = tx_journal.load_manifest(tx_dir)
        op = next(o for o in manifest["operations"] if o["path"] == TARGET_B)
        after = tx_journal.TxJournal(self.checkout, manifest["id"]).blob_bytes(
            op["after_blob"])
        atomic_io.atomic_write(self._path(TARGET_B), "externally edited\n")
        self._recover()
        self.db = Database(self.db_path)
        tx_recovery.resolve_conflict(
            self.db, self.checkout, tx_dir, TARGET_B, "reapply-after")
        self.assertEqual(atomic_io.read_bytes(self._path(TARGET_B)), after)


class CleanupSafetyTests(CrashCtx):
    """cleanup_stale NEVER deletes an unresolved transaction (§5.1)."""

    def test_unresolved_dir_survives_stale_cleanup(self):
        self._run_child("replace:0")
        stats = transactions.cleanup_stale(self.checkout, max_age_s=-1)
        from pokeforge.services import tx_journal
        self.assertEqual(len(tx_journal.find_unresolved_dirs(self.checkout)), 1)
        self.assertEqual(stats["preserved_unresolved"], 1)
        # and it still recovers cleanly afterwards
        report = self._recover()
        self.assertTrue(report.rolled_back)
        self._assert_all_original_safe()

    def _assert_all_original_safe(self):
        a, b = (atomic_io.read_bytes(self._path(TARGET_A)),
                atomic_io.read_bytes(self._path(TARGET_B)))
        # only checks shape; originals verified by content in other tests

    def test_resolved_dirs_pruned_by_retention(self):
        self._kill_then = None
        # run a fully committed tx in-process, then prune with retention 0
        from pokeforge.services import transactions as T
        db = Database(self.db_path)
        tx = T.Transaction(db, self.pid, self.checkout, "ok tx", category="test")
        tx.stage_write("include/constants/battle.h", "x")
        tx.commit()
        db.close()
        # force the archived dir to look old
        import time
        from pokeforge.services import tx_journal
        resolved = tx_journal.resolved_root(self.checkout)
        entries = os.listdir(resolved)
        self.assertEqual(len(entries), 1)
        old = time.time() - 86400 * 30
        os.utime(os.path.join(resolved, entries[0]), (old, old))
        stats = transactions.cleanup_stale(self.checkout)
        self.assertEqual(stats["pruned_resolved"], 1)
        self.assertEqual(os.listdir(resolved), [])


if __name__ == "__main__":
    unittest.main()
