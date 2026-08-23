"""Returns country repeater lists sourced from radioid.net, enriched with live BrandMeister device attributes, cached locally."""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radioid import Radioid, RadioidConfig

DEVICE_API_URL = "https://api.brandmeister.network/v2/device"
TALKGROUP_API_URL = "https://api.brandmeister.network/v2/talkgroup"


def ascii_safe_name(text: str, fallback: str) -> str:
    """Best-effort transliteration of `text` to plain ASCII - AnyTone's own real DMRZone.CSV/
    Channel.CSV exports are ASCII-only (see codeplug.DEFAULT_NAME_CHARS), but BrandMeister's
    global talkgroup registry carries arbitrary Unicode names (Greek, Turkish, German
    umlauts, ...), which likely contributed to a real AnyTone CPS import failing on
    DMRTalkGroups.CSV (and every file after it in the LST) - reproduced against 112 such
    names in the live registry. Decomposes accented Latin letters ("ü" -> "u") and drops
    anything left un-ASCII (Greek/Cyrillic script has no meaningful ASCII form); if nothing
    usable survives, returns `fallback` (e.g. the talkgroup's own numeric ID) instead of an
    empty field."""
    normalized = unicodedata.normalize("NFKD", text)
    safe = normalized.encode("ascii", "ignore").decode("ascii").strip()
    return safe or fallback

# BrandMeister's own device-type label for a personal hotspot (Raspberry Pi + MMDVM board,
# openSPOT, ZUMspot, DVMega, jumbospot, BlueDV, ...), as opposed to a real repeater
# ("Homebrew Repeater", "Motorola IP Site Connect", "Hytera Multi-Site Connect", ...).
# Verified against the live device list: "MMDVM Host" covers 29298 of 33167 devices
# worldwide (88%), the overwhelming majority and the only category small/cheap enough to
# be a personal device rather than a shared community repeater.
HOTSPOT_LINKNAME = "MMDVM Host"

# (radioid.net field, BrandMeister field) pairs that describe the same thing
# but may hold different values between the two sources.
COMPARABLE_FIELDS = [
    ("callsign", "callsign"),
    ("city", "city"),
    ("color_code", "colorcode"),
    ("frequency", "tx"),
]

# How much a mismatch in each COMPARABLE_FIELDS entry actually matters - surfaced by
# repeaters.compare_country_channels() alongside its own cross-source conflicts.
# "critical" (color_code/frequency): would put a channel on the wrong DMR color code or
# frequency - a real functional problem. "low" (callsign/city): cosmetic - spelling or an
# appended locator, not something that breaks anything.
COMPARABLE_FIELD_SEVERITY = {
    "callsign": "low",
    "city": "low",
    "color_code": "critical",
    "frequency": "critical",
}

