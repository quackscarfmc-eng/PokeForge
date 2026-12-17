#!/usr/bin/env python3
# PF-103 — the managed setup environment: versioned toolchain manifest,
# verified resumable downloads (SHA-256 before anything is installed),
# disk-space preflight, cooperative cancellation, offline mode, per-user
# install root and the Setup status screen (Installed / Missing /
# Unsupported / Update available).
#
# Download machinery is exercised against real local files (file:// URLs
# with computed digests), so no network access is needed or used.

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import setup_manager, tx_journal
from fixture_builder import make_mini_checkout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _make_archive(directory: str, name: str, files) -> str:
    path = os.path.join(directory, name)
    with zipfile.ZipFile(path, "w") as zf:
        for rel, content in files:
            zf.writestr(rel, content)
    return path


class ManagedCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-setup-")
        self.serve = os.path.join(self.tmp, "serve")
        os.makedirs(self.serve)
        self.old_env = {}
        for key in ("POKEFORGE_TOOLCHAIN_MANIFEST", "POKEFORGE_MANAGED_ROOT",
                    "POKEFORGE_OFFLINE", "XDG_DATA_HOME"):
            self.old_env[key] = os.environ.get(key)
        os.environ["POKEFORGE_MANAGED_ROOT"] = os.path.join(self.tmp, "managed")
        os.environ.pop("POKEFORGE_OFFLINE", None)
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self._manifest = None

    def tearDown(self):
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fixture_manifest(self, with_digest=True, version="1.0.0"):
        archive = _make_archive(self.serve, "tool-%s.zip" % version,
                                [("bin/tool", "#!/bin/sh\necho tool %s\n" % version),
                                 ("VERSION", version)])
        digest = tx_journal.sha256_file(archive)
        manifest = {
            "schema": 1,
            "manifest_version": 1,
            "components": {
                "tool": {
                    "label": "Test Toolchain",
                    "source": "test fixture (%s)" % self.serve,
                    "redistributable": False,
                    "pinned_version": version,
                    "versions": {
                        version: {
                            "linux-x86_64": {
                                "url": "file://" + archive,
                                "sha256": digest if with_digest else None,
                                "size": os.path.getsize(archive),
                                "format": "zip",
                            },
                            "macos-x86_64": {
                                "url": "file://" + archive,
                                "sha256": digest if with_digest else None,
                                "size": os.path.getsize(archive),
                                "format": "zip",
                            },
                            "windows-x86_64": {
                                "url": "file://" + archive,
                                "sha256": digest if with_digest else None,
                                "size": os.path.getsize(archive),
                                "format": "zip",
                            },
                        }
                    },
                }
            },
        }
        path = os.path.join(self.tmp, "manifest.json")
        with open(path, "w") as f:
            json.dump(manifest, f)
        os.environ["POKEFORGE_TOOLCHAIN_MANIFEST"] = path
        return manifest


class ToolchainManifestTests(ManagedCtx):
    def test_shipped_manifest_is_valid(self):
        os.environ.pop("POKEFORGE_TOOLCHAIN_MANIFEST", None)
        manifest = setup_manager.toolchain_manifest()
        self.assertEqual(manifest["schema"], setup_manager.MANIFEST_SCHEMA)
        self.assertIn("devkitarm", manifest["components"])
        for key in ("make", "git", "emulator"):
            self.assertIn(key, manifest["components"])
        # every version entry names its source + digest route
        for entry in manifest["components"].values():
            self.assertTrue(entry["source"])
            for version in entry["versions"].values():
                for plat in version.values():
                    self.assertIn("url", plat)
                    self.assertIn("sha256", plat)

    def test_component_spec_resolves_platform(self):
        self._fixture_manifest()
        spec = setup_manager.component_spec("tool")
        self.assertEqual(spec["version"], "1.0.0")
        self.assertTrue(spec["url"].startswith("file://"))
        self.assertTrue(spec["sha256"])

    def test_component_without_platform_is_unsupported(self):
        manifest = self._fixture_manifest()
        # drop every platform except an exotic one
        manifest["components"]["tool"]["versions"]["1.0.0"] = {
            "plan9-x86_64": {"url": "file://x", "sha256": "x", "size": 1,
                             "format": "zip"}}
        with open(os.environ["POKEFORGE_TOOLCHAIN_MANIFEST"], "w") as f:
            json.dump(manifest, f)
        with self.assertRaises(setup_manager.SetupError) as cm:
            setup_manager.component_spec("tool")
        self.assertIn("no artifact for", str(cm.exception))


