"""Central cpgen-config.yaml configuration, layered from /etc/cpgen and the user's home directory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CONFIG_FILENAME = "cpgen-config.yaml"
SYSTEM_CONFIG_PATH = Path("/etc/cpgen") / CONFIG_FILENAME
USER_CONFIG_PATH = Path.home() / ".config" / "cpgen" / CONFIG_FILENAME

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "cpgen"
DEFAULT_MAX_CACHE_AGE_DAYS = 90
DEFAULT_REQUEST_TIMEOUT = 30.0


class CpgenConfigError(RuntimeError):
    """Raised when cpgen-config.yaml cannot be read or parsed."""


@dataclass
class CpgenConfig:
    """Access data and cache settings shared across cpgen's data-source modules."""

    callsign: str = ""
    contact_email: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR
    max_cache_age_days: int = DEFAULT_MAX_CACHE_AGE_DAYS
    request_timeout: float = DEFAULT_REQUEST_TIMEOUT
    repeaterbook_api_token: str = ""
    repeaterbook_user_agent: str = ""
    radioid_api_token: str = ""

    @classmethod
    def load(cls) -> "CpgenConfig":
        """Load cpgen-config.yaml, layering /etc/cpgen first and the user's config on top (user wins)."""
        merged: dict[str, Any] = {}
        for path in (SYSTEM_CONFIG_PATH, USER_CONFIG_PATH):
            merged = _deep_merge(merged, _read_yaml(path))
        return cls.from_dict(merged)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CpgenConfig":
        repeaterbook = data.get("repeaterbook") or {}
        radioid = data.get("radioid") or {}
        return cls(
            callsign=data.get("callsign", ""),
            contact_email=data.get("contact_email", ""),
            cache_dir=Path(data["cache_dir"]).expanduser() if "cache_dir" in data else DEFAULT_CACHE_DIR,
            max_cache_age_days=data.get("max_cache_age_days", DEFAULT_MAX_CACHE_AGE_DAYS),
            request_timeout=data.get("request_timeout", DEFAULT_REQUEST_TIMEOUT),
            repeaterbook_api_token=repeaterbook.get("api_token", ""),
            repeaterbook_user_agent=repeaterbook.get("user_agent", ""),
            radioid_api_token=radioid.get("api_token", ""),
        )

    def repeaterbook_config(self):
        from repeaterbook import RepeaterBookConfig

        return RepeaterBookConfig(
            callsign=self.callsign,
            contact_email=self.contact_email,
            api_token=self.repeaterbook_api_token,
            user_agent_override=self.repeaterbook_user_agent,
            cache_dir=self.cache_dir / "repeaterbook",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def radioid_config(self):
        from radioid import RadioidConfig

        return RadioidConfig(
            callsign=self.callsign,
            contact_email=self.contact_email,
            api_token=self.radioid_api_token,
            cache_dir=self.cache_dir / "radioid",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def brandmeister_config(self):
        from brandmeister import BrandmeisterConfig

        return BrandmeisterConfig(
            callsign=self.callsign,
            contact_email=self.contact_email,
            cache_dir=self.cache_dir / "brandmeister",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise CpgenConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise CpgenConfigError(f"{path} must contain a YAML mapping at the top level")
    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged
