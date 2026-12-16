#!/usr/bin/env python3
# PF-020..025 — the visual battle-mechanics system: operation library,
# graph validation (structure + params + combinations), battle-script
# generation, persistence, transactional apply, and the C escape hatch.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pokeforge.db import Database
from pokeforge.services import mechanics
from fixture_builder import make_mini_checkout


class MechCtx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pokeforge-mech-")
        self.db = Database(os.path.join(self.tmp, "t.db"))
        self.checkout = make_mini_checkout(os.path.join(self.tmp, "expansion"))
        self.project = self.db.create_project("MechTest", base_path=self.checkout)
        self.pid = self.project["id"]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _move_model(self, nodes=None):
        return {"kind": "move_effect",
                "hit_graph": {"nodes": nodes if nodes is not None else [
                    {"id": "n1", "op": "deal_damage", "params": {"power_pct": 100},
                     "entry": True, "next": "n2"},
                    {"id": "n2", "op": "inflict_status",
                     "params": {"status": "STATUS1_SLEEP", "target": "target",
                                "chance": 30}},
                ]}}

    def _register_move(self, constant="MOVE_COMET_DIVE"):
        return self.db.create_entity("moves", self.pid, {
            "constant_name": constant, "move_id": 940, "name": "Comet Dive",
            "effect": "EFFECT_HIT", "type": "TYPE_FIRE", "pp": 10,
            "power": 80, "accuracy": 90,
            "category": "DAMAGE_CATEGORY_PHYSICAL", "target": "TARGET_SELECTED",
        })


class TestOperationLibrary(MechCtx):
    def test_catalog_lists_the_documented_ops(self):
        catalog = mechanics.op_catalog()
        ids = {op["id"] for op in catalog}
        for op in ("select_target", "deal_damage", "stat_change",
                   "inflict_status", "set_weather", "set_terrain",
                   "apply_recoil", "multi_hit", "if_condition",
                   "switch_out", "call_script", "custom_c_hook", "end"):
            self.assertIn(op, ids)
        move_catalog = mechanics.op_catalog("move_effect")
        self.assertIn("deal_damage", {o["id"] for o in move_catalog})
        self.assertNotIn("deal_damage", {o["id"]
                                        for o in mechanics.op_catalog("ability")})


class TestGraphValidation(MechCtx):
    def test_valid_move_model_passes(self):
        issues = mechanics.validate_model(self._move_model(), "move_effect")
        self.assertFalse(mechanics.blocking_issues(issues), issues)

    def test_unknown_op_rejected_with_known_list(self):
        issues = mechanics.validate_model(self._move_model(
            [{"id": "n1", "op": "explode_everything", "params": {}}]),
            "move_effect")
        self.assertTrue(any("explode_everything" in i for i in issues))
        self.assertTrue(any("known:" in i for i in issues))

    def test_out_of_range_param_rejected(self):
        issues = mechanics.validate_model(self._move_model(
            [{"id": "n1", "op": "deal_damage", "params": {"power_pct": 999}}]),
            "move_effect")
        self.assertTrue(any("out of range" in i for i in issues))

    def test_cycle_detected(self):
        issues = mechanics.validate_model(self._move_model(
            [{"id": "n1", "op": "stat_change", "params": {"stat": "attack",
                                                          "stages": 1},
              "entry": True, "next": "n2"},
             {"id": "n2", "op": "heal", "params": {"percent": 5},
              "next": "n1"}]),
            "move_effect")
        self.assertTrue(any("cycle" in i.lower() for i in issues))

    def test_dangling_edge_rejected(self):
        issues = mechanics.validate_model(self._move_model(
            [{"id": "n1", "op": "heal", "params": {"percent": 50},
              "entry": True, "next": "ghost"}]),
            "move_effect")
        self.assertTrue(any("ghost" in i for i in issues))

    def test_kind_restriction_enforced(self):
        issues = mechanics.validate_model(
            {"kind": "ability", "triggers": [
                {"event": "on_switch_in", "graph": {"nodes": [
                    {"id": "n1", "op": "multi_hit", "params": {"min_hits": 2,
                                                                "max_hits": 5}}]}}]},
            "ability")
        self.assertTrue(any("not available" in i for i in issues))

    def test_unsupported_combination_warns(self):
        issues = mechanics.validate_model(self._move_model([
            {"id": "n0", "op": "deal_damage", "params": {"power_pct": 100},
             "entry": True, "next": "n1"},
            {"id": "n1", "op": "multi_hit", "params": {"min_hits": 2,
                                                       "max_hits": 5},
             "next": "n2"},
            {"id": "n2", "op": "apply_recoil", "params": {"percent": 25}},
        ]), "move_effect")
        self.assertTrue(any("warning" in i.lower() and "recoil" in i.lower()
                             for i in issues))

    def test_branches_validate(self):
        model = {"kind": "move_effect", "hit_graph": {"nodes": [
            {"id": "n1", "op": "if_condition",
             "params": {"condition": {"kind": "chance", "chance": 30}},
             "entry": True, "then": "n2", "else": "n3"},
            {"id": "n2", "op": "inflict_status",
             "params": {"status": "STATUS1_SLEEP", "target": "target",
                        "chance": 100}},
            {"id": "n3", "op": "stat_change",
             "params": {"stat": "attack", "stages": -1, "target": "target"}},
        ]}}
        issues = mechanics.validate_model(model, "move_effect")
        self.assertFalse(mechanics.blocking_issues(issues), issues)


