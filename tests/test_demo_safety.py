#!/usr/bin/env python3
# PF-107 — demo script safety: portable defaults, and a pre-existing
# database is NEVER deleted unless --reset is passed explicitly.

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fixture_builder import make_mini_checkout

PY = sys.executable
DEMO = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "scripts", "build_demo.py")


class DemoSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-demo-")
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "base"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args):
        return subprocess.run([PY, DEMO, *args], capture_output=True,
                              text=True, timeout=120)

    def test_defaults_are_portable_not_machine_specific(self):
        proc = self._run("--help")
        self.assertEqual(proc.returncode, 0)
        # the default workspace is a temp dir, not a hard-coded machine path
        self.assertIn("pokeforge-demo", proc.stdout)
        with open(DEMO) as f:
            source = f.read()
        self.assertNotIn("/home/", source,
                         "the demo script must not hard-code machine paths")
        self.assertIn("tempfile.gettempdir()", source)

    def test_existing_database_is_preserved_without_reset(self):
        db = os.path.join(self.tmp, "existing.db")
        with open(db, "w") as f:
            f.write("precious user data")
        proc = self._run("--db", db, "--base", self.checkout,
                         "--workspace", self.tmp)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn("REFUSING", proc.stdout)
        self.assertIn("--reset", proc.stdout)
        # the file is byte-identical: nothing was deleted or truncated
        with open(db) as f:
            self.assertEqual(f.read(), "precious user data")

    def test_reset_overwrites_explicitly(self):
        db = os.path.join(self.tmp, "demo.db")
        os.makedirs(os.path.join(self.tmp, "x"), exist_ok=True)
        with open(db, "w") as f:
            f.write("old demo data")
        proc = self._run("--db", db, "--base", self.checkout,
                         "--workspace", self.tmp, "--reset", "--no-make")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(removing)", proc.stdout)
        self.assertIn("applied", proc.stdout)
        # a fresh demo database replaced the old one (it is a SQLite file)
        with open(db, "rb") as f:
            self.assertEqual(f.read(15), b"SQLite format 3")

    def test_paths_are_printed_before_modification(self):
        proc = self._run("--base", self.checkout, "--workspace", self.tmp,
                         "--reset", "--no-make")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        # every path is printed BEFORE anything is modified: the config
        # block appears before the apply phase starts
        self.assertIn("== demo configuration ==", proc.stdout)
        config_pos = proc.stdout.index("== demo configuration ==")
        apply_pos = proc.stdout.index("== applying content")
        self.assertLess(config_pos, apply_pos)
        self.assertIn("database:  %s" % os.path.join(self.tmp, "demo.db"),
                      proc.stdout)
        self.assertIn("checkout:  %s" % self.checkout, proc.stdout)

    def test_missing_checkout_explains_next_step(self):
        proc = self._run("--base", os.path.join(self.tmp, "nowhere"),
                         "--workspace", self.tmp, "--no-make")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no expansion checkout", proc.stdout)
        self.assertIn("git clone", proc.stdout)


if __name__ == "__main__":
    unittest.main()
