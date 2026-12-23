"""The one place cpgen-config.yaml is written (and the change log next to it).

The GUI, the CLI's geo-zone radius write-back and the assistant tools (config_tools.py,
cpgen_mcp.py) all save through write_config(), so every writer takes the same cross-process
lock, keeps the same ".bak" backup and can detect a file changed underneath it
(`expected_sha256` -> ConfigChangedError) instead of silently overwriting another
process's edit. The GUI and cpgen-mcp can run at the same time against the same file.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import yaml

import cache_lock
from config import CpgenConfigError, decrypt_secret_fields, encrypt_secret_fields
from source_cache import write_atomic

# A config save is a few kilobytes; ten seconds only ever runs out when another process
# holds the lock and hangs, which a stale-lock check (thirty seconds) then clears.
_LOCK_TIMEOUT_S = 10.0
_LOCK_STALE_S = 30.0

CHANGE_LOG_SUFFIX = ".changes.jsonl"


class ConfigChangedError(RuntimeError):
    """The file on disk is no longer the version the caller read: another process (the GUI,
    cpgen-mcp, a text editor) saved it in between. The caller reads it again and retries."""


def file_sha256(path: Path) -> str:
    """Hex SHA-256 of `path`'s bytes, "" for a missing file."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""


def read_config(path: Path) -> tuple[dict[str, Any], str]:
    """The decrypted config mapping and the hash of the exact bytes it came from."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}, ""
    try:
        data = yaml.load(raw.decode("utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except yaml.YAMLError as exc:
        raise CpgenConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise CpgenConfigError(f"{path} must contain a YAML mapping at the top level")
    return decrypt_secret_fields(data), hashlib.sha256(raw).hexdigest()


def dump_config(data: dict[str, Any]) -> bytes:
    """The bytes write_config() stores - secrets encrypted, key order kept."""
    return yaml.safe_dump(
        encrypt_secret_fields(data), allow_unicode=True, sort_keys=False
    ).encode("utf-8")


def write_config(
    path: Path, data: dict[str, Any], *, expected_sha256: str | None = None, backup: bool = True,
) -> str:
    """Write `data` to `path` and return the new file's hash.

    `expected_sha256` (from read_config()): raise ConfigChangedError instead of writing when
    the file changed since then. None writes unconditionally (the GUI's own "Speichern",
    whose form is the user's explicit intent). The previous content is copied to
    "<name>.bak" first - PyYAML's round trip loses comments, and that copy is the only way
    back to them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dump_config(data)
    with cache_lock.cross_process_file_lock(path, stale_after_s=_LOCK_STALE_S, timeout_s=_LOCK_TIMEOUT_S):
        if expected_sha256 is not None and file_sha256(path) != expected_sha256:
            raise ConfigChangedError(f"{path} was changed by another program; read it again.")
        if backup and path.exists():
            shutil.copyfile(path, path.with_name(path.name + ".bak"))
        write_atomic(path, payload)
    return hashlib.sha256(payload).hexdigest()


def change_log_path(config_path: Path) -> Path:
    return config_path.with_name(config_path.name + CHANGE_LOG_SUFFIX)


def append_change_log(
    config_path: Path, *, actor: str, summary: Any, reason: str = "", details: dict[str, Any] | None = None,
) -> None:
    """One line per applied change (transparency: who changed what, when and why).
    `actor`: "user", "recommendation", "wizard", "assistant" or "mcp". `summary` is an
    i18n.message (or a list of them, or plain text) - stored, shown later in the reader's
    language with i18n.render(). `details` e.g. {"diff": ...}. Best effort - a failing log
    write never undoes or blocks the change itself."""
    entry = {
        "time": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "actor": actor,
        "summary": summary,
        "reason": reason,
        "details": dict(details or {}),
    }
    try:
        with change_log_path(config_path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_change_log(config_path: Path, limit: int = 200) -> list[dict[str, Any]]:
    """The newest `limit` change-log entries, newest first."""
    try:
        lines = change_log_path(config_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in reversed(lines[-limit:]):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries
