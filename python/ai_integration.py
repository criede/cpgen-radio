"""Registers cpgen's MCP server (`cpgen-mcp`, cpgen_mcp.py) in the configuration files of the
usual AI tools - the GUI's "KI-Integration" dialog (owner: one entry per tool, a backup of
the original file to revert to, instructions what to do in the tool afterwards).

Each tool's file belongs to that tool, not to cpgen: only the one "cpgen" server entry is
added or replaced, every other key stays as it was. The first time cpgen touches a file it
keeps a copy of the original next to it (`<file>.before-cpgen.bak`, or a marker when there
was no file yet); revert() puts exactly that back. A file that does not parse (VS Code
allows comments in mcp.json) is never rewritten - the user edits it by hand from the README.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SERVER_NAME = "cpgen"
BACKUP_SUFFIX = ".before-cpgen.bak"
# Written instead of a backup when the file did not exist: revert then deletes the file.
ABSENT_SUFFIX = ".before-cpgen.absent"


def mcp_command(config_path: Path | None, allow_generate: bool = True) -> tuple[str, list[str]]:
    """(command, args) that start this installation's MCP server. A packaged build has
    `cpgen-mcp` next to the GUI executable (also inside the macOS .app); a source checkout
    starts cpgen_mcp.py with the running Python."""
    args: list[str] = []
    if getattr(sys, "frozen", False):
        name = "cpgen-mcp.exe" if sys.platform == "win32" else "cpgen-mcp"
        command = str(Path(sys.executable).resolve().parent / name)
    else:
        command = str(Path(sys.executable).resolve())
        args.append(str(Path(__file__).resolve().parent / "cpgen_mcp.py"))
    if config_path is not None:
        args += ["--config", str(Path(config_path).resolve())]
    if not allow_generate:
        args.append("--no-generate")
    return command, args


def _home() -> Path:
    return Path.home()


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or _home() / "AppData" / "Roaming")


def _app_support(*parts: str) -> Path:
    """The per-user settings folder of a desktop app named by `parts`."""
    if sys.platform == "win32":
        return _appdata().joinpath(*parts)
    if sys.platform == "darwin":
        return _home().joinpath("Library", "Application Support", *parts)
    return Path(os.environ.get("XDG_CONFIG_HOME") or _home() / ".config").joinpath(*parts)


def _claude_desktop_file() -> Path:
    # The Microsoft Store (MSIX) build of Claude Desktop keeps its settings in a
    # virtualized copy of %APPDATA% - use it when that build is the one installed.
    if sys.platform == "win32":
        packages = Path(os.environ.get("LOCALAPPDATA") or _home() / "AppData" / "Local") / "Packages"
        for package in sorted(packages.glob("Claude_*")) if packages.is_dir() else []:
            candidate = package / "LocalCache" / "Roaming" / "Claude"
            if candidate.is_dir():
                return candidate / "claude_desktop_config.json"
    return _app_support("Claude") / "claude_desktop_config.json"


def _codex_file() -> Path:
    return Path(os.environ.get("CODEX_HOME") or _home() / ".codex") / "config.toml"


@dataclass(frozen=True)
class AiTool:
    key: str
    title: str
    # Where the tool keeps its MCP servers (user scope, valid for every project).
    path: Callable[[], Path]
    # "json": a JSON object whose `root_key` maps server names to entries; "toml": Codex.
    format: str
    root_key: str = "mcpServers"
    # The entry also needs "type": "stdio" (VS Code).
    typed: bool = False
    # A file or folder whose existence says the tool is installed.
    marker: Callable[[], Path] | None = None
    # German source texts (shown through i18n.tr()).
    steps: tuple[str, ...] = ()
    # (label, URL) of the official download / install pages.
    downloads: tuple[tuple[str, str], ...] = ()


TOOLS: tuple[AiTool, ...] = (
    AiTool(
        "claude_desktop", "Claude Desktop", _claude_desktop_file, "json",
        marker=lambda: _claude_desktop_file().parent,
        steps=(
            "Claude Desktop ganz beenden - auch das Symbol im Infobereich der Taskleiste bzw. "
            "in der Menüleiste (Beenden, nicht nur das Fenster schließen).",
            "Claude Desktop neu starten.",
            "Im Eingabefeld zeigt das Werkzeug-Symbol (Search and tools) jetzt \"cpgen\"; dort "
            "lässt es sich ein- und ausschalten.",
            "Fehlt cpgen: Settings > Developer zeigt den Server mit seiner Fehlermeldung.",
        ),
        downloads=(("Claude Desktop", "https://claude.com/download"),),
    ),
    AiTool(
        "claude_code", "Claude Code", lambda: _home() / ".claude.json", "json",
        marker=lambda: _home() / ".claude",
        steps=(
            "Laufende Claude-Code-Sitzungen beenden, bevor Sie hier einrichten - Claude Code "
            "schreibt dieselbe Datei und könnte den Eintrag sonst überschreiben.",
            "Eine neue Sitzung starten (claude im Terminal oder in VS Code).",
            "/mcp zeigt cpgen als verbunden.",
        ),
        downloads=(("Claude Code", "https://code.claude.com/docs/en/setup"),),
    ),
    AiTool(
        "vscode", "VS Code (GitHub Copilot)", lambda: _app_support("Code", "User") / "mcp.json", "json",
        root_key="servers", typed=True, marker=lambda: _app_support("Code", "User"),
        steps=(
            "In VS Code: Befehlspalette (Strg+Umschalt+P) > \"Developer: Reload Window\", oder "
            "VS Code neu starten.",
            "Chat öffnen und den Modus \"Agent\" wählen.",
            "Beim ersten Mal fragt VS Code, ob es dem Server vertrauen darf - bestätigen.",
            "Das Werkzeug-Symbol im Chat listet die Werkzeuge von cpgen; dort lassen sie sich "
            "ein- und ausschalten.",
        ),
        downloads=(("VS Code", "https://code.visualstudio.com/download"),),
    ),
    AiTool(
        "cursor", "Cursor", lambda: _home() / ".cursor" / "mcp.json", "json",
        marker=lambda: _home() / ".cursor",
        steps=(
            "Cursor neu starten.",
            "Cursor Settings > MCP (Tools & MCP): cpgen einschalten, falls es aus ist.",
            "Im Chat den Agent-Modus nutzen.",
        ),
        downloads=(("Cursor", "https://cursor.com/downloads"),),
    ),
    AiTool(
        "codex", "OpenAI Codex / ChatGPT Desktop", _codex_file, "toml",
        marker=lambda: _codex_file().parent,
        steps=(
            "Codex: eine neue Sitzung starten; /mcp zeigt cpgen.",
            "ChatGPT Desktop teilt diese Einstellung mit Codex: die App ganz beenden und neu "
            "starten; die MCP-Server-Einstellungen zeigen cpgen.",
            "Taucht cpgen in einem ChatGPT-Chat nicht auf, Codex nehmen - lokale Werkzeuge "
            "erscheinen dort noch nicht in jeder Art von Chat.",
            "ChatGPT im Browser kann kein Programm auf diesem Rechner starten und funktioniert "
            "daher nicht.",
        ),
        downloads=(
            ("ChatGPT Desktop", "https://chatgpt.com/download"),
            ("Codex CLI", "https://github.com/openai/codex"),
        ),
    ),
)

# German source texts, shown through i18n.tr().
EXAMPLE_PROMPTS: tuple[str, ...] = (
    "Welche Codeplugs gibt es in meiner cpgen-Konfiguration, und wie voll sind sie?",
    "Warum passt mein Codeplug nicht ins Funkgerät? Schlag Änderungen vor.",
    "Nutze den freien Platz meines Codeplugs, aber lass 10 % Reserve.",
    "Warum ist das Relais DB0XYZ nicht in meinem Codeplug?",
    "Zeig mir die Änderung als Diff, übernimm sie und generiere den Codeplug neu.",
)


def tool(key: str) -> AiTool:
    return next(entry for entry in TOOLS if entry.key == key)


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + BACKUP_SUFFIX)


def _absent_path(path: Path) -> Path:
    return path.with_name(path.name + ABSENT_SUFFIX)


def has_backup(entry: AiTool) -> bool:
    path = entry.path()
    return backup_path(path).exists() or _absent_path(path).exists()


def is_present(entry: AiTool) -> bool:
    """Whether the tool looks installed (its settings folder exists)."""
    marker = entry.marker() if entry.marker else entry.path()
    return marker.exists()


class IntegrationError(Exception):
    """A tool's file cannot be changed safely; the message is a German source text with
    {path}/{error} placeholders (shown through i18n.tr())."""

    def __init__(self, template: str, **params: Any) -> None:
        super().__init__(template)
        self.template = template
        self.params = params


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IntegrationError(
            "{path} ist kein reines JSON (z. B. Kommentare) - nicht verändert. Bitte den Eintrag "
            "von Hand einfügen (README). Fehler: {error}", path=path, error=exc,
        ) from exc
    if not isinstance(data, dict):
        raise IntegrationError("{path} enthält kein JSON-Objekt - nicht verändert.", path=path)
    return data


def _json_entry(entry: AiTool, command: str, args: list[str]) -> dict[str, Any]:
    server: dict[str, Any] = {"command": command, "args": args}
    return {"type": "stdio", **server} if entry.typed else server


def _toml_section(command: str, args: list[str]) -> str:
    # JSON string escaping is valid TOML basic-string escaping for these characters.
    quoted = ", ".join(json.dumps(arg) for arg in args)
    return f"[mcp_servers.{SERVER_NAME}]\ncommand = {json.dumps(command)}\nargs = [{quoted}]\n"


def _without_toml_section(text: str) -> str:
    """`text` without cpgen's own [mcp_servers.cpgen] table (and its sub-tables)."""
    header = f"[mcp_servers.{SERVER_NAME}"
    out: list[str] = []
    skipping = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("["):
            skipping = stripped.startswith(header + "]") or stripped.startswith(header + ".")
        if not skipping:
            out.append(line)
    return "".join(out)