class TestAbilityStatusItemConditionModels(MechCtx):
    def test_ability_needs_a_valid_trigger(self):
        issues = mechanics.validate_model({"kind": "ability",
                                           "triggers": []}, "ability")
        self.assertTrue(mechanics.blocking_issues(issues))
        issues = mechanics.validate_model({"kind": "ability", "triggers": [
            {"event": "on_switch_in", "graph": {"nodes": []}}]}, "ability")
        self.assertFalse(mechanics.blocking_issues(issues))
        issues = mechanics.validate_model({"kind": "ability", "triggers": [
            {"event": "on_nonexistent_event", "graph": {"nodes": []}}]},
            "ability")
        self.assertTrue(any("trigger" in i for i in issues))

    def test_status_duration_rules(self):
        issues = mechanics.validate_model({"kind": "status", "properties": {
            "duration_type": "turns", "duration_turns": 99}}, "status")
        self.assertTrue(any("duration_turns" in i for i in issues))
        issues = mechanics.validate_model({"kind": "status", "properties": {
            "duration_type": "turns", "duration_turns": 3,
            "tick_timing": "end_of_turn", "dot_type": "no_dot"}},
            "status")
        self.assertFalse(mechanics.blocking_issues(issues))

    def test_item_context_and_consumption(self):
        issues = mechanics.validate_model({"kind": "item",
                                           "use_contexts": ["battle_use"],
                                           "consumption": "always",
                                           "graph": {"nodes": []}}, "item")
        self.assertFalse(mechanics.blocking_issues(issues))
        issues = mechanics.validate_model({"kind": "item",
                                           "use_contexts": ["nonsense"],
                                           "consumption": "maybe"},
                                          "item")
        self.assertTrue(mechanics.blocking_issues(issues))

    def test_condition_duration(self):
        issues = mechanics.validate_model({"kind": "condition",
                                           "properties": {"duration_turns": 5},
                                           "tick_graph": {"nodes": []}},
                                          "condition")
        self.assertFalse(mechanics.blocking_issues(issues))
        issues = mechanics.validate_model({"kind": "condition",
                                           "properties": {"duration_turns": 0}},
                                          "condition")
        self.assertTrue(mechanics.blocking_issues(issues))


