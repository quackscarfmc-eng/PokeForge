# PokeForge — smart builder
#
# The build check used to be a passive reporter: run `make`, list the
# problems, stop. The smart build replaces it entirely and is an active
# repair loop that always produces a real ROM:
#
#     preflight sanity -> make -> diagnose -> FIX -> make -> ... -> ROM
#
# Design rules:
#   * it NEVER simulates: no checkout or no devkitARM toolchain is a
#     hard stop with guidance, not a fallback to a consistency check;
#   * every fix is derived from a diagnostic the build itself flagged
#     (the builder never "guesses" repairs for a healthy checkout);
#   * all file repairs go through the same apply engine the editors use,
#     so patches stay idempotent, marker-wrapped and reversible;
#   * a crashing fixer is quarantined (recorded, build continues) — a
#     fixer bug must never kill the whole build;
#   * every repair is recorded in an audit trail (build_checks.fixes_json)
#     and streamed to the UI through the on_event callback;
#   * the loop stops as soon as an iteration makes no progress — the
#     remaining errors are reported with guidance instead of being
#     retried forever;
#   * on success the linked .gba is copied next to the checkout so the
#     project folder always contains the playable game.
#
# Diagnostics parsing lives in build_diagnostics.py; the DB sanitizers and
# proactive repairs live in build_repair.py.  This module keeps the
# diagnostic->fixer mapping, the fixer set and the build orchestration,
# and re-exports the historical smart_builder.* surface the tests use.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import apply_engine
from . import projects as project_mgr
from . import toolchain as toolchain_doc
from . import applog
from . import incremental
from .build_check import _devkit_env, _run_make
from .build_diagnostics import (
    DUP_CASE_RE, GENERATED_FILES, MISSING_FILE_RE, NO_NEWLINE_RE,
    OVERFLOW_RE, PATCH_ANCHOR_FILES, REDEF_ENUM_RE, TOOL_SUBMODULES,
    TOOLCHAIN_RE, UNDECLARED_RE, UNDEF_REF_RE, _Diag, _journal_message,
    _mkfix, parse_diagnostics, verify_rom)
from .build_repair import (
    _Ctx, _checkout_constants, _fix_duplicate_constants, _fix_duplicate_ids,
    _fix_encounter_overflow_and_maps, _fix_learnset, _fix_party_size,
    _known_constants, _locate_devkitarm, _preflight_data_repair,
    _rename_constant, _sanitize_all_entities, _sanitize_encounters,
    _sanitize_move, _sanitize_species, _sanitize_trainers,
    _sanitize_trivial)
from ..db import Database

__all__ = ["SmartBuilder", "run_smart_build", "parse_diagnostics",
           "verify_rom", "_Ctx", "_journal_message", "_locate_devkitarm",
           "_run_make", "_fix_duplicate_constants", "_fix_learnset",
           "_fix_party_size", "_fix_encounter_overflow_and_maps"]


# ---------------------------------------------------------------------------
# Fixers (make mode)
# ---------------------------------------------------------------------------


class _Fixer:
    id = "fixer"
    label = "Fixer"

    def matches(self, ctx: _Ctx) -> bool:  # pragma: no cover - overridden
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:  # pragma: no cover
        return None

    @staticmethod
    def _diags(ctx: _Ctx, kind: Optional[str] = None) -> List[_Diag]:
        if kind:
            return [d for d in ctx.diagnostics if d.kind == kind]
        return ctx.diagnostics


class ToolchainFixer(_Fixer):
    id = "toolchain"
    label = "Locate devkitARM"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "toolchain" for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        bin_dir = _locate_devkitarm(ctx.db)
        if bin_dir:
            env = _devkit_env(ctx.db)
            if bin_dir not in env.get("PATH", ""):
                env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
            dkp = os.path.dirname(os.path.dirname(bin_dir))
            env.setdefault("DEVKITPRO", dkp)
            env.setdefault("DEVKITARM", os.path.dirname(bin_dir))
            ctx.env = env
            return _mkfix(self.id, "devkitARM located",
                          "Using toolchain at %s" % bin_dir, changed=True)
        return _mkfix(
            self.id, "devkitARM not found",
            "No arm-none-eabi toolchain on this machine.",
            changed=False,
            guidance="Install devkitPro (devkitARM + gba-tools) from "
                     "https://devkitpro.org and set DEVKITPRO/DEVKITARM, or "
                     "point Settings -> Toolchain (devkitPro) at an existing "
                     "install - the smart build then compiles a real ROM.")


