"""License notices of the third-party software a cpgen package ships (THIRD_PARTY_LICENSES.txt).

A package carries Python packages, Qt, the Python runtime and the Rust worker's crates. Their
licenses (MIT, BSD, Apache-2.0, MPL-2.0, ISC, Unicode, Zlib, LGPL-3.0) require their notice texts
to travel with every binary copy. A license audit found the zip, setup and dmg carried none:
PyInstaller copies a package's dist-info only with --collect-all (DECISIONS #610).
build_portable.py writes this text into every package. A source checkout builds it live, from
the installed packages and rust/Cargo.lock, for the About box.

PySide6's wheels carry only LicenseRef-Qt-Commercial.txt, the wrong license for this use, so it
is left out. cpgen uses Qt under the LGPL-3.0: LICENSES/LGPL-3.0.txt goes with the package,
together with the source offer below. The libraries stay separate, replaceable files (onedir).
"""

from __future__ import annotations

import importlib.metadata
import json
import platform
import re
import subprocess
import sys
import tomllib
from pathlib import Path

NOTICE_FILE = "THIRD_PARTY_LICENSES.txt"
ROOT = Path(__file__).resolve().parent.parent
# Notice files worth copying; a dist-info's RECORD and METADATA never are.
_NOTICE_NAME = re.compile(r"^(licen[cs]e|copying|notice|copyright|authors)", re.IGNORECASE)
# The wheels' own license file that does not apply (module docstring).
_SKIPPED_FILES = {"LicenseRef-Qt-Commercial.txt"}
# A package whose wheel carries no license file: its text, kept in LICENSES/.
_MISSING_TEXTS = {"pyserial": "pyserial-BSD-3-Clause.txt"}
# Bundled by PyInstaller next to the runtime group, without being one of its requirements.
_ALWAYS = ("pyinstaller",)
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[([^\]]*)\])?")
_EXTRA_MARKER = re.compile(r"""extra\s*==\s*["']([^"']+)["']""")
_RULE = "=" * 78


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


_COMPARISON = re.compile(r"""(\w+)\s*(==|!=)\s*["']([^"']*)["']""")


def _platform_matches(marker: str) -> bool:
    """The root group's own platform markers (sys_platform, platform_machine) - evaluated, so a
    Windows build does not list macOS-only pins. Any other comparison counts as true: listing a
    package too many is harmless, one too few is not."""
    values = {"sys_platform": sys.platform, "platform_machine": platform.machine()}

    def truth(found: re.Match[str]) -> str:
        key, operator, value = found.groups()
        if key not in values:
            return "True"
        return str((values[key] == value) == (operator == "=="))

    expression = _COMPARISON.sub(truth, marker)
    if not re.fullmatch(r"[\sTrueFalsandor()]*", expression):
        return True
    return bool(eval(expression, {"__builtins__": {}}))  # only True/False/and/or/() remain


def _root_requirements() -> list[tuple[str, set[str]]]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    roots: list[tuple[str, set[str]]] = []
    for entry in project.get("dependency-groups", {}).get("runtime", []):
        if not isinstance(entry, str):
            continue
        requirement, _, marker = entry.partition(";")
        if marker and not _platform_matches(marker):
            continue
        found = _REQUIREMENT.match(requirement)
        if found:
            roots.append((found.group(1), {e.strip() for e in (found.group(2) or "").split(",") if e.strip()}))
    return roots + [(name, set()) for name in _ALWAYS]


def _installed(name: str) -> importlib.metadata.Distribution | None:
    try:
        return importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def python_distributions() -> list[importlib.metadata.Distribution]:
    """The runtime group and everything it needs, as installed here - the set PyInstaller bundles."""
    seen: dict[str, importlib.metadata.Distribution] = {}
    pending = _root_requirements()
    while pending:
        name, extras = pending.pop()
        key = _canonical(name)
        distribution = _installed(name)
        if distribution is None or (key in seen and not extras):
            continue
        seen[key] = distribution
        for requirement in distribution.requires or []:
            text, _, marker = requirement.partition(";")
            wanted = _EXTRA_MARKER.search(marker)
            if wanted and wanted.group(1) not in extras:
                continue
            found = _REQUIREMENT.match(text)
            if found and _canonical(found.group(1)) not in seen:
                pending.append((found.group(1), {e.strip() for e in (found.group(2) or "").split(",") if e.strip()}))
    return sorted(seen.values(), key=lambda d: _canonical(d.metadata["Name"]))


