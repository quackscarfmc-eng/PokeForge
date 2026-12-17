# PokeForge — structural compatibility detection (PF-012)
#
# Runs the requirement sets from profiles.py against a real checkout and
# produces an explainable report. The apply engine calls ensure_supported()
# before staging any file change; a feature whose required anchors are
# missing is rejected with the full list of what was looked for and where.

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from .profiles import FEATURES, PROFILES, Requirement


class IncompatibleExpansion(Exception):
    """The checkout does not satisfy the requirements of the requested
    feature. PokeForge refuses to patch instead of guessing."""

    def __init__(self, feature: str, report: Dict[str, Any]):
        self.feature = feature
        self.report = report
        info = report.get("features", {}).get(feature, {})
        state = info.get("state")
        explanation = info.get("explanation", "")
        missing = info.get("missing", [])
        lines = ["This pokeemerald-expansion checkout is not compatible "
                 "with the %s feature." % feature]
        if state and state != "unsupported":
            lines.append("  - capability state: %s" % state)
        if explanation:
            lines.append("  - %s" % explanation)
        for m in missing:
            lines.append("  - missing %s in %s%s"
                         % (m["key"], m["file"],
                            (" (looking for: %s)" % m["pattern"]) if m.get("pattern") else ""))
        lines.append("PokeForge will not guess an unknown source layout. Pin the "
                     "checkout to a supported revision (see docs/compatibility.md) "
                     "or add a compatibility profile.")
        super().__init__("\n".join(lines))


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def find_symbol_file(base_path: str, candidates: List[str],
                     symbol_pattern: str) -> Optional[str]:
    """Structural detection across layout variants: return the first
    candidate file that contains the symbol."""
    rx = re.compile(symbol_pattern)
    for rel in candidates:
        text = _read(os.path.join(base_path, rel))
        if text is not None and rx.search(text):
            return rel
    return None


def _check_requirement(base_path: str, req: Requirement) -> Dict[str, Any]:
    if req.kind == "file":
        full = os.path.join(base_path, req.rel)
        ok = os.path.isfile(full) or os.path.isdir(full)
        return {"key": req.key, "file": req.rel, "kind": req.kind,
                "pattern": "", "ok": ok, "detail": "" if ok else "not found",
                "optional": req.optional}
    if req.kind == "regex":
        full = os.path.join(base_path, req.rel)
        text = _read(full)
        if text is None:
            return {"key": req.key, "file": req.rel, "kind": req.kind,
                    "pattern": req.pattern, "ok": False, "detail": "file missing",
                    "optional": req.optional}
        m = re.search(req.pattern, text, re.MULTILINE)
        return {"key": req.key, "file": req.rel, "kind": req.kind,
                "pattern": req.pattern, "ok": bool(m),
                "detail": "" if m else "anchor not found",
                "optional": req.optional}
    if req.kind == "symbol":
        candidates = req.rel.split("|")
        found = find_symbol_file(base_path, candidates, req.pattern)
        return {"key": req.key, "file": found or candidates[0], "kind": req.kind,
                "pattern": req.pattern, "ok": found is not None,
                "detail": "" if found else "symbol not found in any candidate",
                "optional": req.optional, "resolved_file": found}
    if req.kind == "json_group":
        full = os.path.join(base_path, req.rel)
        text = _read(full)
        if text is None:
            return {"key": req.key, "file": req.rel, "kind": req.kind,
                    "pattern": req.pattern, "ok": False, "detail": "file missing",
                    "optional": req.optional}
        try:
            data = json.loads(text)
        except ValueError as e:
            return {"key": req.key, "file": req.rel, "kind": req.kind,
                    "pattern": req.pattern, "ok": False,
                    "detail": "invalid JSON: %s" % e, "optional": req.optional}
        ok = False
        node: Any = data
        if req.pattern == "for_maps":
            ok = any(g.get("for_maps") for g in
                     (data.get("wild_encounter_groups") or []) if isinstance(g, dict))
            if not ok:
                node = None
        else:
            ok = isinstance(data, dict) and req.pattern in data
        return {"key": req.key, "file": req.rel, "kind": req.kind,
                "pattern": req.pattern, "ok": ok,
                "detail": "" if ok else "structure missing", "optional": req.optional}
    return {"key": req.key, "file": req.rel, "kind": req.kind, "pattern": "",
            "ok": False, "detail": "unknown requirement kind", "optional": req.optional}


