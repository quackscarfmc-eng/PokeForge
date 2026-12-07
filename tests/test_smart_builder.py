#!/usr/bin/env python3
# Smart builder tests: the diagnose -> fix -> rebuild loop.
# Run: python3 tests/test_smart_builder.py  (no GUI required)

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from test_logic import make_mini_checkout  # noqa: E402
from pokeforge.db import Database, row_to_camel  # noqa: E402
from pokeforge.seed import seed_demo_project  # noqa: E402
from pokeforge.services import apply_engine  # noqa: E402
from pokeforge.services import smart_builder  # noqa: E402


FAKE_MAKE = r'''
"""Fake `make` for smart-builder tests.

Simulates a staged broken build against a mini expansion checkout:
  stage 1 - generated species file missing        -> fatal error
  stage 2 - species constant collides upstream    -> redefinition of enumerator
  stage 3 - species references unknown ability    -> 'X' undeclared
  stage 4 - everything repaired                   -> success, writes a .gba

Usage: python3 fake_make.py <base_path>
"""
import os
import sys

base = sys.argv[1]
species_h = os.path.join(base, "include/constants/species.h")
custom_h = os.path.join(base, "src/data/pokemon/species_info/custom_pokeforge.h")

if not os.path.isfile(custom_h):
    sys.stderr.write(
        "src/pokemon.c:5:10: fatal error: pokemon/species_info/custom_pokeforge.h:"
        " No such file or directory\n")
    sys.stderr.write("make: *** [Makefile:1: all] Error 1\n")
    sys.exit(2)

if os.path.isfile(species_h):
    text = open(species_h).read()
    if text.count("SPECIES_BULBASAUR,") >= 1 and "PokeForge: SPECIES_BULBASAUR >>>" in text:
        sys.stderr.write(
            "include/constants/species.h:320:5: error: redefinition of enumerator"
            " 'SPECIES_BULBASAUR'\n")
        sys.stderr.write("make: *** [Makefile:1: all] Error 1\n")
        sys.exit(1)

if os.path.isfile(custom_h):
    text = open(custom_h).read()
    if "ABILITY_MYSTERY" in text:
        sys.stderr.write(
            "src/data/pokemon/species_info/custom_pokeforge.h:42:19: error:"
            " 'ABILITY_MYSTERY' undeclared (first use in this function)\n")
        sys.stderr.write("make: *** [Makefile:1: all] Error 1\n")
        sys.exit(1)

rom = os.path.join(base, "pokeemerald.gba")
with open(rom, "wb") as f:
    f.write(b"\x96\xe0" + b"\x00" * 0x9e)          # header up to title
    f.write(b"POKEMON EMER" + b"BPEE")              # title + code
    f.write(b"\x00" * (32 * 1024 * 1024 - 0xb0))    # pad to 32 MB
sys.stdout.write("build ok\n")
sys.exit(0)
'''


class SmartBuilderBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-smart-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        # make-mode tests use a fake `make`; they must not depend on a real
        # devkitARM being installed. Stub the locator for the whole suite
        # (individual tests may override it again).
        self._real_locate = smart_builder._locate_devkitarm
        smart_builder._locate_devkitarm = lambda db=None: "/usr/fake-devkitarm/bin"

    def tearDown(self):
        smart_builder._locate_devkitarm = self._real_locate
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_project(self, with_checkout=True):
        project = seed_demo_project(self.db, "Smart Test", bind=False)
        checkout = None
        if with_checkout:
            checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
            self.db.update_project(project["id"], {"base_path": checkout})
        return project["id"], checkout

    def _write_fake_make(self):
        path = os.path.join(self.tmp, "fake_make.py")
        with open(path, "w") as f:
            f.write(FAKE_MAKE)
        return [sys.executable, path]

    def _bind_fake_make(self, base):
        """The fake make needs the base path; wrap it in a shell-free shim."""
        shim = os.path.join(self.tmp, "make_shim.py")
        # shim receives cwd as argv[1] because make is invoked with cwd=base
        # and no args; emulate via $PWD
        with open(shim, "w") as f:
            f.write(
                "import os, subprocess, sys\n"
                "cmd = %r + [os.getcwd()]\n"
                "sys.exit(subprocess.call(cmd))\n" % (self._write_fake_make(),)
            )
        return [sys.executable, shim]


