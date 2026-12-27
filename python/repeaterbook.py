"""Client for repeaterbook.com: fetches and caches country-wide repeater lists."""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_CACHE_DIR, DEFAULT_MAX_CACHE_AGE_DAYS, api_request, headers_for_log
from source_cache import cache_file_status as _cache_file_status
from source_cache import is_cache_fresh, read_response, error_text, write_atomic
import i18n
import secret_store

US_CA_EXPORT_URL = "https://www.repeaterbook.com/api/export.php"
ROW_EXPORT_URL = "https://www.repeaterbook.com/api/exportROW.php"
US_CA_COUNTRIES = {"united states", "canada"}

# repeaterbook.com's own API docs (https://www.repeaterbook.com/wiki/doku.php?id=api) say
# rate limits are "intentionally unpublished" and only that a client "must back off
# immediately" on a 429 - no specific cooldown duration is given anywhere, so this is a
# reasonable default rather than a documented figure.
RATE_LIMIT_COOLDOWN_HOURS = 4

RATE_LIMIT_MARKER_FILENAME = "rate_limited_until.json"

# RepeaterBook's API terms allow caching only "as needed to complete the immediate
# workflow"; scheduled refreshes and offline databases need written approval. A country
# file is therefore kept at most this long, then deleted, whatever max_cache_age_days says
# for the other sources. One month (owner decision, DECISIONS #516): one day left almost
# no data, since each country costs one request against an unpublished rate limit.
REPEATERBOOK_MAX_CACHE_DAYS = 30

# Holds a SHA-256 fingerprint of the rejected (token, User-Agent) pair - never the token
# itself - plus repeaterbook.com's own message. A different pair lifts the block by itself.
CREDENTIALS_REJECTED_MARKER_FILENAME = "credentials_rejected.json"

# error_code values repeaterbook.com sends with an explicit "Stop retries" instruction.
# Any response whose message says "stop retries" is treated the same, so a new code of
# that kind is honored without a code change.
_STOP_RETRY_ERROR_CODES = frozenset({"ua_mismatch"})

_CREDENTIALS_REJECTED_EXPLANATION = (
    "repeaterbook.com rejects the API token (or the token for this User-Agent). cpgen "
    "therefore stops querying repeaterbook.com until the token or the User-Agent "
    "(user_agent_override) is changed. Fix: copy the token itself (not the page address) "
    "from the repeaterbook.com app registration, check which User-Agent it was issued for, "
    "or request a new token."
)

# Explains what an HTTP 429 actually MEANS, not just that one happened - explicitly
# requested: "die http 429 sperre in den fehlermeldungen inhaltlich erläutern". Prefixed
# onto every RepeaterBookRateLimitedError message below, so both a live-generation failure
# dialog and config_gui.py's own "Zugänge prüfen" connectivity check (which just displays
# str(exception) verbatim - see ConnectivityCheckWorker.run()) explain the cause in plain
# words instead of a bare HTTP status code, before any technical detail (timestamp,
# country, raw response body) that follows it.
_RATE_LIMIT_EXPLANATION = (
    "repeaterbook.com is temporarily blocking requests (HTTP 429 \"Too Many Requests\" - "
    "too many requests in a short time from this network/account). This is not a fault in "
    "cpgen itself - once the block expires, requests work normally again."
)


