#!/usr/bin/env bash
# Shared filesystem layout keeps DEB and RPM installations identical.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/runtime_dependencies.sh"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${CPGEN_VERSION:-0.0.0}"
VERSION="${VERSION#v}"
VERSION="${VERSION#V}"
DISTRO="${CPGEN_DISTRO:-ubuntu-22.04}"
[[ "$VERSION" =~ ^[0-9][0-9A-Za-z.+~]*$ ]] || { echo "Invalid package version: $VERSION" >&2; exit 1; }
[[ "$DISTRO" =~ ^[a-z0-9][a-z0-9.-]*$ ]] || { echo "Invalid distribution: $DISTRO" >&2; exit 1; }

stage_package() {
  local destination="$1"
  [ -x "$ROOT/dist/cpgen/cpgen" ] || { echo "Run build_portable.py first." >&2; exit 1; }
  mkdir -p "$destination/usr/lib/cpgen" "$destination/usr/bin" \
    "$destination/usr/share/applications" "$destination/usr/share/pixmaps" \
    "$destination/usr/share/licenses/cpgen"
  cp -a "$ROOT/dist/cpgen/." "$destination/usr/lib/cpgen/"
  ln -s /usr/lib/cpgen/cpgen "$destination/usr/bin/cpgen"
  ln -s /usr/lib/cpgen/cpgen-cli "$destination/usr/bin/cpgen-cli"
  ln -s /usr/lib/cpgen/cpgen-mcp "$destination/usr/bin/cpgen-mcp"
  cp "$ROOT/assets/icon.png" "$destination/usr/share/pixmaps/cpgen.png"
  cp "$ROOT/LICENSE" "$destination/usr/share/licenses/cpgen/LICENSE"
  cat > "$destination/usr/share/applications/cpgen.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=cpgen
Comment=Codeplug generator for amateur radio DMR/analog transceivers
Exec=/usr/bin/cpgen
Icon=cpgen
Terminal=false
Categories=HamRadio;Utility;
EOF
  chmod -R go=rX "$destination"
}