class TestPreflight(unittest.TestCase):
    """The smart build NEVER simulates: a missing checkout or toolchain is
    a hard stop with actionable guidance, not a fallback."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-pre-")
        self.db = Database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_checkout_stops_with_guidance(self):
        p = seed_demo_project(self.db, "NoBase", bind=False)
        result = smart_builder.run_smart_build(self.db, p["id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["mode"], "make")
        self.assertEqual(result["iterations"], 0, "no make pass must run")
        self.assertIn("Pre-flight failed", result["stop_reason"])
        checkout_fix = [f for f in result["fixes"] if f["fixer"] == "checkout"]
        self.assertEqual(len(checkout_fix), 1)
        self.assertTrue(checkout_fix[0]["guidance"])
        # the stop is recorded in the audit trail as a failed build
        checks = self.db.list_build_checks(p["id"])
        self.assertEqual(checks[0]["triggered_by"], "smart-builder")
        self.assertFalse(checks[0]["ok"])

    def test_toolchain_missing_stops_with_guidance(self):
        p = seed_demo_project(self.db, "NoToolchain", bind=False)
        checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.db.update_project(p["id"], {"base_path": checkout})
        locate = smart_builder._locate_devkitarm
        smart_builder._locate_devkitarm = lambda db=None: None
        try:
            result = smart_builder.run_smart_build(self.db, p["id"])
        finally:
            smart_builder._locate_devkitarm = locate
        # no devkitARM -> a real ROM cannot be compiled -> hard stop (NEVER
        # a simulated fallback)
        self.assertFalse(result["ok"])
        self.assertEqual(result["mode"], "make")
        self.assertEqual(result["iterations"], 0)
        toolchain_fix = [f for f in result["fixes"] if f["fixer"] == "toolchain"]
        self.assertEqual(len(toolchain_fix), 1)
        self.assertIn("devkitPro", toolchain_fix[0]["guidance"])

    def test_invalid_checkout_path_stops_with_guidance(self):
        p = seed_demo_project(self.db, "BadPath", bind=False)
        self.db.update_project(p["id"], {"base_path": os.path.join(self.tmp, "nope")})
        result = smart_builder.run_smart_build(self.db, p["id"])
        self.assertFalse(result["ok"])
        self.assertTrue(any(f["fixer"] == "checkout" for f in result["fixes"]))


class TestMakeModeFake(SmartBuilderBase):
    def test_multi_iteration_repair_loop(self):
        pid, checkout = self._make_project(with_checkout=True)
        # apply everything to the mini checkout (this is a healthy patch set)
        apply_engine.resync_all_files(self.db, pid)

        # --- inject three staged breakages -------------------------------
        # (order matters: every species reapply regenerates the custom file,
        # so the file deletion must come LAST)
        # 1. rename a species constant to one that exists upstream
        row = self.db.find_by_constant("species", "SPECIES_EMBRIX", pid)
        self.assertIsNotNone(row, "demo project must contain SPECIES_EMBRIX")
        apply_engine.reapply_entity(self.db, pid, "species", "SPECIES_EMBRIX",
                                    mode="delete")
        self.db.update_entity("species", row["id"],
                              {"constant_name": "SPECIES_BULBASAUR"})
        apply_engine.reapply_entity(self.db, pid, "species", "SPECIES_BULBASAUR",
                                    mode="update")

        # 2. reference an ability that does not exist anywhere
        stelluxe = self.db.find_by_constant("species", "SPECIES_STELLUXE", pid)
        self.db.update_entity("species", stelluxe["id"],
                              {"abilities": ["ABILITY_MYSTERY"]})
        apply_engine.reapply_entity(self.db, pid, "species", "SPECIES_STELLUXE",
                                    mode="update")

        # 3. delete the generated species file
        custom = os.path.join(checkout,
                              "src/data/pokemon/species_info/custom_pokeforge.h")
        self.assertTrue(os.path.isfile(custom))
        os.remove(custom)

        # --- run the smart builder against the fake make ------------------
        events = []

        def on_event(event, **data):
            events.append((event, data))

        result = smart_builder.run_smart_build(
            self.db, pid,
            make_command=self._bind_fake_make(checkout),
            on_event=on_event)

        self.assertTrue(result["ok"], "smart build should repair everything")
        self.assertEqual(result["mode"], "make")
        # Fixer pack #1 (F0.4) repairs DB-level breakage pre-build (the
        # data-repair phase also regenerates the deleted custom file), so the
        # make loop only faces the checkout-level enum collision.
        self.assertEqual(result["iterations"], 2,
                         "enum collision pass -> success (data repairs pre-build)")

        fixers = [f["fixer"] for f in result["fixes"] if f["changed"]]
        self.assertIn("data-repair", fixers)
        self.assertIn("enum-redefinition", fixers)

        # the collision was resolved by renaming with a _PF suffix
        renamed = self.db.find_by_constant("species", "SPECIES_BULBASAUR_PF", pid)
        self.assertIsNotNone(renamed, "colliding constant should be renamed")
        self.assertIsNone(self.db.find_by_constant("species", "SPECIES_BULBASAUR", pid))

        # the invalid ability was repaired
        stelluxe = self.db.find_by_constant("species", "SPECIES_STELLUXE", pid)
        self.assertEqual(json.loads(stelluxe["abilities"]), ["ABILITY_NONE"])

        # ROM verification
        rom = result["rom"]
        self.assertTrue(rom["found"])
        self.assertEqual(rom["title"], "POKEMON EMER")
        self.assertEqual(rom["code"], "BPEE")
        self.assertTrue(rom["size_ok"])

        # events streamed for the UI
        kinds = [e for e, _ in events]
        self.assertIn("start", kinds)
        self.assertEqual(kinds.count("build-start"), 2)
        self.assertIn("done", kinds)

        # audit trail persisted with the fixes
        checks = self.db.list_build_checks(pid)
        self.assertEqual(checks[0]["build_mode"], "make")
        self.assertEqual(checks[0]["iterations"], 2)
        self.assertGreaterEqual(len(checks[0]["fixes"]), 2)

    def test_marker_corruption_healed_in_preflight(self):
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)

        # corrupt: remove the closing marker of the EMBRIX enum block
        species_h = os.path.join(checkout, "include/constants/species.h")
        with open(species_h) as f:
            text = f.read()
        end_marker = "// <<< PokeForge: SPECIES_EMBRIX <<<"
        self.assertIn(end_marker, text)
        with open(species_h, "w") as f:
            f.write(text.replace(end_marker + "\n", ""))

        result = smart_builder.run_smart_build(
            self.db, pid,
            make_command=self._bind_fake_make(checkout))
        # note: the healthy checkout still fails the fake make stages if
        # SPECIES_BULBASAUR was renamed - it was not, so after preflight the
        # build goes straight through (stage 1: custom file exists, etc.)
        fixers = [f["fixer"] for f in result["fixes"]]
        self.assertIn("marker-integrity", fixers)
        # the block was fully regenerated from the database
        with open(species_h) as f:
            healed = f.read()
        self.assertIn("// >>> PokeForge: SPECIES_EMBRIX >>>", healed)
        self.assertIn("// <<< PokeForge: SPECIES_EMBRIX <<<", healed)
        self.assertIn("SPECIES_EMBRIX,", healed)
        # upstream sentinel survived the strip
        self.assertIn("SPECIES_CUSTOM_END", healed)

    def test_unfixable_error_stops_with_guidance(self):
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)
        # keep the checkout healthy but make the fake build overflow the ROM
        overflow_make = os.path.join(self.tmp, "overflow_make.py")
        with open(overflow_make, "w") as f:
            f.write(
                "import sys\n"
                "sys.stderr.write(\"arm-none-eabi-ld: section `.text' will not fit"
                " in region `rom'\\n\")\n"
                "sys.stderr.write(\"arm-none-eabi-ld: region `rom' overflowed by"
                " 12345 bytes\\n\")\n"
                "sys.exit(1)\n")
        result = smart_builder.run_smart_build(
            self.db, pid,
            make_command=[sys.executable, overflow_make])
        self.assertFalse(result["ok"])
        self.assertTrue(result["stop_reason"])
        guidance = [f for f in result["fixes"] if f.get("guidance")]
        self.assertTrue(any("ROM" in f["title"] for f in guidance))

    def test_toolchain_missing_stops_the_build(self):
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)
        locate = smart_builder._locate_devkitarm
        smart_builder._locate_devkitarm = lambda db=None: None
        try:
            result = smart_builder.run_smart_build(
                self.db, pid,
                make_command=self._bind_fake_make(checkout))
        finally:
            smart_builder._locate_devkitarm = locate
        # no devkitARM on PATH -> the build STOPS with guidance; it never
        # falls back to a simulation
        self.assertFalse(result["ok"])
        self.assertEqual(result["iterations"], 0)
        self.assertTrue(any(f["fixer"] == "toolchain" for f in result["fixes"]))


class TestDbMigration(unittest.TestCase):
    def test_old_database_gains_fix_columns(self):
        tmp = tempfile.mkdtemp(prefix="pokeforge-mig-")
        try:
            path = os.path.join(tmp, "old.db")
            from pokeforge.db import SCHEMA_SQL
            import sqlite3
            # create an old-style build_checks table without the new columns
            conn = sqlite3.connect(path)
            old_schema = SCHEMA_SQL.replace(
                "    fixes_json TEXT NOT NULL DEFAULT '[]',\n", "").replace(
                "    iterations INTEGER NOT NULL DEFAULT 0,\n", "")
            conn.executescript(old_schema)
            conn.execute(
                "INSERT INTO projects(id, name, description, created_at, updated_at)"
                " VALUES('p1', 'Old', '', '2024-01-01', '2024-01-01')")
            conn.execute(
                "INSERT INTO build_checks(id, project_id, ok, returncode, stdout,"
                " stderr, errors_json, warnings_json, duration_ms, triggered_by,"
                " created_at) VALUES('c1','p1',1,0,'','','[]','[]',10,'manual',"
                "'2024-01-01')")
            conn.commit()
            conn.close()

            db = Database(path)  # migration runs on open
            db.save_build_check("p1", True, 0, "", "", [], [], 5, "smart-builder",
                                fixes=[{"fixer": "x", "title": "t", "detail": "d",
                                        "files": [], "changed": True}],
                                build_mode="make", iterations=3)
            checks = db.list_build_checks("p1")
            self.assertEqual(checks[0]["fixes"][0]["fixer"], "x")
            self.assertEqual(checks[0]["iterations"], 3)
            db.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestDiagnostics(unittest.TestCase):
    def test_parse_mixed_output(self):
        stderr = (
            "src/pokemon.c:5:10: fatal error: foo.h: No such file or directory\n"
            "include/constants/species.h:320:5: error: redefinition of enumerator"
            " 'SPECIES_X'\n"
            "include/constants/species.h:1696:5: error: redeclaration of enumerator"
            " 'SPECIES_TREECKO'\n"
            "arm-none-eabi-gcc: command not found\n"
            "make[1]: *** No rule to make target 'tools/gbagfx/gbagfx'\n"
            "arm-none-eabi-ld: region `rom' overflowed by 42 bytes\n")
        diags = smart_builder.parse_diagnostics(stderr, "")
        kinds = [d.kind for d in diags]
        self.assertIn("gcc", kinds)
        self.assertIn("toolchain", kinds)
        self.assertIn("make", kinds)
        self.assertIn("linker", kinds)
        redefs = [d for d in diags if "enumerator" in d.message and
                  ("redefinition" in d.message or "redeclaration" in d.message)]
        self.assertEqual(len(redefs), 2)


class TestThreadingAndLiveProgress(SmartBuilderBase):
    """Regression tests for the 'SQLite objects created in a thread can only
    be used in that same thread' crash and the live progress features."""

    def test_database_created_on_main_thread_works_on_worker(self):
        """The exact user-reported bug: the app opens its Database on the UI
        thread; the smart build worker then uses it -> must not raise."""
        pid, _ = self._make_project(with_checkout=True)
        rows = self.db.list_entities("species", pid)
        self.db.update_entity("species", rows[1]["id"],
                              {"species_id": rows[0]["species_id"]})
        apply_engine.resync_all_files(self.db, pid)

        errors = []
        result = {}

        def worker():
            try:
                result["out"] = smart_builder.run_smart_build(
                    self.db, pid,
                    make_command=self._bind_fake_make(None))
            except Exception as e:  # pragma: no cover - failure path
                errors.append(e)
            finally:
                self.db.close_thread_connection()

        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=60)
        self.assertFalse(t.is_alive(), "worker must finish")
        self.assertEqual(errors, [], "worker must not raise (thread bug)")
        self.assertTrue(result["out"]["ok"])
        # the audit trail was written from the worker thread
        checks = self.db.list_build_checks(pid)
        self.assertEqual(checks[0]["triggered_by"], "smart-builder")
        self.assertEqual(checks[0]["build_mode"], "make")

    def test_concurrent_readers_and_writers(self):
        """Multiple threads using the same Database instance concurrently."""
        pid = seed_demo_project(self.db, "Concurrent", bind=False)["id"]
        errors = []

        def hammer(i):
            try:
                for _ in range(15):
                    self.db.set_setting("k%d" % i, str(i))
                    self.db.list_entities("species", pid)
                    self.db.list_build_checks(pid, limit=3)
            except Exception as e:  # pragma: no cover - failure path
                errors.append("%d: %r" % (i, e))
            finally:
                self.db.close_thread_connection()

        threads = [threading.Thread(target=hammer, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join(timeout=60) for t in threads]
        self.assertEqual(errors, [])
        # main thread connection still healthy afterwards
        self.assertEqual(len(self.db.list_projects()), 1)

    def test_run_make_streams_lines_live(self):
        """on_output receives every line as it is produced, and the final
        result still carries the full stdout/stderr."""
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)
        lines = []

        def on_output(line, stream):
            lines.append((stream, line))

        result = smart_builder._run_make(
            checkout, 1, 30,
            command=[sys.executable, "-c",
                     "import sys\n"
                     "for i in range(5):\n"
                     "    sys.stdout.write('line %d\\n' % i)\n"
                     "    sys.stdout.flush()\n"
                     "sys.stderr.write('boom.c:3:1: error: bad thing\\n')\n"
                     "sys.exit(2)\n"],
            on_output=on_output)
        self.assertEqual(result["returncode"], 2)
        self.assertFalse(result["cancelled"])
        streamed_out = [l for s, l in lines if s == "stdout"]
        self.assertEqual(streamed_out, ["line %d" % i for i in range(5)])
        self.assertIn("boom.c:3:1: error: bad thing", result["stderr"])
        # gcc-style error was parsed as before
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["file"], "boom.c")

    def test_run_make_cancel_kills_process_tree(self):
        """Cancelling mid-build terminates the process group and returns
        promptly with cancelled=True."""
        pid, checkout = self._make_project(with_checkout=True)
        cancel = threading.Event()
        t = threading.Timer(0.4, cancel.set)
        t.start()
        try:
            start = time.time()
            result = smart_builder._run_make(
                checkout, 1, 60,
                command=[sys.executable, "-c",
                         "import time\n"
                         "print('working', flush=True)\n"
                         "time.sleep(30)\n"],
                cancel=cancel)
            elapsed = time.time() - start
        finally:
            t.cancel()
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["ok"])
        self.assertNotEqual(result["returncode"], 0)
        self.assertLess(elapsed, 10, "cancel must not wait for the sleep")
        self.assertIn("working", result["stdout"],
                      "output produced before the cancel is preserved")

    def test_smart_build_cancelled_mid_make(self):
        """The full smart build honours a cancel raised while make runs."""
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)
        cancel = threading.Event()
        t = threading.Timer(0.5, cancel.set)
        t.start()
        try:
            result = smart_builder.run_smart_build(
                self.db, pid, cancel=cancel,
                make_command=[sys.executable, "-c",
                              "import time\n"
                              "print('CC src/pokemon.c', flush=True)\n"
                              "time.sleep(30)\n"])
        finally:
            t.cancel()
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["stop_reason"], "Cancelled by user.")
        # a cancelled run is still recorded for the audit trail
        checks = self.db.list_build_checks(pid)
        self.assertEqual(checks[0]["triggered_by"], "smart-builder")

    def test_smart_build_emits_stage_and_output_events(self):
        """The event stream the progress window renders: stage -> mode ->
        build-start -> make-output... -> build-done -> done."""
        pid, checkout = self._make_project(with_checkout=True)
        apply_engine.resync_all_files(self.db, pid)
        events = []

        def on_event(event, **data):
            events.append((event, data))

        result = smart_builder.run_smart_build(
            self.db, pid, on_event=on_event,
            make_command=self._bind_fake_make(checkout))
        self.assertTrue(result["ok"])
        kinds = [e for e, _ in events]
        self.assertIn("start", kinds)
        self.assertIn("stage", kinds)
        self.assertIn("mode", kinds)
        self.assertIn("build-done", kinds)
        self.assertIn("done", kinds)
        # stage events carry a progress percentage for the progress bar
        stages = [d for e, d in events if e == "stage"]
        self.assertTrue(all("pct" in d and "label" in d for d in stages))
        self.assertGreaterEqual(stages[-1]["pct"], 100)
        # build-done carries the error count for the log console
        dones = [d for e, d in events if e == "build-done"]
        self.assertTrue(all("errors" in d for d in dones))


if __name__ == "__main__":
    unittest.main(verbosity=2)