class TestScriptGeneration(MechCtx):
    def test_move_script_has_label_and_canonical_prefix(self):
        script = mechanics.generate_battle_scripts(
            [{"kind": "move_effect", "entity_constant": "MOVE_COMET_DIVE",
              "graph": self._move_model()}],
            "battle_script_macros.s")
        self.assertIn("BattleScript_EffectCustomCometDive::", script)
        self.assertIn("attackcanceler", script)
        self.assertIn("accuracycheck", script)
        self.assertIn(".include", script)
        self.assertIn("Verify with a smart build", script)

    def test_condition_branch_emits_then_else_labels(self):
        script = mechanics.generate_battle_scripts(
            [{"kind": "move_effect", "entity_constant": "MOVE_COMET_DIVE",
              "graph": {"kind": "move_effect", "hit_graph": {"nodes": [
                  {"id": "n1", "op": "if_condition",
                   "params": {"condition": {"kind": "chance", "chance": 30}},
                   "entry": True, "then": "n2", "else": "n3"},
                  {"id": "n2", "op": "inflict_status",
                   "params": {"status": "STATUS1_SLEEP", "target": "target",
                              "chance": 100}},
                  {"id": "n3", "op": "stat_change",
                   "params": {"stat": "attack", "stages": -1,
                              "target": "target"}}]}}}],
            "battle_script_macros.s")
        self.assertIn("bs_EffectCustomCometDive_b1:", script)  # then-label
        self.assertIn("bs_EffectCustomCometDive_e1:", script)  # else-label
        self.assertIn("bs_EffectCustomCometDive_f1:", script)  # join-label

    def test_invalid_models_are_skipped_not_emitted(self):
        script = mechanics.generate_battle_scripts(
            [{"kind": "ability", "entity_constant": "ABILITY_BAD",
              "graph": {"kind": "ability", "triggers": []}}],
            "battle_script_macros.s")
        self.assertIn("SKIPPED", script)

    def test_effects_enum_and_table_blocks(self):
        rows = [{"kind": "move_effect", "entity_constant": "MOVE_COMET_DIVE",
                 "graph": self._move_model()}]
        enum = mechanics.effect_enum_block(rows)
        self.assertEqual(enum, "EFFECT_CUSTOM_COMET_DIVE,")
        table = mechanics.effect_table_block(rows)
        self.assertIn("[EFFECT_CUSTOM_COMET_DIVE] = BattleScript_EffectCustomCometDive,",
                      table)

    def test_c_hook_notes_document_the_escape_hatch(self):
        notes = mechanics.c_hook_notes({"kind": "ability",
                                        "entity_constant": "ABILITY_STORMDRAIN_X"})
        self.assertIn("battle_util.c", notes)
        self.assertIn(mechanics.SCRIPTS_FILE, notes)


