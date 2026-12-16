#!/usr/bin/env bash
# PokeForge Desktop - macOS build script (PF-037)
# Produces a self-contained onefile executable via Nuitka, then wraps it
# into PokeForge.app so it can be launched from Finder.
#
# Requirements:
#   - Python 3.10+ with tkinter (brew install python-tk)
#   - Xcode Command Line Tools (clang)
#   - pip install nuitka ordered-set zstandard
#
# Usage:
#   ./build-macos.sh              # onefile + .app bundle
#   MODE=dist ./build-macos.sh     # standalone folder (no .app)

set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="PokeForge"
VERSION="$(python3 -c 'from pokeforge import __version__; print(__version__)')"
MODE="${MODE:-onefile}"

echo "== $APP_NAME Desktop v$VERSION - Nuitka $MODE build (macOS) =="

python3 -m nuitka --version >/dev/null 2>&1 || {
    echo "Nuitka not found. Install it with:  pip install nuitka" >&2
    exit 1
}

rm -rf build/PokeForge-macos build/PokeForge-macos.dist \
       build/PokeForge-macos.build "dist/PokeForge.app"

if [ "$MODE" = "dist" ]; then
    python3 -m nuitka --standalone --enable-plugin=tk-inter \
        --include-package=pokeforge --assume-yes-for-downloads \
        --output-dir=build main.py
else
    python3 -m nuitka --onefile --enable-plugin=tk-inter \
        --include-package=pokeforge --assume-yes-for-downloads \
        --output-filename=pokeforge --output-dir=build main.py
fi

# wrap into a minimal .app bundle (Info.plist only; code signing is the
# maintainer's release step, documented in docs/release.md)
mkdir -p "dist/PokeForge.app/Contents/MacOS" "dist/PokeForge.app/Contents/Resources"
cp build/pokeforge "dist/PokeForge.app/Contents/MacOS/PokeForge"
cat > "dist/PokeForge.app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$APP_NAME</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleExecutable</key><string>PokeForge</string>
  <key>CFBundleIdentifier</key><string>org.pokeforge.desktop</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
echo "built: dist/PokeForge.app (v$VERSION)"