def planned_text(entry: AiTool, command: str, args: list[str]) -> str:
    """Exactly what install() writes for cpgen (shown in the dialog before it is written)."""
    if entry.format == "toml":
        return _toml_section(command, args)
    return json.dumps({entry.root_key: {SERVER_NAME: _json_entry(entry, command, args)}}, indent=2)


def installed(entry: AiTool) -> bool:
    path = entry.path()
    try:
        if entry.format == "toml":
            import tomllib

            data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            return SERVER_NAME in (data.get("mcp_servers") or {})
        servers = _read_json(path).get(entry.root_key)
        return isinstance(servers, dict) and SERVER_NAME in servers
    except (OSError, ValueError, IntegrationError):
        return False


def _keep_original(path: Path) -> None:
    """The original, once: later installs keep the first backup (the state before cpgen)."""
    backup, absent = backup_path(path), _absent_path(path)
    if backup.exists() or absent.exists():
        return
    if path.exists():
        shutil.copy2(path, backup)
    else:
        absent.write_text("cpgen created this file; revert deletes it.\n", encoding="utf-8")


def _write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".cpgen-tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def install(entry: AiTool, command: str, args: list[str]) -> Path:
    """Adds or replaces the "cpgen" server in `entry`'s file, after keeping the original.
    Returns the file written."""
    path = entry.path()
    if entry.format == "toml":
        import tomllib

        old = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            tomllib.loads(old)
        except tomllib.TOMLDecodeError as exc:
            raise IntegrationError("{path} lässt sich nicht lesen - nicht verändert. Fehler: {error}",
                                   path=path, error=exc) from exc
        base = _without_toml_section(old).rstrip("\n")
        text = (base + "\n\n" if base else "") + _toml_section(command, args)
        tomllib.loads(text)  # never write a file Codex could not read
    else:
        data = _read_json(path)
        servers = data.get(entry.root_key)
        if servers is None:
            servers = {}
        if not isinstance(servers, dict):
            raise IntegrationError("{path}: \"{key}\" ist kein JSON-Objekt - nicht verändert.",
                                   path=path, key=entry.root_key)
        servers[SERVER_NAME] = _json_entry(entry, command, args)
        data[entry.root_key] = servers
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    _keep_original(path)
    _write(path, text)
    return path


def revert(entry: AiTool) -> bool:
    """Puts the file back as it was before cpgen first changed it; False when there is no
    backup. Changes the tool itself made to the file since then are lost."""
    path = entry.path()
    backup, absent = backup_path(path), _absent_path(path)
    if backup.exists():
        os.replace(backup, path)
        return True
    if absent.exists():
        path.unlink(missing_ok=True)
        absent.unlink()
        return True
    return False