class SubmoduleFixer(_Fixer):
    id = "submodules"
    label = "Init git submodules"

    def matches(self, ctx: _Ctx) -> bool:
        if not ctx.base_path:
            return False
        # in-loop: only react to an actual make error about tools/ targets;
        # (proactive init of missing submodules happens in the preflight)
        return any(d.kind == "make" and "tools/" in d.message for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path or not os.path.isdir(os.path.join(ctx.base_path, ".git")):
            return _mkfix(self.id, "Cannot init submodules",
                          "Checkout is not a git repository.", changed=False)
        try:
            proc = subprocess.run(
                ["git", "submodule", "update", "--init", "--recursive"],
                cwd=ctx.base_path, capture_output=True, text=True, timeout=300)
        except (subprocess.TimeoutExpired, OSError) as e:
            return _mkfix(self.id, "Submodule init failed", str(e), changed=False)
        if proc.returncode != 0:
            return _mkfix(self.id, "Submodule init failed",
                          (proc.stderr or proc.stdout)[-400:], changed=False)
        return _mkfix(self.id, "git submodules initialised",
                      (proc.stdout or proc.stderr or "ok").strip()[-200:] or "ok",
                      changed=True)


class MissingGeneratedFileFixer(_Fixer):
    id = "missing-generated-file"
    label = "Regenerate missing file"

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind != "gcc":
                continue
            m = MISSING_FILE_RE.search(d.message)
            if m and os.path.basename(m.group(1)) in GENERATED_FILES:
                return True
            if d.kind == "gcc" and "No such file or directory" in d.message \
                    and "custom_pokeforge" in (d.file + d.message):
                return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path:
            return None
        result = apply_engine.regenerate_species_files(ctx.db, ctx.project_id)
        files = [f["path"] for f in result.get("files") or []]
        if not files:
            full = os.path.join(ctx.base_path,
                                "src/data/pokemon/species_info/custom_pokeforge.h")
            if os.path.isfile(full):
                return _mkfix(self.id, "Nothing to regenerate",
                              "Generated file is present and up to date.", changed=False)
            return _mkfix(self.id, "Could not regenerate",
                          "No custom species in the project to generate from.",
                          changed=False)
        return _mkfix(self.id, "Regenerated custom species files",
                      "Recreated from the project database: %s" % ", ".join(files),
                      files=files, changed=True)


class EnumRedefinitionFixer(_Fixer):
    id = "enum-redefinition"
    label = "Resolve constant collision"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "gcc" and REDEF_ENUM_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        collisions = set()
        for d in ctx.diagnostics:
            m = REDEF_ENUM_RE.search(d.message)
            if m:
                collisions.add(m.group(1))
        fixes: List[Dict[str, Any]] = []
        files: List[str] = []
        any_changed = False
        for constant in sorted(collisions):
            hit = ctx.find_entity_by_constant(constant)
            if hit:
                kind, row = hit
                new = constant + "_PF"
                taken = set()
                for lst in ctx.db_constants().values():
                    taken.update(lst)
                while new in taken:
                    new += "X"
                touched = _rename_constant(ctx, kind, constant, new)
                apply_engine.reapply_entity(ctx.db, ctx.project_id, kind,
                                            constant, mode="delete")
                apply_engine.reapply_entity(ctx.db, ctx.project_id, kind, new,
                                            mode="update")
                any_changed = True
                fixes.append("%s collides with an existing constant -> renamed to %s"
                             % (constant, new))
                if touched:
                    fixes.append("references updated: %s" % ", ".join(touched))
            else:
                # a marker block without a database entity -> strip and resync
                if ctx.base_path:
                    stripped = apply_engine.strip_orphan_marker_blocks(ctx.base_path)
                    result = apply_engine.resync_all_files(ctx.db, ctx.project_id)
                    files.extend(f["path"] for f in result.get("files") or [])
                    any_changed = True
                    fixes.append("removed orphan marker blocks: %s"
                                 % (", ".join(stripped) or "none"))
        if not fixes:
            return None
        return _mkfix(self.id, "Resolved enumerator collisions",
                      "; ".join(fixes), files=files, changed=any_changed)


class UndeclaredIdentifierFixer(_Fixer):
    id = "undeclared-identifier"
    label = "Repair entity references"

    _OUR_FILES = ("custom_pokeforge.h", "moves_info.h", "types_info.h",
                  "abilities.h", "items.h", "trainers.party", "species_info.h")

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind != "gcc":
                continue
            if UNDECLARED_RE.search(d.message) or "implicit declaration" in d.message:
                if any(name in (d.file + d.message) for name in self._OUR_FILES):
                    return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        repairs = _sanitize_all_entities(ctx)
        result = (apply_engine.resync_all_files(ctx.db, ctx.project_id)
                  if ctx.base_path else {"files": []})
        files = [f["path"] for f in result.get("files") or []]
        if not repairs and not files:
            return _mkfix(self.id, "No repairable reference found",
                          "The undeclared symbol is not PokeForge content.",
                          changed=False,
                          guidance="Check the error location — it points at code "
                                   "PokeForge did not generate.")
        detail = repairs and "; ".join(repairs) or "regenerated all patches"
        return _mkfix(self.id, "Repaired invalid references", detail,
                      files=files, changed=True)


class DuplicateCaseFixer(_Fixer):
    id = "duplicate-case"
    label = "Reassign duplicate ids"

    _ID_COLS = {"species": ("species_id", "SPECIES"),
                "moves": ("move_id", "MOVE")}

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "gcc" and DUP_CASE_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        notes: List[str] = []
        changed = False
        for kind, (col, _prefix) in self._ID_COLS.items():
            rows = ctx.db.list_entities(kind, ctx.project_id)
            seen: Dict[int, str] = {}
            used = {r[col] for r in rows}
            nxt = (max(used) + 1) if used else 1
            for r in rows:
                if r[col] in seen:
                    old = r[col]
                    while nxt in used:
                        nxt += 1
                    ctx.db.update_entity(kind, r["id"], {col: nxt})
                    used.add(nxt)
                    changed = True
                    notes.append("%s %s: id %d -> %d"
                                 % (kind, r["constant_name"], old, nxt))
                else:
                    seen[r[col]] = r["constant_name"]
        if not changed:
            return _mkfix(self.id, "No duplicate ids in project data",
                          "The duplicate case comes from upstream code.",
                          changed=False)
        if ctx.base_path:
            apply_engine.resync_all_files(ctx.db, ctx.project_id)
        return _mkfix(self.id, "Reassigned duplicate ids", "; ".join(notes),
                      changed=True)


class NoNewlineFixer(_Fixer):
    id = "no-newline"
    label = "Add missing newline"

    def matches(self, ctx: _Ctx) -> bool:
        for d in ctx.diagnostics:
            if d.kind == "gcc" and NO_NEWLINE_RE.search(d.message):
                if os.path.basename(d.file) in GENERATED_FILES:
                    return True
        return False

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.base_path:
            return None
        fixed: List[str] = []
        for d in ctx.diagnostics:
            if d.kind == "gcc" and NO_NEWLINE_RE.search(d.message):
                full = os.path.join(ctx.base_path, d.file)
                if os.path.isfile(full):
                    with open(full, "r", encoding="utf-8", errors="surrogateescape") as f:
                        text = f.read()
                    if text and not text.endswith("\n"):
                        with open(full, "w", encoding="utf-8",
                                  errors="surrogateescape") as f:
                            f.write(text + "\n")
                        fixed.append(d.file)
        if not fixed:
            return None
        return _mkfix(self.id, "Added trailing newlines",
                      "Fixed: %s" % ", ".join(fixed), files=fixed, changed=True)


class StaleBuildFixer(_Fixer):
    id = "stale-build"
    label = "Clean stale objects"

    def matches(self, ctx: _Ctx) -> bool:
        if ctx.clean_done or not ctx.base_path:
            return False
        if any(d.kind == "toolchain" for d in ctx.diagnostics):
            return False
        if len(ctx.error_signatures) < 2:
            return False
        return ctx.error_signatures[-1] and ctx.error_signatures[-1] == ctx.error_signatures[-2]

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        try:
            proc = subprocess.run(["make", "clean"], cwd=ctx.base_path,
                                  capture_output=True, text=True, timeout=300,
                                  env=ctx.env or _devkit_env(ctx.db))
        except (subprocess.TimeoutExpired, OSError) as e:
            return _mkfix(self.id, "make clean failed", str(e), changed=False)
        ctx.clean_done = True
        if proc.returncode != 0:
            return _mkfix(self.id, "make clean failed",
                          (proc.stderr or "")[-300:], changed=False)
        return _mkfix(self.id, "Removed stale build objects",
                      "Identical errors repeated with no fixer progress — "
                      "ran `make clean`; the next pass is a full rebuild.",
                      changed=True)


class RomOverflowFixer(_Fixer):
    id = "rom-overflow"
    label = "ROM overflow (guidance)"

    def matches(self, ctx: _Ctx) -> bool:
        return any(d.kind == "linker" and OVERFLOW_RE.search(d.message)
                   for d in ctx.diagnostics)

    def apply(self, ctx: _Ctx) -> Optional[Dict[str, Any]]:
        return _mkfix(
            self.id, "ROM does not fit", "The linked ROM exceeds the GBA ROM region.",
            changed=False,
            guidance="Remove custom content (species, moves, trainers) in the "
                     "editors, or move to a ROM expansion / custom linker config. "
                     "PokeForge will not delete content automatically.")


MAKE_FIXERS: List[_Fixer] = [
    ToolchainFixer(),
    SubmoduleFixer(),
    MissingGeneratedFileFixer(),
    EnumRedefinitionFixer(),
    UndeclaredIdentifierFixer(),
    DuplicateCaseFixer(),
    NoNewlineFixer(),
    RomOverflowFixer(),
    StaleBuildFixer(),
]


def _quarantine_broken_file(path: str) -> str:
    """PF-005: preserve a copy of a broken checkout file instead of letting
    any repair destroy it. The copy lands next to the original with a
    .pokeforge-broken-<stamp> suffix; the original is left untouched."""
    import time as _time
    stamp = _time.strftime("%Y%m%d-%H%M%S")
    dest = "%s.pokeforge-broken-%s" % (path, stamp)
    n = 1
    while os.path.exists(dest):
        dest = "%s.pokeforge-broken-%s-%d" % (path, stamp, n)
        n += 1
    try:
        shutil.copy2(path, dest)
    except OSError:
        return path
    return dest


class SmartBuilder:
    """Diagnose -> fix -> rebuild loop that produces a real ROM.

    There is no simulated mode: the builder runs a REAL make against the
    project's pokeemerald-expansion checkout. A missing checkout or a
    missing devkitARM toolchain stops the run with actionable guidance."""

    def __init__(
        self,
        db: Database,
        project_id: str,
        max_iterations: int = 8,
        make_timeout: int = 2400,
        jobs: Optional[int] = None,
        on_event: Optional[Callable[..., None]] = None,
        make_command: Optional[List[str]] = None,
        cancel: Optional["threading.Event"] = None,
        require_toolchain: bool = True,
        force_clean: bool = False,
        repair_policy: Optional[str] = None,
    ):
        self.db = db
        self.project_id = project_id
        self.max_iterations = max(1, max_iterations)
        self.make_timeout = make_timeout
        self.jobs = jobs
        self.make_command = make_command
        self.cancel = cancel
        # tests drive a fake `make` without devkitARM installed
        self.require_toolchain = require_toolchain
        # F0.3: "Rebuild (clean)" forces make clean + full rebuild, skipping
        # the incremental up-to-date shortcut
        self.force_clean = force_clean
        # PF-006 repair policy: None -> the project's stored setting
        # ("report" by default: safe fixes only, everything else reported)
        self.repair_policy = repair_policy
        # F0.5: every emitted event is buffered here and persisted into
        # build_events once the final check row exists
        self._journal: List[Tuple[str, str]] = []
        self._on_event = on_event or (lambda *a, **k: None)

    # -- events -------------------------------------------------------------

    _JOURNAL_EVENTS = ("start", "mode", "note", "stage", "build-start",
                       "build-done", "fix-start", "fix", "done")

    def emit(self, event: str, **data) -> None:
        # F0.5 build journal: persist the meaningful events (not the raw
        # make-output flood) as structured journal rows
        if event in self._JOURNAL_EVENTS and len(self._journal) < 4000:
            msg = _journal_message(event, data)
            if msg:
                self._journal.append((event, msg))
        # error-log system: tee every meaningful event (and every make
        # line) into the full per-build log file
        log = getattr(self, "_build_log", None)
        if log is not None:
            if event == "make-output":
                log.write(str(data.get("line", "")))
            else:
                msg = _journal_message(event, data)
                if msg:
                    log.write("[%s] %s" % (event, msg))
        try:
            self._on_event(event, **data)
        except Exception:
            pass

    def _cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    # -- preflight ------------------------------------------------------------

    def _preflight(self, ctx: _Ctx) -> bool:
        """Sanity-check the environment and the patched checkout before the
        first make. Returns True when the real-make loop may run; every
        failure is recorded as a guidance fix and stops the run."""
        # 1. a real checkout must be bound - the smart build never simulates
        if not ctx.base_path or not project_mgr.is_expansion_checkout(ctx.base_path):
            ctx.emit("note", text="no pokeemerald-expansion checkout bound to this project")
            ctx.record(_mkfix(
                "checkout", "No expansion checkout bound",
                "The smart build runs a REAL make and needs a "
                "pokeemerald-expansion checkout to compile. This project has "
                "none configured.",
                changed=False,
                guidance="Bind a checkout in Settings (Expansion checkout path) "
                         "or create a project with New project (clone "
                         "pokeemerald-expansion, use an existing checkout, or "
                         "pick the extracted Axolote Demo Hack folder)."))
            return False
        # 2. toolchain doctor (F0.2 + discovery overhaul): real diagnostics,
        #    guided checklist and TIERED DISCOVERY (env overrides, the
        #    Settings toolchain path, standard roots, PATH, filesystem scan).
        #    The smart build never simulates, so a missing toolchain stays a
        #    hard stop - but now the stop tells the user exactly what to do,
        #    and a devkitARM outside /opt/devkitpro is actually found.
        ctx.env = _devkit_env(self.db)
        tc_report = toolchain_doc.detect(db=self.db)
        toolchain_doc.save_report(self.db, tc_report)
        if self.require_toolchain and _locate_devkitarm(self.db) is None:
            ctx.emit("note", text="toolchain doctor: %s"
                     % toolchain_doc.report_summary(tc_report))
            for problem in tc_report.get("problems") or []:
                ctx.emit("note", text="toolchain problem: %s" % problem)
            ctx.record(_mkfix(
                "toolchain", "devkitARM not found",
                "; ".join(tc_report.get("problems") or
                          ["No arm-none-eabi toolchain was found on this "
                           "machine, so the ROM cannot be compiled."]),
                changed=False,
                guidance="\n".join(tc_report.get("checklist") or
                                   ["Install devkitPro (devkitARM + gba-tools) "
                                    "from https://devkitpro.org and set "
                                    "DEVKITPRO/DEVKITARM, or point Settings -> "
                                    "Toolchain (devkitPro) at your install, then "
                                    "run the smart build again. The smart build "
                                    "never simulates."])))
            return False
        if tc_report["ready"]:
            ctx.env = tc_report["env"]
            src = tc_report.get("source") or ""
            if src and src != "standard location":
                ctx.emit("note", text="devkitARM found via %s: %s"
                         % (src, tc_report.get("devkitpro")))
        else:
            bin_dir = _locate_devkitarm(self.db)
            if bin_dir:
                env = _devkit_env(self.db)
                env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
                dkp = os.path.dirname(os.path.dirname(bin_dir))
                env.setdefault("DEVKITPRO", dkp)
                env.setdefault("DEVKITARM", os.path.dirname(bin_dir))
                ctx.env = env
        # 3. submodules: init anything git reports as uninitialized
        if os.path.isdir(os.path.join(ctx.base_path, ".git")):
            try:
                proc = subprocess.run(
                    ["git", "submodule", "status"],
                    cwd=ctx.base_path, capture_output=True, text=True,
                    timeout=60)
                uninit = [l.split()[1] for l in (proc.stdout or "").splitlines()
                          if l.startswith("-")]
            except (subprocess.TimeoutExpired, OSError):
                uninit = []
            if uninit:
                ctx.record(SubmoduleFixer().apply(ctx) or
                           _mkfix("submodules", "submodule init attempted",
                                  "", changed=False))
        # 4. marker integrity
        stripped = apply_engine.strip_orphan_marker_blocks(ctx.base_path)
        if stripped:
            res = apply_engine.resync_all_files(ctx.db, ctx.project_id)
            files = [f["path"] for f in res.get("files") or []]
            ctx.record(_mkfix(
                "marker-integrity", "Repaired broken patch markers",
                "Stripped unbalanced marker blocks (%s) and re-applied "
                "every patch from the database." % ", ".join(stripped),
                files=files, changed=True))
        # 5. wild encounters JSON sanity (PF-005/PF-006 rework: NEVER a
        #    destructive `git checkout --` — the broken file may hold the
        #    user's only copy of hand-authored encounter edits)
        wej = os.path.join(ctx.base_path, "src/data/wild_encounters.json")
        if os.path.isfile(wej):
            try:
                with open(wej, "r", encoding="utf-8") as f:
                    json.load(f)
            except (ValueError, OSError) as e:
                quarantined = _quarantine_broken_file(wej)
                ctx.record(_mkfix(
                    "json-integrity", "wild_encounters.json is broken",
                    "The file is not valid JSON (%s) and the smart build will "
                    "not repair it by force: it may contain hand-authored "
                    "edits that no other copy has." % e,
                    changed=False, classification="lossy",
                    guidance=("Kept your file and preserved a copy at:\n  %s\n"
                              "Options:\n"
                              "  1. Fix the JSON by hand (a stray comma or "
                              "bracket is the usual cause) and re-run.\n"
                              "  2. If the copy is truly unwanted, replace "
                              "src/data/wild_encounters.json with a valid "
                              "encounter file and re-run; the smart builder "
                              "will re-merge every PokeForge encounter row "
                              "from the database.") % quarantined))
                return False  # diagnostics-first: stop, never destroy
        # 6. proactive data repair (fixer pack #1, F0.4): repair everything
        #    that WOULD break the make before ever invoking the compiler
        self._progress(4, "Repairing project data (pre-build checks)")
        ctx.emit("note", text="pre-build data repair: duplicate constants/ids, "
                              "learnsets, party sizes, encounter slots/maps")
        _preflight_data_repair(ctx)
        return True

    # -- main loop -------------------------------------------------------------

    def _progress(self, pct: float, label: str) -> None:
        self.emit("stage", label=label, pct=max(0.0, min(100.0, pct)))

    def _apply_fixer(self, ctx: _Ctx, fixer: _Fixer) -> Optional[Dict[str, Any]]:
        """Run one fixer, quarantining crashes: a broken fixer is recorded
        as a NOTED fix so the build continues instead of dying (the fixer
        set is extensible and must never take the whole run down)."""
        try:
            return fixer.apply(ctx)
        except Exception as e:  # noqa: BLE001 - deliberate quarantine
            return _mkfix(
                fixer.id, "Fixer crashed",
                "%s raised %s: %s" % (fixer.label, type(e).__name__, e),
                changed=False,
                guidance="This is a PokeForge bug - the build continues with "
                         "the remaining fixers. Please report it. The "
                         "underlying compiler error still needs attention.")

    def _publish_rom(self, ctx: _Ctx, rom: Dict[str, Any],
                     project: Dict[str, Any]) -> None:
        """Copy the freshly linked ROM next to the checkout so the project
        folder always contains the playable game (e.g. AxoloteDemoHack/
        Axolote Demo Hack.gba)."""
        if not rom.get("found") or not ctx.base_path:
            return
        try:
            out_dir = os.path.dirname(os.path.abspath(ctx.base_path))
            safe = re.sub(r"[^\w\-. ]+", "_",
                          project.get("name") or "pokeforge").strip() or "pokeforge"
            dest = os.path.join(out_dir, safe + ".gba")
            if os.path.abspath(dest) != os.path.abspath(rom.get("path") or ""):
                shutil.copyfile(rom["path"], dest)
                rom["output_path"] = dest
                ctx.emit("note", text="ROM published: %s" % dest)
        except OSError as e:
            ctx.emit("note", text="Could not copy the ROM next to the checkout: %s" % e)

    def run(self) -> Dict[str, Any]:
        start = time.time()
        project = self.db.get_project(self.project_id)
        if not project:
            raise KeyError("Project not found")
        base_path = project.get("base_path")
        ctx = _Ctx(self.db, self.project_id, project, base_path, self.emit,
                    repair_policy=self.repair_policy if self.repair_policy is not None
                    else (self.db.get_setting("repair_policy:%s" % self.project_id)
                          or "report"))

        # error-log system: every event and every make line of THIS run is
        # teed into a full (untruncated) per-build log file on disk; the
        # database only keeps the tail of the make output
        build_log = applog.BuildLog(project.get("name", ""))
        self._build_log = build_log
        self.emit("note", text="full build log: %s" % build_log.path)

        self.emit("start", project=project.get("name", ""))

        # Phase 0 crash recovery: resolve any interrupted transaction BEFORE
        # anything else looks at the checkout. A build must never compile a
        # half-patched mixed state, and the "up to date" shortcut below must
        # not fire while a crashed apply is still unresolved. All restore
        # writes are atomic per file; quarantined transactions are REPORTED,
        # never auto-discarded.
        try:
            from . import tx_recovery
            recovery = tx_recovery.recover_project(self.db, project)
            if recovery.has_findings:
                for line in recovery.summary_lines():
                    ctx.emit("note", text="crash recovery: %s" % line)
                self.emit("recovery", report=recovery.to_dict())
        except Exception as e:  # recovery must not crash the build entry point
            ctx.emit("note", text="crash recovery scan failed: %s" % e)

        # F0.3 incremental control: nothing changed since the last successful
        # build AND the ROM is still there -> report up-to-date in seconds
        if not self.force_clean and \
                incremental.is_up_to_date(self.db, self.project_id, base_path):
            # PF-028: the ROM of an up-to-date build IS the recorded artifact
            artifact = self.db.latest_artifact(self.project_id)
            rom = ({"found": True, "path": artifact["rom_path"],
                    "size": artifact.get("rom_size") or 0,
                    "title": (artifact.get("validation") or {}).get("title", ""),
                    "code": (artifact.get("validation") or {}).get("code", ""),
                    "artifact": True}
                   if artifact else (verify_rom(base_path) if base_path
                                    else {"found": False}))
            self._progress(100, "Up to date")
            self.emit("note", text="no data or checkout changes since the last "
                                   "successful build - skipping the compile")
            build_log.close()
            outcome = {
                "ok": True, "mode": "make", "iterations": 0,
                "fixes": [], "check": None, "rom": rom,
                "stop_reason": "", "cancelled": False,
                "duration_ms": int((time.time() - start) * 1000),
                "errors": [], "warnings": [], "stdout": "",
                "stderr": "", "up_to_date": True,
                "log_file": build_log.path,
            }
            self.emit("done", ok=True, iterations=0, fixes=[], rom=rom,
                      stop_reason="", cancelled=False,
                      duration_ms=outcome["duration_ms"])
            return outcome

        # F0.3 "Rebuild (clean)": run make clean once, up front
        if self.force_clean and base_path and os.path.isdir(base_path):
            self._progress(3, "Cleaning build tree (make clean)")
            self.emit("note", text="explicit clean rebuild requested - running make clean")
            try:
                subprocess.run(["make", "clean"], cwd=base_path,
                               capture_output=True, text=True, timeout=600,
                               env=ctx.env or _devkit_env(self.db))
                ctx.clean_done = True
            except (subprocess.TimeoutExpired, OSError) as e:
                ctx.emit("note", text="make clean failed: %s" % e)

        self._progress(2, "Pre-flight checks")
        can_build = self._preflight(ctx)
        ctx.emit("mode", mode="make")

        result: Optional[Dict[str, Any]] = None
        stop_reason = ""
        cancelled = False

        span = 85.0 / self.max_iterations  # progress per iteration

        while can_build and ctx.iteration < self.max_iterations:
            if self._cancelled():
                cancelled = True
                stop_reason = "Cancelled by user."
                break
            ctx.iteration += 1
            base_pct = 5 + (ctx.iteration - 1) * span
            self._progress(base_pct, "Building ROM (pass %d of %d)"
                           % (ctx.iteration, self.max_iterations))
            ctx.emit("build-start", iteration=ctx.iteration, mode="make")

            result = _run_make(
                ctx.base_path, self.jobs or (os.cpu_count() or 4),
                self.make_timeout, env=ctx.env, command=self.make_command,
                on_output=lambda line, stream: self.emit(
                    "make-output", line=line, stream=stream),
                cancel=self.cancel)
            result["mode"] = "make"
            if result.get("cancelled"):
                cancelled = True

            ctx.update_from_result(result)
            ctx.emit("build-done", iteration=ctx.iteration, ok=result["ok"],
                     errors=len(result.get("errors") or []),
                     warnings=len(result.get("warnings") or []),
                     duration_ms=result.get("duration_ms"),
                     cancelled=bool(result.get("cancelled")))

            if cancelled or self._cancelled():
                cancelled = True
                stop_reason = "Cancelled by user."
                break

            if result["ok"]:
                break

            # -- diagnose & fix
            self._progress(base_pct + span * 0.5,
                           "Diagnosing %d error(s) (pass %d)"
                           % (len(result.get("errors") or []), ctx.iteration))
            progress = False
            for fixer in MAKE_FIXERS:
                if not fixer.matches(ctx):
                    continue
                ctx.emit("fix-start", fixer=fixer.label)
                fix = self._apply_fixer(ctx, fixer)
                if fix is None:
                    continue
                if ctx.record(fix):
                    progress = True
            self._progress(base_pct + span,
                           "Fixes applied (pass %d)" % ctx.iteration)
            if not progress:
                stop_reason = ("No automatic fix applies to the remaining "
                               "%d error(s)." % len(result.get("errors") or []))
                break
        else:
            if can_build:
                stop_reason = "Iteration limit (%d) reached." % self.max_iterations
        if not can_build:
            stop_reason = ("Pre-flight failed: %s"
                           % (ctx.fixes[-1]["title"] if ctx.fixes
                              else "the project is not ready for a real build"))

        # -- verify ROM / final state
        if not cancelled:
            self._progress(92, "Verifying ROM")
        rom = verify_rom(ctx.base_path, start_ts=start) if ctx.base_path \
            else {"found": False}
        if can_build and result and result.get("ok") and not cancelled:
            if not rom.get("found"):
                result["warnings"] = list(result.get("warnings") or []) + [
                    "make succeeded but no .gba was found in the checkout"]
            else:
                self._publish_rom(ctx, rom, project)

        duration_ms = int((time.time() - start) * 1000)

        final = result or {"ok": False, "returncode": 1, "stdout": "",
                           "stderr": stop_reason, "errors": [], "warnings": [],
                           "duration_ms": 0}
        # close the full per-build log before referencing it from the row
        build_log.close()
        check = self.db.save_build_check(
            self.project_id,
            final.get("ok", False),
            final.get("returncode", 1),
            final.get("stdout", ""),
            final.get("stderr", ""),
            final.get("errors") or [],
            final.get("warnings") or [],
            duration_ms,
            "smart-builder",
            fixes=ctx.fixes,
            build_mode="make",
            iterations=ctx.iteration,
            log_file=build_log.path,
        )
        check["errors"] = json.loads(check.get("errors_json") or "[]")
        check["warnings"] = json.loads(check.get("warnings_json") or "[]")

        # F0.5: persist the buffered build journal under the check row
        try:
            for seq, (stream, message) in enumerate(self._journal):
                self.db.add_build_event(check["id"], seq, stream, message)
        except Exception:
            pass  # journaling must never break the build outcome

        # F0.3 + PF-008 + PF-028: record the outcome. A success stores the
        # full input manifest, the fingerprint, and the EXACT ROM artifact
        # (path + sha1 + structural validation) so the next run can prove
        # "up to date" and the emulator launches the artifact, not a guess.
        if final.get("ok") and not cancelled and rom.get("found"):
            artifact_rom = rom.get("output_path") or rom["path"]
            try:
                recorded = incremental.record_success(
                    self.db, self.project_id, duration_ms, base_path,
                    artifact_rom, build_check_id=check["id"])
                vproblems = (recorded.get("validation") or {}).get("problems") or []
                if vproblems:
                    result["warnings"] = list(result.get("warnings") or []) + [
                        "ROM artifact validation: %s" % "; ".join(vproblems)]
                ctx.emit("note", text="build artifact recorded: %s (sha1 %s)"
                         % (artifact_rom,
                            (recorded.get("artifact") or {}).get("rom_sha1", "")[:12]))
            except Exception as e:  # recording must never flip a successful build
                incremental.record_build(self.db, self.project_id, True, duration_ms)
                ctx.emit("note", text="could not record the build artifact: %s" % e)
        elif final.get("ok") and not cancelled:
            # make ok but no ROM produced: treat as success without artifact
            incremental.record_build(self.db, self.project_id, True, duration_ms)
            incremental.clear_fingerprint(self.db, self.project_id)
        else:
            incremental.record_failure(self.db, self.project_id, duration_ms)

        outcome = {
            "ok": bool(final.get("ok")) and not cancelled and can_build,
            "mode": "make",
            "iterations": ctx.iteration,
            "fixes": ctx.fixes,
            "check": check,
            "rom": rom,
            "stop_reason": stop_reason,
            "cancelled": cancelled,
            "duration_ms": duration_ms,
            "errors": final.get("errors") or [],
            "warnings": final.get("warnings") or [],
            "stdout": final.get("stdout", ""),
            "stderr": final.get("stderr", ""),
            "log_file": build_log.path,
        }
        self._progress(100, "Cancelled" if cancelled else
                       ("Done - ROM ready" if outcome["ok"] else "Stopped"))
        # keep a summary in the rotating application log too, so failures
        # are diagnosable even without opening the per-build file
        try:
            log = applog.logger()
            if outcome["ok"]:
                log.info("smart build OK: %s (%d pass(es), %d fix(es), %.1fs, ROM %s)",
                         project.get("name", ""), ctx.iteration,
                         len([f for f in ctx.fixes if f.get("changed")]),
                         duration_ms / 1000.0, rom.get("path", ""))
            else:
                log.error("smart build STOPPED: %s (%d error(s) remain, log %s)",
                          stop_reason, len(final.get("errors") or []),
                          build_log.path)
        except Exception:
            pass
        # PF-036: plugins observe finished builds (never block them)
        try:
            from .. import plugins
            plugins.manager().run_hook("on_build_done",
                                        {k: v for k, v in outcome.items()
                                         if k not in ("stdout", "stderr", "check")})
        except Exception:
            pass
        self.emit("done", **{k: v for k, v in outcome.items() if k != "check"})
        return outcome



def run_smart_build(
    db: Database,
    project_id: str,
    max_iterations: int = 8,
    make_timeout: int = 2400,
    jobs: Optional[int] = None,
    on_event: Optional[Callable[..., None]] = None,
    make_command: Optional[List[str]] = None,
    cancel: Optional["threading.Event"] = None,
    require_toolchain: bool = True,
    force_clean: bool = False,
    repair_policy: Optional[str] = None,
) -> Dict[str, Any]:
    """One-shot entry point used by the UI and tests."""
    return SmartBuilder(
        db, project_id,
        max_iterations=max_iterations,
        make_timeout=make_timeout,
        jobs=jobs,
        on_event=on_event,
        make_command=make_command,
        cancel=cancel,
        require_toolchain=require_toolchain,
        force_clean=force_clean,
        repair_policy=repair_policy,
    ).run()
