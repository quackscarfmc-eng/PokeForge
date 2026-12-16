# PokeForge — structural validation of staged outputs (PF-014)
#
# Runs against the transaction's staged file contents BEFORE anything is
# written to the checkout. Structural sanity, not compilation: brace
# balance, marker balance, JSON well-formedness, no placeholder leftovers.
# The real compiler verdict comes from the smart build; this catches the
# classes of corruption a compiler would reject before any file changes.

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

MARKER_BEGIN_TOKEN = "// >>> PokeForge:"
MARKER_END_TOKEN = "// <<< PokeForge:"
_PARTY_BEGIN_RX = re.compile(r"/\* PokeForge: .+>>> \*/")
_PARTY_END_RX = re.compile(r"/\* PokeForge: .+<<< \*/")

_C_LIKE = (".h", ".c", ".s", ".inc", ".party")

PLACEHOLDER_RX = re.compile(r"(TODO\(|FIXME\(|XXX\(|待补充|undefined\b|NaN\b)")
# TODO/FIXME in *user-authored* content inside a marker block is fine; the
# check targets PokeForge's own generated scaffolding, so only the header
# comments of generated files are scanned strictly. Keep it permissive:
# match only obvious code placeholders.
_STRICT_PLACEHOLDER_RX = re.compile(r"\bundefined\b|\bNaN\b")


class StagedOutputInvalid(ValueError):
    pass


def _decode(content: bytes) -> str:
    return content.decode("utf-8", "surrogateescape")


def check_c_like(rel: str, text: str, is_new_file: bool) -> List[str]:
    issues: List[str] = []
    if "\x00" in text:
        issues.append("%s: NUL byte in generated output" % rel)
    opens = text.count("{")
    closes = text.count("}")
    if opens != closes:
        issues.append("%s: unbalanced braces ({=%d, }=%d)"
                      % (rel, opens, closes))
    # paren sanity: a big imbalance is always a corruption
    if abs(text.count("(") - text.count(")")) > 64:
        issues.append("%s: parenthesis count wildly off (likely truncation)" % rel)
    begin = text.count(MARKER_BEGIN_TOKEN) + len(_PARTY_BEGIN_RX.findall(text))
    end = text.count(MARKER_END_TOKEN) + len(_PARTY_END_RX.findall(text))
    if begin != end:
        issues.append("%s: unbalanced PokeForge markers (begin=%d, end=%d)"
                      % (rel, begin, end))
    if _STRICT_PLACEHOLDER_RX.search(text):
        issues.append("%s: generated output contains undefined/NaN" % rel)
    if is_new_file and not text.strip():
        issues.append("%s: generated file would be empty" % rel)
    return issues


def check_json(rel: str, text: str) -> List[str]:
    try:
        json.loads(text)
        return []
    except ValueError as e:
        return ["%s: invalid JSON (%s)" % (rel, e)]


def validate_staged(staged: Dict[str, "transactions._StagedFile"]) -> List[str]:
    """staged: rel -> _StagedFile (bytes before/after). Returns issues."""
    issues: List[str] = []
    for rel, f in staged.items():
        if f.kind == "delete" or f.after is None:
            continue
        text = _decode(f.after)
        low = rel.lower()
        if low.endswith(".json"):
            issues.extend(check_json(rel, text))
        elif any(low.endswith(ext) for ext in _C_LIKE):
            issues.extend(check_c_like(rel, text, is_new_file=not f.existed))
    return issues


def staged_files_validator(tx) -> Any:
    """Validator closure suitable for Transaction.add_validator()."""

    def _validate() -> None:
        issues = validate_staged(tx.files)
        if issues:
            raise StagedOutputInvalid("; ".join(issues[:8]))

    return _validate


def validate_generated_code(code: str, name: str = "generated code") -> List[str]:
    """Public API for validating any generated snippet (exporter preview,
    mechanics source preview, tests)."""
    issues = check_c_like(name, code, is_new_file=False)
    return issues