class RepeaterBookError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from repeaterbook.com."""


class RepeaterBookBlockedError(RepeaterBookError):
    """repeaterbook.com told us not to send more requests for now - either a rate limit or a
    token/User-Agent rejection. Callers treat both alike: fall back to (even stale) cache,
    otherwise continue without RepeaterBook data instead of failing the whole run."""


class RepeaterBookCredentialsRejectedError(RepeaterBookBlockedError):
    """repeaterbook.com rejected the token/User-Agent pair with an explicit "Stop retries"
    (e.g. "error_code": "ua_mismatch"). Retrying the same pair can never succeed and only
    risks the app token being revoked, so the rejection is persisted (CREDENTIALS_REJECTED_
    MARKER_FILENAME) and no further request is sent until the token or the User-Agent
    changes - see RepeaterBook._mark_credentials_rejected()."""


class RepeaterBookRateLimitedError(RepeaterBookBlockedError):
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
    max_cache_age_days: int = DEFAULT_MAX_CACHE_AGE_DAYS
    request_timeout: float = 30.0
    # False for work no user asked for (repeater_sources.unattended_sources()): only a
    # fresh cache is read, nothing is downloaded.
    download_allowed: bool = True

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
        cache only while it is younger than REPEATERBOOK_MAX_CACHE_DAYS (a forced refresh);
        an older file is deleted first, because the API terms forbid keeping it."""
        if not self.config.api_token:
            return []
        cache_path = self._cache_path(country)
        if self._is_cache_fresh(cache_path):
            if not force_refresh:
                try:
                    return self._read_cache(cache_path)
                except ValueError:  # damaged or undecryptable: fetch again
                    cache_path.unlink(missing_ok=True)
        elif not self._may_keep(cache_path):
            # Older than REPEATERBOOK_MAX_CACHE_DAYS: the API terms do not allow keeping it.
            cache_path.unlink(missing_ok=True)
        if not self.config.download_allowed:
            raise RepeaterBookBlockedError(
                f"No fresh repeaterbook.com data for {country!r}; it is only downloaded on a user action "
                f"(generation, channel preview, source comparison), not in the background."
            )
        try:
            data = self._download(country)
        except RepeaterBookBlockedError:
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
        """Deletes every per-country cache file - deliberately leaves the rate-limit and
        credentials-rejected markers alone: bypassing either here could get the configured
        callsign/IP/app token blocked by repeaterbook.com. Returns how many files were
        deleted."""
        count = 0
        markers = {self._rate_limit_marker_path(), self._credentials_rejected_marker_path()}
        for path in self.config.cache_dir.glob("*.json"):
            if path in markers:
                continue
            path.unlink()
            count += 1
        return count

    def cache_status(self, country: str) -> dict[str, Any]:
        """Whether this country's own cache file exists and, if so, how many days remain
        before get_country() would consider it stale (config.max_cache_age_days) - used by
        cache_admin.py's cache-management dialog."""
        return _cache_file_status(self._cache_path(country), self._max_cache_age_days())

    def _cache_path(self, country: str) -> Path:
        return self.config.cache_dir / f"{_slugify(country)}.json"

    def _rate_limit_marker_path(self) -> Path:
        return self.config.cache_dir / RATE_LIMIT_MARKER_FILENAME

    def _rate_limited_until(self) -> float | None:
        path = self._rate_limit_marker_path()
        if not path.exists():
            return None
        try:
            until = float(json.loads(path.read_text(encoding="utf-8"))["until"])
        except (json.JSONDecodeError, KeyError, ValueError, TypeError, OSError):
            return None
        # A marker beyond the cap (or NaN/inf) is from before it or tampered with.
        return until if until == until and until <= time.time() + _MAX_RETRY_AFTER_SECONDS else None

    def _mark_rate_limited(self, retry_after_seconds: float | None = None) -> None:
        """The API terms ask to honor Retry-After; without one the fixed default applies."""
        cooldown = retry_after_seconds if retry_after_seconds is not None else RATE_LIMIT_COOLDOWN_HOURS * 3600
        until = time.time() + cooldown
        write_atomic(self._rate_limit_marker_path(), json.dumps({"until": until}).encode("utf-8"))

    def _credentials_rejected_marker_path(self) -> Path:
        return self.config.cache_dir / CREDENTIALS_REJECTED_MARKER_FILENAME

    def _credentials_fingerprint(self) -> str:
        """Hash, not the token itself: the marker sits in the cache directory, which users
        zip up and share when reporting problems."""
        material = f"{self.config.api_token}\n{self.config.user_agent()}".encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    def _credentials_rejection(self) -> str | None:
        """repeaterbook.com's stored rejection message if the CURRENT token/User-Agent pair
        was rejected before, else None. A marker for a different pair is stale - the user
        changed the token or User-Agent - and is removed so the next request goes out."""
        path = self._credentials_rejected_marker_path()
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["fingerprint"] == self._credentials_fingerprint():
                return str(data.get("message", ""))
        except (json.JSONDecodeError, KeyError, TypeError, OSError):
            pass
        path.unlink(missing_ok=True)
        return None

    def _mark_credentials_rejected(self, message: str) -> None:
        self._credentials_rejected_marker_path().write_text(
            json.dumps({"fingerprint": self._credentials_fingerprint(), "message": message, "since": time.time()}),
            encoding="utf-8",
        )

    def _is_cache_fresh(self, path: Path) -> bool:
        return is_cache_fresh(path, self._max_cache_age_days())

    def _may_keep(self, path: Path) -> bool:
        """Younger than the retention limit itself - unlike _is_cache_fresh(), which turns
        false up to REFRESH_SPREAD_MAX_DAYS earlier so refreshes spread out; such a file is
        still allowed as a fallback when the refresh is blocked."""
        try:
            return time.time() - path.stat().st_mtime < self._max_cache_age_days() * 86400
        except OSError:
            return False

    def _max_cache_age_days(self) -> int:
        return min(self.config.max_cache_age_days, REPEATERBOOK_MAX_CACHE_DAYS)

    def _read_cache(self, path: Path) -> list[dict[str, Any]]:
        """A file written before encryption is read as is and rewritten encrypted."""
        raw = path.read_bytes()
        data = json.loads(secret_store.decrypt_bytes(raw).decode("utf-8"))
        if not secret_store.is_encrypted(raw):
            self._write_cache(path, data)
        return data

    def _write_cache(self, path: Path, data: list[dict[str, Any]]) -> None:
        """Encrypted with the key built into cpgen, like the API token: obfuscation on disk,
        no real secrecy (secret_store.py, DECISIONS #517)."""
        write_atomic(path, secret_store.encrypt_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8")))

    def _download(self, country: str) -> list[dict[str, Any]]:
        until = self._rate_limited_until()
        if until is not None and time.time() < until:
            raise RepeaterBookRateLimitedError(
                f"{_RATE_LIMIT_EXPLANATION} The block lasts until "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(until))} "
                f"({(until - time.time()) / 3600:.1f}h left) - request for {country!r} skipped."
            )
        rejection = self._credentials_rejection()
        if rejection is not None:
            raise RepeaterBookCredentialsRejectedError(
                f"{_CREDENTIALS_REJECTED_EXPLANATION} Request for {country!r} skipped. "
                f"(Response from repeaterbook.com: {rejection})"
            )

        if "://" in self.config.api_token:
            # Owner report: the token page's address was pasted instead of the token; sent as
            # X-RB-App-Token it only earns an HTTP 401 "Invalid token header format".
            raise RepeaterBookCredentialsRejectedError(
                f"The RepeaterBook API token setting holds a web address, not a token - copy "
                f"the token itself from the repeaterbook.com app registration. Request for "
                f"{country!r} not sent."
            )
        base_url = US_CA_EXPORT_URL if country.strip().lower() in US_CA_COUNTRIES else ROW_EXPORT_URL
        url = f"{base_url}?{urllib.parse.urlencode({'country': country})}"
        headers = {"User-Agent": self.config.user_agent()}
        if self.config.api_token:
            headers["X-RB-App-Token"] = self.config.api_token
        request = api_request(url, headers)
        try:
            with _NO_REDIRECT_OPENER.open(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(read_response(response).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = error_text(exc)
            if 300 <= exc.code < 400:
                raise RepeaterBookError(
                    f"repeaterbook.com answered the request for {country} with a redirect (HTTP {exc.code} "
                    f"to {exc.headers.get('Location')!r}); not followed, because the API terms forbid "
                    f"sending the app token on to another address."
                ) from exc
            if _is_rate_limited(exc.code, body):
                self._mark_rate_limited(_retry_after_seconds(exc.headers.get("Retry-After")))
                raise RepeaterBookRateLimitedError(
                    f"{_RATE_LIMIT_EXPLANATION} Request for {country} affected. "
                    f"(HTTP {exc.code}: {body}; sent headers: {headers_for_log(headers)})"
                ) from exc
            # HTTP 401 (e.g. "auth_invalid"): this token can never succeed either; retrying
            # it per country only risks the app token being revoked.
            if exc.code == 401 or _is_stop_retries(body):
                self._mark_credentials_rejected(f"HTTP {exc.code}: {body}")
                raise RepeaterBookCredentialsRejectedError(
                    f"{_CREDENTIALS_REJECTED_EXPLANATION} Request for {country} affected. "
                    f"(HTTP {exc.code}: {body}; sent headers: {headers_for_log(headers)})"
                ) from exc
            raise RepeaterBookError(
                f"Failed to fetch repeaterbook data for {country}: HTTP {exc.code}: {body} "
                f"(sent headers: {headers_for_log(headers)})"
            ) from exc
        except urllib.error.URLError as exc:
            raise RepeaterBookError(
                f"Failed to fetch repeaterbook data for {country}: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RepeaterBookError(
                f"Invalid JSON from repeaterbook for {country}: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

        if payload.get("ok") is False:
            # Same "Stop retries" rejection, delivered with HTTP 200 instead of 403.
            if _is_stop_retries(json.dumps(payload)):
                self._mark_credentials_rejected(json.dumps(payload))
                raise RepeaterBookCredentialsRejectedError(
                    f"{_CREDENTIALS_REJECTED_EXPLANATION} Request for {country} affected. "
                    f"(Response: {payload.get('message')})"
                )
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


def check_connectivity(config: RepeaterBookConfig | None = None) -> tuple[str, Any]:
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
        return "skipped", i18n.message("kein API-Token konfiguriert (repeaterbook.com wird übersprungen)")
    client = RepeaterBook(resolved_config)
    try:
        repeaters = client.get_country(CONNECTIVITY_CHECK_COUNTRY, force_refresh=True)
    except RepeaterBookError as exc:
        return "error", str(exc)
    return "ok", i18n.message(
        "{count} Relais für {country} geladen", count=len(repeaters), country=CONNECTIVITY_CHECK_COUNTRY,
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urlopen() follows 3xx by default and would resend X-RB-App-Token to the new address;
    RepeaterBook's API terms say an authenticated request must stop at a redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect)


def _retry_after_seconds(value: str | None) -> float | None:
    """Retry-After is either delta-seconds or an HTTP date (RFC 9110 10.2.3)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return min(float(value), _MAX_RETRY_AFTER_SECONDS)
    try:
        from email.utils import parsedate_to_datetime

        return min(max(0.0, parsedate_to_datetime(value).timestamp() - time.time()), _MAX_RETRY_AFTER_SECONDS)
    except (TypeError, ValueError, OverflowError):
        return None


# A server-sent Retry-After beyond this is not believed: a huge value would block
# RepeaterBook for good (the marker survives "clear cache"), inf even crashes the
# block message's time formatting (DECISIONS #518).
_MAX_RETRY_AFTER_SECONDS = 7 * 86400


def _is_rate_limited(status_code: int, body: str) -> bool:
    if status_code == 429:
        return True
    try:
        return json.loads(body).get("error_code") == "rate_limited"
    except (json.JSONDecodeError, AttributeError):
        return False


def _is_stop_retries(body: str) -> bool:
    """Whether a response tells us to stop retrying this token/User-Agent pair - a known
    error_code (_STOP_RETRY_ERROR_CODES) or a message saying "stop retries"."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    return data.get("error_code") in _STOP_RETRY_ERROR_CODES or "stop retries" in str(data.get("message", "")).lower()


def _default_config() -> RepeaterBookConfig:
    from config import CpgenConfig

    return CpgenConfig.load().repeaterbook_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())


