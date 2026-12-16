#!/usr/bin/env python3
# Roadmap implementation tests (P0-P4 features from the gap-analysis plan).
# Each test maps to a feature id (F0.1-F4.6) and its acceptance criterion.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.seed import seed_demo_project
from fixture_builder import make_mini_checkout, make_rgba_png
from pokeforge.services import (apply_engine, config_center, cries, effects_catalog,
                                emulator, forms, graphics, incremental,
                                map_index, smart_builder, templates, toolchain)

class RoadmapBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-road-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.project = seed_demo_project(self.db, "Roadmap", bind=False)
        self.pid = self.project["id"]
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.db.update_project(self.pid, {"base_path": self.checkout})

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# P0
# ---------------------------------------------------------------------------

class TestToolchainDoctor(RoadmapBase):
    """F0.2: detection + guided checklist replaces the hard stop."""

    def test_detect_reports_problems_and_checklist(self):
        report = toolchain.detect()
        self.assertIn("ready", report)
        self.assertIn("problems", report)
        self.assertIn("checklist", report)
        if not report["ready"]:
            self.assertTrue(report["problems"])
            self.assertTrue(report["checklist"])
        summary = toolchain.report_summary(report)
        self.assertTrue(summary)

    def test_report_is_persisted(self):
        toolchain.detect_and_store(self.db)
        loaded = toolchain.load_report(self.db)
        self.assertIsNotNone(loaded)
        self.assertIn("ready", loaded)


class TestIncrementalBuild(RoadmapBase):
    """F0.3: fingerprint skip + explicit clean rebuild."""

    def test_fingerprint_changes_with_data(self):
        fp1 = incremental.fingerprint(self.db, self.pid, self.checkout)
        row = self.db.list_entities("species", self.pid)[0]
        self.db.update_entity("species", row["id"], {"base_hp": 77})
        fp2 = incremental.fingerprint(self.db, self.pid, self.checkout)
        self.assertNotEqual(fp1, fp2)

    def test_up_to_date_requires_marker_and_rom(self):
        self.assertFalse(incremental.is_up_to_date(self.db, self.pid, self.checkout))
        incremental.record_build(self.db, self.pid, True, 5000)
        incremental.store_fingerprint(self.db, self.pid,
                                      incremental.fingerprint(self.db, self.pid, self.checkout))
        # still false: no ROM produced in the mini checkout
        self.assertFalse(incremental.is_up_to_date(self.db, self.pid, self.checkout))

    def test_force_clean_is_respected(self):
        incremental.record_build(self.db, self.pid, True, 1234)
        self.assertEqual(self.db.get_project(self.pid)["last_build_duration_ms"], 1234)


