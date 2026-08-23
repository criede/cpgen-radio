"""Client for repeatermap.de (DK3ML's German repeater database, https://repeatermap.de/):
fetches and caches its repeater list, merged in parallel with repeaterbook.com by
repeaters.py's own build_country_repeaters().

repeatermap.de's own API (https://repeatermap.de/api.php) is not self-service: a token is
granted on request via the site's contact form, scoped by DK3ML at grant time to one
region - Germany by default, for every publicly documented token so far. Confirmed against
the reference client, qdmr's RepeaterMapSource (see hmatuschek/qdmr on GitHub - the
project repeatermap.de itself names as its own official integration): queried with no
lat/lon/radius, GET https://repeatermap.de/api/v1/repeaters.php returns that whole default
region's FM+DMR repeaters in one response, {"repeaters": [{"call", "mode" ("FM"/"DMR"),
"rx", "tx" (MHz, from the operator's own radio's perspective - "rx" is what it receives,
i.e. the repeater's output, matching repeaters.Repeater.rx_frequency's own convention
exactly - verified against qdmr's own Channel-filling code, which copies a
RepeaterDatabaseEntry's rxFrequency/txFrequency straight into a channel's own rx/tx
fields), "lat", "lon", "qth"}, ...]}. Authentication is an "X-API-Token" header - the token
repeatermap.de issues is itself a hex string (confirmed against qdmr's own settings UI,
which round-trips the stored token through QByteArray::toHex()/fromHex() with no other
transformation), sent lowercased here to match qdmr's own apiToken.toHex().toLower().

A lat/lon/radius query instead searches worldwide around that point rather than by
country, and there is no "give me country X" query at all - see get_country()'s own
docstring for what that means for this client.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

API_URL = "https://repeatermap.de/api/v1/repeaters.php"
CACHE_FILENAME = "repeaters.json"


class RepeaterMapError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from repeatermap.de."""


@dataclass
class RepeaterMapConfig:
    """Access data and cache settings for the repeatermap.de API."""

    callsign: str = ""
    contact_email: str = ""
    api_token: str = ""
    cache_dir: Path = Path.home() / ".cache" / "cpgen" / "repeatermap"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "RepeaterMapConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        ident = self.callsign or self.contact_email or "anonymous"
        return f"cpgen-repeatermap-client/1.0 ({ident})"


class RepeaterMap:
    """Downloads repeatermap.de's default (token-scoped, normally Germany-wide) FM/DMR
    repeater list, cached as a single local JSON file - there's no per-country query, see
    get_country()."""

    def __init__(self, config: RepeaterMapConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return repeatermap.de's repeater list if `country` is Germany, or an empty list
        for any other country. repeatermap.de's own API has no "give me country X" query -
        without a lat/lon/radius it returns whatever region the caller's own API token is
        scoped to (chosen by DK3ML when the token was issued - Germany for every publicly
        documented token so far), and a lat/lon/radius search is worldwide around one
        point, not scoped to a country either. Rather than guess a country from a bare
        callsign prefix (unreliable - Germany alone spans DA-DR, not just "DL") or
        approximate a country with a centroid-and-radius search (which would cut across
        real borders), this only ever contributes data for the one country its default
        response actually documents - a codeplug wanting other countries' repeatermap.de
        data isn't supported by the API as it stands, not a limitation of this client
        alone.

        Without a configured api_token, returns an empty list for every country rather
        than raising - this is a parallel, optional data source (repeaterbook.com already
        covers the same analog ground without needing one), not something every user
        necessarily has requested access to yet.
        """
        if not self.config.api_token:
            return []
        if not _is_germany(country):
            return []
        cache_path = self._cache_path()
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._download()
        self._write_cache(cache_path, data)
        return data

    def is_cached(self) -> bool:
        """Whether the one shared cache file exists - used by cache_admin.py's
        cache-management dialog (there's no per-country concept here to enumerate)."""
        return self._cache_path().exists()

    def invalidate(self) -> bool:
        path = self._cache_path()
        if path.exists():
            path.unlink()
            return True
        return False

    def cache_status(self) -> dict[str, Any]:
        """Whether the one shared cache file exists and, if so, how many days remain before
        get_country() would consider it stale (config.max_cache_age_days) - used by
        cache_admin.py's cache-management dialog."""
        return _cache_file_status(self._cache_path(), self.config.max_cache_age_days)

    def _cache_path(self) -> Path:
        return self.config.cache_dir / CACHE_FILENAME

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> list[dict[str, Any]]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: list[dict[str, Any]]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _download(self) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent(), "X-API-Token": self.config.api_token.lower()}
        request = urllib.request.Request(API_URL, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RepeaterMapError(f"Failed to fetch repeatermap.de data: HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RepeaterMapError(f"Failed to fetch repeatermap.de data: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RepeaterMapError(f"Invalid JSON from repeatermap.de: {exc}") from exc

        repeaters = payload.get("repeaters")
        if repeaters is None:
            raise RepeaterMapError(f"Unexpected repeatermap.de response: {payload}")
        return repeaters


def _is_germany(country: str) -> bool:
    # A local, minimal check rather than importing repeaters.normalize_country() at module
    # level - repeaters.py itself imports this module (to merge repeatermap.de data into
    # its own Repeater objects), so a top-level import back here would be circular; a
    # function-local import would work too (Python resolves it late enough), but this
    # avoids the coupling entirely for a check this simple.
    return country.strip().lower() in ("germany", "de", "dl")


def _default_config() -> RepeaterMapConfig:
    from config import CpgenConfig

    return CpgenConfig.load().repeatermap_config()


def _cache_file_status(path: Path, max_age_days: int) -> dict[str, Any]:
    """{"exists", "age_days", "max_age_days", "remaining_days", "expired"} for one cache
    file - "age_days"/"remaining_days"/"expired" are None when "exists" is False (nothing
    to measure the age of). Duplicated (not shared) across brandmeister.py/repeaterbook.py/
    repeatermapde.py, same as this module's own module-level helpers already are - a
    handful of near-identical lines isn't worth a cross-module dependency for."""
    if not path.exists():
        return {"exists": False, "age_days": None, "max_age_days": max_age_days, "remaining_days": None, "expired": None}
    age_days = (time.time() - path.stat().st_mtime) / 86400
    remaining_days = max_age_days - age_days
    return {
        "exists": True, "age_days": age_days, "max_age_days": max_age_days,
        "remaining_days": remaining_days, "expired": remaining_days <= 0,
    }
