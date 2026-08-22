"""Returns country repeater lists sourced from radioid.net, enriched with live BrandMeister device attributes, cached locally."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radioid import Radioid, RadioidConfig

DEVICE_API_URL = "https://api.brandmeister.network/v2/device"

# (radioid.net field, BrandMeister field) pairs that describe the same thing
# but may hold different values between the two sources.
COMPARABLE_FIELDS = [
    ("callsign", "callsign"),
    ("city", "city"),
    ("color_code", "colorcode"),
    ("frequency", "tx"),
]


class BrandmeisterError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from BrandMeister."""


@dataclass
class BrandmeisterConfig:
    """Access data and cache settings for enriching radioid.net data with BrandMeister attributes."""

    callsign: str = ""
    contact_email: str = ""
    cache_dir: Path = Path.home() / ".cache" / "cpgen" / "brandmeister"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "BrandmeisterConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        ident = self.callsign or self.contact_email or "anonymous"
        return f"cpgen-brandmeister-client/1.0 ({ident})"

    def radioid_config(self) -> RadioidConfig:
        return RadioidConfig(
            callsign=self.callsign,
            contact_email=self.contact_email,
            cache_dir=self.cache_dir / "radioid",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )


class Brandmeister:
    """Combines radioid.net's DMR repeater list with the live BrandMeister device registry, cached as JSON per country."""

    def __init__(self, config: BrandmeisterConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)
        self._radioid = Radioid(self.config.radioid_config())

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return all repeaters for `country`, each carrying its radioid.net fields plus a `brandmeister` dict of live attributes."""
        cache_path = self._cache_path(country)
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._build(country, force_refresh)
        self._write_cache(cache_path, data)
        return data

    def _build(self, country: str, force_refresh: bool) -> list[dict[str, Any]]:
        repeaters = self._radioid.get_country(country, force_refresh=force_refresh)
        devices = self._download_devices()
        enriched = []
        for repeater in repeaters:
            device = devices.get(repeater.get("locator"))
            merged = dict(repeater)
            merged["brandmeister"] = device
            merged["brandmeister_differences"] = self._diff(repeater, device) if device else None
            enriched.append(merged)
        return enriched

    def _diff(self, repeater: dict[str, Any], device: dict[str, Any]) -> dict[str, dict[str, Any]]:
        differences: dict[str, dict[str, Any]] = {}
        for radioid_field, brandmeister_field in COMPARABLE_FIELDS:
            radioid_value = repeater.get(radioid_field)
            brandmeister_value = device.get(brandmeister_field)
            if _values_differ(radioid_value, brandmeister_value):
                differences[radioid_field] = {"radioid": radioid_value, "brandmeister": brandmeister_value}
        return differences

    def _download_devices(self) -> dict[Any, dict[str, Any]]:
        request = urllib.request.Request(DEVICE_API_URL, headers={"User-Agent": self.config.user_agent()})
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                devices = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(f"Failed to fetch BrandMeister device list: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(f"Invalid JSON from BrandMeister device list: {exc}") from exc
        return {device["id"]: device for device in devices}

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


def _default_config() -> BrandmeisterConfig:
    from config import CpgenConfig

    return CpgenConfig.load().brandmeister_config()


def _values_differ(radioid_value: Any, brandmeister_value: Any) -> bool:
    try:
        return float(radioid_value) != float(brandmeister_value)
    except (TypeError, ValueError):
        return str(radioid_value).strip() != str(brandmeister_value).strip()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
