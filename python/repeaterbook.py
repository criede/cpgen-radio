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

from config import DEFAULT_CACHE_DIR, headers_for_log

US_CA_EXPORT_URL = "https://www.repeaterbook.com/api/export.php"
ROW_EXPORT_URL = "https://www.repeaterbook.com/api/exportROW.php"
US_CA_COUNTRIES = {"united states", "canada"}

# repeaterbook.com's own API docs (https://www.repeaterbook.com/wiki/doku.php?id=api) say
# rate limits are "intentionally unpublished" and only that a client "must back off
# immediately" on a 429 - no specific cooldown duration is given anywhere, so this is a
# reasonable default rather than a documented figure.
RATE_LIMIT_COOLDOWN_HOURS = 4

RATE_LIMIT_MARKER_FILENAME = "rate_limited_until.json"

# Explains what an HTTP 429 actually MEANS, not just that one happened - explicitly
# requested: "die http 429 sperre in den fehlermeldungen inhaltlich erläutern". Prefixed
# onto every RepeaterBookRateLimitedError message below, so both a live-generation failure
# dialog and config_gui.py's own "Zugänge prüfen" connectivity check (which just displays
# str(exception) verbatim - see ConnectivityCheckWorker.run()) explain the cause in plain
# German instead of a bare HTTP status code, before any technical detail (timestamp,
# country, raw response body) that follows it.
_RATE_LIMIT_EXPLANATION = (
    "repeaterbook.com blockiert Anfragen vorübergehend (HTTP 429 \"Too Many Requests\" - "
    "zu viele Anfragen in kurzer Zeit von diesem Netzwerk/Konto). Das ist keine Störung von "
    "cpgen selbst - nach Ablauf der Sperre funktionieren Anfragen wieder normal."
)


class RepeaterBookError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from repeaterbook.com."""


class RepeaterBookRateLimitedError(RepeaterBookError):
    """Raised when repeaterbook.com is rate-limiting requests (HTTP 429 / "error_code":
    "rate_limited") - see RepeaterBook._download(). Once raised, no further request is even
    attempted (from this process or a later one) until RATE_LIMIT_COOLDOWN_HOURS have
    passed - see RepeaterBook._mark_rate_limited()/_rate_limited_until()."""


@dataclass
class RepeaterBookConfig:
    """Access data and cache settings for the repeaterbook.com API."""

    callsign: str = ""
    api_token: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "repeaterbook"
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
        from config import default_user_agent

        return default_user_agent()


class RepeaterBook:
    """Downloads country repeater lists from repeaterbook.com with a local JSON cache."""

    def __init__(self, config: RepeaterBookConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return all repeaters for `country` as a list of dicts, refreshing the cache if
        stale. Without a configured api_token, returns an empty list for every country
        instead of even attempting an unauthenticated request - repeaterbook.com's own API
        now requires one (see the module docstring's own note); repeaters.py already merges
        this source in parallel with BrandMeister/radioid.net/repeatermap.de, so a codeplug
        still builds fine from whichever of those it does have access to. Same "optional,
        silently skip" contract as repeatermapde.RepeaterMap.get_country()'s own api_token
        check - deliberately checked before the cache lookup below, so a stale cache from a
        since-removed token is never served back either.

        If repeaterbook.com is currently rate-limited (this call or an earlier one, even
        from a previous process - see _mark_rate_limited()), falls back to this country's
        cache even if stale/expired, rather than raising, as long as there's a cache at all -
        "some (possibly outdated) data" beats none for a country the caller still wants
        included in a codeplug."""
        if not self.config.api_token:
            return []
        cache_path = self._cache_path(country)
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        try:
            data = self._download(country)
        except RepeaterBookRateLimitedError:
            if cache_path.exists():
                return self._read_cache(cache_path)
            raise
        self._write_cache(cache_path, data)
        return data

    def cached_countries(self) -> list[str]:
        """Countries with an on-disk cache file - used by cache_admin.py's cache-management
        dialog."""
        from repeaters import COUNTRY_INFO  # local import - repeaters.py imports this module at load time

        return sorted(country for country in COUNTRY_INFO if self._cache_path(country).exists())

    def invalidate_country(self, country: str) -> bool:
        path = self._cache_path(country)
        if path.exists():
            path.unlink()
            return True
        return False

    def invalidate_all(self) -> int:
        """Deletes every per-country cache file - deliberately leaves the rate-limit
        marker (_rate_limit_marker_path()) alone: bypassing a real rate limit here could get
        the configured callsign/IP blocked by repeaterbook.com. Returns how many files were
        deleted."""
        count = 0
        marker = self._rate_limit_marker_path()
        for path in self.config.cache_dir.glob("*.json"):
            if path == marker:
                continue
            path.unlink()
            count += 1
        return count

    def cache_status(self, country: str) -> dict[str, Any]:
        """Whether this country's own cache file exists and, if so, how many days remain
        before get_country() would consider it stale (config.max_cache_age_days) - used by
        cache_admin.py's cache-management dialog."""
        return _cache_file_status(self._cache_path(country), self.config.max_cache_age_days)

    def _cache_path(self, country: str) -> Path:
        return self.config.cache_dir / f"{_slugify(country)}.json"

    def _rate_limit_marker_path(self) -> Path:
        return self.config.cache_dir / RATE_LIMIT_MARKER_FILENAME

    def _rate_limited_until(self) -> float | None:
        path = self._rate_limit_marker_path()
        if not path.exists():
            return None
        try:
            return float(json.loads(path.read_text(encoding="utf-8"))["until"])
        except (json.JSONDecodeError, KeyError, ValueError, OSError):
            return None

    def _mark_rate_limited(self) -> None:
        until = time.time() + RATE_LIMIT_COOLDOWN_HOURS * 3600
        self._rate_limit_marker_path().write_text(json.dumps({"until": until}), encoding="utf-8")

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
        until = self._rate_limited_until()
        if until is not None and time.time() < until:
            raise RepeaterBookRateLimitedError(
                f"{_RATE_LIMIT_EXPLANATION} Die Sperre gilt noch bis "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(until))} "
                f"(noch {(until - time.time()) / 3600:.1f}h) - Anfrage für {country!r} übersprungen."
            )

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
            if _is_rate_limited(exc.code, body):
                self._mark_rate_limited()
                raise RepeaterBookRateLimitedError(
                    f"{_RATE_LIMIT_EXPLANATION} Anfrage für {country} betroffen. "
                    f"(HTTP {exc.code}: {body}; gesendete Header: {headers_for_log(headers)})"
                ) from exc
            raise RepeaterBookError(
                f"Failed to fetch repeaterbook data for {country}: HTTP {exc.code}: {body} "
                f"(gesendete Header: {headers_for_log(headers)})"
            ) from exc
        except urllib.error.URLError as exc:
            raise RepeaterBookError(
                f"Failed to fetch repeaterbook data for {country}: {exc} (gesendete Header: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RepeaterBookError(
                f"Invalid JSON from repeaterbook for {country}: {exc} (gesendete Header: {headers_for_log(headers)})"
            ) from exc

        if payload.get("ok") is False:
            raise RepeaterBookError(f"repeaterbook.com rejected the request for {country}: {payload.get('message')}")
        results = payload.get("results")
        if results is None:
            raise RepeaterBookError(f"Unexpected repeaterbook response for {country}: {payload}")
        return results


