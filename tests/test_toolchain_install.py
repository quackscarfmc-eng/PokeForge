#!/usr/bin/env python3
# Tests for the OS-aware toolchain & dependency installer
# (services/toolchain_install.py): OS/distro/package-manager detection,
# per-OS install plan building, and the streaming install runner with
# elevation fallback. Run: python3 tests/test_toolchain_install.py
# (no GUI required)

import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database                                    # noqa: E402
from pokeforge.services import toolchain as doctor                   # noqa: E402
from pokeforge.services import toolchain_install as inst             # noqa: E402


def _fake_devkitpro(root: str) -> str:
    bin_dir = os.path.join(root, "devkitARM", "bin")
    os.makedirs(bin_dir, exist_ok=True)
    gcc = os.path.join(bin_dir, "arm-none-eabi-gcc")
    with open(gcc, "w") as f:
        f.write("#!/bin/sh\necho 'arm-none-eabi-gcc fake 13.2.0'\n")
    os.chmod(gcc, 0o755)
    return root


def _report(missing=(), present=("make", "git", "python3", "gcc")):
    """A doctor-shaped report with configurable missing components."""
    comps = {}
    for key in ("make", "git", "python3", "gcc"):
        ok = key not in missing and key in present
        comps[key] = {"ok": ok, "detail": "/usr/bin/%s" % key if ok
                      else "not found"}
    comps["devkitarm"] = {
        "ok": "devkitarm" not in missing,
        "detail": "" if "devkitarm" not in missing else "not found"}
    return {
        "ready": not missing, "components": comps,
        "missing": [k for k in ("make", "git", "python3", "gcc", "devkitarm")
                    if k in missing],
        "problems": ["x"] if missing else [], "notes": [], "checklist": [],
        "os_family": "linux",
    }


class TestOSDetection(unittest.TestCase):
    def test_os_family(self):
        self.assertEqual(inst.os_family("Linux"), "linux")
        self.assertEqual(inst.os_family("Darwin"), "macos")
        self.assertEqual(inst.os_family("Windows"), "windows")
        self.assertEqual(inst.os_family("Plan9"), "unknown")

    def test_linux_distro_parses_os_release(self):
        with tempfile.NamedTemporaryFile("w", suffix="-osr", delete=False) as f:
            f.write('NAME="Debian GNU/Linux"\n'
                    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n'
                    'VERSION_ID="13"\nID=debian\nID_LIKE=debian\n')
            path = f.name
        try:
            info = inst.linux_distro(path)
            self.assertEqual(info["id"], "debian")
            self.assertEqual(info["id_like"], "debian")
            self.assertIn("trixie", info["pretty_name"])
        finally:
            os.unlink(path)

    def test_linux_distro_missing_file(self):
        self.assertEqual(inst.linux_distro("/no/such/os-release"), {})

    def test_package_manager_prefers_first_match(self):
        which = lambda n: "/usr/bin/apt-get" if n == "apt-get" else None
        self.assertEqual(inst.package_manager(which), "apt")
        which = lambda n: "/usr/bin/dnf" if n == "dnf" else None
        self.assertEqual(inst.package_manager(which), "dnf")
        self.assertEqual(inst.package_manager(lambda n: None), "")

    def test_os_description_uses_distro(self):
        desc = inst.os_description("linux", {"pretty_name":
                                             "Ubuntu 24.04 LTS"})
        self.assertIn("Ubuntu 24.04 LTS", desc)
        self.assertIn("Linux", desc)
        self.assertIn("macOS", inst.os_description("macos", {}))
        self.assertIn("Windows", inst.os_description("windows", {}))


