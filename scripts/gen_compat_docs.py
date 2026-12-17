#!/usr/bin/env python3
"""Regenerate the derived compatibility data (PF-102 / PF-108).

Writes:
  * pokeforge/compat/manifests/<profile>.json  — the machine-readable
    capability matrix (one source of truth; UI + docs derive from it)
  * docs/compatibility.md                      — the human-readable guide

The docs-consistency gate in scripts/check.py verifies both stay in sync
with pokeforge/compat/profiles.py; run this script after changing profiles.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pokeforge.compat import capability_matrix


def main() -> int:
    written = capability_matrix.write_manifests()
    for path in written:
        print("wrote %s" % os.path.relpath(path, ROOT))
    docs_path = os.path.join(ROOT, "docs", "compatibility.md")
    with open(docs_path, "w", encoding="utf-8") as f:
        f.write(capability_matrix.generate_docs())
    print("wrote %s" % os.path.relpath(docs_path, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