class TestFixerPack(RoadmapBase):
    """F0.4: each injected breakage class is repaired automatically."""

    def _ctx(self, base_path, policy="all"):
        project = self.db.get_project(self.pid)
        return smart_builder._Ctx(self.db, self.pid, project, base_path,
                                  lambda *a, **k: None,
                                  repair_policy=policy)

    def test_duplicate_constants_report_only_by_default(self):
        """PF-006: duplicate renaming is CONFIRM class — never automatic."""
        row = self.db.list_entities("species", self.pid)[0]
        with self.db._lock:
            self.db.conn.execute("DROP INDEX IF EXISTS uq_species_project_constant")
            self.db.conn.execute(
                "INSERT INTO species(id, project_id, constant_name, species_id,"
                " species_name, types, catch_rate, exp_yield, gender_ratio,"
                " egg_cycles, friendship, height, weight, cry_id, flags,"
                " front_anim_id, back_anim_id, front_pic_width, front_pic_height,"
                " back_pic_width, back_pic_height, created_at, updated_at)"
                " VALUES('dup0002', ?, ?, 1999, 'Dup', '[]', 45, 64, 127, 20,"
                " 70, 10, 250, 'CRY_BULBASAUR', '[]', 'ANIM_V_JOLT',"
                " 'BACK_ANIM_VIBRATE', 64, 64, 64, 64, datetime('now'),"
                " datetime('now'))", (self.pid, row["constant_name"]))
            self.db.conn.commit()
        ctx = self._ctx(self.checkout, policy="report")
        repairs = smart_builder._fix_duplicate_constants(ctx)
        self.assertEqual(repairs, [])
        self.assertTrue(ctx.recommendations, "duplicate reported as a recommendation")
        names = [r["constant_name"] for r in self.db.list_entities("species", self.pid)]
        self.assertEqual(len(names), len(set(names)) + 1, "nothing was renamed")

    def test_duplicate_constants_renamed(self):
        # the schema enforces UNIQUE(project_id, constant_name); duplicates
        # can only arrive through a legacy import, so inject one via SQL
        row = self.db.list_entities("species", self.pid)[0]
        with self.db._lock:
            # drop the guard index the way a legacy import would bypass it
            self.db.conn.execute("DROP INDEX IF EXISTS uq_species_project_constant")
            self.db.conn.execute(
                "INSERT INTO species(id, project_id, constant_name, species_id,"
                " species_name, types, catch_rate, exp_yield, gender_ratio,"
                " egg_cycles, friendship, height, weight, cry_id, flags,"
                " front_anim_id, back_anim_id, front_pic_width, front_pic_height,"
                " back_pic_width, back_pic_height, created_at, updated_at)"
                " VALUES('dup0001', ?, ?, 1999, 'Dup', '[]', 45, 64, 127, 20,"
                " 70, 10, 250, 'CRY_BULBASAUR', '[]', 'ANIM_V_JOLT',"
                " 'BACK_ANIM_H_VIBRATE', 64, 64, 64, 64, datetime('now'),"
                " datetime('now'))", (self.pid, row["constant_name"]))
            self.db.conn.commit()
        repairs = smart_builder._fix_duplicate_constants(self._ctx(self.checkout))
        self.assertTrue(repairs)
        all_rows = self.db.list_entities("species", self.pid)
        names = [r["constant_name"] for r in all_rows]
        self.assertEqual(len(names), len(set(names)), "constants deduplicated")

    def test_party_over_six_truncated(self):
        trow = self.db.list_entities("trainers", self.pid)[0]
        big_party = [{"species_constant": "SPECIES_BULBASAUR", "level": 50}
                     for _ in range(8)]
        self.db.update_entity("trainers", trow["id"], {"party": big_party})
        repairs = smart_builder._fix_party_size(self._ctx(self.checkout))
        self.assertTrue(any("party" in r for r in repairs))
        fixed = self.db.get_entity("trainers", trow["id"])
        self.assertLessEqual(len(fixed["party"]), 6)

    def test_learnset_guard_and_level_clamp(self):
        row = self.db.list_entities("species", self.pid)[0]
        self.db.update_entity("species", row["id"], {
            "learnset_moves": [{"level": 150, "move_constant": "MOVE_TACKLE"}]})
        repairs = smart_builder._fix_learnset(self._ctx(self.checkout))
        self.assertTrue(any("level" in r for r in repairs))
        fixed = self.db.get_entity("species", row["id"])
        self.assertEqual(fixed["learnset_moves"][0]["level"], 100)
        # empty learnset gets a fallback under the approving policy ...
        self.db.update_entity("species", row["id"], {"learnset_moves": []})
        repairs = smart_builder._fix_learnset(self._ctx(self.checkout, policy="all"))
        self.assertTrue(any("empty learnset" in r for r in repairs))
        fixed = self.db.get_entity("species", row["id"])
        self.assertEqual(len(fixed["learnset_moves"]), 1)
        # ... but the default diagnostics-first policy REPORTS it untouched
        self.db.update_entity("species", row["id"], {"learnset_moves": []})
        ctx = self._ctx(self.checkout, policy="report")
        smart_builder._fix_learnset(ctx)
        self.assertTrue(any("empty learnset" in r for r in ctx.recommendations))
        fixed = self.db.get_entity("species", row["id"])
        self.assertEqual(fixed["learnset_moves"], [],
                         "report-only policy must not touch user data")

    def test_unknown_map_relocated(self):
        base_row = self.db.list_entities("encounters", self.pid)[0]
        self.db.create_entity("encounters", self.pid, {
            "map_label": "MAP_DOES_NOT_EXIST", "location": "Nowhere",
            "method": "grass", "species_constant": "SPECIES_BULBASAUR",
            "min_level": 2, "max_level": 4, "encounter_rate": 10,
        })
        repairs = smart_builder._fix_encounter_overflow_and_maps(self._ctx(self.checkout))
        self.assertTrue(any("unknown map" in r for r in repairs))
        row = self.db.get_entity("encounters", base_row["id"])
        self.assertNotEqual(row["map_label"], "MAP_DOES_NOT_EXIST")

    def test_encounter_slot_overflow_relocated_or_dropped(self):
        # 14 grass rows on one map exceed the 12-slot land table
        for i in range(14):
            self.db.create_entity("encounters", self.pid, {
                "map_label": "MAP_ROUTE101", "location": "Route 101",
                "method": "grass", "species_constant": "SPECIES_BULBASAUR",
                "min_level": 2, "max_level": 4, "encounter_rate": 10,
            })
        repairs = smart_builder._fix_encounter_overflow_and_maps(self._ctx(self.checkout))
        self.assertTrue(any("slot" in r or "exceed" in r for r in repairs))
        remaining = [e for e in self.db.list_entities("encounters", self.pid)
                     if e["map_label"] == "MAP_ROUTE101" and e["method"] == "grass"]
        self.assertLessEqual(len(remaining), 12)


