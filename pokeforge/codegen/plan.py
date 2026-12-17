# PokeForge — change-plan model
# (split out of codegen.py; see the package docstring there)

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------


@dataclass
class ChangeStep:
    target_file: str
    action: str  # insert | replace | delete | create_folder
    reason: str
    risk_level: str  # low | medium | high
    warnings: List[str] = field(default_factory=list)


@dataclass
class ChangePlan:
    mode: str  # add | edit | delete
    entity_type: str
    entity_constant: str
    steps: List[ChangeStep] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    generated_code: str = ""
    is_blocked: bool = False
    # PF-105 source conflict guard: {rel: sha256} of every target file at
    # plan-creation time; apply re-verifies and refuses on external drift
    before_hashes: Dict[str, str] = field(default_factory=dict)
    # PF-106 plugin validation failures surfaced into the plan (a failed
    # validation hook is DEGRADED, never invisible)
    validation_degraded: bool = False


def plan_to_markdown(p: ChangePlan) -> str:
    lines: List[str] = []
    lines.append("# Change Plan")
    lines.append("")
    lines.append("- **Mode:** `%s`" % p.mode)
    lines.append("- **Entity type:** `%s`" % p.entity_type)
    lines.append("- **Entity constant:** `%s`" % p.entity_constant)
    lines.append("- **Blocked:** `%s`" % ("YES" if p.is_blocked else "no"))
    lines.append("- **Steps:** %d" % len(p.steps))
    lines.append("")
    if p.errors:
        lines.append("## Errors (apply blocked)")
        for e in p.errors:
            lines.append("- %s" % e)
        lines.append("")
    if p.warnings:
        lines.append("## Warnings")
        for w in p.warnings:
            lines.append("- %s" % w)
        lines.append("")
    if p.steps:
        lines.append("## Steps")
        for i, s in enumerate(p.steps):
            lines.append("### %d. `%s` — `%s`" % (i + 1, s.action, s.target_file))
            lines.append("- **Reason:** %s" % s.reason)
            lines.append("- **Risk:** `%s`" % s.risk_level)
            if s.warnings:
                for w in s.warnings:
                    lines.append("  - %s" % w)
            lines.append("")
    if p.generated_code:
        lines.append("## Generated code (preview)")
        lines.append("```c")
        lines.append(p.generated_code)
        lines.append("```")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Encounter / trainer validation
# ---------------------------------------------------------------------------


