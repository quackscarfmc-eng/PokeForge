#!/usr/bin/env python3
# Tests for the error-log system (applog) and the tiered devkitPro
# toolchain discovery (the fix for "unable to build a final output ROM").
# Run: python3 tests/test_applog_toolchain.py  (no GUI required)

import logging
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database                                    # noqa: E402
from pokeforge.services import applog                                # noqa: E402
from pokeforge.services import toolchain                             # noqa: E402


def _make_fake_devkitpro(root: str) -> str:
    """A minimal devkitPro-looking tree: <root>/devkitARM/bin/arm-none-eabi-gcc."""
    bin_dir = os.path.join(root, "devkitARM", "bin")
    os.makedirs(bin_dir, exist_ok=True)
    gcc = os.path.join(bin_dir, "arm-none-eabi-gcc")
    with open(gcc, "w") as f:
        f.write("#!/bin/sh\necho 'arm-none-eabi-gcc fake'\n")
    os.chmod(gcc, 0o755)
    return root


class TestAppLog(unittest.TestCase):
    @staticmethod
    def _detach_handlers():
        log = logging.getLogger(applog.APP_LOGGER_NAME)
        for h in list(log.handlers):
            log.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-applog-")
        self.prev_dir = os.environ.get("POKEFORGE_LOG_DIR")
        os.environ["POKEFORGE_LOG_DIR"] = self.tmp
        # reset the module singleton so each test gets a fresh file
        self._detach_handlers()
        applog._setup_done = False
        self.log_path = applog.setup()

    def tearDown(self):
        if self.prev_dir is None:
            os.environ.pop("POKEFORGE_LOG_DIR", None)
        else:
            os.environ["POKEFORGE_LOG_DIR"] = self.prev_dir
        self._detach_handlers()
        applog._setup_done = False
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_setup_creates_rotating_log_and_builds_dir(self):
        self.assertTrue(os.path.isfile(self.log_path))
        self.assertTrue(os.path.isdir(applog.builds_log_dir()))
        # a second setup must not duplicate handlers
        n = len(applog.logger().handlers)
        applog.setup()
        self.assertEqual(len(applog.logger().handlers), n)

    def test_log_exception_writes_traceback(self):
        try:
            raise ValueError("boom-marker")
        except ValueError as e:
            applog.log_exception("unit-test", e)
        with open(self.log_path) as f:
            content = f.read()
        self.assertIn("unit-test", content)
        self.assertIn("ValueError", content)
        self.assertIn("boom-marker", content)
        self.assertIn("Traceback", content)  # via format_exception

    def test_build_log_full_output_and_tail_reader(self):
        with applog.BuildLog("Proj") as blog:
            self.assertTrue(os.path.isfile(blog.path))
            for i in range(300):
                blog.write("make line %d" % i)
        with open(blog.path) as f:
            content = f.read()
        self.assertIn("PokeForge smart build log", content)
        self.assertIn("make line 299", content)
        # tail reader drops the head for big files
        tail = applog.read_log(blog.path, max_bytes=200)
        self.assertNotIn("make line 0\n", tail)
        self.assertIn("make line 299", tail)
        # listing finds it
        self.assertTrue(any(os.path.samefile(blog.path, p)
                            for p in applog.list_build_logs()))

    def test_thread_excepthook_logs(self):
        applog.install_excepthooks()
        try:
            raise RuntimeError("thread-boom")
        except RuntimeError as exc:
            import threading
            # exercise the REAL threading.excepthook with synthetic args
            args = threading.ExceptHookArgs(
                (RuntimeError, exc, exc.__traceback__, None))
            threading.excepthook(args)
        with open(self.log_path) as f:
            content = f.read()
        self.assertIn("thread-boom", content)
        self.assertIn("uncaught (thread", content)


class TestToolchainDiscovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-tc-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        # clean env so tests are deterministic
        self.prev = {k: os.environ.pop(k, None) for k in
                     ("DEVKITPRO", "DEVKITARM", "POKEFORGE_DEVKITPRO")}
        self._reset_cache()

    def tearDown(self):
        for k, v in self.prev.items():
            if v is not None:
                os.environ[k] = v
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        self._reset_cache()

    @staticmethod
    def _reset_cache():
        toolchain._locate_cache.update({"ts": 0.0, "root": None,
                                        "scanned": False, "source": ""})

    def test_none_found_returns_none_and_checklist(self):
        # point the scan at an empty sandbox so nothing is found
        os.environ["POKEFORGE_LOG_DIR"] = os.path.join(self.tmp, "logs")
        old_argv = sys.argv
        sys.argv = [os.path.join(self.tmp, "nowhere", "PokeForge")]
        try:
            self._reset_cache()
            # make the bounded scan harmless: roots derive from argv/cwd
            self.assertIsNone(toolchain.locate_devkitpro(refresh=True))
            report = toolchain.detect(refresh=True)
            self.assertFalse(report["ready"])
            self.assertTrue(any("devkitARM" in p for p in report["problems"]))
            # the checklist mentions the Settings override
            self.assertTrue(any("Settings" in c for c in report["checklist"]))
        finally:
            sys.argv = old_argv

    def test_env_override_wins(self):
        fake = _make_fake_devkitpro(os.path.join(self.tmp, "dkp-env"))
        os.environ["POKEFORGE_DEVKITPRO"] = fake
        self._reset_cache()
        self.assertEqual(toolchain.locate_devkitpro(refresh=True), fake)
        self.assertEqual(toolchain.locate_source(), "POKEFORGE_DEVKITPRO env")
        # env_for_root builds the make environment
        env = toolchain.env_for_root(fake)
        self.assertEqual(env["DEVKITPRO"], fake)
        self.assertEqual(env["DEVKITARM"], os.path.join(fake, "devkitARM"))
        self.assertIn(os.path.join(fake, "devkitARM", "bin"), env["PATH"])

    def test_settings_path_tier(self):
        fake = _make_fake_devkitpro(os.path.join(self.tmp, "dkp-set"))
        self.assertTrue(toolchain.set_toolchain_path(self.db, fake))
        self._reset_cache()
        # standard locations absent -> the Settings tier finds it
        old_argv = sys.argv
        sys.argv = [os.path.join(self.tmp, "nowhere", "PokeForge")]
        try:
            self.assertEqual(toolchain.locate_devkitpro(db=self.db, refresh=True),
                             fake)
            self.assertEqual(toolchain.locate_source(self.db), "Settings")
        finally:
            sys.argv = old_argv
        # clearing falls back to auto-detection
        toolchain.set_toolchain_path(self.db, None)
        self._reset_cache()
        old_argv = sys.argv
        sys.argv = [os.path.join(self.tmp, "nowhere", "PokeForge")]
        try:
            self.assertIsNone(toolchain.locate_devkitpro(db=self.db, refresh=True))
        finally:
            sys.argv = old_argv

    def test_invalid_settings_path_rejected(self):
        self.assertFalse(toolchain.set_toolchain_path(self.db, self.tmp))

    def test_bounded_scan_finds_prefixed_install(self):
        """The sandbox layout: <exe-dir>/toolchain/root/opt/devkitpro."""
        fake = _make_fake_devkitpro(
            os.path.join(self.tmp, "toolchain", "root", "opt", "devkitpro"))
        app_dir = os.path.join(self.tmp, "app")
        os.makedirs(app_dir, exist_ok=True)
        old_argv = sys.argv
        old_cwd = os.getcwd()
        sys.argv = [os.path.join(app_dir, "PokeForge")]
        os.chdir(app_dir)
        try:
            self._reset_cache()
            found = toolchain.locate_devkitpro(refresh=True)
            self.assertEqual(found, fake)
            self.assertEqual(toolchain.locate_source(), "filesystem scan")
            self.assertEqual(toolchain.locate_devkitarm_bin(refresh=False),
                             os.path.join(fake, "devkitARM", "bin"))
        finally:
            sys.argv = old_argv
            os.chdir(old_cwd)

    def test_report_roundtrip_and_summary(self):
        fake = _make_fake_devkitpro(os.path.join(self.tmp, "dkp-std"))
        os.environ["DEVKITPRO"] = fake
        self._reset_cache()
        report = toolchain.detect(db=self.db, refresh=True)
        self.assertEqual(report["devkitpro"], fake)
        self.assertIn("DEVKITPRO env", report["source"])
        self.assertIn("devkitARM", toolchain.report_summary(report))
        toolchain.save_report(self.db, report)
        loaded = toolchain.load_report(self.db)
        self.assertEqual(loaded["devkitpro"], fake)


class TestBuildCheckLogColumn(unittest.TestCase):
    def test_log_file_persisted_and_migrated(self):
        tmp = tempfile.mkdtemp(prefix="pf-bclog-")
        try:
            db = Database(os.path.join(tmp, "t.db"))
            project = db.create_project(name="LogTest")
            row = db.save_build_check(project["id"], True, 0, "out", "err", [], [],
                                      10, "smart-builder", fixes=[],
                                      build_mode="make", iterations=1,
                                      log_file="/tmp/x.log")
            self.assertEqual(row["log_file"], "/tmp/x.log")
            checks = db.list_build_checks(project["id"])
            self.assertEqual(checks[0]["log_file"], "/tmp/x.log")
            db.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
