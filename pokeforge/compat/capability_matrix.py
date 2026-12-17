# PokeForge — machine-readable capability matrix (PF-102)
#
# ONE source of truth for what PokeForge can do with each engine revision.
# The old model ("this checkout is supported") overstated support: a green
# overall profile must never imply every editor can safely apply. The
# matrix is feature-by-feature with four explicit states:
#
#   supported   write enabled — every required anchor verified
#   read_only   PokeForge can inspect/index, but never patches
#   unsupported known incompatible — the apply gates refuse with the reason
#   unknown     not validated for this profile — refused, never guessed
#
# The per-profile manifests (pokeforge/compat/manifests/<profile>.json) are
# GENERATED from profiles.py (the requirement sets) + the declared intent
# below, so the anchors in the manifest can never drift from the apply
# engine's actual expectations. docs/compatibility.md and the UI support
# matrix are generated from the same manifests (docs gate enforces sync).

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from .profiles import FEATURES, PROFILES

SUPPORTED = "supported"
READ_ONLY = "read_only"
UNSUPPORTED = "unsupported"
UNKNOWN = "unknown"

STATES = (SUPPORTED, READ_ONLY, UNSUPPORTED, UNKNOWN)

# The declared intent per profile id: what PokeForge PROMISES for checkouts
# matching this profile family. Structural verification still happens per
# checkout (a "supported" feature with a missing anchor reports
# unsupported + the exact missing anchor, never a silent downgrade).
DECLARED_STATES: Dict[str, Dict[str, str]] = {
    "expansion-master-2026-12": {
        "species": SUPPORTED,
        "starter_distribution": SUPPORTED,
        "move": SUPPORTED,
        "type": SUPPORTED,
        "ability": SUPPORTED,
        "item": SUPPORTED,
        "status": SUPPORTED,
        "encounters": SUPPORTED,
        "trainers": SUPPORTED,
        "forms": SUPPORTED,
        "config": SUPPORTED,
        "graphics": SUPPORTED,
        "mechanics": SUPPORTED,
        # the map index reads data/maps; PokeForge does not author maps
        # (Option A: focused editor — companion tools own map authoring)
        "maps": READ_ONLY,
    },
    "expansion-legacy-1.6": {
        # legacy layouts are DETECTED and can be inspected/indexed, but the
        # apply engine refuses to patch them (migrate forward instead)
        **{name: READ_ONLY for name in FEATURES},
    },
}

MANIFEST_SCHEMA = 1


class FeatureStatus:
    """The resolved status of one feature on one checkout."""

    __slots__ = ("feature", "state", "missing", "optional_missing",
                 "profile", "notes")

    def __init__(self, feature: str, state: str, missing: List[Dict[str, Any]],
                 optional_missing: List[Dict[str, Any]], profile: Optional[str],
                 notes: str = ""):
        self.feature = feature
        self.state = state
        self.missing = missing
        self.optional_missing = optional_missing
        self.profile = profile
        self.notes = notes

    def __repr__(self) -> str:  # pragma: no cover — debugging aid
        return "FeatureStatus(%s=%s)" % (self.feature, self.state)

    @property
    def can_write(self) -> bool:
        return self.state == SUPPORTED

    def explanation(self) -> str:
        """The exact missing-anchor explanation (never a bare 'no')."""
        if self.state == SUPPORTED:
            return "write enabled"
        parts: List[str] = []
        if self.notes:
            parts.append(self.notes)
        if self.missing:
            parts.append("; ".join("%s missing %s in %s" % (
                m["kind"], m["key"], m["file"]) for m in self.missing))
        return " | ".join(parts) or "state: %s" % self.state


# ---------------------------------------------------------------------------
# Manifest generation (from profiles.py — never hand-edited)
# ---------------------------------------------------------------------------

def manifest_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifests")


