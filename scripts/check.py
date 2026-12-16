#!/usr/bin/env python3
# One authoritative gate for every change: lint (compileall + pyflakes
# when available), unit tests, integration tests. CI runs exactly this.
# GUI tests run separately under Xvfb (see ci.yml / the README).

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

SUITES = [
    ("unit: logic + codegen + db", ["python3", "tests/test_logic.py"]),
    ("unit: smart builder", ["python3", "tests/test_smart_builder.py"]),
    ("unit: editors e2e (tk)", ["python3", "tests/test_editors.py"],
     {"DISPLAY"}),
    ("unit: roadmap features", ["python3", "tests/test_roadmap.py"]),
    ("unit: toolchain", ["python3", "tests/test_applog_toolchain.py"]),
    ("unit: toolchain install", ["python3", "tests/test_toolchain_install.py"]),
    ("PF-001/010: transactions + failure injection",
     ["python3", "tests/test_transactions.py"]),
    ("PF-004: complete snapshots", ["python3", "tests/test_snapshots.py"]),
    ("PF-009/011/012/013: compatibility", ["python3", "tests/test_compat.py"]),
    ("PF-008/028: build manifest + artifacts",
     ["python3", "tests/test_build_manifest.py"]),
    ("PF-005/006: repair policy", ["python3", "tests/test_repair_policy.py"]),
    ("PF-020..025: mechanics", ["python3", "tests/test_mechanics.py"]),
    ("PF-007/017: config center", ["python3", "tests/test_config_center.py"]),
    ("PF-026: integration workflow", ["python3", "tests/test_integration_workflow.py"]),
    ("PF-029/030/031/036: workflow tools", ["python3", "tests/test_workflow_tools.py"]),
]


def run(cmd, env_extra=None, timeout=1200):
    env = dict(os.environ)
    if env_extra:
        for key in env_extra:
            env.setdefault(key, os.environ.get(key, ""))
            if not env[key]:
                env[key] = ":99"
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout, env=env)
    return proc


def main():
    failures = []
    # 1. syntax gate over the whole tree
    proc = run(["python3", "-m", "compileall", "-q", "pokeforge", "tests",
                "scripts"])
    if proc.returncode != 0:
        print("FAIL: compileall\n", proc.stdout, proc.stderr)
        return 1
    # 2. pyflakes when present (advisory gate in CI, never a blocker here)
    try:
        import pyflakes  # noqa: F401
        proc = run(["python3", "-m", "pyflakes", "pokeforge"], timeout=300)
        if proc.stdout.strip():
            print("pyflakes notes (advisory):\n%s" % proc.stdout[:4000])
    except ImportError:
        pass
    # 3. version consistency: one authoritative number
    from pokeforge.db import APP_VERSION
    pyproject = open(os.path.join(ROOT, "pyproject.toml")).read()
    if 'version = "%s"' % APP_VERSION not in pyproject:
        failures.append("version drift: APP_VERSION=%s is not the pyproject "
                         "version" % APP_VERSION)
    # 4. the test suites
    for entry in SUITES:
        name, cmd = entry[0], entry[1]
        needs_display = entry[2] if len(entry) > 2 else None
        if needs_display and not os.environ.get("DISPLAY"):
            print("SKIP  %-45s (needs $DISPLAY — run under Xvfb)" % name)
            continue
        start = time.time()
        proc = run(cmd, env_extra=needs_display)
        took = time.time() - start
        if proc.returncode == 0:
            print("PASS  %-45s (%.1fs)" % (name, took))
        else:
            print("FAIL  %-45s (%.1fs)" % (name, took))
            tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-25:])
            print(tail)
            failures.append(name)
    if failures:
        print("\n%d suite(s) failed: %s" % (len(failures), ", ".join(failures)))
        return 1
    print("\nAll non-GUI suites passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
