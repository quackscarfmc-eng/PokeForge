#!/usr/bin/env python3
"""End-to-end demo build for the "Axolote Demo Hack" project.

Seeds the demo project, binds it to the real pokeemerald-expansion checkout,
applies every piece of custom content through the app's own apply engine,
and (optionally) runs `make` to produce a playable ROM.

Usage:
  python3 scripts/build_demo.py [--no-make] [--db PATH] [--base PATH]
"""

import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

WORKSPACE = "/home/z/my-project/workspace/AxoloteDemoHack"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(WORKSPACE, "demo.db"))
    ap.add_argument("--base", default=os.path.join(WORKSPACE, "base"))
    ap.add_argument("--no-make", action="store_true")
    args = ap.parse_args()

    os.environ["POKEFORGE_DB"] = args.db
    if os.path.exists(args.db):
        os.remove(args.db)

    from pokeforge.db import Database
    from pokeforge.seed import seed_demo_project
    from pokeforge.services import apply_engine, projects

    db = Database(args.db)
    print("== seeding demo project ==")
    project = seed_demo_project(db, "Axolote Demo Hack")
    pid = project["id"]

    print("== binding real pokeemerald-expansion checkout ==")
    if not projects.is_expansion_checkout(args.base):
        print("FATAL: %s is not an expansion checkout" % args.base)
        return 2
    version = projects.detect_expansion_version(args.base)
    ids = projects.detect_next_ids(args.base)
    project = db.update_project(pid, dict({"base_path": os.path.abspath(args.base),
                                           "expansion_version": version}, **ids))
    print("   base:    %s" % project["base_path"])
    print("   version: %s" % project["expansion_version"])
    print("   next ids: %s" % ids)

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

    print("== building the ROM (make) ==")
    env = dict(os.environ)
    dkp = "/home/z/dkroot/opt/devkitpro"
    if os.path.isdir(os.path.join(dkp, "devkitARM", "bin")):
        env["DEVKITPRO"] = dkp
        env["DEVKITARM"] = os.path.join(dkp, "devkitARM")
        env["PATH"] = (os.path.join(dkp, "devkitARM", "bin")
                       + os.pathsep + os.path.join(dkp, "tools", "bin")
                       + os.pathsep + env.get("PATH", ""))
    start = time.time()
    proc = subprocess.run(["make", "-j%d" % (os.cpu_count() or 2)],
                          cwd=args.base, capture_output=True, text=True, env=env)
    dur = int(time.time() - start)
    print("   make exit=%d in %ds" % (proc.returncode, dur))
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-60:])
        print(tail)
        return 1
    rom = os.path.join(args.base, "pokeemerald.gba")
    size = os.path.getsize(rom) if os.path.isfile(rom) else 0
    print("   ROM: %s (%d bytes, %.1f MB)" % (rom, size, size / 1048576))
    print("ALL-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
