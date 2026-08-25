#!/usr/bin/env python3
"""Build a portable distribution of cpgen for the current platform: a dist/cpgen/ folder
containing cpgen(.exe on Windows) - launches config_gui.py's GUI directly, no console
window - plus every DLL/shared-library/Qt resource PyInstaller finds it needs, the example
config, ovfrequenzen.yaml, the bundled APRS symbol sprite sheets, and - unless
--no-cache-seed is passed - a copy of seed_cache/ (checked into the repo - a curated,
DACH-focused snapshot of BrandMeister/radioid.net/RepeaterBook/repeatermap.de/geoapi.world
data, refreshed occasionally by hand; see seed_cache/README.md) as dist/cpgen/cache/. That
seed lets a copy of the folder placed on another machine start out with already-downloaded
repeater/talkgroup/geocoding data instead of an empty cache - see
config.bootstrap_cache_from_bundle(), which copies it into the real cache directory the
first time the portable build runs there and finds nothing. Runs on Windows, Linux and
macOS alike (see .github/workflows/release.yml, which runs this on all three, without
--no-cache-seed, so every official release ships this seed) - on macOS, PyInstaller's own
--windowed/--onedir combination still produces a single dist/cpgen/ folder (not a .app
bundle; packaging/macos/build_dmg.sh wraps it into one for the .dmg).

Not a true installer (nothing is written to Program Files/a package manager/the registry) -
"portable" here means the whole dist/cpgen/ folder can be copied anywhere (a USB stick, a
network share, another machine) and the cpgen executable inside it just runs from there. See
packaging/ for the separate installable-package builds (Windows: Inno Setup; Linux: .deb;
macOS: .dmg), which start from this same PyInstaller output.

Usage:
    python build_portable.py [--no-cache-seed] [--zip]

Requires PyInstaller and Pillow (pip install pyinstaller Pillow) - neither is a runtime
dependency of cpgen itself, so they're deliberately not in requirements.txt. Pillow is only
used to turn assets/icon.png (the one committed app icon source) into the platform-specific
formats PyInstaller/Inno Setup actually want (.ico on Windows, .icns on macOS) - see
build_icon() below.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
APP_NAME = "cpgen"

# Every local module config_gui.py's own import chain can reach only via a function-body
# "import x" (not a top-level one) - PyInstaller's static analysis does follow those too,
# but listing them explicitly here is cheap insurance against a missed one silently
# breaking a feature (e.g. codeplug generation) only once packaged, not during normal
# `python config_gui.py` development runs where every module is just importable from disk.
HIDDEN_IMPORTS = [
    "anytone", "brandmeister", "cache_admin", "codeplug", "config", "cpgen",
    "geoapi_world", "license_free", "manual_channels", "opengd77", "ov_frequenzen",
    "radioid", "repeaterbook", "repeatermapde", "repeaters",
]


ICON_SOURCE = ROOT / "assets" / "icon.png"


def build_icon() -> Path | None:
    """Generate the platform-specific app icon (Windows: .ico, macOS: .icns) from the one
    committed source image (ICON_SOURCE) - Linux has no equivalent (see build_deb.sh, which
    uses ICON_SOURCE directly). Returns None (and just warns) if ICON_SOURCE is missing, so
    a checkout without it still produces an unbranded but working build rather than failing
    outright.
    """
    if not ICON_SOURCE.is_file():
        print(f"No {ICON_SOURCE} - building without a custom app icon.", file=sys.stderr)
        return None
    try:
        from PIL import Image
    except ImportError:
        print("Pillow not installed - run: pip install Pillow", file=sys.stderr)
        raise SystemExit(1)

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    source = Image.open(ICON_SOURCE).convert("RGBA")
    if sys.platform == "darwin":
        icon_path = BUILD_DIR / "icon.icns"
        source.save(icon_path, format="ICNS")
    elif sys.platform == "win32":
        icon_path = BUILD_DIR / "icon.ico"
        source.save(icon_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    else:
        return None
    print(f"Built app icon: {icon_path}")
    return icon_path


def build_exe() -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller not installed - run: pip install pyinstaller", file=sys.stderr)
        raise SystemExit(1)

    icon_path = build_icon()

    args = [
        "--name", APP_NAME,
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR),
        "--specpath", str(BUILD_DIR),
        "--add-data", f"{ROOT / 'cpgen-config.yaml.example'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'ovfrequenzen.yaml'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'aprs-symbols-primary.png'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'aprs-symbols-alternate.png'}{';' if sys.platform == 'win32' else ':'}.",
        # PySide6-Addons' QtWebEngine ships its own subprocess executable, locales and
        # .pak resource files alongside the usual DLLs/plugins - --collect-all is the
        # blunt but reliable way to make sure all of that actually ends up in dist/, not
        # just the plain-PySide6 pieces plain import analysis would find on its own.
        "--collect-all", "PySide6",
    ]
    if icon_path is not None:
        args += ["--icon", str(icon_path)]
    for module in HIDDEN_IMPORTS:
        args += ["--hidden-import", module]
    args.append(str(ROOT / "config_gui.py"))

    import PyInstaller.__main__

    PyInstaller.__main__.run(args)
    return DIST_DIR / APP_NAME


def seed_cache(app_dir: Path) -> None:
    source = ROOT / "seed_cache"
    if not source.is_dir():
        print(f"No seed_cache/ directory at {source} - building without a seed (--no-cache-seed behavior).")
        return
    dest = app_dir / "cache"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    # Only the per-source subdirectories - not seed_cache/README.md, which documents this
    # directory itself and has no business sitting in a live cache/ folder.
    for entry in source.iterdir():
        if entry.is_dir():
            shutil.copytree(entry, dest / entry.name)
    total_bytes = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    print(f"Seeded {dest} from {source} ({total_bytes / 1_000_000:.1f} MB).")


def zip_dist(app_dir: Path) -> Path:
    archive_base = DIST_DIR / APP_NAME
    archive_path = shutil.make_archive(str(archive_base), "zip", root_dir=DIST_DIR, base_dir=app_dir.name)
    print(f"Zipped: {archive_path}")
    return Path(archive_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-cache-seed", action="store_true", help="Don't bundle seed_cache/.")
    parser.add_argument("--zip", action="store_true", help="Also produce dist/cpgen.zip.")
    args = parser.parse_args()

    app_dir = build_exe()
    if not args.no_cache_seed:
        seed_cache(app_dir)
    if args.zip:
        zip_dist(app_dir)
    exe_name = f"{APP_NAME}.exe" if sys.platform == "win32" else APP_NAME
    print(f"\nPortable build ready: {app_dir / exe_name}")


if __name__ == "__main__":
    main()