class TestPlanBuilding(unittest.TestCase):
    def _plan(self, missing, family="linux", distro=None, pkg=None):
        return inst.build_install_plan(
            report=_report(missing), family=family,
            distro=distro or {"id": "ubuntu", "id_like": "debian"},
            pkg=pkg)

    # ---- Debian / Ubuntu (apt) ----------------------------------------

    def test_apt_plan_full_missing(self):
        plan = self._plan(["make", "git", "python3", "gcc", "devkitarm"])
        keys = [s.key for s in plan.steps]
        self.assertEqual(keys, ["host-packages", "dkp-pacman-download",
                                "dkp-pacman-install", "devkitarm",
                                "devkitarm-manual"])
        host = plan.steps[0]
        self.assertTrue(host.needs_root)
        self.assertEqual(host.provides, ("make", "git", "python3", "gcc"))
        self.assertIn("apt-get update", host.resolve_argv()[2])
        for name in ("make", "git", "python3", "gcc"):
            self.assertIn(name, host.resolve_argv()[2])
        self.assertEqual(host.resolve_argv()[0], "sh")
        # mirror fallback for the GitHub release download
        fb_titles = [f["title"] for f in plan.steps[1].fallbacks]
        self.assertTrue(any("apt.devkitpro.org" in t for t in fb_titles))
        # the toolchain step carries the direct-download last resort
        dk = plan.steps[3]
        self.assertTrue(dk.needs_root)
        self.assertEqual(dk.provides, ("devkitarm",))
        argv = dk.resolve_argv()
        self.assertIn("dkp-pacman", argv[0])
        self.assertIn("devkitARM", argv)
        self.assertIn("gba-tools", argv)
        fb_titles = [f["title"] for f in dk.fallbacks]
        self.assertTrue(any("direct download" in t for t in fb_titles))

    def test_apt_plan_only_devkitarm_missing(self):
        plan = self._plan(["devkitarm"])
        keys = [s.key for s in plan.steps]
        self.assertNotIn("host-packages", keys)
        self.assertIn("dkp-pacman-download", keys)
        self.assertIn("devkitarm", keys)

    def test_apt_plan_respects_present_components(self):
        plan = self._plan(["git", "devkitarm"])
        host = plan.steps[0]
        self.assertEqual(host.provides, ("git",))
        self.assertIn("git", host.resolve_argv()[2])
        self.assertNotIn(" make", host.resolve_argv()[2])

    def test_ready_report_needs_no_steps(self):
        plan = self._plan([])
        self.assertEqual(plan.steps, [])
        self.assertTrue(plan.notes)

    # ---- Arch (pacman) -------------------------------------------------

    def test_arch_plan_adds_repo_block(self):
        plan = self._plan(["make", "devkitarm"],
                          distro={"id": "arch", "id_like": "arch"},
                          pkg="pacman")
        repo = [s for s in plan.steps if s.key == "dkp-repo"][0]
        self.assertTrue(repo.needs_root)
        script = repo.resolve_argv()[2]
        self.assertIn("[dkp-libs]", script)
        self.assertIn("Server = https://pkg.devkitpro.org/packages", script)
        self.assertIn("[dkp-linux]", script)
        self.assertIn("packages/linux/$arch/", script)
        self.assertIn("pacman-key --recv-keys", script)
        self.assertIn("grep -q", script)  # only appended when absent
        self.assertIn("sed -i", script)   # stale old blocks are removed
        self.assertNotIn("'[devkitpro]'", script)  # old 404 repo name gone
        self.assertNotIn("devkitpro-pacman\"", script)
        # ordered fallback variants for the repo step
        titles = [f["title"] for f in repo.fallbacks]
        self.assertTrue(any("-Syy" in t for t in titles))
        self.assertTrue(any("single-repository" in t for t in titles))
        self.assertTrue(any("best-effort" in t for t in titles))
        host = [s for s in plan.steps if s.key == "host-packages"][0]
        self.assertIn("make", host.resolve_argv())
        # the toolchain step itself carries mirror-independent fallbacks
        dk = [s for s in plan.steps if s.key == "devkitarm"][0]
        self.assertIn("gba-dev", dk.resolve_argv())
        fb_titles = [f["title"] for f in dk.fallbacks]
        self.assertTrue(any("explicit packages" in t for t in fb_titles))
        self.assertTrue(any("direct download" in t for t in fb_titles))
        # the direct-download fallback needs no pacman and no root
        direct = [f for f in dk.fallbacks
                  if "direct download" in f["title"]][0]
        self.assertFalse(direct.get("needs_root", dk.needs_root))
        self.assertTrue(callable(direct["argv"]))

    # ---- Fedora (dnf) ---------------------------------------------------

    def test_dnf_plan_installs_pacman_package(self):
        plan = self._plan(["make", "devkitarm"],
                          distro={"id": "fedora"}, pkg="dnf")
        keys = [s.key for s in plan.steps]
        self.assertIn("host-packages", keys)
        self.assertIn("dkp-pacman-dnf", keys)
        self.assertIn("dkp-repo", keys)
        self.assertIn("devkitarm", keys)
        host = [s for s in plan.steps if s.key == "host-packages"][0]
        self.assertEqual(host.resolve_argv()[0], "dnf")
        self.assertIn("make", host.resolve_argv())
        boot = [s for s in plan.steps if s.key == "dkp-pacman-dnf"][0]
        self.assertIn("dnf install -y pacman", boot.resolve_argv()[2])
        # manual guide as a self-skipping safety net
        manual = [s for s in plan.steps if s.key == "devkitarm-manual"][0]
        self.assertTrue(manual.guided)
        self.assertEqual(manual.provides, ("devkitarm",))

    def test_unknown_pkg_manager_downloads_directly(self):
        plan = self._plan(["make", "devkitarm"],
                          distro={"id": "clear-linux-os"}, pkg="")
        keys = [s.key for s in plan.steps]
        self.assertNotIn("host-packages", keys)
        self.assertEqual(keys, ["devkitarm", "devkitarm-manual"])
        auto = plan.steps[0]
        self.assertFalse(auto.guided)
        self.assertTrue(callable(auto.argv))
        manual = plan.steps[1]
        self.assertTrue(manual.guided)
        self.assertTrue(plan.notes)

    # ---- macOS -----------------------------------------------------------

    def test_macos_plan_with_brew(self):
        plan = self._plan(["python3", "make", "devkitarm"],
                          family="macos", distro={}, pkg="brew")
        keys = [s.key for s in plan.steps]
        self.assertIn("host-packages", keys)
        self.assertIn("clt", keys)                    # make via CLT
        self.assertIn("dkp-pacman-download", keys)
        self.assertIn("dkp-pacman-install", keys)
        self.assertIn("devkitarm", keys)
        dev = [s for s in plan.steps if s.key == "devkitarm"][0]
        self.assertEqual(dev.resolve_argv()[0],
                         "/opt/devkitpro/pacman/bin/pacman")

    def test_macos_without_brew_is_guided(self):
        plan = self._plan(["devkitarm"], family="macos", distro={}, pkg="")
        self.assertTrue(any(s.key == "homebrew" and s.guided
                            for s in plan.steps))

    # ---- Windows ---------------------------------------------------------

    def test_windows_plan_uses_winget_and_installer(self):
        plan = self._plan(["git", "python3", "devkitarm", "gcc"],
                          family="windows", distro={}, pkg="winget")
        keys = [s.key for s in plan.steps]
        self.assertIn("git-winget", keys)
        self.assertIn("python-winget", keys)
        self.assertIn("dkp-installer-download", keys)
        self.assertIn("devkitarm", keys)
        git = [s for s in plan.steps if s.key == "git-winget"][0]
        self.assertIn("winget", git.resolve_argv())
        self.assertIn("Git.Git", git.resolve_argv())
        dev = [s for s in plan.steps if s.key == "devkitarm"][0]
        self.assertIn("GBA", dev.detail)

    def test_windows_without_winget_guides_git(self):
        plan = self._plan(["git", "devkitarm"], family="windows",
                          distro={}, pkg="")
        git = [s for s in plan.steps if s.key == "git-manual"][0]
        self.assertTrue(git.guided)
        self.assertEqual(git.provides, ("git",))

    # ---- clipboard text ---------------------------------------------------

    def test_plan_copy_text_prefixes_sudo(self):
        plan = self._plan(["make", "devkitarm"])
        text = inst.plan_copy_text(plan)
        self.assertIn("sudo sh -c", text)
        self.assertIn("sudo dkp-pacman", text)
        self.assertIn("# PokeForge toolchain setup", text)