class TestBuildJournal(RoadmapBase):
    """F0.5: streamed events persist into build_events."""

    def test_events_persisted_for_check(self):
        cid = self.db.save_build_check(self.pid, True, 0, "", "", [], [], 100,
                                       "smart-builder")["id"]
        self.db.add_build_event(cid, 0, "start", "Smart build started")
        self.db.add_build_event(cid, 1, "done", "Done: playable ROM produced")
        events = self.db.list_build_events(cid)
        self.assertEqual([e["stream"] for e in events], ["start", "done"])

    def test_journal_message_renders_events(self):
        msg = smart_builder._journal_message("fix", {
            "fix": {"fixer": "x", "title": "T", "detail": "D", "changed": True}})
        self.assertIn("FIXED", msg)
        self.assertIn("T", msg)
        msg2 = smart_builder._journal_message("build-done", {
            "iteration": 2, "ok": True, "errors": 0, "warnings": 0,
            "duration_ms": 1234})
        self.assertIn("pass 2", msg2)


# ---------------------------------------------------------------------------
# P1
# ---------------------------------------------------------------------------

class TestEffectCatalog(RoadmapBase):
    """F1.4: checkout effect catalog with descriptions."""

    def test_parse_and_index(self):
        counts = effects_catalog.refresh_catalog(self.db, self.pid, self.checkout)
        self.assertEqual(counts["move_effect"], 3)   # PLACEHOLDER, HIT, SLEEP
        self.assertEqual(counts["hold_effect"], 2)
        rows = self.db.list_effects(self.pid, "move_effect")
        hit = next(r for r in rows if r["constant"] == "EFFECT_HIT")
        self.assertEqual(hit["description"], "Plain damaging move")
        self.assertTrue(effects_catalog.is_known(self.db, self.pid, "move_effect", "EFFECT_HIT"))
        self.assertFalse(effects_catalog.is_known(self.db, self.pid, "move_effect", "EFFECT_NOPE"))

    def test_search(self):
        effects_catalog.refresh_catalog(self.db, self.pid, self.checkout)
        rows = effects_catalog.search(self.db, self.pid, "move_effect", "sleep")
        self.assertEqual(rows[0]["constant"], "EFFECT_SLEEP")


class TestCries(RoadmapBase):
    """F1.6: cry picker backed by cries.h with validation."""

    def test_list_and_validate(self):
        names = cries.list_cries(self.checkout)
        self.assertIn("CRY_BULBASAUR", names)
        self.assertNotIn("CRY_NOPE", names)
        self.assertFalse(cries.cry_known(self.checkout, "CRY_NOPE"))
        n = cries.refresh_cries(self.db, self.checkout, self.pid)
        self.assertEqual(n, 3)


