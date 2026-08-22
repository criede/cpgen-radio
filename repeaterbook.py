"""Client for repeaterbook.com: fetches and caches country-wide repeater lists."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

US_CA_EXPORT_URL = "https://www.repeaterbook.com/api/export.php"
ROW_EXPORT_URL = "https://www.repeaterbook.com/api/exportROW.php"
US_CA_COUNTRIES = {"united states", "canada"}


class RepeaterBookError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from repeaterbook.com."""


@dataclass
class RepeaterBookConfig:
    """Access data and cache settings for the repeaterbook.com API."""

    callsign: str = ""
    contact_email: str = ""
    api_token: str = ""
    user_agent_override: str = ""
    cache_dir: Path = Path.home() / ".cache" / "cpgen" / "repeaterbook"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "RepeaterBookConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        ident = self.callsign or self.contact_email or "anonymous"
        return f"cpgen-repeaterbook-client/1.0 ({ident})"


class RepeaterBook:
    """Downloads country repeater lists from repeaterbook.com with a local JSON cache."""

    def __init__(self, config: RepeaterBookConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return all repeaters for `country` as a list of dicts, refreshing the cache if stale."""
        cache_path = self._cache_path(country)
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._download(country)
        self._write_cache(cache_path, data)
        return data

    def _cache_path(self, country: str) -> Path:
        return self.config.cache_dir / f"{_slugify(country)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> list[dict[str, Any]]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: list[dict[str, Any]]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _download(self, country: str) -> list[dict[str, Any]]:
        base_url = US_CA_EXPORT_URL if country.strip().lower() in US_CA_COUNTRIES else ROW_EXPORT_URL
        url = f"{base_url}?{urllib.parse.urlencode({'country': country})}"
        headers = {"User-Agent": self.config.user_agent()}
        if self.config.api_token:
            headers["X-RB-App-Token"] = self.config.api_token
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RepeaterBookError(f"Failed to fetch repeaterbook data for {country}: HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RepeaterBookError(f"Failed to fetch repeaterbook data for {country}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RepeaterBookError(f"Invalid JSON from repeaterbook for {country}: {exc}") from exc

        if payload.get("ok") is False:
            raise RepeaterBookError(f"repeaterbook.com rejected the request for {country}: {payload.get('message')}")
        results = payload.get("results")
        if results is None:
            raise RepeaterBookError(f"Unexpected repeaterbook response for {country}: {payload}")
        return results


def _default_config() -> RepeaterBookConfig:
    from config import CpgenConfig

    return CpgenConfig.load().repeaterbook_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
