"""Client for repeatermap.de (DK3ML's German repeater database, https://repeatermap.de/):
fetches and caches its repeater list, merged in parallel with repeaterbook.com by
repeaters.py's own build_country_repeaters().

repeatermap.de's own API (https://repeatermap.de/api.php) is not self-service: a token is
granted on request via the site's contact form, scoped by DK3ML at grant time to one
region. This region can include several countries; it is not a country filter. Confirmed against
the reference client, qdmr's RepeaterMapSource (see hmatuschek/qdmr on GitHub - the
project repeatermap.de itself names as its own official integration): queried with no
lat/lon/radius, GET https://repeatermap.de/api/v1/repeaters.php returns that whole default
region's FM+DMR repeaters in one response, {"repeaters": [{"call", "mode" ("FM"/"DMR"),
"rx", "tx" (MHz, from the REPEATER's own perspective, not the operator's radio's - "rx" is
what the repeater itself receives, i.e. the radio's own transmit/uplink frequency, the
opposite of repeaters.Repeater.rx_frequency's own convention. An earlier version of this
docstring claimed the opposite ("already the radio's own perspective", "verified against
qdmr's own Channel-filling code") - that was wrong; repeaters._from_repeatermap() now
swaps "rx"/"tx" when building a Repeater from this data, the same correction
_from_hotspot_device() already applies to BrandMeister's own hotspot "tx"/"rx"), "lat",
"lon", "qth"}, ...]}. Authentication is an "X-API-Token" header - the token
repeatermap.de issues is itself a hex string (confirmed against qdmr's own settings UI,
which round-trips the stored token through QByteArray::toHex()/fromHex() with no other
transformation), sent lowercased here to match qdmr's own apiToken.toHex().toLower().

This API carries no tones, 1750 Hz, narrow or color code. The site's web map shows them from
its own token-free endpoint api/v1/map.php ("mode_details"); whether cpgen may use that is
open, see TODO.md ("repeatermap.de mode details").

A lat/lon/radius query instead searches worldwide around that point rather than by
country, and there is no "give me country X" query at all - see get_country()'s own
docstring for what that means for this client.
"""

from __future__ import annotations

import json
import time
import warnings
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_CACHE_DIR, api_request, headers_for_log
from source_cache import cache_file_status as _cache_file_status
from source_cache import read_response, error_text, write_atomic
import i18n

API_URL = "https://repeatermap.de/api/v1/repeaters.php"
CACHE_FILENAME = "repeaters.json"


class RepeaterMapError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from repeatermap.de."""


@dataclass
class RepeaterMapConfig:
    """Access data and cache settings for the repeatermap.de API."""

    callsign: str = ""
    api_token: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "repeatermap"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "RepeaterMapConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()


class RepeaterMap:
    """Downloads repeatermap.de's default (token-scoped, potentially multinational) FM/DMR
    repeater list, cached as a single local JSON file - there's no per-country query, see
    get_country()."""

    def __init__(self, config: RepeaterMapConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Filter the shared region response before merging a country's sources.

        Old caches contain multinational rows too, so filtering happens on every
        read. The source provides no country field; fixed-station allocations
        identify the country. Unknown calls are reported instead of assigned DL.
        """
        if not self.config.api_token:
            return []
        cache_path = self._cache_path()
        if not force_refresh and self._is_cache_fresh(cache_path):
            data = self._read_cache(cache_path)
        else:
            data = self._download()
            self._write_cache(cache_path, data)
        # Local import avoids the source-client/model import cycle.
        from repeaters import country_from_station_callsign, normalize_country

        requested = normalize_country(country.strip())
        selected = []
        unknown = set()
        for record in data:
            callsign = str(record.get("call") or "")
            assigned = country_from_station_callsign(callsign)
            if assigned is None:
                unknown.add(callsign)
            elif assigned == requested:
                selected.append(record)
        if unknown:
            warnings.warn("repeatermap.de: country not determinable; repeaters left out: " + ", ".join(sorted(unknown)))
        return selected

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
        write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    def _download(self) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent(), "X-API-Token": self.config.api_token.lower()}
        request = api_request(API_URL, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(read_response(response).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = error_text(exc)
            raise RepeaterMapError(
                f"Failed to fetch repeatermap.de data: HTTP {exc.code}: {body} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except urllib.error.URLError as exc:
            raise RepeaterMapError(
                f"Failed to fetch repeatermap.de data: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RepeaterMapError(
                f"Invalid JSON from repeatermap.de: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

        repeaters = payload.get("repeaters")
        if repeaters is None:
            raise RepeaterMapError(f"Unexpected repeatermap.de response: {payload}")
        return repeaters


def check_connectivity(config: RepeaterMapConfig | None = None) -> tuple[str, Any]:
    """Live reachability probe for repeatermap.de - used by config_gui.py's "Allgemein"
    tab. Unlike repeaterbook.check_connectivity(), returns ("skipped", ...) rather than
    attempting a request at all when no api_token is configured - repeatermap.de access is
    deliberately optional (see get_country()'s own docstring; a token isn't self-service),
    so "not configured" isn't an error here, just a fact worth reporting distinctly from
    "configured but unreachable"."""
    resolved_config = config or _default_config()
    if not resolved_config.api_token:
        return "skipped", i18n.message("kein API-Token konfiguriert (repeatermap.de wird übersprungen)")
    client = RepeaterMap(resolved_config)
    try:
        repeaters = client.get_country("Germany", force_refresh=True)
    except RepeaterMapError as exc:
        return "error", str(exc)
    return "ok", i18n.message("{count} Relais geladen", count=len(repeaters))


def _default_config() -> RepeaterMapConfig:
    from config import CpgenConfig

    return CpgenConfig.load().repeatermap_config()


