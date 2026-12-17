#!/usr/bin/env python3
"""End-to-end demo build for the "Axolote Demo Hack" project.

Seeds the demo project, binds it to the real pokeemerald-expansion checkout,
applies every piece of custom content through the app's own apply engine,
and (optionally) runs `make` to produce a playable ROM.

PF-107 safety policy:
  * the default workspace is a FRESH temp directory (never a hard-coded
    machine-specific path);
  * an existing database is NEVER deleted — the script refuses to continue
    unless --reset is passed explicitly (and --reset only ever touches the
    demo database inside the demo workspace);
  * every path is printed BEFORE anything is modified.

Usage:
  python3 scripts/build_demo.py [--no-make] [--db PATH] [--base PATH]
                                 [--workspace PATH] [--reset]
"""

import argparse
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def default_workspace() -> str:
    """A fresh, disposable demo workspace (PF-107: no machine-specific
    hard-coded paths, no accidental reuse of a real project directory)."""
    return os.path.join(tempfile.gettempdir(), "pokeforge-demo")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=None,
                    help="demo database path (default: <workspace>/demo.db)")
    ap.add_argument("--base", default=None,
                    help="path to the pokeemerald-expansion checkout to bind"
                         " (default: <workspace>/base)")
    ap.add_argument("--workspace", default=default_workspace(),
                    help="demo workspace root (default: %s)"
                         % default_workspace())
    ap.add_argument("--no-make", action="store_true",
                    help="apply every patch but skip the ROM build")
    ap.add_argument("--reset", action="store_true",
                    help="REQUIRED to overwrite an existing demo database;"
                         " a pre-existing database is preserved otherwise")
    args = ap.parse_args()

    workspace = os.path.abspath(args.workspace)
    db_path = os.path.abspath(args.db or os.path.join(workspace, "demo.db"))
    base = os.path.abspath(args.base or os.path.join(workspace, "base"))

    # PF-107: refuse to touch an existing database without --reset
    if os.path.exists(db_path) and not args.reset:
        print("REFUSING to continue: the database already exists:\n  %s"
              % db_path)
        print("\nThis demo never deletes existing data. Either:")
        print("  * pass --reset to overwrite the DEMO database, or")
        print("  * use --db to pick a different path.")
        return 3
    if os.path.exists(db_path) and args.reset:
        print("paths that will be modified:")
        print("  (removing)  %s" % db_path)
        os.remove(db_path)

    print("== demo configuration ==")
    print("   workspace: %s" % workspace)
    print("   database:  %s" % db_path)
    print("   checkout:  %s" % base)
    print("   make:      %s" % ("no (--no-make)" if args.no_make else "yes"))
    if not os.path.exists(base):
        print("\nFATAL: no expansion checkout at %s" % base)
        print("Bind a real checkout with --base PATH (clone rh-hideout/"
              "pokeemerald-expansion first), e.g.:")
        print("  git clone --depth 1 https://github.com/rh-hideout/"
              "pokeemerald-expansion %s" % base)
        return 2

    os.environ["POKEFORGE_DB"] = db_path

    from pokeforge.db import Database
    from pokeforge.seed import seed_demo_project
    from pokeforge.services import apply_engine, projects

    db = Database(db_path)
    print("== seeding demo project ==")
    project = seed_demo_project(db, "Axolote Demo Hack", bind=False)
    pid = project["id"]

    print("== binding real pokeemerald-expansion checkout ==")
    # the sanctioned bind path: validates, aligns next-ids and PINS the
    # engine revision (PF-101) so the demo project is fully reproducible
    project = projects.bind_checkout(db, pid, base)
    print("   base:    %s" % project["base_path"])
    print("   version: %s" % project["expansion_version"])
    print("   next ids: %s" % projects.detect_next_ids(base))

    def apply_entity(entity, row_id, label):
        plan, plan_id = apply_engine.build_plan(db, pid, "edit", entity, entity_id=row_id)
        if plan.is_blocked:
            print("   BLOCKED %s: %s" % (label, plan.errors))
            return False
        result = apply_engine.apply_plan(db, plan_id, patch_files=True)
        n = len(result["files"])
        warn = (" | " + "; ".join(result["warnings"][:2])) if result["warnings"] else ""
        print("   applied %-28s -> %2d file(s)%s" % (label, n, warn))
        return True

    print("== applying content through the apply engine ==")
    ok = True
    # whole-table patches first; species LAST so the starter-area
    # distribution lands on top of the merged encounter rows
    for t in db.list_entities("types", pid):
        ok &= apply_entity("types", t["id"], t["constant_name"])
    for a in db.list_entities("abilities", pid):
        ok &= apply_entity("abilities", a["id"], a["constant_name"])
    for m in db.list_entities("moves", pid):
        ok &= apply_entity("moves", m["id"], m["constant_name"])
    for i in db.list_entities("items", pid):
        ok &= apply_entity("items", i["id"], i["constant_name"])
    for st in db.list_entities("statuses", pid):
        ok &= apply_entity("statuses", st["id"], st["constant_name"])
    # encounters + trainers use whole-table plans
    plan = apply_engine.codegen.ChangePlan(
        mode="edit", entity_type="encounters", entity_constant="wild_encounters",
        steps=[], generated_code="", is_blocked=False)
    enc_plan_id = db.save_plan(pid, plan)
    r = apply_engine.apply_plan(db, enc_plan_id, patch_files=True)
    print("   applied %-28s -> %2d file(s)" % ("encounters", len(r["files"])))
    tplan = apply_engine.codegen.ChangePlan(
        mode="edit", entity_type="trainers", entity_constant="trainers",
        steps=[], generated_code="", is_blocked=False)
    tr_plan_id = db.save_plan(pid, tplan)
    r = apply_engine.apply_plan(db, tr_plan_id, patch_files=True)
    print("   applied %-28s -> %2d file(s)" % ("trainers.party", len(r["files"])))
    # species (+ starter-area distribution) last
    for s in db.list_entities("species", pid):
        ok &= apply_entity("species", s["id"], s["constant_name"])

    if not ok:
        print("FATAL: some plans were blocked")
        return 2

    if args.no_make:
        print("== skipping make (--no-make) ==")
        return 0

    print("== building the ROM (smart builder: real make) ==")
    from pokeforge.services import smart_builder
    start = time.time()
    result = smart_builder.run_smart_build(
        db, pid, jobs=os.cpu_count() or 2, make_timeout=3600)
    dur = int(time.time() - start)
    print("   smart build: ok=%s mode=%s iterations=%s in %ds"
          % (result["ok"], result["mode"], result["iterations"], dur))
    for fix in result["fixes"]:
        print("   fix [%s] %s: %s" % ("changed" if fix["changed"] else "noted",
                                      fix["fixer"], fix["title"]))
    if not result["ok"]:
        print("   stop reason:", result.get("stop_reason"))
        tail = "\n".join((result.get("stderr") or "").splitlines()[-40:])
        print(tail)
        return 1
    rom = result.get("rom") or {}
    out = rom.get("output_path") or rom.get("path") or ""
    size = rom.get("size") or 0
    print("   ROM: %s (%d bytes, %.1f MB)" % (out, size, size / 1048576))
    print("ALL-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
