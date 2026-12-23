#!/usr/bin/env bash
set -euo pipefail
export QT_QPA_PLATFORM=xcb
export QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu
set +e
timeout 30s xvfb-run -a /usr/bin/cpgen > dist/linux-startup.log 2>&1
status=$?
set -e
cat dist/linux-startup.log
[ "$status" -eq 124 ] || { echo "GUI exited early: $status" >&2; exit 1; }
! grep -Ei 'Traceback|error while loading shared libraries|Could not load the Qt platform plugin' dist/linux-startup.log
/usr/bin/cpgen-cli --help | grep -q usage || { echo "cpgen-cli --help failed" >&2; exit 1; }
/usr/bin/cpgen-mcp --help | grep -q usage || { echo "cpgen-mcp --help failed" >&2; exit 1; }