# A tiny, low-repeater-count country - used only by check_connectivity() (config_gui.py's
# "Allgemein" tab), never by real generation, so an occasional reachability probe costs as
# little bandwidth/request weight as realistically possible while still exercising the
# exact same request path (headers, rate-limit gate, response parsing) real generation does.
CONNECTIVITY_CHECK_COUNTRY = "Liechtenstein"


def check_connectivity(config: RepeaterBookConfig | None = None) -> tuple[str, str]:
    """Live reachability probe for repeaterbook.com - fetches CONNECTIVITY_CHECK_COUNTRY's
    own (small) repeater list via the normal get_country(force_refresh=True) path, so it's
    a genuine end-to-end check (auth header, real HTTP round-trip, real response parsing),
    not just a local token-presence check. This still counts as one real request against
    repeaterbook.com's own rate limiting (see RATE_LIMIT_COOLDOWN_HOURS) - callers should
    debounce how often this runs (see config_gui.py's own "Zugänge prüfen" wiring), not
    call it on every keystroke. Returns ("skipped", ...) without attempting a request at
    all when no api_token is configured - see get_country()'s own docstring, repeaterbook.com
    access is optional, same as repeatermapde.check_connectivity()."""
    resolved_config = config or _default_config()
    if not resolved_config.api_token:
        return "skipped", "kein API-Token konfiguriert (repeaterbook.com wird übersprungen)"
    client = RepeaterBook(resolved_config)
    try:
        repeaters = client.get_country(CONNECTIVITY_CHECK_COUNTRY, force_refresh=True)
    except RepeaterBookError as exc:
        return "error", str(exc)
    return "ok", f"{len(repeaters)} Relais für {CONNECTIVITY_CHECK_COUNTRY} geladen"


def _is_rate_limited(status_code: int, body: str) -> bool:
    if status_code == 429:
        return True
    try:
        return json.loads(body).get("error_code") == "rate_limited"
    except (json.JSONDecodeError, AttributeError):
        return False


def _default_config() -> RepeaterBookConfig:
    from config import CpgenConfig

    return CpgenConfig.load().repeaterbook_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())


def _cache_file_status(path: Path, max_age_days: int) -> dict[str, Any]:
    """{"exists", "age_days", "max_age_days", "remaining_days", "expired"} for one cache
    file - "age_days"/"remaining_days"/"expired" are None when "exists" is False (nothing
    to measure the age of). Duplicated (not shared) across brandmeister.py/repeaterbook.py/
    repeatermapde.py, same as _slugify() already is - a handful of near-identical lines
    isn't worth a cross-module dependency for."""
    if not path.exists():
        return {"exists": False, "age_days": None, "max_age_days": max_age_days, "remaining_days": None, "expired": None}
    age_days = (time.time() - path.stat().st_mtime) / 86400
    remaining_days = max_age_days - age_days
    return {
        "exists": True, "age_days": age_days, "max_age_days": max_age_days,
        "remaining_days": remaining_days, "expired": remaining_days <= 0,
    }
