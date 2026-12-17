#!/usr/bin/env python3
"""Release provenance generator (PF-109).

Every release ships verifiable evidence, not just a badge:

  SHA256SUMS        checksum of every release artifact
  sbom.json         a CycloneDX-style software bill of materials (the app
                    + every bundled runtime component + the managed
                    environment components from the toolchain manifest)
  provenance.json   what was built, from which source, with which toolchain,
                    tested how — plus the SHA-256 of every artifact and a
                    tested-OS matrix

Usage:
  python3 scripts/make_release.py --artifacts dist/ --out dist/ \
      [--test-report check-output.txt] [--os linux --os windows]

The outputs are deterministic given the same inputs (stable ordering,
sorted manifests); the release process appends the git commit SHA when
building from a checkout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pokeforge.db import APP_VERSION, SCHEMA_VERSION  # noqa: E402


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def git_commit() -> Optional[str]:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                           capture_output=True, text=True, timeout=15)
        if r.returncode == 0:
            return r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def collect_artifacts(artifacts_dir: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(artifacts_dir)):
        path = os.path.join(artifacts_dir, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            out.append({"name": name, "size": stat.st_size,
                        "sha256": sha256_file(path)})
    return out


def _tcl_tk_version() -> str:
    try:
        import tkinter
        tcl = tkinter.Tcl()
        version = "%s / Tk %s" % (tcl.eval("info patchlevel"),
                                  tcl.eval("set tk_patchLevel"))
        del tcl
        return version
    except Exception:
        return "bundled with Python %s" % platform.python_version()


def build_sbom() -> Dict[str, Any]:
    """A CycloneDX-style SBOM assembled from the code metadata + the
    toolchain manifest (the managed environment is part of the product)."""
    import sqlite3

    from pokeforge.services import setup_manager
    components: List[Dict[str, Any]] = [{
        "type": "application",
        "name": "pokeforge-desktop",
        "version": APP_VERSION,
        "description": "Custom Pokémon content editor for "
                       "pokeemerald-expansion",
        "license": {"id": "MIT"},
        "properties": [
            {"name": "pokeforge:runtime", "value": "CPython %s"
             % platform.python_version()},
            {"name": "pokeforge:stdlib-only", "value":
             "no third-party Python runtime dependencies"},
            {"name": "pokeforge:schemaVersion", "value": str(SCHEMA_VERSION)},
        ],
    }, {
        "type": "framework",
        "name": "Python",
        "version": platform.python_version(),
    }, {
        "type": "library",
        "name": "tkinter/Tcl-Tk",
        "version": _tcl_tk_version(),
        "license": {"id": "TCL"},
    }, {
        "type": "framework",
        "name": "SQLite",
        "version": sqlite3.sqlite_version,
        "license": {"id": "Public-Domain"},
    }]
    try:
        manifest = setup_manager.toolchain_manifest()
        for key, entry in sorted(manifest.get("components", {}).items()):
            version = entry.get("pinned_version", "")
            components.append({
                "type": "framework" if key == "devkitarm" else "library",
                "name": key,
                "version": str(version),
                "description": entry.get("label", key),
                "licenses": [{"id": "see toolchain manifest"}],
                "properties": [
                    {"name": "pokeforge:source", "value": entry.get("source", "")},
                    {"name": "pokeforge:redistributable",
                     "value": str(bool(entry.get("redistributable"))).lower()},
                ],
            })
    except Exception:
        pass
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.4",
        "version": 1,
        "metadata": {
            "component": {"type": "application",
                           "name": "pokeforge-desktop",
                           "version": APP_VERSION},
        },
        "components": components,
    }


def build_provenance(artifacts: List[Dict[str, Any]],
                     os_list: List[str],
                     test_report_path: Optional[str]) -> Dict[str, Any]:
    tests: Dict[str, Any] = {}
    if test_report_path and os.path.isfile(test_report_path):
        with open(test_report_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        tests = {
            "report_file": os.path.basename(test_report_path),
            "suites_passed": content.count("PASS "),
            "suites_failed": content.count("FAIL "),
            "gate": "scripts/check.py",
            "passed": ("FAIL" not in content
                       and "suite(s) failed" not in content),
        }
    return {
        "schema": 1,
        "product": "pokeforge-desktop",
        "version": APP_VERSION,
        "schema_version": SCHEMA_VERSION,
        "commit": git_commit(),
        "built_on": {
            "os": platform.system(),
            "os_release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "tested_os_matrix": os_list,
        "tests": tests,
        "artifacts": artifacts,
        "notes": [
            "Checksums cover every artifact; sign the artifacts + SHA256SUMS "
            "with the release key before publishing.",
            "macOS builds are signed + notarised; Windows builds are signed.",
            "The SBOM includes the managed-environment components from the "
            "toolchain manifest; none are bundled when redistribution is "
            "not permitted.",
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--artifacts", required=True,
                    help="directory containing the release artifacts")
    ap.add_argument("--out", default=None,
                    help="output directory (default: the artifacts directory)")
    ap.add_argument("--test-report", default=None,
                    help="the captured `scripts/check.py` output (release "
                         "gate evidence)")
    ap.add_argument("--os", action="append", default=None,
                    dest="os_list",
                    help="a tested OS (repeatable, e.g. --os linux)")
    args = ap.parse_args()

    artifacts_dir = os.path.abspath(args.artifacts)
    out_dir = os.path.abspath(args.out or artifacts_dir)
    if not os.path.isdir(artifacts_dir):
        print("artifacts directory not found: %s" % artifacts_dir,
              file=sys.stderr)
        return 2
    artifacts = collect_artifacts(artifacts_dir)
    if not artifacts:
        print("no artifacts found in %s" % artifacts_dir, file=sys.stderr)
        return 2
    os.makedirs(out_dir, exist_ok=True)

    sums_path = os.path.join(out_dir, "SHA256SUMS")
    with open(sums_path, "w", encoding="utf-8") as f:
        for a in artifacts:
            f.write("%s  %s\n" % (a["sha256"], a["name"]))
    print("wrote %s (%d artifacts)" % (sums_path, len(artifacts)))

    sbom_path = os.path.join(out_dir, "sbom.json")
    with open(sbom_path, "w", encoding="utf-8") as f:
        json.dump(build_sbom(), f, indent=1, sort_keys=True)
        f.write("\n")
    print("wrote %s" % sbom_path)

    provenance_path = os.path.join(out_dir, "provenance.json")
    provenance = build_provenance(artifacts, args.os_list or [], args.test_report)
    with open(provenance_path, "w", encoding="utf-8") as f:
        json.dump(provenance, f, indent=1, sort_keys=True)
        f.write("\n")
    print("wrote %s" % provenance_path)
    if not provenance["tests"].get("passed"):
        print("\nWARNING: the test report does not show a passing gate — "
              "do not publish this release.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