class DownloadTests(ManagedCtx):
    def test_verified_download_and_install(self):
        self._fixture_manifest()
        messages = []
        lock = setup_manager.install_component("tool", progress_cb=messages.append)
        self.assertEqual(lock["version"], "1.0.0")
        self.assertTrue(lock["sha256"])
        self.assertTrue(os.path.isdir(lock["install_dir"]))
        self.assertTrue(os.path.isfile(os.path.join(lock["install_dir"], "VERSION")))
        self.assertTrue(any("no admin rights" in m for m in messages))
        # install lock is queryable -> status becomes Installed
        self.assertEqual(setup_manager.installed_version("tool")["version"], "1.0.0")

    def test_corrupted_download_is_refused(self):
        self._fixture_manifest()
        spec = setup_manager.component_spec("tool")
        # corrupt the served archive AFTER the manifest pinned its digest
        with open(spec["url"].replace("file://", ""), "ab") as f:
            f.write(b"tampered")
        with self.assertRaises(setup_manager.IntegrityError) as cm:
            setup_manager.download_component(spec)
        self.assertIn("integrity check FAILED", str(cm.exception))
        # nothing was installed
        self.assertIsNone(setup_manager.installed_version("tool"))

    def test_missing_digest_never_installs_silently(self):
        """The trust boundary: no published digest -> NO auto-install; the
        user is routed to the guided official installer."""
        self._fixture_manifest(with_digest=False)
        spec = setup_manager.component_spec("tool")
        with self.assertRaises(setup_manager.SetupError) as cm:
            setup_manager.download_component(spec)
        self.assertIn("no published digest", str(cm.exception))
        self.assertIn("guided official installer", str(cm.exception))

    def test_download_is_resumable(self):
        self._fixture_manifest()
        spec = setup_manager.component_spec("tool")
        dest = os.path.join(setup_manager.downloads_dir(),
                            os.path.basename(spec["url"]))
        # simulate an interrupted download: half the bytes are already there
        source = spec["url"].replace("file://", "")
        with open(source, "rb") as src:
            head = src.read()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest + ".part", "wb") as f:
            f.write(head[:len(head) // 2])
        got = setup_manager.download_component(spec)
        self.assertEqual(got, dest)
        self.assertEqual(tx_journal.sha256_file(dest), spec["sha256"])

    def test_cancellation_is_cooperative(self):
        self._fixture_manifest()
        spec = setup_manager.component_spec("tool")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(setup_manager.DownloadCancelled):
            setup_manager.download_component(spec, cancel_event=cancel)

    def test_offline_mode_refuses_network(self):
        self._fixture_manifest()
        spec = setup_manager.component_spec("tool")
        os.environ["POKEFORGE_OFFLINE"] = "1"
        with self.assertRaises(setup_manager.OfflineMode):
            setup_manager.download_component(spec)
        # and via the settings key
        os.environ.pop("POKEFORGE_OFFLINE", None)
        self.db.set_setting("offline_mode", "1")
        with self.assertRaises(setup_manager.OfflineMode):
            setup_manager.download_component(spec, db=self.db)
        self.db.set_setting("offline_mode", "0")

    def test_disk_preflight(self):
        self._fixture_manifest()
        with self.assertRaises(setup_manager.SetupError) as cm:
            setup_manager.preflight_disk(os.path.join(self.tmp, "dl"),
                                         needed_bytes=10 ** 15)
        self.assertIn("not enough disk space", str(cm.exception))
        setup_manager.preflight_disk(os.path.join(self.tmp, "dl"),
                                     needed_bytes=1024)  # fine


class SetupStatusTests(ManagedCtx):
    def test_status_states_for_fresh_environment(self):
        self._fixture_manifest()
        checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        project = self.db.create_project("S", base_path=checkout)
        status = setup_manager.setup_status(self.db, project)
        self.assertEqual(status["engine"]["state"], setup_manager.INSTALLED)
        self.assertIn("expansion-master-2026-12", json.dumps(status["engine"]["lock"]))
        self.assertEqual(status["toolchain"]["state"], setup_manager.MISSING)
        keys = {c["key"]: c["state"] for c in status["toolchain"]["components"]}
        self.assertEqual(keys["tool"], setup_manager.MISSING)
        self.assertFalse(status["offline"])

    def test_status_after_managed_install_and_update(self):
        self._fixture_manifest()
        checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        project = self.db.create_project("S", base_path=checkout)
        setup_manager.install_component("tool")
        status = setup_manager.setup_status(self.db, project)
        tool = next(c for c in status["toolchain"]["components"]
                    if c["key"] == "tool")
        self.assertEqual(tool["state"], setup_manager.INSTALLED)
        # a NEW manifest pin makes it "Update available"
        archive = _make_archive(self.serve, "tool-2.0.0.zip",
                                [("bin/tool", "v2"), ("VERSION", "2.0.0")])
        manifest = setup_manager.toolchain_manifest()
        manifest["components"]["tool"]["pinned_version"] = "2.0.0"
        manifest["components"]["tool"]["versions"]["2.0.0"] = {
            "linux-x86_64": {"url": "file://" + archive,
                             "sha256": tx_journal.sha256_file(archive),
                             "size": os.path.getsize(archive), "format": "zip"},
            "macos-x86_64": {"url": "file://" + archive, "sha256": None,
                             "size": 0, "format": "zip"},
            "windows-x86_64": {"url": "file://" + archive, "sha256": None,
                               "size": 0, "format": "zip"},
        }
        with open(os.environ["POKEFORGE_TOOLCHAIN_MANIFEST"], "w") as f:
            json.dump(manifest, f)
        status2 = setup_manager.setup_status(self.db, project)
        tool2 = next(c for c in status2["toolchain"]["components"]
                     if c["key"] == "tool")
        self.assertEqual(tool2["state"], setup_manager.UPDATE_AVAILABLE)

    def test_engine_drift_in_status(self):
        self._fixture_manifest()
        checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        project = self.db.create_project("S", base_path=checkout)
        with open(os.path.join(checkout, "include", "constants", "moves.h"),
                  "a") as f:
            f.write("// drift\n")
        status = setup_manager.setup_status(self.db, project)
        self.assertEqual(status["engine"]["state"], setup_manager.INSTALLED)
        self.assertIn("changed outside PokeForge", status["engine"]["detail"])
        self.assertTrue(status["engine"]["changed"])

    def test_project_without_checkout_reports_missing_engine(self):
        project = self.db.create_project("Bare")
        status = setup_manager.setup_status(self.db, project)
        self.assertEqual(status["engine"]["state"], setup_manager.MISSING)


if __name__ == "__main__":
    unittest.main()