def detect_report(base_path: Optional[str],
                  features: Optional[List[str]] = None) -> "CompatibilityReport":
    """Run every (or the given) feature's requirements against the checkout."""
    checks: List[Dict[str, Any]] = []
    feats: Dict[str, Dict[str, Any]] = {}
    names = features or list(FEATURES)
    for name in names:
        reqs = FEATURES.get(name, [])
        results = [_check_requirement(base_path or "", r) for r in reqs]
        checks.extend(results)
        missing = [r for r in results if not r["ok"] and not r["optional"]]
        optional_missing = [r for r in results if not r["ok"] and r["optional"]]
        feats[name] = {
            "supported": not missing,
            "missing": missing,
            "optional_missing": optional_missing,
            "requirements_checked": len(results),
        }
    return CompatibilityReport({
        "base_path": base_path,
        "profile": profile_for_checkout(base_path),
        "features": feats,
        "checks": checks,
    })


def ensure_supported(base_path: Optional[str], feature: str) -> None:
    """Raise IncompatibleExpansion unless the feature is fully SUPPORTED on
    this checkout (PF-102: the four-state capability matrix gates every
    patch — read_only / unsupported / unknown all refuse, with the exact
    missing-anchor explanation; a green overall profile never implies every
    editor can apply)."""
    from . import capability_matrix
    status = capability_matrix.feature_status(base_path, feature)
    if status.state == capability_matrix.SUPPORTED:
        return
    lines = ["This pokeemerald-expansion checkout is not compatible "
             "with the %s feature (%s state: %s)."
             % (feature, status.state, status.explanation())]
    if status.state == capability_matrix.UNSUPPORTED:
        for m in status.missing:
            lines.append("  - missing %s in %s%s"
                         % (m["key"], m["file"],
                            (" (looking for: %s)" % m["pattern"]) if m.get("pattern") else ""))
    lines.append("PokeForge will not guess an unknown source layout. Pin the "
                 "checkout to a supported revision (see docs/compatibility.md) "
                 "or add a compatibility profile.")
    raise IncompatibleExpansion(feature, {
        "base_path": base_path,
        "profile": {"id": status.profile},
        "features": {feature: {"supported": False,
                                "missing": status.missing,
                                "state": status.state,
                                "explanation": status.explanation()}},
    })


def feature_supported(base_path: Optional[str, str], feature: str) -> bool:
    try:
        ensure_supported(base_path, feature)
        return True
    except IncompatibleExpansion:
        return False


def profile_for_checkout(base_path: Optional[str]) -> Optional[Dict[str, Any]]:
    """Recognise the expansion family by structural markers only."""
    if not base_path:
        return None
    matched: List[Dict[str, Any]] = []
    for profile in PROFILES:
        if all(_read(os.path.join(base_path, rel)) is not None and marker in _read(
                os.path.join(base_path, rel) or "")
                for rel, marker in profile["markers"]):
            matched.append(profile)
    if len(matched) == 1:
        return matched[0]
    if not matched:
        return None
    # multiple matches: the most specific (most markers) wins
    return max(matched, key=lambda p: len(p["markers"]))


class CompatibilityReport:
    def __init__(self, data: Dict[str, Any]):
        self.data = data

    @property
    def base_path(self) -> Optional[str]:
        return self.data.get("base_path")

    @property
    def profile(self) -> Optional[Dict[str, Any]]:
        return self.data.get("profile")

    def supported(self, feature: str) -> bool:
        return bool(self.data.get("features", {}).get(feature, {}).get("supported"))

    def summary_lines(self) -> List[str]:
        profile = self.profile or {}
        lines = ["profile: %s" % (profile.get("label") or "UNRECOGNISED layout")]
        for name, info in sorted(self.data.get("features", {}).items()):
            state = "supported" if info["supported"] else "NOT supported"
            extra = ("" if info["supported"]
                     else " — missing: %s" % ", ".join(
                         m["key"] for m in info["missing"]))
            lines.append("  %-22s %s%s" % (name, state, extra))
        return lines

    def to_json(self) -> Dict[str, Any]:
        return self.data