def build_manifest(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Assemble the machine-readable manifest for one profile: every
    feature's declared state + the exact structural requirements (files,
    anchors, symbols, JSON groups) the apply engine verifies."""
    pid = profile["id"]
    declared = DECLARED_STATES.get(pid, {})
    features: Dict[str, Any] = {}
    for name, reqs in FEATURES.items():
        state = declared.get(name, UNKNOWN)
        if state not in STATES:
            state = UNKNOWN
        features[name] = {
            "state": state,
            "requirements": [
                {"key": r.key, "file": r.rel, "kind": r.kind,
                 "pattern": r.pattern, "optional": r.optional,
                 "description": r.description}
                for r in reqs
            ],
        }
    return {
        "schema": MANIFEST_SCHEMA,
        "profile_id": pid,
        "profile_label": profile.get("label", pid),
        "generator": "pokeforge.compat.capability_matrix",
        "features": features,
        "notes": profile.get("notes", ""),
    }


def build_all_manifests() -> Dict[str, Dict[str, Any]]:
    return {p["id"]: build_manifest(p) for p in PROFILES}


def write_manifests() -> List[str]:
    """(Re)generate every manifest file; returns the written paths. Used by
    scripts/gen_compat_docs.py and the docs-consistency gate (PF-108)."""
    os.makedirs(manifest_dir(), exist_ok=True)
    written: List[str] = []
    for pid, manifest in build_all_manifests().items():
        path = os.path.join(manifest_dir(), pid + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1, sort_keys=True)
            f.write("\n")
        written.append(path)
    return written


def load_manifest(profile_id: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(manifest_dir(), profile_id + ".json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("schema") == MANIFEST_SCHEMA:
            return data
    except (OSError, ValueError):
        pass
    # fall back to the in-memory build (manifests are derived data)
    return build_all_manifests().get(profile_id)


# ---------------------------------------------------------------------------
# Status resolution: declared intent x structural detection
# ---------------------------------------------------------------------------

def feature_status(base_path: Optional[str], feature: str) -> FeatureStatus:
    """Resolve one feature's status on a checkout.

    The DECLARED state bounds what PokeForge will ever do on the profile;
    the STRUCTURAL detection refines it: a declared-supported feature whose
    anchors are missing reports unsupported with the exact missing-anchor
    explanation (that is the docs/compatibility.md example: a master-family
    checkout where mechanics is not supported because the battle-script
    table is absent)."""
    from .detect import detect_report, profile_for_checkout
    report = detect_report(base_path, [feature])
    info = report.data["features"].get(feature, {})
    missing = info.get("missing", [])
    optional_missing = info.get("optional_missing", [])
    profile = profile_for_checkout(base_path)
    pid = (profile or {}).get("id")
    declared = DECLARED_STATES.get(pid or "", {}).get(feature, UNKNOWN)
    notes = ""
    if profile is None:
        state = UNKNOWN
        notes = ("checkout does not match any pinned compatibility profile — "
                 "see docs/compatibility.md")
    elif declared in (READ_ONLY, UNSUPPORTED, UNKNOWN):
        state = declared
        notes = _state_note(declared)
    elif declared == SUPPORTED:
        state = SUPPORTED if not missing else UNSUPPORTED
        if missing:
            notes = "anchors missing from this checkout"
    else:  # pragma: no cover — defensive
        state = UNKNOWN
    return FeatureStatus(feature, state, missing, optional_missing, pid, notes)


def _state_note(state: str) -> str:
    return {
        READ_ONLY: "read-only on this profile: PokeForge can inspect and index "
                   "but never patches (migrate the checkout forward)",
        UNSUPPORTED: "known incompatible with this profile",
        UNKNOWN: "not validated for this profile — PokeForge refuses to guess",
    }.get(state, "")


def matrix_for_checkout(base_path: Optional[str]) -> List[Dict[str, Any]]:
    """The full feature matrix for the UI compatibility view."""
    out: List[Dict[str, Any]] = []
    for feature in FEATURES:
        st = feature_status(base_path, feature)
        out.append({
            "feature": st.feature,
            "state": st.state,
            "missing": st.missing,
            "optional_missing": st.optional_missing,
            "profile": st.profile,
            "explanation": st.explanation(),
        })
    return out


# ---------------------------------------------------------------------------
# Documentation generation (docs/compatibility.md is derived data)
# ---------------------------------------------------------------------------

def generate_docs() -> str:
    """Markdown for docs/compatibility.md, generated from the manifests."""
    from ..db import APP_VERSION
    lines: List[str] = []
    lines.append("# Compatibility (generated — do not edit by hand)")
    lines.append("")
    lines.append("This file is GENERATED from `pokeforge/compat/profiles.py` +"
                 " the declared capability matrix"
                 " (`pokeforge/compat/capability_matrix.py`) by"
                 " `scripts/gen_compat_docs.py`; the docs-consistency gate"
                 " (PF-108) fails the build when it drifts.")
    lines.append("")
    lines.append("PokeForge never infers support from a version string. Every"
                 " feature below is verified STRUCTURALLY against the actual"
                 " checkout before any patch: files, insertion anchors,"
                 " symbols and JSON groups. A feature can therefore report"
                 " `unsupported` on a checkout whose overall profile is"
                 " supported — the report always names the exact missing"
                 " anchor.")
    lines.append("")
    lines.append("## Feature states")
    lines.append("")
    lines.append("| state | meaning |")
    lines.append("|---|---|")
    lines.append("| `supported` | write enabled — every required anchor verified |")
    lines.append("| `read_only` | PokeForge inspects/indexes, never patches |")
    lines.append("| `unsupported` | known incompatible / required anchors missing |")
    lines.append("| `unknown` | not validated — PokeForge refuses to guess |")
    lines.append("")
    for profile in PROFILES:
        pid = profile["id"]
        manifest = build_manifest(profile)
        lines.append("## Profile: %s" % manifest["profile_label"])
        lines.append("")
        lines.append("- profile id: `%s`" % pid)
        if profile.get("notes"):
            lines.append("- notes: %s" % profile["notes"])
        lines.append("")
        lines.append("| feature | declared state | requirements verified before apply |")
        lines.append("|---|---|---|")
        for name, info in manifest["features"].items():
            reqs = ", ".join("`%s`" % r["key"] for r in info["requirements"])
            lines.append("| `%s` | `%s` | %s |" % (name, info["state"], reqs or "—"))
        lines.append("")
    lines.append("## Tested fixtures")
    lines.append("")
    lines.append("Integration tests run the full workflow against a pinned"
                 " programmatic miniature of each supported layout"
                 " (`tests/fixture_builder.py`), so every requirement above is"
                 " exercised end-to-end on every `scripts/check.py` run.")
    lines.append("")
    lines.append("Generated by PokeForge %s." % APP_VERSION)
    return "\n".join(lines) + "\n"
