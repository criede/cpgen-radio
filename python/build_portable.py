#!/usr/bin/env python3
"""Build a portable distribution of cpgen for the current platform: a dist/cpgen/ folder
containing cpgen(.exe on Windows) - launches config_gui.py's GUI directly, no console
window - and cpgen-cli(.exe), the console command line (cpgen.py, see add_cli()), plus every DLL/shared-library/Qt resource PyInstaller finds it needs, the example
config, DARC-DOK.yaml (+ dok-neighbors.json), cept-frequencies.yaml, bandplans.yaml, the bundled APRS symbol sprite sheets, anytone_templates/ (static
AnyTone CPS CSVs bundled verbatim - see anytone.py's own comment on why), and
the native `radiohorizon_precompute` worker, plus
an optional radiohorizon_preload/ directory if supplied locally (no preload data is
shipped in the repository). Runs on
Windows, Linux and macOS alike (see .github/workflows/release.yml, which runs this on all three) -
on macOS, PyInstaller's own --windowed/--onedir combination still produces a single
dist/cpgen/ folder (not a .app bundle; packaging/macos/build_dmg.sh wraps it into one for
the .dmg).

Not a true installer (nothing is written to Program Files/a package manager/the registry) -
"portable" here means the whole dist/cpgen/ folder can be copied anywhere (a USB stick, a
network share, another machine) and the cpgen executable inside it just runs from there. See
packaging/ for the separate installable-package builds (Windows: Inno Setup; Linux: .deb;
macOS: .dmg), which start from this same PyInstaller output.

Usage (from the repo root):
    python python/build_portable.py [--zip]

Requires PyInstaller, Pillow, and a Rust/Cargo toolchain - none is a runtime
dependency of cpgen itself, so they're in pyproject.toml's "build" group, not "runtime". Pillow is only
used to turn assets/icon.png (the one committed app icon source) into the platform-specific
formats PyInstaller/Inno Setup actually want (.ico on Windows, .icns on macOS) - see
build_icon() below.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_DIR = ROOT / "python"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
APP_NAME = "cpgen"

# Every local module config_gui.py's own import chain can reach only via a function-body
# "import x" (not a top-level one) - PyInstaller's static analysis does follow those too,
# but listing them explicitly here is cheap insurance against a missed one silently
# breaking a feature (e.g. codeplug generation) only once packaged, not during normal
# `python config_gui.py` development runs where every module is just importable from disk.
HIDDEN_IMPORTS = [
    "anytone", "bandplan", "benshi_protocol", "benshi_transport", "brandmeister", "cache_admin", "cept_frequencies", "codeplug", "codeplug_pdf", "config",
    "ai_integration", "copernicus_dem", "cpgen", "dok_reachability", "qdmr", "codeplug_advisor", "codeplug_analysis", "config_store", "config_tools",
    "geoapi_world", "germany_border", "h3", "license_free", "manual_channels", "map_style", "opengd77",
    "ov_frequenzen", "radioid", "radiohorizon_background", "radiohorizon_precompute",
    "radiohorizon_scheduler", "radiohorizon_worker", "repeaterbook", "repeatermapde",
    "radiofoundry", "radiofoundry_cps", "radiofoundry_image", "repeaters", "socketio", "vgc", "vgc_bluetooth",
]


ICON_SOURCE = ROOT / "assets" / "icon.png"


def build_rust_worker() -> Path:
    """Build the mandatory native worker for the current target platform."""
    target_dir = BUILD_DIR / "rust-target"
    subprocess.run(
        ["cargo", "build", "--release", "--target-dir", str(target_dir),
         "-p", "radiohorizon_precompute"],
        cwd=ROOT / "rust", check=True,
    )
    name = "radiohorizon_precompute.exe" if sys.platform == "win32" else "radiohorizon_precompute"
    binary = target_dir / "release" / name
    if not binary.is_file():
        raise FileNotFoundError(f"Cargo succeeded but did not create {binary}")
    return binary


def verify_bundled_rust_worker(app_dir: Path) -> Path:
    """Refuse a package whose native worker is missing or cannot speak protocol v1."""
    name = "radiohorizon_precompute.exe" if sys.platform == "win32" else "radiohorizon_precompute"
    candidates = list(app_dir.rglob(name))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected one bundled {name}, found {len(candidates)}")
    worker = candidates[0]
    completed = subprocess.run(
        [str(worker), "--protocol", "jsonl"], input='{"command":"shutdown"}\n',
        text=True, encoding="utf-8", errors="replace", capture_output=True,
        timeout=15, check=True,
    )
    first_line = completed.stdout.splitlines()[0] if completed.stdout.splitlines() else ""
    try:
        hello = json.loads(first_line)
    except ValueError as exc:
        raise RuntimeError(f"Bundled worker returned invalid hello: {first_line!r}") from exc
    if hello.get("event") != "hello" or hello.get("protocol_version") != 1:
        raise RuntimeError(f"Bundled worker returned incompatible hello: {hello!r}")
    print(f"Verified bundled Radio Horizon worker: {worker}")
    return worker


def write_version_file() -> Path:
    """Write the release version (from the CPGEN_VERSION env var, set by
    .github/workflows/release.yml for tagged builds) to a file bundled into the frozen
    build via --add-data, so config._detect_app_version() can read it at runtime instead of
    falling back to "0.0.0-dev" (its git-describe detection only works from a dev checkout).
    """
    from config import VERSION_FILENAME

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    version_path = BUILD_DIR / VERSION_FILENAME
    version_path.write_text(os.environ.get("CPGEN_VERSION", "0.0.0-dev"), encoding="utf-8")
    return version_path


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


CLI_NAME = f"{APP_NAME}-cli"
# The MCP server (cpgen_mcp.py, stdio) - a console executable like the CLI, started by an MCP
# client such as Claude Desktop.
MCP_NAME = f"{APP_NAME}-mcp"


def build_exe() -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller not installed - run: pip install pyinstaller", file=sys.stderr)
        raise SystemExit(1)

    icon_path = build_icon()
    version_path = write_version_file()
    rust_worker = build_rust_worker()
    write_license_notices()

    import PyInstaller.__main__

    PyInstaller.__main__.run(_pyinstaller_args(
        APP_NAME, PYTHON_DIR / "config_gui.py", True, DIST_DIR, BUILD_DIR,
        icon_path, version_path, rust_worker,
    ))
    app_dir = DIST_DIR / APP_NAME
    verify_bundled_rust_worker(app_dir)
    copy_licenses_beside(app_dir)
    add_cli(app_dir, icon_path, version_path, rust_worker)
    add_cli(app_dir, icon_path, version_path, rust_worker, name=MCP_NAME, entry=PYTHON_DIR / "cpgen_mcp.py")
    return app_dir


def write_license_notices() -> Path:
    """THIRD_PARTY_LICENSES.txt for this build's packages and crates (third_party_licenses.py):
    every package must carry the notice texts of what it bundles (DECISIONS #610)."""
    sys.path.insert(0, str(PYTHON_DIR))
    import third_party_licenses

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    path = third_party_licenses.write(BUILD_DIR / third_party_licenses.NOTICE_FILE)
    if "(Rust crate)" not in path.read_text(encoding="utf-8"):
        raise RuntimeError(f"{path} lists no Rust crate - is cargo on PATH?")
    print(f"Wrote {path}")
    return path


def copy_licenses_beside(app_dir: Path) -> None:
    """The same texts at the top of the folder, where a user of the zip finds them (PyInstaller
    puts --add-data under _internal)."""
    shutil.copy2(ROOT / "LICENSE", app_dir / "LICENSE")
    shutil.copy2(BUILD_DIR / "THIRD_PARTY_LICENSES.txt", app_dir / "THIRD_PARTY_LICENSES.txt")
    shutil.copytree(ROOT / "LICENSES", app_dir / "LICENSES", dirs_exist_ok=True)


def add_cli(
    app_dir: Path, icon_path: Path | None, version_path: Path, rust_worker: Path,
    name: str = CLI_NAME, entry: Path = PYTHON_DIR / "cpgen.py",
) -> None:
    """Put a console executable `cpgen-cli` (cpgen.py's cli()) beside the GUI executable -
    or, with `name`/`entry`, another console program (`cpgen-mcp`, cpgen_mcp.py).
    The GUI one is --windowed: on Windows it has no console, so a CLI run from it would
    print nothing. The CLI is built as its own onedir with the same options; its executable
    carries its own Python modules, and the binaries/data it needs are a subset of the GUI's
    (config_gui imports cpgen), so only the executable moves over - plus, as insurance, any
    file of its _internal the GUI build lacks."""
    import PyInstaller.__main__

    cli_dist = BUILD_DIR / f"{name}-dist"
    PyInstaller.__main__.run(_pyinstaller_args(
        name, entry, False, cli_dist, BUILD_DIR / name,
        icon_path, version_path, rust_worker,
    ))
    exe_name = f"{name}.exe" if sys.platform == "win32" else name
    built = cli_dist / name
    targets = [app_dir]
    mac_app = DIST_DIR / f"{APP_NAME}.app" / "Contents" / "MacOS"
    if sys.platform == "darwin" and mac_app.is_dir():
        targets.append(mac_app)
    for target in targets:
        shutil.copy2(built / exe_name, target / exe_name)
    internal = app_dir / "_internal"
    added = 0
    for source in (built / "_internal").rglob("*"):
        destination = internal / source.relative_to(built / "_internal")
        if source.is_file() and not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            added += 1
    if added:
        print(f"{name}: {added} file(s) the GUI build lacked were added to {internal}.")
    completed = subprocess.run(
        [str(app_dir / exe_name), "--help"], text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=120,
    )
    if completed.returncode != 0 or "usage" not in completed.stdout:
        raise RuntimeError(f"Bundled {exe_name} --help failed: {completed.stdout}{completed.stderr}")
    print(f"Verified bundled command line: {app_dir / exe_name}")


def _pyinstaller_args(
    name: str, entry: Path, windowed: bool, distpath: Path, workpath: Path,
    icon_path: Path | None, version_path: Path, rust_worker: Path,
) -> list[str]:
    args = [
        "--name", name,
        "--onedir",
        "--windowed" if windowed else "--console",
        "--noconfirm",
        "--distpath", str(distpath),
        "--workpath", str(workpath),
        "--specpath", str(workpath),
        "--add-data", f"{version_path}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'cpgen-config.yaml.example'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'DARC-DOK.yaml'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'dok-neighbors.json'}{';' if sys.platform == 'win32' else ':'}.",
        # Shipped DOK reachability (dok_reachability.DEFAULT_PATH reads it from _MEIPASS).
        # Without it a package silently computes every new user's DOK zones itself.
        "--add-data", f"{ROOT / 'data' / 'dok-reachable.json'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'cept-frequencies.yaml'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'bandplans.yaml'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'data' / 'betriebsfunk-de.yaml'}{';' if sys.platform == 'win32' else ':'}.",
        # Leaflet (with its BSD-2-Clause LICENSE), inlined into every map page - no CDN.
        "--add-data", f"{ROOT / 'data' / 'leaflet'}{';' if sys.platform == 'win32' else ':'}leaflet",
        "--add-data", f"{ROOT / 'aprs-symbols-primary.png'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'aprs-symbols-alternate.png'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ICON_SOURCE}{';' if sys.platform == 'win32' else ':'}assets",
        "--add-data",
        f"{ROOT / 'anytone_templates'}{';' if sys.platform == 'win32' else ':'}anytone_templates",
        "--add-binary", f"{rust_worker}{';' if sys.platform == 'win32' else ':'}.",
        # Licenses (DECISIONS #610): read by the About dialog from _MEIPASS.
        "--add-data", f"{ROOT / 'LICENSE'}{';' if sys.platform == 'win32' else ':'}.",
        "--add-data", f"{ROOT / 'LICENSES'}{';' if sys.platform == 'win32' else ':'}LICENSES",
        "--add-data", f"{BUILD_DIR / 'THIRD_PARTY_LICENSES.txt'}{';' if sys.platform == 'win32' else ':'}.",
    ]
    # The user documents the GUI's "Hilfe" menu shows (config_gui.DOCS_DIR).
    for doc in ("README.md", "README.de.md", "QUICKSTART.md", "QUICKSTART.de.md", "FEATURES.md", "TODO.md",
                "THIRD_PARTY_NOTICES.md", "docs/assistant.md"):
        args += ["--add-data", f"{ROOT / doc}{';' if sys.platform == 'win32' else ':'}docs"]
    # Their pictures, at the same relative path the Markdown uses.
    for picture in sorted((ROOT / "assets" / "readme").glob("*.png")):
        args += ["--add-data", f"{picture}{';' if sys.platform == 'win32' else ':'}docs/assets/readme"]
    # The shipped per-OV-cell reachability list (dok_reachability.py) - built monthly on
    # main by a workflow, so a checkout before its first run has none; the program then
    # computes everything itself.
    shipped_doks = ROOT / "data" / "dok-reachable.json"
    if shipped_doks.is_file():
        args += ["--add-data", f"{shipped_doks}{';' if sys.platform == 'win32' else ':'}."]
    preload_dir = ROOT / "radiohorizon_preload"
    if preload_dir.is_dir():
        # Optional precomputed terrain path-loss data, bundled like DARC-DOK.yaml/
        # anytone_templates/ above. Guarded (unlike those two) since it's the one bundled
        # asset a checkout could plausibly be missing (when no preload data is supplied),
        # and a build without it should still succeed - radiohorizon_zones.PRELOAD_CACHE_DIR
        # just finds nothing there, same as any user's own not-yet-warm cache.
        args += [
            "--add-data",
            f"{preload_dir}{';' if sys.platform == 'win32' else ':'}radiohorizon_preload",
        ]
    else:
        print(f"No {preload_dir} - building without a bundled preload cache.", file=sys.stderr)
    args += [
        # PySide6-Addons' QtWebEngine ships its own subprocess executable, locales and
        # .pak resource files alongside the usual DLLs/plugins - --collect-all is the
        # blunt but reliable way to make sure all of that actually ends up in dist/, not
        # just the plain-PySide6 pieces plain import analysis would find on its own.
        "--collect-all", "PySide6",
        # cryptography (secret_store.py's AESGCM) ships a compiled Rust extension module -
        # --collect-all makes sure that binary actually ends up in dist/, not just the
        # pure-Python wrapper plain import analysis would find on its own.
        "--collect-all", "cryptography",
        # imagecodecs (copernicus_dem.py's Copernicus DEM tile decoding, via tifffile) ships
        # a large number of compiled codec extension modules - --collect-all is the only
        # reliable way to get all of them into dist/, since plain import analysis has no way
        # to know which ones tifffile might load at runtime depending on a tile's own
        # compression. numpy needs the same treatment for its own compiled core.
        "--collect-all", "imagecodecs",
        "--collect-all", "numpy",
        # scipy (codeplug.py's own _bounded_voronoi_cells() - the real Voronoi-diagram
        # geometry behind the DOK/Distrikt zone pickers, see DECISIONS.md) also ships
        # compiled extension modules (built on numpy's own C API) PyInstaller's plain
        # import analysis can't fully discover on its own.
        "--collect-all", "scipy",
        # shapely (codeplug.py's own _clip_to_germany() - clips a DOK/Distrikt zone's own
        # Voronoi cell down to Germany's real national border, see germany_border.py) wraps
        # the compiled GEOS library as a bundled shared library, not just Python - plain
        # import analysis won't find that binary on its own either.
        "--collect-all", "shapely",
        "--collect-all", "reportlab",
        # bleak (benshi_transport.py, VR-N76 Bluetooth programming) picks its platform
        # backend at runtime, invisible to import analysis; on Windows that backend sits on
        # the compiled WinRT projection packages.
        "--collect-submodules", "bleak",
        # pyserial (radiofoundry_cps.py) picks its platform port backend at import time.
        "--collect-submodules", "serial",
        # cpgen_mcp.py: the MCP SDK loads transports and extensions lazily. Every subpackage
        # except mcp.cli: importing it exits ("typer is required", the mcp[cli] extra), which
        # failed every v0.0.36 build in collect_submodules("mcp").
        *[
            argument
            for package in ("mcp.client", "mcp.extensions", "mcp.os", "mcp.server", "mcp.shared", "mcp.types")
            for argument in ("--collect-submodules", package)
        ],
        "--hidden-import", "mcp._method",
    ]
    if sys.platform == "win32":
        args += ["--collect-all", "winrt"]
    if icon_path is not None:
        args += ["--icon", str(icon_path)]
    for module in HIDDEN_IMPORTS:
        args += ["--hidden-import", module]
    args.append(str(entry))
    return args


def zip_dist(app_dir: Path) -> Path:
    archive_base = DIST_DIR / APP_NAME
    archive_path = shutil.make_archive(str(archive_base), "zip", root_dir=DIST_DIR, base_dir=app_dir.name)
    print(f"Zipped: {archive_path}")
    return Path(archive_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", action="store_true", help="Also produce dist/cpgen.zip.")
    args = parser.parse_args()

    app_dir = build_exe()
    if args.zip:
        zip_dist(app_dir)
    exe_name = f"{APP_NAME}.exe" if sys.platform == "win32" else APP_NAME
    print(f"\nPortable build ready: {app_dir / exe_name}")


if __name__ == "__main__":
    main()