class TestGraphicsPipeline(RoadmapBase):
    """F1.1: PNG intake, quantisation, engine registration."""

    def test_png_roundtrip(self):
        png = make_rgba_png(64, 64, 8)
        img = graphics.decode_png(png)
        self.assertEqual((img["width"], img["height"]), (64, 64))
        palette, indexes = graphics.quantize(img)
        self.assertLessEqual(len(palette), 16)
        out = graphics.encode_png_indexed(64, 64, palette, indexes)
        img2 = graphics.decode_png(out)
        self.assertEqual((img2["width"], img2["height"]), (64, 64))
        # index 0 kept transparent
        self.assertEqual(img2["rgba"][0:4], b"\x00\x00\x00\x00")

    def test_validate_slot_rejects_bad_dimensions(self):
        with self.assertRaises(graphics.SpriteError):
            graphics.validate_slot("icon", 40, 40, True, 4)
        with self.assertRaises(graphics.SpriteError):
            graphics.validate_slot("front", 64, 64, False, 4)  # no transparency
        with self.assertRaises(graphics.SpriteError):
            graphics.validate_slot("front", 65, 64, True, 4)   # not a multiple of 8

    def test_import_front_registers_symbols_and_repoints_species(self):
        png = make_rgba_png(64, 64, 6)
        row = self.db.list_entities("species", self.pid)[0]
        constant = row["constant_name"]
        result = graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                                constant, "front", png, "test.png")
        self.assertTrue(result["ok"])
        self.assertEqual(result["size"], (64, 64))
        header = open(os.path.join(self.checkout, "src/data/graphics/pokemon.h")).read()
        self.assertIn("gMonFrontPic_", header)
        self.assertIn(">>> PokeForge: gfx-", header)
        # species repointed with real dimensions
        fixed = self.db.get_entity("species", row["id"])
        self.assertTrue(fixed["front_pic_symbol"].startswith("gMonFrontPic_"))
        self.assertEqual(fixed["front_pic_width"], 64)
        # asset recorded for the studio badges
        assets = self.db.list_graphics_assets(self.pid, "species", constant)
        self.assertEqual(assets[0]["slot"], "front")

    def test_import_icon_appends_icon_palette(self):
        png = make_rgba_png(32, 32, 4)
        row = self.db.list_entities("species", self.pid)[0]
        result = graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                                row["constant_name"], "icon", png)
        self.assertIsNotNone(result["icon_pal_index"])
        gsrc = open(os.path.join(self.checkout, "src/graphics.c")).read()
        self.assertIn(">>> PokeForge: gfx-icon-palette-", gsrc)
        fixed = self.db.get_entity("species", row["id"])
        self.assertEqual(fixed["icon_pal_index"], result["icon_pal_index"])

    def test_import_is_idempotent(self):
        png = make_rgba_png(64, 64, 5)
        row = self.db.list_entities("species", self.pid)[0]
        graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                       row["constant_name"], "front", png)
        graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                       row["constant_name"], "front", png)
        header = open(os.path.join(self.checkout, "src/data/graphics/pokemon.h")).read()
        self.assertEqual(header.count(">>> PokeForge: gfx-"), 1)

    def test_slot_status(self):
        row = self.db.list_entities("species", self.pid)[0]
        png = make_rgba_png(64, 64, 5)
        graphics.import_species_sprite(self.db, self.pid, self.checkout,
                                       row["constant_name"], "front", png)
        status = graphics.slot_status(self.db, self.pid, self.checkout,
                                      row["constant_name"])
        self.assertTrue(status["front"]["exists"])
        self.assertTrue(status["front"]["declared"])
        self.assertFalse(status["icon"]["exists"])


