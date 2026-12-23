#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/package_common.sh"
WORK="$(mktemp -d "$ROOT/dist/rpm.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
stage_package "$WORK/staged"
cat > "$WORK/cpgen.spec" <<EOF
Name: cpgen
Version: $VERSION
Release: 1
Summary: Codeplug generator for amateur radio DMR/analog transceivers
License: GPL-3.0-only
BuildArch: x86_64
Requires: $runtime_requires

%description
Generates amateur-radio codeplugs from repeater data and user configuration.

%install
mkdir -p "%{buildroot}"
cp -a "$WORK/staged/." "%{buildroot}/"

%files
/usr/lib/cpgen
/usr/bin/cpgen
/usr/bin/cpgen-cli
/usr/bin/cpgen-mcp
/usr/share/applications/cpgen.desktop
/usr/share/pixmaps/cpgen.png
%license /usr/share/licenses/cpgen
EOF
# Preserve frozen libraries: RPM stripping/debug rewriting can damage PyInstaller data.
rpmbuild -bb --define "_topdir $WORK" --define '__os_install_post %{nil}' \
  --define '_build_id_links none' "$WORK/cpgen.spec"
# No version in the file name: QUICKSTART links releases/latest/download/<name> (DECISIONS #545).
cp "$WORK/RPMS/x86_64/"*.rpm "$ROOT/dist/cpgen-${DISTRO}.x86_64.rpm"