class TestPersistenceAndApply(MechCtx):
    def test_save_rejects_invalid_and_persists_valid(self):
        self._register_move()
        with self.assertRaises(mechanics.MechanicError):
            mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                   "MOVE_COMET_DIVE",
                                   {"kind": "move_effect",
                                    "hit_graph": {"nodes": [
                                        {"id": "n1", "op": "nonsense",
                                         "params": {}}]}})
        row = mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                     "MOVE_COMET_DIVE", self._move_model())
        self.assertIn("BattleScript_EffectCustomCometDive", row["generated_script"])
        loaded = self.db.find_mechanic(self.pid, "move_effect", "MOVE_COMET_DIVE")
        self.assertEqual(loaded["graph"]["hit_graph"]["nodes"][0]["op"],
                         "deal_damage")

    def test_apply_writes_scripts_enums_and_table(self):
        self._register_move()
        mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                "MOVE_COMET_DIVE", self._move_model())
        result = mechanics.apply_all_mechanics(self.db, self.pid)
        self.assertTrue(result["ok"], result)
        written = {f["path"] for f in result["files"]}
        self.assertIn("src/data/battle_scripts/pokeforge_effects.s", written)
        self.assertIn("include/constants/battle_move_effects.h", written)
        self.assertIn("src/battle_scripts.c", written)
        script = open(os.path.join(
            self.checkout, "src/data/battle_scripts/pokeforge_effects.s")).read()
        self.assertIn("BattleScript_EffectCustomCometDive::", script)
        header = open(os.path.join(
            self.checkout, "include/constants/battle_move_effects.h")).read()
        self.assertIn("EFFECT_CUSTOM_COMET_DIVE", header)
        table = open(os.path.join(self.checkout, "src/battle_scripts.c")).read()
        self.assertIn("MECHANICS_TABLE", table)

    def test_apply_is_idempotent(self):
        self._register_move()
        mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                "MOVE_COMET_DIVE", self._move_model())
        first = mechanics.apply_all_mechanics(self.db, self.pid)
        script_after_first = open(os.path.join(
            self.checkout, "src/data/battle_scripts/pokeforge_effects.s")).read()
        second = mechanics.apply_all_mechanics(self.db, self.pid)
        script_after_second = open(os.path.join(
            self.checkout, "src/data/battle_scripts/pokeforge_effects.s")).read()
        self.assertEqual(script_after_first, script_after_second)
        self.assertTrue(second["ok"])

    def test_move_apply_includes_mechanics_files(self):
        from pokeforge.services import apply_engine
        self._register_move()
        mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                "MOVE_COMET_DIVE", self._move_model())
        plan, plan_id = apply_engine.build_plan(
            self.db, self.pid, "edit", "moves",
            entity_id=self.db.find_by_constant("moves", "MOVE_COMET_DIVE",
                                               self.pid)["id"])
        result = apply_engine.apply_plan(self.db, plan_id)
        files = [f["path"] for f in result["files"]]
        self.assertIn("src/data/battle_scripts/pokeforge_effects.s", files)

    def test_delete_cleans_up(self):
        self._register_move()
        mechanics.save_mechanic(self.db, self.pid, "move_effect",
                                "MOVE_COMET_DIVE", self._move_model())
        mechanics.apply_all_mechanics(self.db, self.pid)
        mechanics.delete_mechanic(self.db, self.pid, "move_effect",
                                  "MOVE_COMET_DIVE", base_path=self.checkout)
        self.assertIsNone(self.db.find_mechanic(self.pid, "move_effect",
                                                "MOVE_COMET_DIVE"))


class TestTransformationModel(MechCtx):
    """PF-024: advanced form transformation editor rules."""

    def test_reversion_validation(self):
        from pokeforge.services import forms
        self.assertFalse(forms.validate_transformation(
            {"reversion": "revert_after_turns", "duration_turns": 4}))
        self.assertTrue(forms.validate_transformation(
            {"reversion": "revert_after_turns", "duration_turns": 0}))
        self.assertTrue(forms.validate_transformation(
            {"reversion": "revert_if_weather"}))
        self.assertFalse(forms.validate_transformation(
            {"reversion": "revert_if_weather", "weather": "WEATHER_RAIN"}))
        self.assertTrue(forms.validate_transformation(
            {"temporary": True, "reversion": "permanent"}))

    def test_transformation_persists_and_notes(self):
        from pokeforge.services import forms
        base = self.db.create_entity("species", self.pid, {
            "constant_name": "SPECIES_MORPHMON", "species_id": 2400,
            "species_name": "Morphmon", "types": '["TYPE_FIRE"]',
            "abilities": '["ABILITY_BLAZE"]', "egg_groups": '["EGG_GROUP_FIELD"]',
            "growth_rate": "GROWTH_MEDIUM_FAST", "body_color": "BODY_COLOR_RED",
            "description": "A transformation model test species.",
            "learnset_moves": [], "evolutions": [], "cry_id": "CRY_BULBASAUR",
        })
        form = forms.add_form(self.db, self.pid, "SPECIES_MORPHMON",
                             {"species_name": "Mega Morphmon"},
                             template="mega", trigger_item="ITEM_GLIMMORANITE")
        updated = forms.set_form_transformation(self.db, self.pid, form["id"], {
            "reversion": "revert_after_turns", "duration_turns": 3,
            "temporary": True, "revert_stats_restore": True})
        reloaded = self.db.get_form(form["id"])
        self.assertEqual(reloaded["transformation"]["reversion"],
                         "revert_after_turns")
        notes = forms.transformation_notes(reloaded)
        self.assertIn("revert_after_turns", notes)


if __name__ == "__main__":
    unittest.main()
