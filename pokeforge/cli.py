# PokeForge — command-line interface (PF-110)
#
# The same application services the GUI uses, callable from a shell or a
# build pipeline: project validation, apply preview (dry-run), apply,
# build, export/import (.pforge), crash recovery, ROM test scenarios,
# environment doctor and setup status.
#
#   pokeforge doctor
#   pokeforge project list|info|validate <project>       [--db PATH]
#   pokeforge apply <project> --entity moves --id <id>   [--dry-run]
#   pokeforge build <project>                             [--jobs N]
#   pokeforge export <project> <out.pforge>
#   pokeforge import <archive.pforge>                     [--name NAME]
#   pokeforge recover <project>
#   pokeforge test-rom <project>                          [--rom PATH]
#   pokeforge setup status | setup install <component>
#   pokeforge gui                                          (default)
#
# `python -m pokeforge` routes here when arguments are present; with no
# arguments the desktop GUI launches as before.

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional


def _db(path: Optional[str]):
    from .db import Database
    return Database(path) if path else Database()


def _resolve_project(db, ref: str):
    project = db.get_project(ref)
    if project:
        return project
    for row in db.list_projects():
        if row["name"].lower() == ref.lower() or row["name"].startswith(ref):
            return row
    print("Project not found: %s" % ref, file=sys.stderr)
    return None


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_doctor(args) -> int:
    import platform
    from .services import toolchain
    from .db import APP_VERSION, SCHEMA_VERSION

    print("PokeForge %s doctor" % APP_VERSION)
    print("  python       %s (%s)" % (platform.python_version(), sys.executable))
    print("  platform     %s" % platform.platform())
    print("  schema       v%d" % SCHEMA_VERSION)
    problems: List[str] = []
    for label, ok, detail in (
        ("git", bool(__import__("shutil").which("git")), "engine checkout + provenance"),
        ("make", bool(toolchain.locate_make()), "ROM builds"),
    ):
        state = "OK " if ok else "MISSING"
        print("  %-12s %s (%s)" % (label, state, detail))
        if not ok:
            problems.append(label)
    report = toolchain.detect(refresh=True)
    dkp = report.get("devkitpro") or ""
    if dkp:
        print("  %-12s OK  %s (via %s, gcc %s)"
              % ("devkitARM", dkp, report.get("source") or "found",
                 report.get("gcc_version") or "?"))
    else:
        print("  %-12s MISSING (ROM builds need it; see `pokeforge setup status`)"
              % "devkitARM")
        problems.append("devkitARM")
    from .services import setup_manager
    print("  offline mode %s" % ("ON" if setup_manager.offline_mode() else "off"))
    print("  managed env  %s" % setup_manager.managed_root())
    if problems:
        print("\nproblems: %s — run `pokeforge setup status`" % ", ".join(problems))
        return 1
    print("\nAll core components present.")
    return 0


def cmd_project_list(args) -> int:
    db = _db(args.db)
    projects = db.list_projects()
    if not projects:
        print("No projects. Create one in the GUI or import a .pforge archive.")
        return 0
    for p in projects:
        print("%-24s %s" % (p["name"], p.get("base_path") or "(no checkout)"))
    return 0