class TestRunner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-inst-")
        # nested so data_dir() (= sibling of the log dir) stays inside tmp
        os.environ["POKEFORGE_LOG_DIR"] = os.path.join(self.tmp, "logs")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.events = []

    def tearDown(self):
        os.environ.pop("POKEFORGE_LOG_DIR", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sink(self, kind, **data):
        self.events.append((kind, data))

    def _runner(self, **kw):
        return inst.InstallRunner(db=self.db, on_event=self._sink, **kw)

    def _kinds(self):
        return [e[0] for e in self.events]

    def test_streaming_success_and_failure(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("good", "ok step",
                           argv=[sys.executable, "-c", "print('alpha')"]))
        plan.add(inst.Step("bad", "bad step",
                           argv=[sys.executable, "-c",
                                 "import sys; sys.exit(3)"]))
        result = self._runner().run_plan(plan)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["bad"])
        kinds = self._kinds()
        self.assertIn("step-start", kinds)
        self.assertIn("out", kinds)
        self.assertIn("step-fail", kinds)
        outs = [e[1].get("line", "") for e in self.events
                if e[0] == "out"]
        self.assertTrue(any("alpha" in l for l in outs))
        self.assertTrue(result["log_path"])
        with open(result["log_path"]) as f:
            body = f.read()
        self.assertIn("alpha", body)
        self.assertIn("[exit 3]", body)

    def test_all_done_records_success(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("only", "only step",
                           argv=[sys.executable, "-c", "print('beta')"]))
        result = self._runner().run_plan(plan)
        self.assertTrue(result["ok"])
        self.assertEqual(result["failed"], [])
        self.assertIsInstance(result["ready"], bool)
        self.assertIsInstance(result["report"], dict)

    def test_guided_step_is_manual_not_executed(self):
        plan = inst.Plan("linux", "", "test")
        plan.add(inst.Step("man", "manual thing", guided=True,
                           url="https://example.org"))
        result = self._runner().run_plan(plan)
        self.assertEqual(result["manual"], ["man"])
        self.assertEqual(result["failed"], [])
        self.assertTrue(result["ok"])
        manual_events = [e for e in self.events if e[0] == "step-manual"]
        self.assertEqual(manual_events[0][1].get("url"),
                         "https://example.org")

    def test_resolved_provides_skip_step(self):
        # git exists on this machine -> a step that only provides git is
        # skipped without running
        self.assertTrue(shutil.which("git"))
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("gitstep", "would install git",
                           argv=[sys.executable, "-c", "print('nope')"],
                           provides=("git",)))
        result = self._runner().run_plan(plan)
        self.assertIn("gitstep", result["skipped"])
        self.assertNotIn("gitstep", result["failed"])

    def test_internal_marker_never_skips(self):
        # "_dkp_pacman" is an internal marker: the step must still run
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("install", "installs pacman wrapper",
                           argv=[sys.executable, "-c", "print('ran')"],
                           provides=("_dkp_pacman",)))
        result = self._runner().run_plan(plan)
        self.assertNotIn("install", result["skipped"])
        outs = [e[1].get("line", "") for e in self.events if e[0] == "out"]
        self.assertTrue(any("ran" in l for l in outs))

    # ---- fallback chains -------------------------------------------------

    def test_fallback_runs_after_primary_failure(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("withfb", "has a fallback",
                           argv=[sys.executable, "-c",
                                 "print('mirror 404'); import sys; sys.exit(1)"],
                           fallbacks=[{
                               "title": "second mirror",
                               "argv": [sys.executable, "-c",
                                        "print('fallback-win')"],
                               "copy_text": "echo fallback-win",
                           }]))
        result = self._runner().run_plan(plan)
        self.assertTrue(result["ok"])
        self.assertEqual(result["failed"], [])
        kinds = self._kinds()
        self.assertIn("step-fallback", kinds)
        self.assertIn("step-done", kinds)
        done = [e for e in self.events if e[0] == "step-done"][0][1]
        self.assertIn("second mirror", done.get("via") or "")
        outs = [e[1].get("line", "") for e in self.events if e[0] == "out"]
        self.assertTrue(any("fallback-win" in l for l in outs))
        with open(result["log_path"]) as f:
            body = f.read()
        self.assertIn("[fallback]", body)
        self.assertIn("[ok] withfb (via fallback 1: second mirror)", body)
        # the clipboard text lists the alternative as well
        self.assertIn("alternative 1", inst.plan_copy_text(plan))

    def test_step_fails_only_after_all_fallbacks(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("nofb", "all routes broken",
                           argv=[sys.executable, "-c", "import sys; sys.exit(1)"],
                           fallbacks=[
                               {"title": "fb A", "argv": [sys.executable,
                                                          "-c",
                                                          "import sys; sys.exit(2)"]},
                               {"title": "fb B", "argv": [sys.executable,
                                                          "-c",
                                                          "import sys; sys.exit(3)"]},
                           ]))
        result = self._runner().run_plan(plan)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["nofb"])
        fail_events = [e for e in self.events if e[0] == "step-fail"]
        self.assertEqual(len(fail_events), 1)
        self.assertIn("3 attempt(s) failed", fail_events[0][1]["error"])
        self.assertIn("exit code 3", fail_events[0][1]["error"])
        fallback_events = [e for e in self.events if e[0] == "step-fallback"]
        self.assertEqual(len(fallback_events), 2)
        self.assertEqual(fallback_events[0][1].get("next_title"), "fb A")
        with open(result["log_path"]) as f:
            body = f.read()
        self.assertIn("[exit 1]", body)
        self.assertIn("[exit 3]", body)

    def test_unresolvable_primary_uses_fallback(self):
        def _broken():
            raise inst.StepResolutionError("release lookup failed (offline)")
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("resfb", "primary cannot resolve",
                           argv=_broken,
                           fallbacks=[{"title": "mirror B",
                                       "argv": [sys.executable, "-c",
                                                "print('resolved-fb')"]}]))
        result = self._runner().run_plan(plan)
        self.assertTrue(result["ok"])
        self.assertEqual(result["failed"], [])
        outs = [e[1].get("line", "") for e in self.events if e[0] == "out"]
        self.assertTrue(any("resolved-fb" in l for l in outs))

    def test_all_attempts_unresolvable_become_manual(self):
        def _broken():
            raise inst.StepResolutionError("offline")
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("ghost", "nothing resolvable", argv=_broken,
                           fallbacks=[{"title": "also broken",
                                       "argv": _broken}]))
        result = self._runner().run_plan(plan)
        self.assertTrue(result["ok"])          # manual hand-off, not failure
        self.assertEqual(result["manual"], ["ghost"])
        self.assertEqual(result["failed"], [])
        manual = [e for e in self.events if e[0] == "step-manual"][0][1]
        self.assertIn("could not prepare the step", manual.get("detail", ""))

    def test_cancel_skips_fallbacks(self):
        plan = inst.Plan("linux", "apt", "test")
        cancel = threading.Event()
        cancel.set()
        plan.add(inst.Step("never", "cancelled step",
                           argv=[sys.executable, "-c", "print('x')"],
                           fallbacks=[{"title": "fb",
                                       "argv": [sys.executable, "-c",
                                                "print('y')"]}]))
        result = self._runner(cancel_event=cancel).run_plan(plan)
        self.assertTrue(result["cancelled"])
        self.assertNotIn("step-start", self._kinds())
        self.assertNotIn("step-fallback", self._kinds())

    def test_root_step_without_rights_becomes_script(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("root-step", "needs admin",
                           argv=[sys.executable, "-c", "print('root')"],
                           needs_root=True))
        result = self._runner(elevation="script").run_plan(plan)
        self.assertIn("root-step", result["manual"])
        self.assertTrue(result["script_path"])
        with open(result["script_path"]) as f:
            script = f.read()
        self.assertIn("sudo", script)
        self.assertIn("root", script)
        self.assertTrue(any(e[0] == "script-fallback" for e in self.events))
        self.assertTrue(result["ok"])  # manual step is not a failure

    def test_script_fallback_without_forcing(self):
        # no passwordless sudo / pkexec / terminal in the test environment;
        # resolve_elevation must land on the script fallback by itself
        mode, argv, script = inst.resolve_elevation(True, ["/bin/true"])
        if shutil.which("sudo"):
            try:
                import subprocess as sp
                ok = sp.run(["sudo", "-n", "true"],
                            capture_output=True).returncode == 0
            except Exception:
                ok = False
        else:
            ok = False
        if ok or shutil.which("pkexec"):
            self.skipTest("passwordless sudo/pkexec available - "
                          "cannot force the fallback here")
        self.assertEqual(mode, "script")
        self.assertTrue(script and os.path.exists(script))
        os.unlink(script)

    def _wait_for_out(self):
        deadline = 600
        while deadline:
            if any(e[0] == "out" for e in self.events):
                return
            import time
            time.sleep(0.05)
            deadline -= 1

    def test_cancel_stops_between_and_during(self):
        plan = inst.Plan("linux", "apt", "test")
        plan.add(inst.Step("slow", "slow step",
                           argv=[sys.executable, "-c",
                                 "import time; print('tick'); "
                                 "time.sleep(30)"]))
        cancel = threading.Event()
        cancel.set()
        result = self._runner(cancel_event=cancel).run_plan(plan)
        self.assertTrue(result["cancelled"])

        # cancel while the step streams (watchdog must kill the silent proc)
        self.events.clear()
        cancel2 = threading.Event()
        plan2 = inst.Plan("linux", "apt", "test")
        plan2.add(inst.Step("slow2", "slow step 2",
                            argv=[sys.executable, "-c",
                                  "import time; print('t2'); "
                                  "time.sleep(30)"]))
        runner = self._runner(cancel_event=cancel2)

        def late_cancel():
            self._wait_for_out()
            cancel2.set()

        threading.Thread(target=late_cancel, daemon=True).start()
        result = runner.run_plan(plan2)
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["ok"])  # interrupted step counts as stopped

    def test_env_for_dkp_pacman_falls_back_to_pacman(self):
        fake_bin = os.path.join(self.tmp, "dkpbin")
        os.makedirs(fake_bin)
        fake = os.path.join(fake_bin, "pacman")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho fake-pacman\n")
        os.chmod(fake, 0o755)
        old = inst._DKP_PACMAN_BIN_DIRS
        inst._DKP_PACMAN_BIN_DIRS = (fake_bin,)
        try:
            argv = ["dkp-pacman", "-Syyu", "devkitARM"]
            env = self._runner()._env_for(argv)
            self.assertTrue(env["PATH"].startswith(fake_bin))
            self.assertEqual(argv[0], fake)
        finally:
            inst._DKP_PACMAN_BIN_DIRS = old


