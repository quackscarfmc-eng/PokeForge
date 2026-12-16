#!/usr/bin/env python3
# PF-001/002/003/010 — transaction manager: atomic writes, staging,
# validation, rollback on injected failure at EVERY phase, DB atomicity.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import atomic_io, transactions
from fixture_builder import make_mini_checkout


class TxCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-tx-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("TxTest", base_path=self.checkout)

    def tearDown(self):
        transactions.FAIL_POINTS.clear()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _path(self, rel):
        return os.path.join(self.checkout, rel)

    def _tx(self):
        return transactions.Transaction(self.db, self.project["id"],
                                        self.checkout, "test tx",
                                        category="test")

    # -- happy path -----------------------------------------------------------

    def test_commit_writes_and_journals(self):
        tx = self._tx()
        tx.stage_write("include/constants/battle.h", "new content")
        tx.add_db_op(self.db.set_setting, "tx_probe", "1")
        result = tx.commit()
        self.assertEqual(result["state"], "COMMITTED")
        self.assertEqual(atomic_io.read_text(self._path("include/constants/battle.h")),
                         "new content")
        self.assertEqual(self.db.get_setting("tx_probe"), "1")
        rows = self.db.list_transactions(self.project["id"])
        self.assertEqual(rows[0]["state"], "COMMITTED")
        states = [s[0] for s in rows[0]["state_history"]]
        self.assertIn("PREPARING", states)
        self.assertIn("VALIDATING", states)
        self.assertIn("COMMITTING", states)
        self.assertIn("COMMITTED", states)

    def test_atomic_write_leaves_no_temp_files(self):
        atomic_io.atomic_write(self._path("a.txt"), "hello")
        leftovers = [n for n in os.listdir(self.checkout)
                     if n.startswith(".pf-")]
        self.assertEqual(leftovers, [])
        self.assertEqual(atomic_io.read_text(self._path("a.txt")), "hello")

    def test_unchanged_staging_is_idempotent(self):
        before = atomic_io.read_text(self._path("include/constants/moves.h"))
        tx = self._tx()
        self.assertFalse(tx.stage_write("include/constants/moves.h", before))
        result = tx.commit()
        self.assertEqual(result["files"], [])

    # -- preflight + validation failures touch NOTHING -----------------------

    def test_missing_required_file_is_fatal(self):
        os.remove(self._path("include/constants/items.h"))
        tx = self._tx()
        with self.assertRaises(transactions.PreflightError):
            tx.stage_write("include/constants/items.h", "x")
        self.assertEqual(tx.state, "PREPARING")  # nothing happened yet

    def test_validation_failure_aborts_before_any_write(self):
        original = atomic_io.read_text(self._path("src/data/types_info.h"))

        def bad_validator():
            raise ValueError("synthetic validation failure")

        tx = self._tx()
        tx.stage_write("src/data/types_info.h", original + "// touch\n")
        tx.add_validator(bad_validator, "synthetic")
        with self.assertRaises(transactions.TransactionError):
            tx.commit()
        # the file was never touched
        self.assertEqual(atomic_io.read_text(self._path("src/data/types_info.h")),
                         original)
        rows = self.db.list_transactions(self.project["id"])
        self.assertEqual(rows[0]["state"], "ABORTED")
        self.assertIn("synthetic validation failure", rows[0]["error"] or "")

    # -- failure injection at every phase (PF-010) -----------------------------

    def _inject_at(self, point):
        original = atomic_io.read_text(self._path("src/data/moves_info.h"))
        original2 = atomic_io.read_text(self._path("include/constants/moves.h"))
        tx = self._tx()
        tx.stage_write("src/data/moves_info.h", original + "// x\n")
        tx.stage_write("include/constants/moves.h", original2 + "// y\n")
        tx.add_db_op(self.db.set_setting, "probe_db_op", "done")
        transactions.FAIL_POINTS.add(point)
        with self.assertRaises(transactions.TransactionError):
            tx.commit()
        # EVERY file is back to its original content
        self.assertEqual(atomic_io.read_text(self._path("src/data/moves_info.h")),
                         original)
        self.assertEqual(atomic_io.read_text(self._path("include/constants/moves.h")),
                         original2)
        # no DB op survived
        self.assertIsNone(self.db.get_setting("probe_db_op"))
        # and the journal tells the story
        rows = self.db.list_transactions(self.project["id"])
        self.assertEqual(rows[0]["state"], "ABORTED")
        self.assertIn("injected failure", rows[0]["error"] or "")

    def test_inject_before_first_replace(self):
        self._inject_at("replace:0")

    def test_inject_between_replaces(self):
        self._inject_at("replace:1")

    def test_inject_after_all_replaces(self):
        self._inject_at("replace-done")

    def test_inject_during_db_ops(self):
        self._inject_at("db-ops:begin")

    def test_created_file_rolled_back_on_failure(self):
        original = atomic_io.read_text(self._path("src/data/moves_info.h"))
        tx = self._tx()
        created = "src/data/pokemon/species_info/created_by_tx.h"
        tx.stage_write(created, "brand new", required=False)
        tx.stage_write("src/data/moves_info.h", original + "// x\n")
        transactions.FAIL_POINTS.add("replace:1")
        with self.assertRaises(transactions.TransactionError):
            tx.commit()
        self.assertFalse(os.path.exists(self._path(created)))
        self.assertEqual(atomic_io.read_text(self._path("src/data/moves_info.h")),
                         original)

    def test_delete_rolled_back_on_failure(self):
        victim = "include/constants/battle.h"
        original = atomic_io.read_text(self._path(victim))
        tx = self._tx()
        tx.stage_delete(victim)
        transactions.FAIL_POINTS.add("replace-done")
        with self.assertRaises(transactions.TransactionError):
            tx.commit()
        self.assertEqual(atomic_io.read_text(self._path(victim)), original)

    # -- DB atomicity -----------------------------------------------------------

    def test_db_ops_are_atomic(self):
        tx = self._tx()
        tx.stage_write("include/constants/battle.h", "x")

        def failing_op():
            self.db.set_setting("op1", "done")
            self.db.set_setting("op2", "done")
            raise RuntimeError("db op exploded")

        tx.add_db_op(failing_op)
        with self.assertRaises(transactions.TransactionError):
            tx.commit()
        # neither op survived: the whole phase rolled back
        self.assertIsNone(self.db.get_setting("op1"))
        self.assertIsNone(self.db.get_setting("op2"))
        # the staged file write rolled back too
        self.assertFalse(atomic_io.read_text(
            self._path("include/constants/battle.h")).startswith("x"))


if __name__ == "__main__":
    unittest.main()
