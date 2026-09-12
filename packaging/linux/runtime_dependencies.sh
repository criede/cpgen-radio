#!/usr/bin/env bash
# One list per package family feeds both the build environment and package metadata.
case "${CPGEN_DISTRO:-ubuntu-22.04}" in
  debian-12|debian-13|ubuntu-22.04|ubuntu-24.04|ubuntu-26.04)
    family=deb
    alsa=libasound2
    glib=libglib2.0-0
    case "${CPGEN_DISTRO:-ubuntu-22.04}" in
      debian-13|ubuntu-24.04|ubuntu-26.04) alsa=libasound2t64; glib=libglib2.0-0t64 ;;
    esac
    runtime_dependencies=(libc6 libstdc++6 libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0
      libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
      libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libdbus-1-3 libnss3
      libxcomposite1 libxdamage1 libxrandr2 libxi6 libxext6 libxrender1 fontconfig "$alsa" "$glib")
    ;;
  opensuse-leap-16.0|opensuse-tumbleweed)
    family=rpm
    runtime_dependencies=(libGL1 libEGL1 libxkbcommon0 libxkbcommon-x11-0
      libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
      libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libdbus-1-3 mozilla-nss
      libXcomposite1 libXdamage1 libXrandr2 libXi6 libXext6 libXrender1
      libasound2 fontconfig libgthread-2_0-0)
    ;;
  *) echo "Unsupported distribution: $CPGEN_DISTRO" >&2; exit 1 ;;
esac
runtime_requires="$(IFS=,; echo "${runtime_dependencies[*]}")"