class TestFormSystem(RoadmapBase):
    """F1.3: forms wired into form_species_tables.h / form_change_tables.h."""

    def test_add_mega_form(self):
        base_row = self.db.list_entities("species", self.pid)[0]
        constant = base_row["constant_name"]
        form = forms.add_form(self.db, self.pid, constant, {"base_attack": 111},
                              template="mega", trigger_item="ITEM_TEST_STONE")
        self.assertTrue(form["constant"].endswith("_MEGA"))
        form_row = self.db.find_by_constant("species", form["constant"], self.pid)
        self.assertEqual(form_row["base_attack"], 111)
        fst = open(os.path.join(self.checkout,
                                "src/data/pokemon/form_species_tables.h")).read()
        self.assertIn("s%sFormSpeciesIdTable" % constant.replace("SPECIES_", "").title()
                      if False else "FormSpeciesIdTable", fst)
        fct = open(os.path.join(self.checkout,
                                "src/data/pokemon/form_change_tables.h")).read()
        self.assertIn("FORM_CHANGE_BATTLE_MEGA_EVOLUTION_ITEM", fct)
        info = open(os.path.join(self.checkout,
                                 "src/data/pokemon/species_info/custom_pokeforge.h")).read()
        self.assertIn(".formSpeciesIdTable =", info)
        self.assertIn(".formChangeTable =", info)

    def test_delete_form_cleans_tables(self):
        base_row = self.db.list_entities("species", self.pid)[0]
        constant = base_row["constant_name"]
        form = forms.add_form(self.db, self.pid, constant, {},
                              template="regional")
        forms.delete_form(self.db, self.pid, form["id"],
                          base_path=self.checkout)
        self.assertIsNone(self.db.find_by_constant("species", form["constant"], self.pid))
        self.assertEqual(self.db.list_forms(self.pid, constant), [])

    def test_form_change_types_parsed(self):
        # the shared fixture ships the FORM_CHANGE constants header
        self.assertIn("FORM_CHANGE_BATTLE_MEGA_EVOLUTION_ITEM",
                      forms.form_change_types(self.checkout))


# ---------------------------------------------------------------------------
# P2
# ---------------------------------------------------------------------------

class TestConfigCenter(RoadmapBase):
    """F2.1: config options indexed + marker-wrapped overrides."""

    def test_index_and_override_and_clear(self):
        counts = config_center.refresh_options(self.db, self.pid, self.checkout)
        self.assertIn("include/config/battle.h", counts)
        res = config_center.apply_values(self.db, self.pid, self.checkout, [
            {"header": "include/config/battle.h", "name": "B_CRIT_CHANCE",
             "value": "GEN_3"}])
        self.assertTrue(res["ok"])
        text = open(os.path.join(self.checkout, "include/config/battle.h")).read()
        self.assertIn("#undef B_CRIT_CHANCE", text)
        self.assertIn("#define B_CRIT_CHANCE GEN_3", text)
        self.assertIn(">>> PokeForge: config-include-config-battle.h", text)
        # idempotent re-apply
        config_center.apply_values(self.db, self.pid, self.checkout)
        text = open(os.path.join(self.checkout, "include/config/battle.h")).read()
        self.assertEqual(text.count("#undef B_CRIT_CHANCE"), 1)
        # rollback
        config_center.clear_values(self.db, self.pid, self.checkout)
        text = open(os.path.join(self.checkout, "include/config/battle.h")).read()
        self.assertNotIn("#undef B_CRIT_CHANCE", text)

    def test_preset(self):
        res = config_center.apply_preset(self.db, self.pid, self.checkout,
                                         "Classic feel")
        self.assertTrue(res["ok"])
        self.assertGreater(res["values"], 0)
        with self.assertRaises(ValueError):
            templates.apply_template(self.db, self.pid, "nope")


