# Release process (PF-037)

One authoritative version number, three platforms, one tag.

## 1. Version

The version lives in **one place**: `APP_VERSION` in
`pokeforge/db/schema.py` (re-exported as `pokeforge.__version__`).
`pyproject.toml` must carry the same number — `scripts/check.py` and the CI
hygiene job fail on drift.

Bump it for a release:

```bash
$EDITOR pokeforge/db/schema.py            # APP_VERSION = "x.y.z"
python3 - <<'EOF'
import re
v = open("pokeforge/db/schema.py").read()
version = re.search(r'APP_VERSION = "([0-9.]+)"', v).group(1)
s = open("pyproject.toml").read()
open("pyproject.toml", "w").write(re.sub(r'version = "[0-9.]+"',
                                         'version = "%s"' % version, s, count=1))
EOF
python3 scripts/check.py   # must pass, including the version check
```

## 2. CI must be green

`ci.yml` runs: compileall + pyflakes, the full unit/integration gate
(including transaction failure-injection and the integration workflow),
the GUI smoke walk under Xvfb, a packaging job (wheel builds and imports),
and hygiene (no tracked bytecode/DBs/secrets, version consistency).

## 3. Tag and build

```bash
git tag -s vX.Y.Z -m "PokeForge vX.Y.Z"
git push origin vX.Y.Z
```

`release.yml` then builds, per platform:

| platform | script | artifact |
| --- | --- | --- |
| Linux | `build-linux.sh` (Nuitka onefile) | `pokeforge` binary |
| Windows | `build-windows.ps1` (Nuitka onefile, no console) | `pokeforge.exe` |
| macOS | `build-macos.sh` (Nuitka onefile + Info.plist) | `PokeForge.app` |

Artifacts are attached to the GitHub release with generated notes.

## 4. Post-release checklist

- update `docs/compatibility.md` if the supported expansion profile moved,
- refresh the compatibility matrix table in the release notes,
- verify the shipped binary boots on a clean VM (GUI smoke script works
  against the packaged app too),
- never commit build outputs, databases, logs or ROMs (CI enforces this).