def cmd_project_info(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import engine_lock
    print("Project:      %s" % project["name"])
    print("  id:          %s" % project["id"])
    print("  checkout:    %s" % (project.get("base_path") or "(none)"))
    print("  engine:      %s" % (project.get("expansion_version") or "unknown"))
    lock = engine_lock.get_lock(project)
    if lock:
        print("  pinned:      %s" % (lock.get("commit_sha")
                                     or "fingerprint " + str(
                                         lock.get("anchor_fingerprint"))[:16]))
        print("  profile:     %s" % lock.get("profile_label"))
        drift = engine_lock.check_drift(db, project)
        if not drift["ok"]:
            print("  DRIFT:       %s" % ", ".join(drift["changed"]))
    else:
        print("  pinned:      (unpinned — pre-1.4 project)")
    base = project.get("base_path")
    if base and os.path.isdir(base):
        from .compat import matrix_for_checkout
        print("  capabilities:")
        for entry in matrix_for_checkout(base):
            print("    %-22s %s" % (entry["feature"], entry["state"]))
    db.close()
    return 0


def cmd_project_validate(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import health_audit
    report = health_audit.run_health_audit(db, project["id"])
    print(health_audit.audit_summary(report))
    db.close()
    return 0 if report["ok"] else 1


def cmd_apply(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    if not args.entity:
        print("--entity is required (species|moves|types|abilities|items|"
              "statuses|encounters|trainers)", file=sys.stderr)
        return 2
    from .services import apply_engine
    plural = args.entity if args.entity.endswith("s") else args.entity + "s"
    if args.id:
        row = db.get_entity(plural, args.id)
    else:
        row = db.find_by_constant(plural, args.constant or "", project["id"])
    if not row:
        print("Entity not found (--id %s / --constant %s)"
              % (args.id, args.constant), file=sys.stderr)
        return 2
    plan, plan_id = apply_engine.build_plan(
        db, project["id"], "edit", plural, entity_id=row["id"])
    if args.dry_run:
        from .services import patch_preview
        preview = patch_preview.preview_plan(db, plan_id)
        print(patch_preview.preview_to_text(preview))
        db.close()
        return 0 if not preview["blocked"] else 1
    if plan.is_blocked:
        print("Plan is blocked by validation errors:", file=sys.stderr)
        for error in plan.errors:
            print("  - %s" % error, file=sys.stderr)
        db.close()
        return 1
    result = apply_engine.apply_plan(db, plan_id)
    print("applied %s %s -> %d file(s)"
          % (plural, plan.entity_constant, len(result["files"])))
    for warning in result["warnings"]:
        print("  warning: %s" % warning)
    db.close()
    return 0


def cmd_build(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import smart_builder, tx_recovery
    recovery = tx_recovery.recover_project(db, project)
    for line in recovery.summary_lines():
        print("recovery: %s" % line)
    print("building %s (smart builder: real make)..." % project["name"])
    result = smart_builder.run_smart_build(db, project["id"],
                                           jobs=args.jobs or (os.cpu_count() or 2))
    print("build ok=%s mode=%s iterations=%s"
          % (result["ok"], result["mode"], result["iterations"]))
    for fix in result.get("fixes") or []:
        print("  fix [%s] %s" % ("changed" if fix["changed"] else "noted",
                                 fix["title"]))
    if not result["ok"]:
        print("stop reason: %s" % result.get("stop_reason"))
        tail = "\n".join((result.get("stderr") or "").splitlines()[-25:])
        if tail:
            print(tail)
        db.close()
        return 1
    rom = result.get("rom") or {}
    print("ROM: %s (%d bytes)" % (rom.get("output_path") or "?",
                                  rom.get("size") or 0))
    db.close()
    return 0


def cmd_export(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import project_archive
    result = project_archive.export_project(db, project["id"], args.dest,
                                            progress_cb=lambda m: print("  %s" % m))
    print("exported %s -> %s (%d generated files, %d assets)"
          % (project["name"], result["path"], result["generated"],
             result["assets"]))
    db.close()
    return 0


def cmd_import(args) -> int:
    db = _db(args.db)
    from .services import project_archive
    try:
        report = project_archive.import_project(
            db, args.archive, new_name=args.name,
            progress_cb=lambda m: print("  %s" % m))
    except project_archive.ArchiveError as e:
        print("import failed: %s" % e, file=sys.stderr)
        return 1
    print("imported as '%s' (%s)" % (report["project"]["name"],
                                      report["project"]["id"]))
    for table, count in report["entities"].items():
        if count:
            print("  %-20s %d" % (table, count))
    if report["assets_missing"]:
        print("  missing assets: %s" % ", ".join(report["assets_missing"]))
    print("Next: bind a pokeemerald-expansion checkout (Settings) and run "
          "`pokeforge project validate %s`."
          % report["project"]["name"].replace(" ", "-"))
    db.close()
    return 0


def cmd_recover(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import tx_recovery
    report = tx_recovery.recover_project(db, project)
    lines = report.summary_lines()
    if not lines:
        print("No unresolved transactions.")
    for line in lines:
        print(line)
    if report.quarantined:
        print("\nQuarantined transaction(s) need MANUAL resolution "
              "(Recovery Centre).", file=sys.stderr)
        db.close()
        return 1
    db.close()
    return 0


def cmd_test_rom(args) -> int:
    db = _db(args.db)
    project = _resolve_project(db, args.project)
    if not project:
        return 2
    from .services import rom_tests
    report = rom_tests.run_all_scenarios(
        db, project["id"], rom_path=args.rom,
        emulator_path=project.get("emulator_path"))
    if not report.get("rom"):
        print("No ROM found: build first or pass --rom PATH.", file=sys.stderr)
        return 2
    print("ROM: %s" % report["rom"])
    print(rom_tests.scenario_summary(report))
    db.close()
    return 0 if report["ok"] else 1


def cmd_setup_status(args) -> int:
    db = _db(args.db)
    from .services import setup_manager
    status = setup_manager.setup_status(db)
    print("Setup status%s"
          % ("  [OFFLINE MODE]" if status["offline"] else ""))
    engine = status["engine"]
    print("  engine    %-16s %s" % (engine["state"], engine["detail"]))
    for component in status["toolchain"]["components"]:
        print("  %-10s %-16s %s" % ("tool: " + component["key"],
                                     component["state"], component["detail"]))
    emulator = status["emulator"]
    print("  emulator  %-16s %s" % (emulator["state"], emulator["detail"]))
    for note in status["notes"]:
        print("  note: %s" % note)
    db.close()
    return 0


def cmd_setup_install(args) -> int:
    db = _db(args.db)
    from .services import setup_manager
    try:
        spec = setup_manager.component_spec(args.component)
    except setup_manager.SetupError as e:
        print("%s" % e, file=sys.stderr)
        db.close()
        return 2
    print("Installing %s %s" % (spec["label"], spec["version"]))
    print("  source:       %s" % spec.get("source"))
    print("  url:          %s" % spec.get("url"))
    print("  sha256:       %s" % (spec.get("sha256") or "(no published digest)"))
    print("  install into: %s (per-user, no admin rights)"
          % setup_manager.component_install_dir(args.component))
    try:
        lock = setup_manager.install_component(
            args.component, progress_cb=lambda m: print("  %s" % m), db=db)
    except setup_manager.SetupError as e:
        print("install refused: %s" % e, file=sys.stderr)
        db.close()
        return 1
    print("installed %s %s" % (lock["component"], lock["version"]))
    db.close()
    return 0


def cmd_gui(_args) -> int:
    from .__main__ import main
    return main()


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pokeforge",
        description="PokeForge — custom Pokémon content editor for "
                    "pokeemerald-expansion (GUI plus CLI automation).")
    parser.add_argument("--db", help="project database path "
                        "(default: POKEFORGE_DB / the app default)")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("doctor", help="environment check")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("project", help="project inspection + validation")
    psub = p.add_subparsers(dest="sub")
    psub.add_parser("list").set_defaults(func=cmd_project_list)
    pi = psub.add_parser("info")
    pi.add_argument("project")
    pi.set_defaults(func=cmd_project_info)
    pv = psub.add_parser("validate")
    pv.add_argument("project")
    pv.set_defaults(func=cmd_project_validate)

    p = sub.add_parser("apply", help="apply one entity's plan to the checkout")
    p.add_argument("project")
    p.add_argument("--entity", help="species|moves|types|abilities|items|"
                   "statuses|encounters|trainers")
    p.add_argument("--id", help="entity row id")
    p.add_argument("--constant", help="entity constant name")
    p.add_argument("--dry-run", action="store_true",
                   help="print the semantic patch preview; write nothing")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("build", help="run the smart ROM build (real make)")
    p.add_argument("project")
    p.add_argument("--jobs", type=int, default=None)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("export", help="export the project as a .pforge archive")
    p.add_argument("project")
    p.add_argument("dest")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("import", help="import a .pforge archive as a new project")
    p.add_argument("archive")
    p.add_argument("--name", default=None)
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("recover", help="scan + resolve crashed transactions")
    p.add_argument("project")
    p.set_defaults(func=cmd_recover)

    p = sub.add_parser("test-rom", help="run the ROM test scenarios")
    p.add_argument("project")
    p.add_argument("--rom", default=None, help="ROM path (default: latest artifact)")
    p.set_defaults(func=cmd_test_rom)

    p = sub.add_parser("setup", help="managed environment setup")
    psub = p.add_subparsers(dest="sub")
    psub.add_parser("status").set_defaults(func=cmd_setup_status)
    pi2 = psub.add_parser("install")
    pi2.add_argument("component", help="toolchain manifest component key")
    pi2.set_defaults(func=cmd_setup_install)

    p = sub.add_parser("gui", help="launch the desktop GUI")
    p.set_defaults(func=cmd_gui)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        # no arguments at all -> the desktop GUI (previous behaviour)
        return cmd_gui(args)
    if getattr(args, "command", None) == "project" and \
            not getattr(args, "sub", None):
        parser.error("project requires a subcommand (list|info|validate)")
    if getattr(args, "command", None) == "setup" and \
            not getattr(args, "sub", None):
        parser.error("setup requires a subcommand (status|install)")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
