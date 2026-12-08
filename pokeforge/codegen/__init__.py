# PokeForge — code generators for pokeemerald-expansion
# Python port of src/lib/poke-codegen.ts, rewritten to target the CURRENT
# pokeemerald-expansion master layout (enum markers, per-file species info,
# moves_info.h / abilities.h / items.h tables, trainers.party syntax).
#
# The generators produce two things:
#   1. section-tagged snippets ("// ---- N. file ----") used for the change
#      plan preview and the code-package export;
#   2. precise entry builders (species_info_entry, move_info_entry, ...)
#      shared with the apply engine, which patches the real checkout.
#
# Split into emit.py (C emitters), validate.py (rules) and plan.py (model);
# this __init__ re-exports the full historical codegen.* surface.

from __future__ import annotations

from .emit import (constant_to_folder, level_up_learnset_array,
                   move_info_entry, resolve_gfx, species_info_entry,
                   to_pascal_case, trainer_party_block, trainer_party_label,
                   type_info_entry, ability_entry, item_entry,
                   generate_ability_code, generate_encounters_code,
                   generate_item_code, generate_move_code,
                   generate_species_code, generate_status_code,
                   generate_trainer_code, generate_type_code)
from .validate import (ValidationIssue, validate_ability,
                        validate_constant_name, validate_encounter,
                        validate_item, validate_move, validate_species,
                        validate_status, validate_trainer, validate_type)
from .plan import ChangePlan, ChangeStep, plan_to_markdown

__all__ = [
    "ChangePlan", "ChangeStep", "ValidationIssue",
    "ability_entry", "constant_to_folder", "item_entry",
    "level_up_learnset_array", "move_info_entry", "plan_to_markdown",
    "resolve_gfx", "species_info_entry", "to_pascal_case",
    "trainer_party_block", "trainer_party_label", "type_info_entry",
    "generate_ability_code", "generate_encounters_code",
    "generate_item_code", "generate_move_code", "generate_species_code",
    "generate_status_code", "generate_trainer_code", "generate_type_code",
    "validate_ability", "validate_constant_name", "validate_encounter",
    "validate_item", "validate_move", "validate_species",
    "validate_status", "validate_trainer", "validate_type",
]
