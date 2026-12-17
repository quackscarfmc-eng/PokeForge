#!/usr/bin/env python3
# PF-110 — CLI automation: the same application services the GUI uses,
# callable from a shell (project validate, apply --dry-run, build, export,
# import, recover, test-rom, doctor, setup status).

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge import cli
from pokeforge.db import Database
from fixture_builder import make_mini_checkout

PY = sys.executable
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CliCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-cli-")
        self.db_path = os.path.join(self.tmp, "cli.db")
        self.db = Database(self.db_path)
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "co"))
        self.project = self.db.create_project("CliProj", base_path=self.checkout)
        self.pid = self.project["id"]
        self.db.create_entity("moves", self.pid, {
            "constant_name": "MOVE_CLI", "move_id": 1455, "name": "CliMove",
            "effect": "EFFECT_HIT", "power": 30, "type": "TYPE_WATER",
            "category": "DAMAGE_CATEGORY_SPECIAL", "target": "TARGET_SELECTED",
            "pp": 15, "accuracy": 100, "priority": 0, "crit_stage": 0,
            "flags": json.dumps([]),
        })
        self.db.close()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args):
        return subprocess.run(
            [PY, "-m", "pokeforge", "--db", self.db_path, *args],
            capture_output=True, text=True, cwd=ROOT, timeout=180)

    def test_help_lists_every_command(self):
        proc = self.run_cli("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for command in ("doctor", "project", "apply", "build", "export",
                        "import", "recover", "test-rom", "setup"):
            self.assertIn(command, proc.stdout)

    def test_doctor(self):
        proc = self.run_cli("doctor")
        self.assertIn("doctor", proc.stdout)
        self.assertIn("python", proc.stdout)
        # git is present in the test environment; doctor exits 0/1 but never
        # crashes either way
        self.assertIn(proc.returncode, (0, 1))

    def test_project_list_and_info(self):
        proc = self.run_cli("project", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CliProj", proc.stdout)
        proc = self.run_cli("project", "info", "CliProj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pinned:", proc.stdout)
        self.assertIn("capabilities:", proc.stdout)
        self.assertIn("species", proc.stdout)

    def test_project_validate_reports_health(self):
        proc = self.run_cli("project", "validate", "CliProj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Project health", proc.stdout)

    def test_project_validate_fails_on_broken_project(self):
        db = Database(self.db_path)
        db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_BROKEN", "species_id": 2000,
            "species_name": "Broken",
            "types": json.dumps(["TYPE_GHOST_TYPE"]),
            "abilities": json.dumps(["ABILITY_MISSING"]),
            "learnset_moves": [{"level": 1, "move_constant": "MOVE_NOTHING"}],
            "evolutions": [],
        })
        db.close()
        proc = self.run_cli("project", "validate", "CliProj")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("error", proc.stdout)

    def test_apply_dry_run_writes_nothing(self):
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        before = open(target).read()
        proc = self.run_cli("apply", "CliProj", "--entity", "moves",
                            "--constant", "MOVE_CLI", "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Patch preview", proc.stdout)
        self.assertIn("MOVE_CLI", proc.stdout)
        self.assertIn("Entities affected", proc.stdout)
        # nothing was written
        self.assertEqual(open(target).read(), before)

    def test_apply_for_real(self):
        proc = self.run_cli("apply", "CliProj", "--entity", "moves",
                            "--constant", "MOVE_CLI")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("applied moves MOVE_CLI", proc.stdout)
        target = os.path.join(self.checkout, "include", "constants", "moves.h")
        self.assertIn("MOVE_CLI", open(target).read())

    def test_apply_unknown_entity_fails_cleanly(self):
        proc = self.run_cli("apply", "CliProj", "--entity", "moves",
                            "--constant", "MOVE_MISSING", "--dry-run")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not found", proc.stderr)

    def test_recover_clean_project(self):
        proc = self.run_cli("recover", "CliProj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("No unresolved transactions", proc.stdout)

    def test_recover_after_crash(self):
        # crash a child exactly after the first replacement, then recover
        # through the CLI (fresh process, like a user would)
        child = os.path.join(ROOT, "tests", "crash_child.py")
        proc = subprocess.run(
            [PY, child, self.db_path, self.checkout, self.pid, "replace:0"],
            capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(proc.returncode, 70)
        proc = self.run_cli("recover", "CliProj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("rolled back", proc.stdout)
        # the project is byte-identical to its pre-crash state
        moves_h = open(os.path.join(self.checkout, "include",
                                    "constants", "moves.h")).read()
        self.assertNotIn("crash-a", moves_h)

    def test_export_and_import_round_trip(self):
        dest = os.path.join(self.tmp, "cli.pforge")
        proc = self.run_cli("export", "CliProj", dest)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("exported CliProj", proc.stdout)
        proc = self.run_cli("import", dest, "--name", "CliProj2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("imported as 'CliProj2'", proc.stdout)
        db = Database(self.db_path)
        imported = [p for p in db.list_projects()
                    if p["name"] == "CliProj2"][0]
        rows = db.list_entities("moves", imported["id"])
        self.assertEqual(rows[0]["constant_name"], "MOVE_CLI")
        db.close()

    def test_test_rom(self):
        # build a fake ROM artifact for the project
        rom = os.path.join(self.tmp, "pokeemerald.gba")
        _make_rom(rom)
        db = Database(self.db_path)
        db.record_artifact(self.pid, rom, rom_sha1="x",
                           rom_size=os.path.getsize(rom))
        db.close()
        proc = self.run_cli("test-rom", "CliProj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Boot to title", proc.stdout)
        self.assertIn("[PASS]", proc.stdout)

    def test_test_rom_without_rom(self):
        proc = self.run_cli("test-rom", "CliProj")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("No ROM found", proc.stderr)

    def test_setup_status(self):
        proc = self.run_cli("setup", "status")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Setup status", proc.stdout)
        self.assertIn("engine", proc.stdout)
        self.assertIn("toolchain", proc.stdout)
        self.assertIn("emulator", proc.stdout)

    def test_setup_install_refuses_unknown_component(self):
        proc = self.run_cli("setup", "install", "not-a-component")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown toolchain component", proc.stderr)

    def test_no_arguments_still_routes_to_gui_help(self):
        # `python -m pokeforge` with no args starts the GUI; without a
        # display it must fail with an actionable message, never a crash
        env = dict(os.environ)
        env.pop("DISPLAY", None)
        proc = subprocess.run([PY, "-m", "pokeforge"], capture_output=True,
                              text=True, timeout=60, cwd=ROOT, env=env)
        self.assertNotEqual(proc.returncode, 0)
        combined = proc.stderr + proc.stdout
        self.assertTrue("display" in combined.lower() or "tkinter" in combined,
                        combined)


def _make_rom(path: str) -> None:
    logo = bytes((
        0x24, 0xFF, 0xAE, 0x51, 0x69, 0x9A, 0xA2, 0x21, 0x3D, 0x84, 0x82, 0x0A,
        0x84, 0xE4, 0x09, 0xAD, 0x11, 0x24, 0x8B, 0x98, 0xC0, 0x81, 0x7F, 0x21,
        0xA3, 0x52, 0xBE, 0x19, 0x93, 0x09, 0xCE, 0x2B))
    blob = bytearray(b"\x00" * (1024 * 1024))
    struct.pack_into("<I", blob, 0x00, 0x08000000)
    blob[0x04:0x04 + len(logo)] = logo
    blob[0xA0:0xA8] = b"POKEEMER"
    blob[0xAC:0xB0] = b"BPEE"
    blob[0x200:0x200 + 8] = b"CliMove\x00"     # the project's move name
    chk = 0
    for i in range(0xA0, 0xBD):
        chk += -blob[i] - 1
    blob[0xBD] = chk & 0xFF
    with open(path, "wb") as f:
        f.write(bytes(blob))


if __name__ == "__main__":
    unittest.main()
