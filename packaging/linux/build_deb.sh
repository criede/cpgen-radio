#!/usr/bin/env bash
# Builds a Debian package (dist/cpgen_<version>_amd64.deb) from the PyInstaller onedir
# output at dist/cpgen/ (see build_portable.py, which must be run first). Run from the
# repository root:
#   CPGEN_VERSION=1.0.0 packaging/linux/build_deb.sh
# CPGEN_VERSION defaults to "0.0.0" for a local test build. A leading "v"/"V" (as in a git
# tag like "v1.0.0") is stripped here, not by the caller - Debian package versions must
# start with a digit.
set -euo pipefail

VERSION="${CPGEN_VERSION:-0.0.0}"
VERSION="${VERSION#v}"
VERSION="${VERSION#V}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC_APP="$ROOT/dist/cpgen"
PKG_DIR="$ROOT/dist/cpgen_${VERSION}_amd64"
APP_DIR="$PKG_DIR/usr/lib/cpgen"

if [ ! -d "$SRC_APP" ]; then
  echo "Expected $SRC_APP - run build_portable.py first." >&2
  exit 1
fi

rm -rf "$PKG_DIR"
mkdir -p "$APP_DIR" "$PKG_DIR/usr/bin" "$PKG_DIR/usr/share/applications" "$PKG_DIR/usr/share/pixmaps" "$PKG_DIR/DEBIAN"

cp -r "$SRC_APP/." "$APP_DIR/"
chmod +x "$APP_DIR/cpgen"
ln -s /usr/lib/cpgen/cpgen "$PKG_DIR/usr/bin/cpgen"

# assets/icon.png is the one committed app icon source (see build_portable.py's
# build_icon(), which turns it into .ico/.icns for Windows/macOS) - /usr/share/pixmaps/
# accepts a single arbitrary-size PNG directly, no icon-theme directory tree needed.
if [ -f "$ROOT/assets/icon.png" ]; then
  cp "$ROOT/assets/icon.png" "$PKG_DIR/usr/share/pixmaps/cpgen.png"
fi

cat > "$PKG_DIR/usr/share/applications/cpgen.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=cpgen
Comment=Codeplug generator for amateur radio DMR/analog transceivers
Exec=/usr/bin/cpgen
Icon=/usr/share/pixmaps/cpgen.png
Terminal=false
Categories=HamRadio;Utility;
EOF

cat > "$PKG_DIR/DEBIAN/control" <<EOF
Package: cpgen
Version: ${VERSION}
Section: hamradio
Priority: optional
Architecture: amd64
Maintainer: cpgen <noreply@example.com>
Description: Codeplug generator for amateur radio DMR/analog transceivers
 Aggregates repeater data from BrandMeister, RepeaterBook, repeatermap.de and
 radioid.net and generates AnyTone/OpenGD77 codeplugs.
EOF

# Debian packages are picky about permissions: directories world-readable/executable,
# files world-readable, DEBIAN/ itself not group/other-writable.
chmod -R go=rX "$PKG_DIR"
chmod 755 "$PKG_DIR/DEBIAN"

dpkg-deb --build --root-owner-group "$PKG_DIR"
echo "Built: ${PKG_DIR}.deb"