# A trailing 4- or 6-character Maidenhead locator (e.g. "JO51HT") - used by
# _city_values_differ() to recognize "city name plus an appended locator" as the same city,
# not a real disagreement between radioid.net and BrandMeister.
_LOCATOR_SUFFIX_RE = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.IGNORECASE)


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

    def get_hotspots(self, callsigns: list[str]) -> list[dict[str, Any]]:
        """Return the live BrandMeister hotspot device (HOTSPOT_LINKNAME) for each of
        `callsigns` that currently has one online, from the same global device registry
        get_country() enriches repeaters with. A callsign with none online right now (or
        that only has a real repeater, not a hotspot) is silently skipped - not every
        operator runs one. Always a live fetch - there's no cache for the raw device list,
        same as the repeater-enrichment path in _build().
        """
        devices = self._download_devices()
        wanted = {callsign.strip().upper() for callsign in callsigns}
        return [
            device
            for device in devices.values()
            if device.get("linkname") == HOTSPOT_LINKNAME and (device.get("callsign") or "").strip().upper() in wanted
        ]

    def get_talkgroups(self, force_refresh: bool = False) -> dict[int, str]:
        """Return every talkgroup ID -> name in BrandMeister's live global registry
        (cached like get_country()), each name passed through ascii_safe_name() - real
        entries include Greek/Turkish/German-umlaut names that broke a real AnyTone CPS
        import once written verbatim. Any ID with no registry entry (e.g. 7, the
        XLX-reflector local module) isn't included here - see cpgen.py's
        _resolve_talkgroups(), which lets the "talkgroups:" config supply an explicit
        name for those instead of looking one up here."""
        cache_path = self.config.cache_dir / "talkgroups.json"
        if not force_refresh and self._is_cache_fresh(cache_path):
            raw = self._read_cache(cache_path)
        else:
            raw = self._download_talkgroups()
            self._write_cache(cache_path, raw)
        return {
            int(talkgroup_id): ascii_safe_name(name, talkgroup_id) for talkgroup_id, name in raw.items()
        }

    def get_static_talkgroups(self, device_id: int) -> list[tuple[int, int]]:
        """Return [(talkgroup_id, slot), ...] for `device_id`'s own statically-subscribed
        talkgroups (https://api.brandmeister.network/v2/device/<id>/talkgroup) - live, not
        cached, since this is only ever looked up for a handful of geo-zone repeaters per
        run rather than the whole country list get_country() enriches. An empty list means
        the device genuinely has none configured, not necessarily an error."""
        request = urllib.request.Request(
            f"{DEVICE_API_URL}/{device_id}/talkgroup", headers={"User-Agent": self.config.user_agent()}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(f"Failed to fetch static talkgroups for device {device_id}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(f"Invalid JSON for device {device_id}'s static talkgroups: {exc}") from exc
        return [
            (int(entry["talkgroup"]), int(entry["slot"]))
            for entry in raw
            if "talkgroup" in entry and "slot" in entry
        ]

    def cached_countries(self) -> list[str]:
        """Countries with an on-disk cache file for this (outer, BrandMeister-enriched)
        layer - used by cache_admin.py's cache-management dialog."""
        from repeaters import COUNTRY_INFO  # local import - repeaters.py imports this module at load time

        return sorted(country for country in COUNTRY_INFO if self._cache_path(country).exists())

    def invalidate_country(self, country: str) -> int:
        """Deletes this country's own cache file AND the underlying raw radioid.net one
        (self._radioid) - both must go for the next fetch to be genuinely fresh, not just
        re-enriched on top of a still-stale radioid.net layer. Returns how many files were
        actually deleted (0, 1 or 2)."""
        count = 0
        path = self._cache_path(country)
        if path.exists():
            path.unlink()
            count += 1
        if self._radioid.invalidate_country(country):
            count += 1
        return count

    def invalidate_all(self) -> int:
        """Deletes every cache file this client (and its own underlying Radioid client) has
        ever written - every country's own enriched cache, plus get_talkgroups()'s own
        cache and every raw radioid.net cache file. Returns how many files were deleted."""
        count = 0
        for path in self.config.cache_dir.glob("*.json"):
            path.unlink()
            count += 1
        count += self._radioid.invalidate_all()
        return count

    def _download_talkgroups(self) -> dict[str, str]:
        request = urllib.request.Request(TALKGROUP_API_URL, headers={"User-Agent": self.config.user_agent()})
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(f"Failed to fetch BrandMeister talkgroup list: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(f"Invalid JSON from BrandMeister talkgroup list: {exc}") from exc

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
            differs = (
                _city_values_differ(radioid_value, brandmeister_value) if radioid_field == "city"
                else _values_differ(radioid_value, brandmeister_value)
            )
            if differs:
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

    def cache_status(self, country: str) -> dict[str, Any]:
        """Whether this country's own cache file exists and, if so, how many days remain
        before get_country() would consider it stale (config.max_cache_age_days) - used by
        cache_admin.py's cache-management dialog."""
        return _cache_file_status(self._cache_path(country), self.config.max_cache_age_days)

    def _cache_path(self, country: str) -> Path:
        return self.config.cache_dir / f"{_slugify(country)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: Any) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _default_config() -> BrandmeisterConfig:
    from config import CpgenConfig

    return CpgenConfig.load().brandmeister_config()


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


def _values_differ(radioid_value: Any, brandmeister_value: Any) -> bool:
    try:
        return float(radioid_value) != float(brandmeister_value)
    except (TypeError, ValueError):
        # Case differences alone don't count - "db0xx" and "DB0XX" aren't a real conflict.
        return str(radioid_value).strip().lower() != str(brandmeister_value).strip().lower()


_POSTAL_CODE_RE = re.compile(r"^\d{4,5}$")


def _harmless_extra_city_word(word: str) -> bool:
    """A single extra word - a Maidenhead locator or a postal code - that doesn't make two
    city values a real conflict when only one side has it. Position-agnostic (front, back,
    wherever) - see _city_words_conflict(), which uses this against a plain word-count
    difference, not a fixed "trailing word" slot."""
    return bool(_LOCATOR_SUFFIX_RE.match(word) or _POSTAL_CODE_RE.match(word))


def _city_words(value: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", value.lower())


def _city_words_conflict(a: str, b: str) -> bool:
    """Tokenized word comparison (alphanumeric runs, lowercased - so "-" vs. "/" vs. ", " vs.
    a plain space between words never matters, only the words themselves) - True unless
    both sides have the exact same words, or the only difference is one or more extra words
    on the longer side that are each individually harmless (_harmless_extra_city_word()) -
    a locator, a postal code - added anywhere, not just at the end."""
    a_words = _city_words(a)
    b_words = _city_words(b)
    if a_words == b_words:
        return False
    shorter, longer = (a_words, b_words) if len(a_words) <= len(b_words) else (b_words, a_words)
    shorter_counts = Counter(shorter)
    longer_counts = Counter(longer)
    if any(longer_counts[word] < count for word, count in shorter_counts.items()):
        return True  # shorter has a word longer doesn't (or has more of it) - a real difference, not just an addition
    extra_words = list((longer_counts - shorter_counts).elements())
    return not (extra_words and all(_harmless_extra_city_word(word) for word in extra_words))


_MIN_HARMLESS_SUBSTRING_LENGTH = 6


def _city_values_differ(radioid_value: Any, brandmeister_value: Any) -> bool:
    """Same as _values_differ(), but additionally treats these as agreement, not a conflict,
    since none of them are a real disagreement about which city this is - just a cosmetic
    difference in how the same city is written:
    - One side, if longer than _MIN_HARMLESS_SUBSTRING_LENGTH characters, appearing
      verbatim (case-insensitive) anywhere inside the other - whatever comes before/after
      it, with or without a separator between them. A short (<=6 character) value isn't
      trusted for this on its own - too easy to appear inside a same-length-ballpark but
      genuinely different city name by coincidence.
    - A locator or postal code appended (or prepended) on either side, e.g. "Brocken/Harz"
      vs. "Brocken-Harz JO51HT", or "12345 Musterstadt" vs. "Musterstadt" - see
      _city_words_conflict(), the fallback for what the plain-substring check above misses
      (e.g. a short city name with a locator attached).
    - A "/"-introduced addition on either side, whatever it says, e.g. "Musterstadt /
      Ortsteil" vs. "Musterstadt" - checked by also comparing each side's own text before
      its first "/" (if any) against the other side's full value.
    """
    a = str(radioid_value or "").strip()
    b = str(brandmeister_value or "").strip()
    a_lower, b_lower = a.lower(), b.lower()
    if a_lower == b_lower:
        return False
    if len(a_lower) > _MIN_HARMLESS_SUBSTRING_LENGTH and a_lower in b_lower:
        return False
    if len(b_lower) > _MIN_HARMLESS_SUBSTRING_LENGTH and b_lower in a_lower:
        return False
    a_primary = a.split("/", 1)[0].strip()
    b_primary = b.split("/", 1)[0].strip()
    candidates = {(a, b), (a_primary, b), (a, b_primary), (a_primary, b_primary)}
    return all(_city_words_conflict(one, other) for one, other in candidates)


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
