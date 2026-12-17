#!/usr/bin/env python3
# Phase 0 — single-writer project lock: two PokeForge processes can never
# patch the same checkout simultaneously (§8 Phase 0, §13 risk register).

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.services import project_lock
from fixture_builder import make_mini_checkout


class ProjectLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-lock-")
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        # isolate the in-process refcount state between tests
        project_lock._LOCAL_HOLDS.clear()

    def tearDown(self):
        project_lock._LOCAL_HOLDS.clear()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_acquire_release(self):
        lock = project_lock.ProjectLock(self.checkout)
        lock.acquire(purpose="test")
        self.assertTrue(os.path.exists(lock.path))
        self.assertTrue(lock.held_by_us())
        holder = lock.holder()
        self.assertEqual(holder["pid"], os.getpid())
        self.assertTrue(holder["host"])
        lock.release()
        self.assertFalse(os.path.exists(lock.path))
        self.assertFalse(lock.held_by_us())

    def test_reentrant_in_process(self):
        lock = project_lock.ProjectLock(self.checkout)
        lock.acquire()
        lock.acquire()          # GUI session + apply in the same process
        lock.release()
        self.assertTrue(lock.held_by_us())   # still held once
        lock.release()
        self.assertFalse(lock.held_by_us())

    def test_second_process_is_refused(self):
        code = (
            "import sys, time\n"
            "sys.path.insert(0, %r)\n"
            "from pokeforge.services import project_lock\n"
            "lock = project_lock.ProjectLock(%r)\n"
            "lock.acquire(purpose='child-session')\n"
            "print(lock.path, flush=True)\n"
            "time.sleep(30)\n"
        ) % (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
             self.checkout)
        proc = subprocess.Popen([sys.executable, "-c", code],
                                stdout=subprocess.PIPE, text=True)
        try:
            lock_path = proc.stdout.readline().strip()
            self.assertTrue(lock_path, "child did not acquire the lock")
            self.assertTrue(os.path.exists(lock_path))
            # THIS process must now be refused
            lock = project_lock.ProjectLock(self.checkout)
            with self.assertRaises(project_lock.ProjectLockError) as cm:
                lock.acquire(timeout=0.5)
            self.assertIn("another PokeForge process", str(cm.exception))
        finally:
            proc.kill()
            proc.wait()

    def test_stale_lock_is_taken_over(self):
        # a lock file whose owning pid is definitely dead
        dead_pid = _dead_pid()
        lock = project_lock.ProjectLock(self.checkout)
        with open(lock.path, "w") as f:
            import json
            json.dump({"pid": dead_pid, "host": project_lock.socket.gethostname(),
                       "started": "2026-01-01 00:00:00"}, f)
        lock.acquire(timeout=0.1)          # takeover must succeed
        self.assertTrue(lock.held_by_us())
        lock.release()

    def test_context_manager(self):
        with project_lock.exclusive(self.checkout, purpose="ctx"):
            self.assertTrue(project_lock.ProjectLock(self.checkout).held_by_us())
        self.assertFalse(project_lock.ProjectLock(self.checkout).held_by_us())
        self.assertFalse(os.path.exists(
            project_lock.ProjectLock(self.checkout).path))


def _dead_pid() -> int:
    """A pid that is guaranteed not to exist: spawn a real child, kill it,
    and use its (now dead) pid."""
    import time
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    proc.kill()
    proc.wait()
    # give the reaper a moment so os.kill(pid, 0) raises
    for _ in range(50):
        try:
            os.kill(proc.pid, 0)
            time.sleep(0.02)
        except OSError:
            return proc.pid
    raise RuntimeError("could not obtain a dead pid for the test")


if __name__ == "__main__":
    unittest.main()