class TestComponentOK(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-comp-")
        os.environ["POKEFORGE_LOG_DIR"] = self.tmp
        self.db = Database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        os.environ.pop("POKEFORGE_LOG_DIR", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_devkitarm_with_fake_root(self):
        root = _fake_devkitpro(os.path.join(self.tmp, "dkp"))
        os.environ["POKEFORGE_DEVKITPRO"] = root
        try:
            ok, detail = inst.component_ok("devkitarm", db=self.db)
            self.assertTrue(ok)
            self.assertEqual(detail, root)
        finally:
            os.environ.pop("POKEFORGE_DEVKITPRO", None)

    def test_devkitarm_missing(self):
        old = os.environ.get("POKEFORGE_DEVKITPRO")
        os.environ.pop("POKEFORGE_DEVKITPRO", None)
        os.environ["POKEFORGE_NO_SCAN"] = "1"
        try:
            ok, _ = inst.component_ok("devkitarm", db=self.db)
            self.assertFalse(ok)
        finally:
            os.environ.pop("POKEFORGE_NO_SCAN", None)
            if old:
                os.environ["POKEFORGE_DEVKITPRO"] = old

    def test_host_components_on_this_machine(self):
        self.assertTrue(inst.component_ok("git")[0])
        self.assertTrue(inst.component_ok("python3")[0])
        ok, detail = inst.component_ok("make")
        self.assertEqual((ok, detail), (bool(shutil.which("make")),
                                        shutil.which("make") or "not found"))


class TestDoctorReportShape(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-doc-")
        os.environ["POKEFORGE_LOG_DIR"] = self.tmp
        self.db = Database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        os.environ.pop("POKEFORGE_LOG_DIR", None)
        os.environ.pop("POKEFORGE_DEVKITPRO", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_report_has_components_missing_os(self):
        report = doctor.detect(db=self.db, refresh=True)
        for key in ("components", "missing", "os_family", "make_path",
                    "devkitpro"):
            self.assertIn(key, report)
        self.assertIn(report["os_family"], ("linux", "macos", "windows",
                                            "unknown"))
        self.assertEqual(sorted(report["components"].keys()),
                         ["devkitarm", "gcc", "git", "make", "python3"])
        self.assertEqual(report["missing"],
                         [k for k, v in report["components"].items()
                          if not v["ok"]])

    def test_ready_when_fake_toolchain_present(self):
        root = _fake_devkitpro(os.path.join(self.tmp, "dkp"))
        os.environ["POKEFORGE_DEVKITPRO"] = root
        report = doctor.detect(db=self.db, refresh=True)
        self.assertTrue(report["components"]["devkitarm"]["ok"])
        self.assertTrue(report["ready"])
        self.assertEqual(report["env"]["DEVKITARM"],
                         os.path.join(root, "devkitARM"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
