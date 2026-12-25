"""Finds Chrome or Edge for the web pages that need WebSerial (RadioFoundry's web flasher):
Firefox and Safari have no WebSerial, so the system's default browser may not do. Owner:
"wenn default browser nicht chrome oder edge, nicht den default browser nehmen, sondern
chrome oder edge explizit". Qt-free; the GUI says how to install Chrome when none is found."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Windows registers both under App Paths (machine or user install).
_WINDOWS_APP_PATHS = ("chrome.exe", "msedge.exe")
_WINDOWS_DIRS = (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")
_MAC_APPS = ("Google Chrome", "Microsoft Edge")
_LINUX_COMMANDS = ("google-chrome", "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable")


def _windows_registered(exe: str) -> Path | None:
    import winreg

    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key_path) as key:
                value, _kind = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        path = Path(str(value).strip('"'))
        if path.is_file():
            return path
    return None


def find() -> list[str] | None:
    """The command line prefix that opens a URL in Chrome or Edge (Chrome first), None when
    neither is installed."""
    if sys.platform == "win32":
        for exe in _WINDOWS_APP_PATHS:
            path = _windows_registered(exe)
            if path is not None:
                return [str(path)]
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA")):
            for relative in _WINDOWS_DIRS:
                if base and (Path(base) / relative).is_file():
                    return [str(Path(base) / relative)]
        return None
    if sys.platform == "darwin":
        for app in _MAC_APPS:
            for root in (Path("/Applications"), Path.home() / "Applications"):
                if (root / f"{app}.app").is_dir():
                    return ["open", "-a", str(root / f"{app}.app")]
        return None
    for command in _LINUX_COMMANDS:
        path = shutil.which(command)
        if path:
            return [path]
    return None


def open_url(url: str) -> bool:
    """Opens an http(s) URL in Chrome or Edge; False when neither is installed."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"not a web URL: {url}")
    command = find()
    if command is None:
        return False
    subprocess.Popen([*command, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
    return True


def platform_key() -> str:
    """windows, mac or linux: which install hint the GUI shows."""
    return "windows" if sys.platform == "win32" else "mac" if sys.platform == "darwin" else "linux"
