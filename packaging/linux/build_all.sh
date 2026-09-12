#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
# Public security maintenance including Debian LTS, reviewed 2026-09-12.
# Keep the lifecycle table in packaging/linux/README.md current with this list.
for CPGEN_DISTRO in debian-12 debian-13 ubuntu-22.04 ubuntu-24.04 ubuntu-26.04 \
  opensuse-leap-16.0 opensuse-tumbleweed; do
  export CPGEN_DISTRO
  source packaging/linux/runtime_dependencies.sh
  echo "Building $CPGEN_DISTRO ($family)"
  bash "packaging/linux/build_${family}.sh"
done
for package in dist/cpgen_*_amd64.deb; do
  dpkg-deb --info "$package"
  dpkg-deb --contents "$package" > /dev/null
done
for package in dist/cpgen-*.x86_64.rpm; do
  rpm -qp --info "$package"
  rpm -qp --requires "$package"
  rpm -qpl "$package" > /dev/null
done