def _license_name(distribution: importlib.metadata.Distribution) -> str:
    metadata = distribution.metadata
    expression = metadata.get("License-Expression")
    if expression:
        return expression
    declared = (metadata.get("License") or "").strip()
    if declared and "\n" not in declared and len(declared) < 120:
        return declared
    classifiers = [c.split("::")[-1].strip() for c in metadata.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(classifiers) or "see the text below"


def _python_entry(distribution: importlib.metadata.Distribution) -> list[str]:
    name = distribution.metadata["Name"]
    lines = [_RULE, f"{name} {distribution.version} - {_license_name(distribution)}"]
    home = distribution.metadata.get("Home-page") or next(
        (url.split(",", 1)[-1].strip() for url in distribution.metadata.get_all("Project-URL") or []), ""
    )
    if home:
        lines.append(f"Source: {home}")
    lines.append(_RULE)
    texts = []
    for file in distribution.files or []:
        path = Path(str(file))
        if path.name in _SKIPPED_FILES or not _NOTICE_NAME.match(path.name):
            continue
        if not any(part.endswith(".dist-info") for part in path.parts):
            continue
        try:
            texts.append(f"--- {path.name} ---\n{Path(str(file.locate())).read_text(encoding='utf-8', errors='replace').strip()}")
        except OSError:
            continue
    declared = (distribution.metadata.get("License") or "").strip()
    if not texts and "\n" in declared:
        texts.append(declared)
    kept = _MISSING_TEXTS.get(_canonical(name))
    if not texts and kept:
        texts.append((ROOT / "LICENSES" / kept).read_text(encoding="utf-8").strip())
    if _canonical(name).startswith("pyside6") or _canonical(name) == "shiboken6":
        texts.append(_qt_note())
    if not texts:
        texts.append("No license file in the package; license as named above.")
    return lines + texts + [""]


def _qt_note() -> str:
    try:
        import PySide6
        from PySide6.QtCore import qVersion

        versions = f"PySide6 {PySide6.__version__}, Qt {qVersion()}"
    except ImportError:
        versions = "PySide6 and Qt"
    return (
        f"{versions} are used under the GNU Lesser General Public License v3 (LGPL-3.0, "
        "LICENSES/LGPL-3.0.txt beside this file; the GPL-3.0 it builds on is cpgen's own LICENSE). "
        "The Qt libraries are separate files of this package and can be replaced by compatible "
        "builds of your own. Source code: https://download.qt.io/official_releases/qt/ "
        "(Qt), https://download.qt.io/official_releases/QtForPython/ (PySide6). Qt WebEngine "
        "contains Chromium, whose third-party notices are inside the WebEngine resources "
        "(chrome://credits) and at https://doc.qt.io/qt-6/qtwebengine-licensing.html."
    )


def _python_runtime() -> list[str]:
    text = ""
    for candidate in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE"):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8", errors="replace").strip()
            break
    return [
        _RULE, f"Python {platform.python_version()} - PSF-2.0", "Source: https://www.python.org/downloads/source/",
        _RULE, text or "Python Software Foundation License Version 2: https://docs.python.org/3/license.html", "",
    ]


def rust_section(rust_dir: Path = ROOT / "rust") -> list[str]:
    """Every crate the worker links for this platform (cargo metadata over Cargo.lock), with the
    license files of its source in cargo's registry. Empty without cargo: a source checkout
    without a Rust toolchain has no worker of its own to describe."""
    try:
        completed = subprocess.run(
            ["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", _rust_host()],
            cwd=rust_dir, capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    metadata = json.loads(completed.stdout)
    members = set(metadata.get("workspace_members") or [])
    used = {node["id"] for node in (metadata.get("resolve") or {}).get("nodes") or []}
    lines: list[str] = []
    for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] in members or package["id"] not in used:
            continue
        lines += [_RULE, f"{package['name']} {package['version']} (Rust crate) - {package.get('license') or 'see below'}"]
        if package.get("repository"):
            lines.append(f"Source: {package['repository']}")
        lines.append(_RULE)
        directory = Path(package["manifest_path"]).parent
        texts = [
            f"--- {path.name} ---\n{path.read_text(encoding='utf-8', errors='replace').strip()}"
            for path in sorted(directory.iterdir())
            if path.is_file() and _NOTICE_NAME.match(path.name)
        ]
        lines += texts or ["No license file in the crate; license as named above."]
        lines.append("")
    return lines


def _rust_host() -> str:
    try:
        completed = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, timeout=60)
        for line in completed.stdout.splitlines():
            if line.startswith("host:"):
                return line.split(":", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "x86_64-pc-windows-msvc" if sys.platform == "win32" else "x86_64-unknown-linux-gnu"


def build_text(include_rust: bool = True) -> str:
    """The whole THIRD_PARTY_LICENSES.txt: the hand-written notices for data and bundled
    assets (THIRD_PARTY_NOTICES.md), then every Python package, Python itself and the crates."""
    lines = [
        "cpgen Radio - third-party licenses",
        "cpgen itself is licensed under the GNU General Public License v3 (LICENSE).",
        "",
        (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8").strip(),
        "",
        "PYTHON PACKAGES",
        "",
    ]
    for distribution in python_distributions():
        lines += _python_entry(distribution)
    lines += _python_runtime()
    if include_rust:
        crates = rust_section()
        if crates:
            lines += ["RUST CRATES (cpgen-radiohorizon worker)", ""] + crates
    return "\n".join(lines).rstrip() + "\n"


def write(path: Path) -> Path:
    path.write_text(build_text(), encoding="utf-8", newline="\n")
    return path


def bundled_text() -> str:
    """The notices for the About box: the package's file, else built live (no crates - the
    live build would run cargo on the GUI thread)."""
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS")) / NOTICE_FILE
        if bundled.is_file():
            return bundled.read_text(encoding="utf-8")
        return f"{NOTICE_FILE} is missing from this package."
    return build_text(include_rust=False)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / NOTICE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Wrote {write(target)}")
