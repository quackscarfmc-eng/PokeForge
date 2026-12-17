#!/usr/bin/env python3
# PF-101 — engine pinning: every project records an immutable engine lock
# (commit SHA, submodule SHAs, profile, generator version, anchor
# fingerprint); upstream drift is detected, never silently accepted.

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import engine_lock
from fixture_builder import make_mini_checkout


class EngineLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-pin-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        # make the fixture a real git repository so SHA pinning is exercised
        subprocess.run(["git", "init", "-q"], cwd=self.checkout, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=self.checkout, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.checkout, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.checkout, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.checkout, check=True)
        self.project = self.db.create_project("PinTest", base_path=self.checkout)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _project(self):
        return self.db.get_project(self.project["id"])

    def test_project_creation_pins_the_engine(self):
        lock = engine_lock.get_lock(self._project())
        self.assertIsNotNone(lock, "project creation must record an engine lock")
        self.assertEqual(lock["schema"], engine_lock.LOCK_SCHEMA)
        self.assertEqual(lock["profile_id"], "expansion-master-2026-12")
        self.assertRegex(lock["commit_sha"] or "", r"^[0-9a-f]{40}$")
        self.assertEqual(lock["submodules"], {})
        self.assertTrue(lock["anchor_fingerprint"])
        self.assertEqual(len(lock["anchor_hashes"]),
                         len(engine_lock.anchor_files()))
        self.assertIn("generator_version", lock)

    def test_no_drift_when_unchanged(self):
        drift = engine_lock.check_drift(self.db, self._project())
        self.assertTrue(drift["ok"])
        self.assertEqual(drift["changed"], [])
        self.assertTrue(drift["pinned"])

    def test_anchor_edit_is_detected_as_drift(self):
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        with open(target, "a") as f:
            f.write("// external edit\n")
        drift = engine_lock.check_drift(self.db, self._project())
        self.assertFalse(drift["ok"])
        self.assertIn("include/constants/moves.h", drift["changed"])

    def test_known_transition_clears_drift(self):
        """PokeForge's own verified writes (applies/restores) must not be
        reported as EXTERNAL drift forever: the pin learns the new state."""
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        with open(target, "a") as f:
            f.write("// pokeforge-managed block\n")
        self.assertFalse(engine_lock.check_drift(self.db, self._project())["ok"])
        engine_lock.refresh_anchors(self.db, self._project(),
                                    reason="test apply")
        drift = engine_lock.check_drift(self.db, self._project())
        self.assertTrue(drift["ok"])
        self.assertEqual(drift["changed"], [])
        # ...but an edit AFTER the known transition still drifts
        with open(target, "a") as f:
            f.write("// external edit\n")
        drift = engine_lock.check_drift(self.db, self._project())
        self.assertFalse(drift["ok"])
        self.assertIn("include/constants/moves.h", drift["changed"])
        # refresh_anchors on an unpinned project is a no-op, never an error
        raw = self.db.create_project("Legacy")
        engine_lock.refresh_anchors(
            self.db, self.db.get_project(raw["id"]), reason="test")

    def test_unpinned_project_reports_not_pinned(self):
        # pre-PF-101 databases have projects without a pin; a base path set
        # through update_project (legacy flow) does not auto-pin
        raw = self.db.create_project("Legacy")
        self.db.update_project(raw["id"], {"base_path": self.checkout})
        drift = engine_lock.check_drift(self.db, self.db.get_project(raw["id"]))
        self.assertTrue(drift["ok"])
        self.assertFalse(drift["pinned"])

    def test_migration_is_explicit_with_diff(self):
        # simulate an upstream change on a second checkout
        upstream = make_mini_checkout(os.path.join(self.tmp, "upstream"))
        subprocess.run(["git", "init", "-q"], cwd=upstream, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=upstream, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=upstream, check=True)
        subprocess.run(["git", "add", "-A"], cwd=upstream, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=upstream, check=True)
        with open(os.path.join(upstream, "include", "constants", "moves.h"), "a") as f:
            f.write("// upstream feature\n")
        subprocess.run(["git", "add", "-A"], cwd=upstream, check=True)
        subprocess.run(["git", "commit", "-qm", "upstream change"], cwd=upstream, check=True)

        plan = engine_lock.plan_migration(self.db, self._project(), upstream)
        self.assertTrue(plan["requires_backup"])
        self.assertTrue(any(c["what"] == "commit" for c in plan["changes"]))
        self.assertTrue(any(c["what"] == "anchor file"
                            for c in plan["changes"]))
        # committing the migration requires an explicit call: the project is
        # first REBOUND to the new checkout, then re-pinned
        self.db.update_project(self.project["id"], {"base_path": upstream})
        engine_lock.commit_migration(self.db, self.project["id"], upstream)
        # the pin now describes the upstream checkout: no drift
        self.assertTrue(engine_lock.check_drift(self.db, self._project())["ok"])
        # ...and editing an anchor on it drifts again
        with open(os.path.join(upstream, "include", "constants", "items.h"), "a") as f:
            f.write("// touch\n")
        self.assertFalse(engine_lock.check_drift(self.db, self._project())["ok"])

    def test_fingerprint_is_deterministic_and_sensitive(self):
        fp1 = engine_lock.fingerprint_checkout(self.checkout)
        fp2 = engine_lock.fingerprint_checkout(self.checkout)
        self.assertEqual(fp1, fp2)
        with open(os.path.join(self.checkout, "include", "constants", "items.h"),
                  "a") as f:
            f.write("// touch\n")
        self.assertNotEqual(fp1, engine_lock.fingerprint_checkout(self.checkout))


if __name__ == "__main__":
    unittest.main()
