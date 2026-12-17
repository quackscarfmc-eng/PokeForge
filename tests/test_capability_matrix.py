#!/usr/bin/env python3
# PF-102 — the capability matrix: machine-readable, one source of truth,
# four explicit feature states; apply/build gates enforce the specific
# feature status (never a broad "checkout is supported" label).

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.compat import (IncompatibleExpansion, READ_ONLY, SUPPORTED,
                               UNKNOWN, UNSUPPORTED, capability_matrix,
                               ensure_supported, feature_status,
                               matrix_for_checkout)
from fixture_builder import make_mini_checkout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ManifestTests(unittest.TestCase):
    def test_manifests_exist_for_every_profile(self):
        from pokeforge.compat import PROFILES
        for profile in PROFILES:
            manifest = capability_matrix.load_manifest(profile["id"])
            self.assertIsNotNone(manifest, "missing manifest for %s" % profile["id"])
            self.assertEqual(manifest["schema"], capability_matrix.MANIFEST_SCHEMA)
            self.assertEqual(sorted(manifest["features"]),
                             sorted(capability_matrix.FEATURES if False else
                                    __import__("pokeforge.compat.profiles",
                                               fromlist=["FEATURES"]).FEATURES))
            for name, info in manifest["features"].items():
                self.assertIn(info["state"], capability_matrix.STATES)

    def test_manifest_requirements_match_profiles_py(self):
        """The manifest is GENERATED: the anchors can never drift from the
        apply engine's actual expectations."""
        from pokeforge.compat import PROFILES
        built = capability_matrix.build_all_manifests()
        for profile in PROFILES:
            on_disk = capability_matrix.load_manifest(profile["id"])
            self.assertEqual(on_disk, built[profile["id"]],
                             "%s manifest is stale — run scripts/gen_compat_docs.py"
                             % profile["id"])

    def test_declared_states_cover_every_feature(self):
        for pid, states in capability_matrix.DECLARED_STATES.items():
            from pokeforge.compat.profiles import FEATURES
            missing = set(FEATURES) - set(states)
            self.assertFalse(missing, "profile %s missing states: %s" % (pid, missing))


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pf-cap-")
        self.master = make_mini_checkout(os.path.join(self.tmp, "master"))
        self.legacy = make_mini_checkout(os.path.join(self.tmp, "legacy"), "legacy")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_master_feature_states(self):
        for feature in ("species", "move", "mechanics", "encounters", "trainers"):
            status = feature_status(self.master, feature)
            self.assertEqual(status.state, SUPPORTED, feature)

    def test_maps_is_read_only_on_master(self):
        status = feature_status(self.master, "maps")
        self.assertEqual(status.state, READ_ONLY)
        with self.assertRaises(IncompatibleExpansion) as cm:
            ensure_supported(self.master, "maps")
        self.assertIn("read-only", str(cm.exception))

    def test_legacy_is_read_only_everywhere(self):
        for feature in ("species", "move", "encounters"):
            status = feature_status(self.legacy, feature)
            self.assertEqual(status.state, READ_ONLY, feature)
            with self.assertRaises(IncompatibleExpansion):
                ensure_supported(self.legacy, feature)

    def test_supported_profile_with_missing_anchor_reports_unsupported(self):
        """The docs example: a master-family checkout where mechanics is
        NOT supported because the battle-script table is missing — with the
        exact missing anchor named."""
        for rel in ("src/battle_scripts.c", "src/battle_script_commands.c",
                    "src/data/battle_scripts.c"):
            full = os.path.join(self.master, rel)
            if os.path.isfile(full):
                os.remove(full)
        status = feature_status(self.master, "mechanics")
        self.assertEqual(status.state, UNSUPPORTED)
        self.assertTrue(any("gBattleScriptsForMoveEffects" in str(m)
                            for m in status.missing))
        with self.assertRaises(IncompatibleExpansion) as cm:
            ensure_supported(self.master, "mechanics")
        self.assertIn("gBattleScriptsForMoveEffects", str(cm.exception))

    def test_unrecognised_layout_is_unknown_not_guessy(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        status = feature_status(empty, "species")
        self.assertEqual(status.state, UNKNOWN)
        with self.assertRaises(IncompatibleExpansion) as cm:
            ensure_supported(empty, "species")
        self.assertIn("does not match any pinned compatibility profile",
                      str(cm.exception))

    def test_matrix_for_checkout_lists_every_feature(self):
        matrix = matrix_for_checkout(self.master)
        self.assertEqual(len(matrix), len(_features()))
        states = {e["feature"]: e["state"] for e in matrix}
        self.assertEqual(states["species"], SUPPORTED)
        self.assertEqual(states["maps"], READ_ONLY)

    def test_matrix_entries_explain_missing_anchors(self):
        matrix = matrix_for_checkout(self.legacy)
        entry = next(e for e in matrix if e["feature"] == "species")
        self.assertEqual(entry["state"], READ_ONLY)
        self.assertTrue(entry["explanation"])


class DocsTests(unittest.TestCase):
    def test_docs_are_generated_and_in_sync(self):
        docs = os.path.join(ROOT, "docs", "compatibility.md")
        self.assertTrue(os.path.isfile(docs), "docs/compatibility.md is missing")
        with open(docs, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("GENERATED", content)
        self.assertIn("`supported`", content)
        self.assertIn("`read_only`", content)
        self.assertIn("`unknown`", content)
        self.assertIn("expansion-master-2026-12", content)
        self.assertIn("expansion-legacy-1.6", content)
        # the file must match a fresh generation (PF-108 gate)
        self.assertEqual(content, capability_matrix.generate_docs(),
                         "docs/compatibility.md is stale — run "
                         "scripts/gen_compat_docs.py")


def _features():
    from pokeforge.compat.profiles import FEATURES
    return FEATURES


if __name__ == "__main__":
    unittest.main()
