#!/usr/bin/env bash
# Builds a macOS disk image (dist/cpgen.dmg) from the PyInstaller .app bundle at
# dist/cpgen.app. PyInstaller's own --onedir --windowed combination (see
# build_portable.py) produces BOTH dist/cpgen/ (the plain onedir folder the portable .zip
# build uses) AND, only on macOS, dist/cpgen.app (a proper double-clickable app bundle
# wrapping that same build) automatically - nothing extra to build here beyond wrapping
# that .app into a disk image with a drag-to-Applications shortcut, the standard macOS
# "install" experience. Run from the repository root, after build_portable.py:
#   packaging/macos/build_dmg.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP="$ROOT/dist/cpgen.app"
DMG_ROOT="$ROOT/dist/dmg_root"
DMG_PATH="$ROOT/dist/cpgen.dmg"

if [ ! -d "$APP" ]; then
  echo "Expected $APP - run build_portable.py first (on macOS, --windowed produces a .app bundle automatically alongside dist/cpgen/)." >&2
  exit 1
fi

rm -rf "$DMG_ROOT" "$DMG_PATH"
mkdir -p "$DMG_ROOT"
cp -R "$APP" "$DMG_ROOT/"
# The licenses beside the app, visible before it is copied (the same files are inside it).
cp "$ROOT/LICENSE" "$ROOT/dist/cpgen/THIRD_PARTY_LICENSES.txt" "$DMG_ROOT/"
ln -s /Applications "$DMG_ROOT/Applications"

hdiutil create -volname "cpgen" -srcfolder "$DMG_ROOT" -ov -format UDZO "$DMG_PATH"
rm -rf "$DMG_ROOT"
echo "Built: $DMG_PATH"
