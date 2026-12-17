#!/usr/bin/env python3
# PF-105 — source conflict guard: a plan carries the SHA-256 of every target
# file at creation time; apply re-verifies and refuses when the source
# drifted (external editor / git / another apply), telling the user to
# re-plan. Includes the transaction-level external-edit conflict guard.

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import apply_engine, atomic_io, transactions
from fixture_builder import make_mini_checkout


class ConflictGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-conflict-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("ConflictTest",
                                               base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        transactions.FAIL_POINTS.clear()
        transactions.HARD_KILL_POINTS.clear()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _move(self, name="MOVE_PF_TEST", power=80):
        return apply_engine.build_plan(
            self.db, self.pid, "edit", "moves",
            data={"constantName": name, "name": name.title(),
                  "type": "TYPE_FIRE", "power": power, "pp": 10,
                  "accuracy": 100, "category": "DAMAGE_CATEGORY_SPECIAL",
                  "target": "TARGET_SELECTED", "priority": 0,
                  "critStage": 0, "flags": []})

    def test_plan_records_before_hashes(self):
        plan, plan_id = self._move()
        self.assertTrue(plan.before_hashes)
        stored = self.db.get_plan(plan_id)
        self.assertEqual(stored["before_hashes"],
                         {k: v for k, v in plan.before_hashes.items()})
        self.assertIn("include/constants/moves.h", stored["before_hashes"])
        self.assertIn("src/data/moves_info.h", stored["before_hashes"])

    def test_apply_succeeds_without_drift(self):
        _plan, plan_id = self._move()
        result = apply_engine.apply_plan(self.db, plan_id)
        self.assertTrue(result["ok"])
        self.assertTrue(result["files"])

    def test_external_edit_between_plan_and_apply_refused(self):
        _plan, plan_id = self._move()
        # an external tool (editor / git pull) edits a target after planning
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        with open(target, "a") as f:
            f.write("// external edit\n")
        with self.assertRaises(apply_engine.PlanConflictError) as cm:
            apply_engine.apply_plan(self.db, plan_id)
        self.assertIn("include/constants/moves.h", str(cm.exception))
        self.assertIn("changed after this plan was created", str(cm.exception))
        # the external edit itself is preserved (PokeForge never reverts it)
        self.assertIn("// external edit",
                      atomic_io.read_text(target))

    def test_replanning_after_drift_applies_cleanly(self):
        _plan, plan_id = self._move()
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        with open(target, "a") as f:
            f.write("// external edit\n")
        with self.assertRaises(apply_engine.PlanConflictError):
            apply_engine.apply_plan(self.db, plan_id)
        # the recovery path: re-plan (captures the new hashes) -> applies
        _plan2, plan_id2 = self._move()
        result = apply_engine.apply_plan(self.db, plan_id2)
        self.assertTrue(result["ok"])

    def test_transaction_refuses_target_edited_after_staging(self):
        """The transaction-level guard: a file changed between staging and
        commit is an external-edit conflict (Phase 0 requirement)."""
        target = os.path.join(self.checkout, "include", "constants", "battle.h")
        original = atomic_io.read_bytes(target)
        tx = transactions.Transaction(self.db, self.pid, self.checkout,
                                      "conflict tx", category="test")
        # arm a hook that simulates a concurrent external write between
        # staging and commit: the validator runs in VALIDATING, then we
        # mutate the file before PREPARED re-reads it
        def external_edit():
            if not getattr(external_edit, "done", False):
                external_edit.done = True
                with open(target, "a") as f:
                    f.write("// concurrent external write\n")
        tx.add_validator(external_edit, "simulate concurrent edit")
        tx.stage_write("include/constants/battle.h", "replaced content")
        with self.assertRaises(transactions.TransactionError) as cm:
            tx.commit()
        self.assertIn("changed outside PokeForge", str(cm.exception))
        # the file keeps the external edit; the transaction never ran
        self.assertIn("// concurrent external write",
                      atomic_io.read_text(target))
        self.assertNotEqual(atomic_io.read_bytes(target), original)

    def test_symlink_escape_rejected(self):
        outside = os.path.join(self.tmp, "outside.txt")
        with open(outside, "w") as f:
            f.write("outside")
        link = os.path.join(self.checkout, "link_to_outside.h")
        os.symlink(outside, link)
        tx = transactions.Transaction(self.db, self.pid, self.checkout,
                                      "escape tx", category="test")
        with self.assertRaises(transactions.TransactionError):
            tx.stage_write("link_to_outside.h", "nope")
        with open(outside) as f:
            self.assertEqual(f.read(), "outside", "the escape target is untouched")

    def test_absolute_and_dotdot_paths_rejected(self):
        tx = transactions.Transaction(self.db, self.pid, self.checkout,
                                      "path tx", category="test")
        for bad in ("/etc/passwd", "../../outside.h", "a/../../escape.h"):
            with self.assertRaises(transactions.TransactionError):
                tx.stage_write(bad, "x")

    def test_duplicate_targets_chain_deterministically(self):
        """Re-staging the same path chains: the journal keeps ONE operation
        whose before is the pre-transaction content (no ambiguity)."""
        target = "include/constants/battle.h"
        tx = transactions.Transaction(self.db, self.pid, self.checkout,
                                      "chain tx", category="test")
        tx.stage_write(target, "first")
        tx.stage_write(target, "second")
        self.assertEqual(len(tx.files), 1)
        self.assertEqual(tx.files[target].after, b"second")
        result = tx.commit()
        self.assertEqual(result["changed"], [target])
        self.assertEqual(atomic_io.read_text(
            os.path.join(self.checkout, target)), "second")


if __name__ == "__main__":
    unittest.main()
