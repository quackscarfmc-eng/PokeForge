#!/usr/bin/env bash
# ============================================================================
# PokeForge Desktop — Linux build script (Nuitka)
#
# Produces a single self-contained executable:
#     build/PokeForge-linux/pokeforge          (onefile, default)
# or, with MODE=dist:
#     build/PokeForge-linux.dist/pokeforge     (standalone folder)
#
# Requirements:
#   - Python 3.10+ with tkinter (Debian/Ubuntu: sudo apt install python3-tk)
#   - gcc / make (sudo apt install build-essential)
#   - pip install nuitka
#
# Usage:
#   ./build-linux.sh              # onefile build
#   MODE=dist ./build-linux.sh    # standalone dist folder
# ============================================================================
set -euo pipefail

cd "$(dirname "$0")"

APP_NAME="PokeForge"
VERSION="$(python3 -c 'from pokeforge import __version__; print(__version__)')"
MODE="${MODE:-onefile}"
OUTPUT_DIR="build"
JOBS="$(nproc 2>/dev/null || echo 4)"

echo "== $APP_NAME Desktop v$VERSION — Nuitka $MODE build (Linux, ${JOBS} jobs) =="

PYTHON="${PYTHON:-python3}"
$PYTHON -m nuitka --version >/dev/null 2>&1 || {
    echo "Nuitka not found. Install it with:  pip install nuitka" >&2
    exit 1
}

rm -rf "$OUTPUT_DIR/PokeForge-linux" "$OUTPUT_DIR/PokeForge-linux.dist" \
       "$OUTPUT_DIR/PokeForge-linux.build" "$OUTPUT_DIR/pokeforge.build"

COMMON_ARGS=(
    --output-dir="$OUTPUT_DIR"
    --output-filename="pokeforge"
    --enable-plugin=tk-inter
    --include-package=pokeforge
    --assume-yes-for-downloads
    --jobs="$JOBS"
    --company-name="PokeForge"
    --product-name="PokeForge Desktop"
    --file-version="$VERSION"
    --file-description="Custom Pokemon editor for pokeemerald-expansion"
    --windows-console-mode=disable
    main.py
)

if [ "$MODE" = "dist" ]; then
    echo "-- standalone dist build"
    $PYTHON -m nuitka --standalone "${COMMON_ARGS[@]}"
    BUILT="$OUTPUT_DIR/PokeForge-linux.dist"
else
    echo "-- onefile build"
    $PYTHON -m nuitka --onefile "${COMMON_ARGS[@]}"
    BUILT="$OUTPUT_DIR"
fi

BIN="$BUILT/pokeforge"

echo
echo "== Build complete: $BIN =="
file "$BIN" || true
ls -lh "$BIN"