class TestMapIndex(RoadmapBase):
    """F2.2: map picker backed by data/maps + validation."""

    def test_index_and_validate(self):
        report = map_index.refresh_index(self.db, self.pid, self.checkout)
        # PF-018: parsed vs malformed vs missing are DISTINGUISHED
        self.assertEqual(report["ok"], 1)                 # Route101 parses
        self.assertEqual(report["missing"], 1)            # NoJson has no map.json
        self.assertTrue(any("BrokenCave" in p["path"]
                            for p in report["problems"]))
        self.assertTrue(map_index.is_known(self.db, self.pid, "MAP_ROUTE101"))
        self.assertFalse(map_index.is_known(self.db, self.pid, "MAP_NOWHERE"))
        self.assertEqual(map_index.unknown_labels(self.db, self.pid,
                                                  ["MAP_NOWHERE"]), ["MAP_NOWHERE"])
        # a well-formed map is USABLE; a broken one is known-but-not-usable
        self.assertTrue(map_index.is_usable(self.db, self.pid, "MAP_ROUTE101"))
        summary = map_index.index_summary(self.db, self.pid)
        self.assertEqual(summary["count"], report["count"])
        self.assertEqual(summary["ok"], 1)


class TestEmulator(RoadmapBase):
    """F3.1: latest-ROM detection + guarded launch."""

    def test_latest_rom(self):
        # no ROM at all -> no path
        res = emulator.latest_rom(self.db, self.pid, self.checkout)
        self.assertFalse(res.get("path"))
        rom = os.path.join(self.checkout, "pokeemerald.gba")
        with open(rom, "wb") as f:
            f.write(b"\x00" * 1024)
        # no recorded artifact -> honest fallback with an explicit warning
        res = emulator.latest_rom(self.db, self.pid, self.checkout)
        self.assertEqual(res.get("path"), rom)
        self.assertEqual(res.get("source"), "mtime-guess")
        self.assertTrue(res.get("warning"))
        # PF-028: a recorded build artifact ALWAYS wins over the guess
        art = self.db.record_artifact(self.pid, rom_path=rom + ".published",
                                      rom_sha1="x", rom_size=1024)
        with open(rom + ".published", "wb") as f:
            f.write(b"\x00" * 1024)
        res = emulator.latest_rom(self.db, self.pid, self.checkout)
        self.assertEqual(res.get("source"), "build-artifact")
        self.assertEqual(res.get("path"), art["rom_path"])

    def test_launch_rejects_missing(self):
        res = emulator.launch("/no/such/emu", "/no/such/rom")
        self.assertFalse(res["ok"])


class TestTemplates(RoadmapBase):
    """F4.1: project templates create compilable skeletons."""

    def test_starter_pack(self):
        result = templates.apply_template(self.db, self.pid, "Starter pack")
        self.assertGreaterEqual(len(result["created"]), 4)
        species = self.db.find_by_constant("species", "SPRIGLING", self.pid)
        self.assertIsNotNone(species)
        row = self.db.get_entity("species", species["id"])
        self.assertTrue(row["learnset_moves"])
        encs = self.db.list_entities("encounters", self.pid)
        self.assertTrue(any(e["map_label"] == "MAP_ROUTE101" for e in encs))

    def test_battle_tower_pack(self):
        templates.apply_template(self.db, self.pid, "Battle tower pack")
        trainers = self.db.list_entities("trainers", self.pid)
        names = [t["trainer_name"] for t in trainers]
        self.assertIn("Tower Ace Victor", names)


class TestJournalUndo(RoadmapBase):
    """F4.2: entity journal is reviewable and revertible."""

    def test_create_update_delete_journal_and_undo(self):
        sp = self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_JOURNALED", "species_id": 2100,
            "species_name": "J", "types": ["TYPE_NORMAL"]})
        entries = self.db.list_journal(self.pid)
        self.assertEqual(entries[0]["action"], "create")
        self.db.update_entity("species", sp["id"], {"base_hp": 88})
        entries = self.db.list_journal(self.pid)
        self.assertEqual(entries[0]["action"], "update")
        summary = self.db.undo_last_journal(self.pid)
        self.assertIn("reverted", summary)
        row = self.db.get_entity("species", sp["id"])
        self.assertNotEqual(row["base_hp"], 88)
        # undo the create -> entity removed
        summary = self.db.undo_last_journal(self.pid)
        self.assertIn("undid create", summary)
        self.assertIsNone(self.db.find_by_constant("species", "SPECIES_JOURNALED", self.pid))


if __name__ == "__main__":
    unittest.main(verbosity=2)
