#!/usr/bin/env python3
# PF-109 — release provenance: every release ships verifiable evidence
# (SHA-256 sums of all artifacts, an SBOM, a provenance manifest with the
# commit SHA, build host, tested-OS matrix and the test-gate report).

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

PY = sys.executable
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "scripts", "make_release.py")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-prov-")
        self.artifacts = os.path.join(self.tmp, "dist")
        os.makedirs(self.artifacts)
        for name, blob in (("pokeforge-linux", b"binary A"),
                           ("pokeforge-windows.exe", b"binary B" * 100)):
            with open(os.path.join(self.artifacts, name), "wb") as f:
                f.write(blob)
        self.report = os.path.join(self.tmp, "check-output.txt")
        with open(self.report, "w") as f:
            f.write("PASS  unit: logic + codegen + db (1.0s)\n"
                    "PASS  PF-001/010: transactions (0.2s)\n"
                    "All non-GUI suites passed.\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args):
        return subprocess.run([PY, SCRIPT, *args], capture_output=True,
                              text=True, timeout=120, cwd=ROOT)

    def test_generates_sums_sbom_and_provenance(self):
        proc = self._run("--artifacts", self.artifacts,
                         "--test-report", self.report,
                         "--os", "linux", "--os", "windows")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        sums = os.path.join(self.artifacts, "SHA256SUMS")
        sbom = os.path.join(self.artifacts, "sbom.json")
        provenance = os.path.join(self.artifacts, "provenance.json")
        for path in (sums, sbom, provenance):
            self.assertTrue(os.path.isfile(path), path)

        # SHA256SUMS covers EVERY artifact with real, verifiable digests
        import hashlib
        with open(sums) as f:
            lines = [line.split() for line in f.read().splitlines()]
        self.assertEqual(len(lines), 2)
        for digest, name in lines:
            h = hashlib.sha256()
            with open(os.path.join(self.artifacts, name), "rb") as f2:
                h.update(f2.read())
            self.assertEqual(h.hexdigest(), digest)

        # the SBOM names the app + the managed-environment components
        with open(sbom) as f:
            data = json.load(f)
        names = {c["name"] for c in data["components"]}
        self.assertIn("pokeforge-desktop", names)
        self.assertIn("devkitarm", names)
        self.assertIn("SQLite", names)

        # the provenance records the test gate + tested OS matrix
        with open(provenance) as f:
            prov = json.load(f)
        self.assertEqual(prov["product"], "pokeforge-desktop")
        self.assertEqual(prov["tests"]["suites_passed"], 2)
        self.assertTrue(prov["tests"]["passed"])
        self.assertEqual(prov["tested_os_matrix"], ["linux", "windows"])
        self.assertEqual(len(prov["artifacts"]), 2)
        self.assertIn("commit", prov)

    def test_failing_test_report_warns(self):
        with open(self.report, "a") as f:
            f.write("FAIL  something (0.1s)\n1 suite(s) failed\n")
        proc = self._run("--artifacts", self.artifacts,
                         "--test-report", self.report)
        self.assertEqual(proc.returncode, 0)   # generation succeeds...
        self.assertIn("WARNING", proc.stderr)  # ...but publishing is flagged
        with open(os.path.join(self.artifacts, "provenance.json")) as f:
            prov = json.load(f)
        self.assertFalse(prov["tests"]["passed"])

    def test_deterministic_output(self):
        self._run("--artifacts", self.artifacts, "--test-report", self.report)
        with open(os.path.join(self.artifacts, "provenance.json")) as f:
            first = f.read()
        os.remove(os.path.join(self.artifacts, "provenance.json"))
        os.remove(os.path.join(self.artifacts, "sbom.json"))
        os.remove(os.path.join(self.artifacts, "SHA256SUMS"))
        self._run("--artifacts", self.artifacts, "--test-report", self.report)
        with open(os.path.join(self.artifacts, "provenance.json")) as f:
            second = f.read()
        self.assertEqual(first, second)

    def test_missing_artifacts_directory(self):
        proc = self._run("--artifacts", os.path.join(self.tmp, "nope"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not found", proc.stderr)


if __name__ == "__main__":
    unittest.main()
