# PokeForge — expansion compatibility framework (PF-011, PF-012)
#
# Versioned compatibility profiles + structural detection: PokeForge never
# guesses an unknown source layout. Before any patch, the required files,
# symbols, declarations and insertion anchors of the target feature are
# verified against the actual checkout; a missing or ambiguous anchor is a
# hard INCOMPATIBILITY with an actionable message, never an invitation to
# append generated content into the wrong place (PF-009).

from __future__ import annotations

from .detect import (CompatibilityReport, IncompatibleExpansion, Requirement,
                     detect_report, ensure_supported, feature_supported,
                     find_symbol_file, profile_for_checkout)
from .profiles import FEATURES, PROFILES, Requirements
from . import capability_matrix
from .capability_matrix import (READ_ONLY, SUPPORTED, UNKNOWN, UNSUPPORTED,
                                feature_status, matrix_for_checkout)

__all__ = [
    "CompatibilityReport", "IncompatibleExpansion", "Requirement",
    "detect_report", "ensure_supported", "feature_supported",
    "find_symbol_file", "profile_for_checkout",
    "FEATURES", "PROFILES", "Requirements",
    "capability_matrix", "READ_ONLY", "SUPPORTED", "UNSUPPORTED", "UNKNOWN",
    "feature_status", "matrix_for_checkout",
]
