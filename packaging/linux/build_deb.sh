#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/package_common.sh"
WORK="$(mktemp -d "$ROOT/dist/deb.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
stage_package "$WORK"
mkdir -p "$WORK/DEBIAN"
cat > "$WORK/DEBIAN/control" <<EOF
Package: cpgen
Version: ${VERSION}
Section: hamradio
Priority: optional
Architecture: amd64
Maintainer: cpgen <noreply@example.com>
Depends: ${runtime_requires}
Description: Codeplug generator for amateur radio DMR/analog transceivers
 Aggregates repeater data from BrandMeister, RepeaterBook, repeatermap.de and
 radioid.net and generates amateur-radio codeplugs.
EOF
chmod 755 "$WORK/DEBIAN"
# No version in the file name: QUICKSTART links releases/latest/download/<name> (DECISIONS #545).
dpkg-deb --build --root-owner-group "$WORK" "$ROOT/dist/cpgen_${DISTRO}_amd64.deb"
