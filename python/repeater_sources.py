"""The registry of repeater data sources.

Before, every source was wired by hand in about ten places - build_country_repeaters(),
compare_country_channels(), the source priority list, the comparison tab's columns and
cache fingerprint, cache_admin.py and the connectivity check - so adding one meant copying
that wiring again. Now each source is one RepeaterSource subclass here (or in its own client
module) and every consumer iterates `CpgenConfig.repeater_sources()`.

A source has a role:
- ROLE_PRIMARY: its records create channels and vote on frequencies, tones and color code.
- ROLE_ENRICH: it only knows the output frequency (EchoLink, FM-Funknetz, the network part
  of DF6AX). It adds networks, online state, a missing tone or missing coordinates to a
  channel a primary source already has; it never creates one and never votes.

`priority` gives, per field group, the rank of the source when sources disagree (lower
wins); see repeaters._resolve_group().
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from typing import Any, ClassVar
from urllib.parse import quote

import i18n
import repeaters as repeaters_module
from source_cache import JsonFileCache, SourceFetchError

ROLE_PRIMARY = "primary"
ROLE_ENRICH = "enrich"

# Field groups ranked by RepeaterSource.priority.
PRIORITY_FIELDS = ("frequency", "ctcss", "color_code", "location", "status")
DEFAULT_PRIORITY = 100


@dataclass
class SourceFetch:
    """One source's repeaters for one country, plus conflicts the source itself reports
    for a callsign (radioid.net's offset fix, radioid.net vs. BrandMeister differences) -
    compare_country_channels() adds them to that callsign's group."""

    repeaters: list[Any]
    conflicts: dict[str, list[Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class Correction:
    """Where to report a wrong entry: `url` is a web page or a prepared mailto: draft;
    "" when the source has no route (the data comes from the sysop's own device or
    software) - `hint` then says whom to ask instead."""

    url: str
    hint: str
    # Language of a prepared mail or form comment: German for German-speaking sources.
    german: bool = True
    # Our field label (source_corrections.FIELDS) -> the label of the matching field in the
    # source's own form, as read from the form; the fill-in help shows it.
    form_fields: dict[str, str] = field(default_factory=dict)
    # Without a route (url ""): the detail window shows this instead of a button - short,
    # one line break at most, so the column stays as narrow as a button; `hint` is the tooltip.
    short: str = ""


def mail_correction(address: str, german: bool) -> Correction:
    """A correction by mail; the GUI fills subject and body from the comparison
    (source_corrections.mail_url()). `german`: the language the recipient reads."""
    return Correction(f"mailto:{address}", "Öffnet einen Mail-Entwurf." if german
                      else "Öffnet einen Mail-Entwurf (englisch).", german)


class RepeaterSource:
    """One repeater data source. Subclasses set the class attributes and implement fetch()
    and the cache operations; `config` is the source's own config object."""

    key: ClassVar[str] = ""
    label: ClassVar[str] = ""
    role: ClassVar[str] = ROLE_PRIMARY
    # Country -> keys of the sources this one only copies there. Where such an original
    # is in a group, this source does not vote (one original must not count twice in a
    # frequency or status majority); without the original it votes as usual.
    copies: ClassVar[dict[str, frozenset[str]]] = {}
    # None: every country. Otherwise the only countries the source has data for.
    countries: ClassVar[frozenset[str] | None] = None
    # True: one cache file per country (listed per country in the cache dialog).
    per_country_cache: ClassVar[bool] = False
    needs_token: ClassVar[bool] = False
    # False for a second view on another source's cache (DF6AX's network part): the cache
    # dialog and the connectivity check list the cache only once, under its owner.
    owns_cache: ClassVar[bool] = True
    # Shown in the "Über" menu, the About dialog and each codeplug's SOURCES.txt.
    # `url` without "https://".
    attribution: ClassVar[str] = ""
    url: ClassVar[str] = ""
    # One German sentence for the General tab's source table (translated via i18n).
    description: ClassVar[str] = ""
    priority: ClassVar[dict[str, int]] = {}
    # None: any mode. Otherwise the only modes the source lists at all (a DMR-only registry
    # cannot report FM) - a missing mode outside them is no mode conflict.
    listed_modes: ClassVar[frozenset[str] | None] = None
    # Key of a source that must list every record of this one too; a group without it is
    # a "critical" conflict (BrandMeister's repeaters are all registered at radioid.net).
    expected_in: ClassVar[str | None] = None
    # A mode this source confirms for other sources' records (ircDDB: D-Star); see
    # unconfirmed_mode().
    confirms_mode: ClassVar[str | None] = None

    def __init__(self, config: Any):
        self.config = config

    def unattended(self) -> "RepeaterSource":
        """This source for work nobody asked for right now (the background precalculation).
        Same as self unless the source's terms allow downloads only on a user action."""
        return self

    def unconfirmed_mode(self, callsign: str, country: str) -> dict[str, Any] | None:
        """For a `confirms_mode` source: an i18n.message() note when another source's
        `confirms_mode` for this repeater is not backed by this source, else None."""
        return None

    def correction(self, repeater: Any) -> Correction | None:
        """How to get this source's record `repeater` corrected (the detail window's
        "Daten korrigieren" button); None = no route known. Each route is taken from the
        source's own site (DECISIONS #431) - never a guessed URL or address."""
        return None

    def correction_page(self, correction: Correction) -> str:
        """The page "Daten korrigieren" opens - the route's own URL unless a source can go
        one step further (przemienniki.net: straight into its pre-filled change form)."""
        return correction.url

    @classmethod
    def make_config(cls, cpgen_config: Any, config_method: str) -> Any:
        """The source's config from CpgenConfig (see SOURCE_CLASSES)."""
        return getattr(cpgen_config, config_method)()

    def has_token(self) -> bool:
        return not self.needs_token or bool(getattr(self.config, "api_token", ""))

    def covers(self, country: str) -> bool:
        return self.countries is None or repeaters_module.normalize_country(country) in self.countries

    def rank(self, field_group: str) -> int:
        return self.priority.get(field_group, DEFAULT_PRIORITY)

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        raise NotImplementedError

    # --- cache operations (cache_admin.py, the comparison tab's fingerprint) ---

    def cached_countries(self) -> list[str]:
        return []

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    def cache_mtime(self, country: str) -> float | None:
        raise NotImplementedError

    def is_cached(self) -> bool:
        return bool(self.cached_countries()) if self.per_country_cache else bool(self.cache_status()["exists"])

    def cache_fresh(self, country: str) -> bool:
        """Whether fetch(country) would answer from the cache without trying a download. The
        stored merged country list (repeaters.cached_country_repeaters()) is reused only
        then - otherwise an expired source would never be refreshed on its schedule. A
        source without its key fetches nothing, so it counts as fresh."""
        if not self.has_token():
            return True
        try:
            return self.cache_status(country).get("expired") is False
        except (NotImplementedError, ValueError, OSError):
            return False

    def invalidate(self, countries: list[str] | None = None) -> int:
        raise NotImplementedError

    def refresh(self, countries: list[str] | None = None) -> list[str]:
        raise NotImplementedError

    def check_connectivity(self) -> tuple[str, Any]:
        raise NotImplementedError


def cache_fingerprint(sources: "list[RepeaterSource]", country: str) -> dict[str, float | None]:
    """mtime of each covering source's cache for `country` (None: not cached). Everything
    derived from repeater data (comparison, channel preview, the background plan's "done
    today") is stale once this changes - e.g. after the cache dialog invalidated or refreshed
    a source."""
    return {source.key: source.cache_mtime(country) for source in sources if source.covers(country)}


def _mtime(path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


class _PerCountryClientSource(RepeaterSource):
    """Shared cache operations of the two older per-country clients (BrandMeister,
    RepeaterBook): one JSON file per country, `invalidate_country()`/`invalidate_all()`."""

    per_country_cache = True

    def client(self) -> Any:
        raise NotImplementedError

    def cached_countries(self) -> list[str]:
        return self.client().cached_countries()

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        if country is None:
            raise ValueError(f"{self.label}: country is required for a per-country cache")
        return self.client().cache_status(country)

    def cache_mtime(self, country: str) -> float | None:
        return _mtime(self.client()._cache_path(country))

    def invalidate(self, countries: list[str] | None = None) -> int:
        client = self.client()
        if countries is None:
            return client.invalidate_all()
        return sum(1 for country in countries if client.invalidate_country(country))

    def refresh(self, countries: list[str] | None = None) -> list[str]:
        targets = countries if countries is not None else self.cached_countries()
        client = self.client()
        for country in targets:
            client.get_country(country, force_refresh=True)
        return targets


class RadioidSource(_PerCountryClientSource):
    """radioid.net's repeater list - registered DMR repeaters with color code and
    talkgroups. Its cache is built by brandmeister.Brandmeister, which still downloads the
    BrandMeister device registry next to it; that registry is BrandmeisterSource's data."""

    key = "radioid"
    listed_modes = frozenset({"DMR"})
    description = "Weltweite DMR-Relaisliste von radioid.net (Farbcode, Talkgroups)."
    label = "radioid.net"
    attribution = "radioid.net Repeaterliste"
    url = "radioid.net"
    # Behind BrandMeister (8), whose data comes from the running repeater (DECISIONS #444).
    priority = {"frequency": 10, "ctcss": 10, "color_code": 10, "location": 10, "status": 10}

    def correction(self, repeater: Any) -> Correction | None:
        return Correction(
            "https://radioid.net/support",
            "radioid.net: Fehler über die Support-Seite melden. Selbst ändern kann nur der Inhaber der Relais-ID nach dem Anmelden (Menü Repeaters)."
            " Normalerweise prüft radioid.net die Lizenzurkunde des Relais - Fehler in den Frequenzen sind dort daher unwahrscheinlich.",
            german=False,
        )

    def client(self) -> Any:
        from brandmeister import Brandmeister

        return Brandmeister(self.config)

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        records = self.client().get_country(country, force_refresh=force_refresh)
        return SourceFetch(_converted(records, repeaters_module._from_radioid, country))

    def check_connectivity(self) -> tuple[str, Any]:
        import brandmeister

        return brandmeister.check_connectivity(self.config)


class BrandmeisterSource(RepeaterSource):
    """BrandMeister's device registry: the repeaters (6-digit ids) connected to it, with the
    frequency, color code and position the running repeater reports. A second view on the
    registry radioid.net's cache download keeps next to it (owns_cache False)."""

    key = "brandmeister"
    listed_modes = frozenset({"DMR"})
    expected_in = "radioid"
    description = ("DMR-Relais am BrandMeister-Netz mit Frequenz, Farbcode und Standort aus dem laufenden "
                   "Relais; nur in den letzten 30 Tagen gesehene.")
    label = "BrandMeister"
    attribution = "BrandMeister Geräteliste (brandmeister.network)"
    url = "brandmeister.network"
    owns_cache = False
    priority = {"frequency": 8, "ctcss": 8, "color_code": 8, "location": 8, "status": 8}

    def correction(self, repeater: Any) -> Correction | None:
        device = repeater.sources.get("brandmeister")
        if not device:
            return None
        return Correction(
            f"https://brandmeister.network/?page=device&id={quote(str(device))}",
            "BrandMeister-Geräteseite. Ändern kann nur der Sysop (SelfCare-Dashboard bzw. "
            "Konfiguration des Relais).",
            german=False,
        )

    def client(self) -> Any:
        from brandmeister import Brandmeister

        return Brandmeister(self.config)

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        devices, as_of = self.client().repeater_devices(country, force_refresh=force_refresh)
        converted = (repeaters_module.from_brandmeister_repeater(device, country, as_of) for device in devices)
        return SourceFetch([repeater for repeater in converted if repeater is not None])

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        path = self.client()._devices_cache_path()
        return {"exists": path.exists(), "path": str(path)}

    def cache_mtime(self, country: str) -> float | None:
        return _mtime(self.client()._devices_cache_path())

    def cache_fresh(self, country: str) -> bool:
        client = self.client()
        return client._is_cache_fresh(client._devices_cache_path())

    def check_connectivity(self) -> tuple[str, Any]:
        import brandmeister

        return brandmeister.check_connectivity(self.config)


class RepeaterBookSource(_PerCountryClientSource):
    """repeaterbook.com - needs an approved app token since 2026."""

    key = "repeaterbook"
    description = "Große weltweite Relaisdatenbank (FM, DMR, D-Star, C4FM u.a.), Schwerpunkt Nordamerika; braucht ein App-Token."
    label = "RepeaterBook"
    # Wording verbatim from https://www.repeaterbook.com/wiki/doku.php?id=data_use.
    attribution = "Data courtesy of RepeaterBook.com."
    url = "repeaterbook.com"
    needs_token = True
    priority = {"frequency": 30, "ctcss": 30, "color_code": 30, "location": 30, "status": 30}

    def correction(self, repeater: Any) -> Correction | None:
        record_id = repeater.sources.get("repeaterbook")
        iso_code = repeaters_module.COUNTRY_INFO.get(repeaters_module.normalize_country(repeater.country), ("", ""))[0]
        # Only the "rest of world" details page is verified (state_id = ISO code); the
        # US/Canada one needs a numeric state id the export does not give.
        if record_id and iso_code and iso_code not in ("US", "CA"):
            return Correction(
                f"https://www.repeaterbook.com/repeaters/update2.php?state_id={iso_code}&ID={quote(str(record_id))}",
                "RepeaterBook \"Report Update\": braucht ein kostenloses Konto, ein Admin prüft die Änderung.",
                german=False,
            )
        return Correction("https://www.repeaterbook.com/admin-contact", "RepeaterBook-Kontaktformular.", german=False)

    def client(self) -> Any:
        from repeaterbook import RepeaterBook

        return RepeaterBook(self.config)

    def unattended(self) -> RepeaterSource:
        """Fresh cache only, never a download: RepeaterBook's terms need written approval
        for scheduled refreshes, so only a user action fetches its data."""
        import dataclasses

        return RepeaterBookSource(dataclasses.replace(self.config, download_allowed=False))

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        from repeaterbook import RepeaterBookBlockedError

        try:
            records = self.client().get_country(country, force_refresh=force_refresh)
        except RepeaterBookBlockedError as exc:
            raise SourceFetchError(f"{exc} Continuing without repeaterbook.com data for {country!r}.") from exc
        return SourceFetch(_converted(records, repeaters_module._from_repeaterbook, country))

    def check_connectivity(self) -> tuple[str, Any]:
        import repeaterbook

        return repeaterbook.check_connectivity(self.config)


class RepeaterMapSource(RepeaterSource):
    """repeatermap.de - one shared, token-scoped (possibly multinational) file."""

    key = "repeatermap"
    description = "Relaiskarte für Deutschland und Nachbarländer mit FM- und Digitalrelais; Token nur auf Anfrage."
    label = "repeatermap.de"
    attribution = "repeatermap.de"
    url = "repeatermap.de"
    needs_token = True
    priority = {"frequency": 20, "ctcss": 20, "color_code": 20, "location": 20, "status": 20}

    def correction(self, repeater: Any) -> Correction | None:
        # The callsign step lists the callsign's entries, each with "Korrigieren"; the
        # per-entry form id is not in the API data cpgen reads.
        return Correction(
            f"https://repeatermap.de/new_repeater.php?callsign={quote(repeater.callsign)}",
            "repeatermap.de: beim passenden Eintrag \"Korrigieren\" wählen; nur zu ändernde Felder ausfüllen.",
            form_fields={
                "RX MHz (Ausgabe)": "Ausgabe", "TX MHz (Eingabe)": "Eingabe", "Farbcode": "Color Code",
                # The form names tones from the repeater's side: it receives our uplink.
                "CTCSS TX": "CTCSS Receive", "CTCSS RX": "CTCSS Transmit",
                "Koordinaten": "geogr. Breite / geogr. Länge", "Locator": "Locator",
                "Status": "Bemerkungen (kein eigenes Feld)",
            },
        )

    def client(self) -> Any:
        from repeatermapde import RepeaterMap

        return RepeaterMap(self.config)

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        from repeatermapde import RepeaterMapError

        try:
            records = self.client().get_country(country, force_refresh=force_refresh)
        except RepeaterMapError as exc:
            raise SourceFetchError(f"{exc} Continuing without repeatermap.de data for {country!r}.") from exc
        return SourceFetch(_converted(records, repeaters_module._from_repeatermap, country))

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        return self.client().cache_status()

    def cache_mtime(self, country: str) -> float | None:
        return _mtime(self.client()._cache_path())

    def invalidate(self, countries: list[str] | None = None) -> int:
        return 1 if self.client().invalidate() else 0

    def refresh(self, countries: list[str] | None = None) -> list[str]:
        self.client().get_country("Germany", force_refresh=True)
        return [self.label]

    def check_connectivity(self) -> tuple[str, Any]:
        import repeatermapde

        return repeatermapde.check_connectivity(self.config)


# _SingleFileSource._by_country(): (class, converter, path) -> (file mtime, country -> repeaters).
_SINGLE_FILE_BY_COUNTRY: dict[tuple[str, str, str], tuple[float, dict[str, list[Any]]]] = {}
_SINGLE_FILE_LOCK = threading.Lock()


class _SingleFileSource(RepeaterSource):
    """A keyless source downloaded as one whole file (all its countries at once) and cached
    as JSON (source_cache.JsonFileCache). Subclasses give `module`: a module with
    `download(SourceConfig)` (JSON-able raw data) and `to_repeaters(data)`."""

    # None: the user's max_cache_age_days, like every other list. A fixed age only where the
    # content needs it (online state, ircDDB's seen history), DECISIONS #704.
    max_cache_age_hours: ClassVar[float | None] = None
    # Cache subdirectory and file name; two sources share one file by naming the same one.
    cache_name: ClassVar[str] = ""
    # The module function turning the cached data into Repeaters.
    converter: ClassVar[str] = "to_repeaters"

    @classmethod
    def make_config(cls, cpgen_config: Any, config_method: str) -> Any:
        hours = cls.max_cache_age_hours
        if hours is None:
            hours = cpgen_config.max_cache_age_days * 24.0
        return getattr(cpgen_config, config_method)(hours)

    def module(self) -> Any:
        raise NotImplementedError

    def cache(self) -> JsonFileCache:
        name = self.cache_name or self.key
        return JsonFileCache(self.config.cache_dir / name / f"{name}.json", self.config.max_cache_age_hours)

    def raw(self, force_refresh: bool = False) -> Any:
        return self.cache().get(lambda: self.module().download(self.config), force_refresh)

    def all_repeaters(self, force_refresh: bool = False) -> list[Any]:
        return getattr(self.module(), self.converter)(self.raw(force_refresh))

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        country = repeaters_module.normalize_country(country)
        # Copies: the merge in repeaters.py changes Repeater objects in place.
        return SourceFetch(copy.deepcopy(self._by_country(force_refresh).get(country, [])))

    def _by_country(self, force_refresh: bool) -> dict[str, list[Any]]:
        """The whole file parsed once per file version and grouped by country. fetch() is
        called once per configured country, and each call parsed the WHOLE file again
        (HearHam: ~2.8 s each, 62 s of one 11-country PD755 build); every recommendation
        variant repeated that. Keyed by path and mtime, so a refreshed file is parsed anew."""
        cache = self.cache()
        key = (type(self).__name__, self.converter, str(cache.path))
        mtime = cache.mtime()
        if not force_refresh and mtime is not None and cache.is_fresh():
            with _SINGLE_FILE_LOCK:
                hit = _SINGLE_FILE_BY_COUNTRY.get(key)
            if hit is not None and hit[0] == mtime:
                return hit[1]
        by_country: dict[str, list[Any]] = {}
        for repeater in self.all_repeaters(force_refresh):
            if repeater.country:
                by_country.setdefault(repeaters_module.normalize_country(repeater.country), []).append(repeater)
        mtime = cache.mtime()
        if mtime is not None:
            with _SINGLE_FILE_LOCK:
                _SINGLE_FILE_BY_COUNTRY[key] = (mtime, by_country)
        return by_country

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        return self.cache().status()

    def cache_mtime(self, country: str) -> float | None:
        return self.cache().mtime()

    def invalidate(self, countries: list[str] | None = None) -> int:
        return 1 if self.cache().invalidate() else 0

    def refresh(self, countries: list[str] | None = None) -> list[str]:
        self.raw(force_refresh=True)
        return [self.label]

    def check_connectivity(self) -> tuple[str, Any]:
        try:
            found = self.all_repeaters(force_refresh=True)
        except SourceFetchError as exc:
            return "error", str(exc)
        return "ok", i18n.message("{count} Einträge geladen", count=len(found))


# Enrich sources rank last everywhere: their tone, color code or location only fills a gap.
_ENRICH_PRIORITY = {"frequency": 90, "ctcss": 90, "color_code": 90, "location": 90, "status": 90}

# National lists: the club's own data - best for frequencies, tones and status; radioid.net
# stays first for the DMR color code.
_NATIONAL_PRIORITY = {"frequency": 5, "ctcss": 5, "color_code": 15, "location": 5, "status": 5}


class OevsvSource(_SingleFileSource):
    """ÖVSV repeater list (Austria), oevsv.py."""

    key = "oevsv"
    description = "Offizielle Relaisliste des österreichischen Amateurfunkverbands (CC BY 4.0), für Relais in Österreich maßgeblich."
    label = "ÖVSV"
    attribution = "ÖVSV Repeaterliste (repeater.oevsv.at), CC BY 4.0"
    url = "repeater.oevsv.at"
    countries = frozenset({"Austria"})
    priority = _NATIONAL_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        # The site's ticket form needs an ÖVSV login; the UKW-Referat's address does not.
        return mail_correction("ukw@oevsv.at", german=True)

    def module(self) -> Any:
        import oevsv

        return oevsv


class UskaSource(_SingleFileSource):
    """USKA repeater list (Switzerland), uska.py."""

    key = "uska"
    description = "Offizielle Relaisliste des Schweizer Amateurfunkverbands, für Relais in der Schweiz maßgeblich."
    label = "USKA"
    attribution = "USKA Relaisliste (uska.ch)"
    url = "uska.ch"
    countries = frozenset({"Switzerland"})
    priority = _NATIONAL_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        return mail_correction("qrg@uska.ch", german=True)

    def module(self) -> Any:
        import uska

        return uska


class Dl3elSource(_SingleFileSource):
    """The DL3EL list (DARC relay list) as published in DF6AX's relay map, df6ax.py: FM
    channels with input frequency and tone - primary. Owns the shared DF6AX cache file."""

    key = "dl3el"
    # cpgen reads only DF6AX's analog FM part of the DL3EL list (df6ax.py sets every record
    # to FM); DL3EL's page sends digital entries to their sysops.
    listed_modes = frozenset({"FM"})
    description = "DARC-Relaisliste (DL3EL) über die DF6AX-Karte: FM-Relais in Deutschland mit Eingabefrequenz und CTCSS."
    label = "DL3EL (via DF6AX)"
    attribution = "DL3EL-Relaisliste über die DF6AX-Relaiskarte (df6ax.de)"
    url = "df6ax.de"
    countries = frozenset({"Germany"})
    cache_name = "df6ax"
    # After radioid.net for frequencies (it reads the running DMR repeater), first for tones.
    priority = {"frequency": 15, "ctcss": 5, "color_code": 50, "location": 15, "status": 15}

    def correction(self, repeater: Any) -> Correction | None:
        return mail_correction("relais@beiderwieden.de", german=True)

    def module(self) -> Any:
        import df6ax

        return df6ax


class Df6axSource(Dl3elSource):
    """DF6AX's network part of the same file: BrandMeister/DMR+/FM-Funknetz
    membership, online state, FM-Funknetz tone - enrich only."""

    key = "df6ax"
    listed_modes = None  # network dashboards of every mode, unlike the DL3EL part it inherits from
    description = "Netzinformationen der DF6AX-Karte (BrandMeister, DMR+, FM-Funknetz); ergänzt nur bestehende Kanäle."
    label = "DF6AX (Netze)"
    attribution = "DF6AX-Relaiskarte (df6ax.de)"
    role = ROLE_ENRICH
    owns_cache = False
    converter = "to_enrich_repeaters"
    priority = _ENRICH_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        # The network data is DF6AX's own merge; its imprint takes error reports here.
        return mail_correction("frank@df6ax.de", german=True)


class EchoLinkSource(_SingleFileSource):
    """EchoLink node locations (echolink.py), worldwide - enrich only."""

    key = "echolink"
    description = "EchoLink-Knotenliste: ergänzt Netz, Online-Status und CTCSS-Ton bestehender Kanäle, erzeugt selbst keine."
    label = "EchoLink"
    attribution = "EchoLink-Knotenliste (echolink.org)"
    url = "echolink.org"
    role = ROLE_ENRICH
    # Nodes come and go; a few hours keeps "who is on EchoLink" current.
    max_cache_age_hours = 4.0
    priority = _ENRICH_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        return Correction("", "Nur durch den Relaisbetreiber korrigierbar, in den EchoLink-Einstellungen des "
                          "Relais (Frequenz, Ton, Standort) - bitte den Sysop ansprechen.",
                          short="Nur Sysop:\nEchoLink-Einstellungen")

    def module(self) -> Any:
        import echolink

        return echolink


class FmFunknetzSource(_SingleFileSource):
    """FM-Funknetz dashboard (fmfunknetz.py) - enrich only."""

    key = "fmfunknetz"
    description = "FM-Funknetz-Dashboard: ergänzt Netz, Online-Status und CTCSS-Ton bestehender Kanäle, erzeugt selbst keine."
    label = "FM-Funknetz"
    attribution = "FM-Funknetz-Dashboard (fmdash.dg7aa.de)"
    url = "fmdash.dg7aa.de"
    role = ROLE_ENRICH
    max_cache_age_hours = 4.0
    priority = _ENRICH_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        # Owner: like EchoLink, the dashboard shows what the repeater itself reports to the
        # network - only its sysop can fix it (replaces the ticket-system route).
        return Correction("", "Nur durch den Relaisbetreiber korrigierbar, in den FM-Funknetz-Einstellungen des "
                          "Relais (Frequenz, Ton, Standort) - bitte den Sysop ansprechen.",
                          short="Nur Sysop:\nFM-Funknetz-Einstellungen")

    def module(self) -> Any:
        import fmfunknetz

        return fmfunknetz


class SralSource(_SingleFileSource):
    """SRAL station list (Finland), sral.py."""

    key = "sral"
    description = "Offizielle Relaisliste des finnischen Amateurfunkverbands SRAL; nur nichtkommerzielle Nutzung."
    label = "SRAL"
    attribution = "SRAL Toistinlista (automatic.sral.fi), nur nichtkommerzielle Nutzung"
    url = "automatic.sral.fi"
    countries = frozenset({"Finland"})
    priority = _NATIONAL_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        station = repeater.sources.get("sral")
        if station:
            return Correction(
                f"https://automatic.sral.fi/station/{quote(str(station))}",
                "SRAL-Stationsseite; Korrekturen an die dort genannten Sysops, sonst an automatic@sral.fi.",
                german=False,
            )
        return mail_correction("automatic@sral.fi", german=False)

    def module(self) -> Any:
        import sral

        return sral


class UkRepeaterSource(_SingleFileSource):
    """ukrepeater.net (United Kingdom, ETCC-licensed repeaters), ukrepeater.py."""

    key = "ukrepeater"
    description = "Liste der lizenzierten Relais in Großbritannien (ETCC/RSGB)."
    label = "ukrepeater.net"
    attribution = "ukrepeater.net (ETCC)"
    url = "ukrepeater.net"
    countries = frozenset({"United Kingdom"})
    priority = _NATIONAL_PRIORITY

    def correction(self, repeater: Any) -> Correction | None:
        return Correction(
            f"https://ukrepeater.net/my_repeater.php?callsign={quote(repeater.callsign)}",
            "ukrepeater.net-Eintrag; dort den zuständigen ETCC-Agent anschreiben oder \"Report STATUS Change\".",
            german=False,
        )

    def module(self) -> Any:
        import ukrepeater

        return ukrepeater


class PrzemiennikiSource(_SingleFileSource):
    """przemienniki.net (Poland and neighbours, partly partner data), przemienniki.py."""

    key = "przemienniki"
    description = "Relaisliste für Polen und Nachbarländer, teils Kopien anderer Landeslisten."
    label = "przemienniki.net"
    attribution = "przemienniki.net"
    url = "przemienniki.net"
    # Between repeatermap.de (20) and RepeaterBook (30): curated, but for several
    # countries only a copy of a national list.
    priority = {"frequency": 25, "ctcss": 25, "color_code": 25, "location": 25, "status": 25}
    # Partner data it repeats (its own source notes; Sweden's original is no cpgen source).
    copies = {"United Kingdom": frozenset({"ukrepeater"}), "Finland": frozenset({"sral"})}

    # The site's own language versions (verified 2026-12-22 from the entry page's
    # hreflang links and their "Korrektur melden"/"Report correction" forms): German on
    # repeate.rs/de, English on repeate.rs/uk, Polish on przemienniki.net. Owner: "bei
    # Links auf przemienniki die Sprache korrekt setzen gem. Sprache der GUI, notfalls
    # Englisch" - the GUI has German and English, so Polish is never chosen.
    _ENTRY_PREFIX = "https://przemienniki.net/przemienniki/"
    _LANGUAGE_SITES = {
        "de": ("https://repeate.rs/de/repeaters/", "https://repeate.rs/de/neuer-repeater/",
               'przemienniki.net-Eintrag (deutsche Seite); dort "Korrektur melden".',
               {"RX MHz (Ausgabe)": "Sendefrequenz [MHz]", "TX MHz (Eingabe)": "Empfangsfrequenz [MHz]",
                "CTCSS TX": "RX CTCSS", "CTCSS RX": "TX CTCSS", "Farbcode": "Color Code (CC)",
                "Status": "Status", "Koordinaten": "Breitengrad (Lat) / Längengrad (Lng)",
                "Locator": "Maidenhead-Locator"}),
        "en": ("https://repeate.rs/uk/repeaters/", "https://repeate.rs/uk/report-a-change/",
               'przemienniki.net-Eintrag (englische Seite); dort "Report correction".',
               {"RX MHz (Ausgabe)": "TX Frequency [MHz]", "TX MHz (Eingabe)": "RX Frequency [MHz]",
                "CTCSS TX": "RX CTCSS", "CTCSS RX": "TX CTCSS", "Farbcode": "Color Code (CC)",
                "Status": "Status", "Koordinaten": "Latitude (Lat) / Longitude (Lng)",
                "Locator": "Maidenhead Locator"}),
    }

    def correction(self, repeater: Any) -> Correction | None:
        # Its correction form keys on an internal id the export does not carry, so the
        # entry page (export <link>) with its correction button; else the blank form. Form
        # fields are named from the repeater's side: it sends (TX) our RX and receives our TX.
        # The report text itself stays English (german=False): przemienniki's team reads it.
        entry_base, blank_form, hint, fields = self._LANGUAGE_SITES.get(
            i18n.current_language(), self._LANGUAGE_SITES["en"],
        )
        entry_url = repeater.entry_url
        if entry_url.startswith(self._ENTRY_PREFIX):
            entry_url = entry_base + entry_url[len(self._ENTRY_PREFIX):]
        if entry_url:
            return Correction(entry_url, hint, german=False, form_fields=fields)
        return Correction(blank_form, "przemienniki.net-Korrekturformular.", german=False, form_fields=fields)

    def correction_page(self, correction: Correction) -> str:
        """Owner: "bei repeate.rs direkt in die Seite zum Ändern springen". The entry page's
        "Korrektur melden" is a POST form (hidden repeater_id, not the export's <id>; checked
        2026-12-22: a GET with the id shows an empty form, the POST a pre-filled one). So the
        entry page is read once, and a local page that posts that same form is opened - the
        browser lands in the pre-filled change form. Any failure: the entry page as before."""
        import os
        import re
        import tempfile
        from html import escape
        from pathlib import Path

        from source_cache import http_get

        import przemienniki

        if "/repeaters/" not in correction.url or not przemienniki.is_trusted_url(correction.url):
            return correction.url
        try:
            page = http_get(correction.url, self.config.user_agent(), 10, self.label).decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 - fall back to the entry page itself
            print(f"przemienniki.net: change form not reachable ({exc}) - opening the entry page")
            return correction.url
        match = re.search(
            r'<form action="([^"]+)" method="post">\s*<input type="hidden" name="repeater_id" value="(\d+)"', page,
        )
        if match is None:
            return correction.url
        action, repeater_id = match.groups()
        if not przemienniki.is_trusted_url(action):
            return correction.url
        document = (
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            f"<body onload=\"document.forms[0].submit()\"><form action=\"{escape(action)}\" method=\"post\">"
            f"<input type=\"hidden\" name=\"repeater_id\" value=\"{repeater_id}\">"
            f"<noscript><button type=\"submit\">{escape(action)}</button></noscript></form></body></html>"
        )
        # A fresh, unpredictable name: a fixed one in the shared temp dir could be pre-planted.
        handle, name = tempfile.mkstemp(prefix=f"cpgen-przemienniki-{repeater_id}-", suffix=".html")
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(document)
        return Path(name).as_uri()

    def module(self) -> Any:
        import przemienniki

        return przemienniki


class HearHamSource(_SingleFileSource):
    """HearHam (worldwide, crowd-sourced), hearham.py."""

    key = "hearham"
    description = "Weltweite, offene Relaisliste von HearHam; nach den anderen Quellen gewertet."
    label = "HearHam"
    attribution = "HearHam (hearham.com)"
    url = "hearham.com"
    # After RepeaterBook: crowd-sourced like it, with less review.
    priority = {"frequency": 35, "ctcss": 35, "color_code": 35, "location": 35, "status": 35}

    def correction(self, repeater: Any) -> Correction | None:
        # HearHam's correction route is a comment on the entry (login); the page cannot be
        # pre-filled from outside, so the GUI puts the comment on the clipboard.
        record_id = repeater.sources.get("hearham")
        if not record_id:
            return None
        return Correction(
            f"https://hearham.com/repeaters/{quote(str(record_id))}/comment",
            "HearHam-Kommentar zum Eintrag (Anmeldung nötig): Text aus der Zwischenablage einfügen.",
            german=False,
        )

    def module(self) -> Any:
        import hearham

        return hearham


class IrcddbSource(_SingleFileSource):
    """ircDDB D-Star network repeater list (worldwide), ircddb.py."""

    key = "ircddb"
    listed_modes = frozenset({"D-Star"})
    description = "D-Star-Relais des ircDDB-Netzes weltweit (status.ircddb.net); kurz zuvor gehörter Verkehr zählt als online."
    label = "ircDDB"
    attribution = "ircDDB (status.ircddb.net, DL5DI)"
    url = "status.ircddb.net"
    # The list holds only what is active right now; the D-Star hint needs many samples within
    # ircddb.STALE_AFTER (30 days), else one absence would flag a repeater.
    max_cache_age_hours = 24.0
    # After HearHam: only what the gateway sysop registered, no review - but its
    # frequencies come from the live gateway configuration, so ahead of Open Repeater.
    priority = {"frequency": 38, "ctcss": 38, "color_code": 38, "location": 38, "status": 38}

    confirms_mode = "D-Star"

    def history_cache(self) -> JsonFileCache:
        return JsonFileCache(self.config.cache_dir / self.key / "seen.json", 24.0 * 365 * 100)

    def raw(self, force_refresh: bool = False) -> Any:
        """The list, and its entries folded into the seen history (ircddb.update_seen())
        whenever this download is newer than what the history holds."""
        import ircddb

        data = super().raw(force_refresh)
        history_cache = self.history_cache()
        try:
            history = history_cache.read()
        except (OSError, ValueError):
            history = {}
        if str(data.get("fetched") or "") not in (history.get("last_fetched"), ""):
            updated = ircddb.update_seen(history, data)
            updated["last_fetched"] = data.get("fetched")
            history_cache.write(updated)
            history = updated
        self._history = history
        return data

    def unconfirmed_mode(self, callsign: str, country: str) -> dict[str, Any] | None:
        import datetime

        import ircddb

        history = getattr(self, "_history", None)
        if history is None:
            self.raw()
            history = getattr(self, "_history", {})
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        last = ircddb.unconfirmed_since(history, callsign, country, now)
        if last is None:
            return None
        when = i18n.message("zuletzt {date}", date=last[:10]) if last else i18n.message("nie")
        return i18n.message(
            "D-Star bei ircDDB seit über {days} Tagen nicht gesehen ({when}) - "
            "Modus evtl. veraltet (nicht jedes D-Star-Relais ist bei ircDDB).",
            days=ircddb.STALE_AFTER.days, when=when,
        )

    def correction(self, repeater: Any) -> Correction | None:
        return Correction("", "ircDDB übernimmt die Daten aus der Gateway-Konfiguration des Sysops; "
                          "eine Korrekturstelle gibt es nicht - bitte den Sysop ansprechen.",
                          short="Nur Sysop:\nGateway-Konfiguration")

    def module(self) -> Any:
        import ircddb

        return ircddb


class OpenRepeaterSource(RepeaterSource):
    """Open Repeater (openrepeater.py) - free API key, fetched and cached per country."""

    key = "openrepeater"
    description = "Weltweite Relaisdatenbank Open Repeater; braucht einen kostenlosen API-Key (30 Abfragen pro Tag)."
    label = "Open Repeater"
    attribution = "Open Repeater (openrepeater.org), CC0"
    url = "openrepeater.org"
    needs_token = True
    per_country_cache = True
    priority = {"frequency": 40, "ctcss": 40, "color_code": 40, "location": 40, "status": 40}

    def correction(self, repeater: Any) -> Correction | None:
        # The entry page needs an id the API may not give (unverified); the listed
        # address for corrections works without one.
        return mail_correction("contributors@openrepeater.org", german=False)

    def _directory(self):
        return self.config.cache_dir / self.key

    def cache(self, country: str) -> JsonFileCache:
        import openrepeater

        code = openrepeater.country_code(country)
        # A daily quota (30 requests per key): after a refusal (HTTP 429) a retry the same day
        # is refused too and only uses up the next day's requests - wait a day.
        return JsonFileCache(
            self._directory() / f"{code}.json", self.config.max_cache_age_hours,
            retry_after_failure_s=openrepeater.RETRY_AFTER_FAILURE_S,
        )

    def fetch(self, country: str, force_refresh: bool = False) -> SourceFetch:
        import openrepeater

        if not self.has_token():
            return SourceFetch([])  # optional source, like repeatermap.de without a token
        country = repeaters_module.normalize_country(country)
        data = self.cache(country).get(lambda: openrepeater.download(self.config, country), force_refresh)
        return SourceFetch(openrepeater.to_repeaters(data, country))

    def cached_countries(self) -> list[str]:
        return sorted(repeaters_module.normalize_country(path.stem) for path in self._directory().glob("*.json"))

    def cache_status(self, country: str | None = None) -> dict[str, Any]:
        if country is None:
            raise ValueError(f"{self.label}: country is required for a per-country cache")
        return self.cache(country).status()

    def cache_mtime(self, country: str) -> float | None:
        return self.cache(country).mtime()

    def invalidate(self, countries: list[str] | None = None) -> int:
        targets = countries if countries is not None else self.cached_countries()
        return sum(1 for country in targets if self.cache(country).invalidate())

    def refresh(self, countries: list[str] | None = None) -> list[str]:
        targets = countries if countries is not None else self.cached_countries()
        for country in targets:
            self.fetch(country, force_refresh=True)
        return targets

    def check_connectivity(self) -> tuple[str, Any]:
        if not self.has_token():
            return "skipped", i18n.message("kein API-Key konfiguriert (Open Repeater wird übersprungen)")
        try:
            found = self.fetch("Germany", force_refresh=True).repeaters
        except SourceFetchError as exc:
            return "error", str(exc)
        return "ok", i18n.message("{count} Relais geladen", count=len(found))


def _converted(records, convert, country: str) -> list[Any]:
    """Converted records; a single malformed one is skipped with a warning, not fatal."""
    import warnings

    repeaters = []
    skipped = 0
    for record in records:
        try:
            repeater = convert(record)
        except repeaters_module._MALFORMED_DATA_ERRORS:
            skipped += 1
            continue
        if repeater is not None:
            repeater.country = country
            repeaters.append(repeater)
    if skipped:
        warnings.warn(f"{skipped} malformed record(s) for {country!r} skipped.")
    return repeaters


# Display order (comparison tab, cache dialog, connectivity check); each entry also names
# the CpgenConfig method building its config.
SOURCE_CLASSES: list[tuple[type[RepeaterSource], str]] = [
    (RadioidSource, "brandmeister_config"),
    (BrandmeisterSource, "brandmeister_config"),
    (RepeaterBookSource, "repeaterbook_config"),
    (RepeaterMapSource, "repeatermap_config"),
    (OevsvSource, "source_config"),
    (UskaSource, "source_config"),
    (Dl3elSource, "source_config"),
    (Df6axSource, "source_config"),
    (EchoLinkSource, "source_config"),
    (FmFunknetzSource, "source_config"),
    (SralSource, "source_config"),
    (UkRepeaterSource, "source_config"),
    (PrzemiennikiSource, "source_config"),
    (HearHamSource, "source_config"),
    (IrcddbSource, "source_config"),
    (OpenRepeaterSource, "openrepeater_config"),
]


def build_sources(cpgen_config: Any, include_disabled: bool = False) -> list[RepeaterSource]:
    """Every registered source with its config from `cpgen_config` - only the enabled ones
    ("repeater_sources:" in the config) unless `include_disabled`."""
    return [
        source_class(source_class.make_config(cpgen_config, config_method))
        for source_class, config_method in SOURCE_CLASSES
        if include_disabled or cpgen_config.repeater_source_is_enabled(source_class.key)
    ]


def unattended_sources(sources: list[RepeaterSource]) -> list[RepeaterSource]:
    """`sources` for the background precalculation - see RepeaterSource.unattended()."""
    return [source.unattended() for source in sources]


SOURCES_FILENAME = "SOURCES.txt"


def used_source_keys(items: Any) -> set[str]:
    """Keys of the sources behind `items`: repeaters (repeaters.Repeater), channels
    carrying one (codeplug.GeneratedChannel) or comparison records - anything with a
    `sources` dict, directly or on `.repeater`."""
    used: set[str] = set()
    for item in items:
        sources = getattr(item, "sources", None)
        if sources is None:
            sources = getattr(getattr(item, "repeater", None), "sources", None)
        used.update(str(key) for key in (sources or {}))
    return used


def used_attributions(keys: Any) -> list[tuple[str, str]]:
    """(attribution text, url) of the sources in `keys`, in registry order - what every
    view and file showing their data names (owner: "alle Quellen kennzeichnen", only those
    whose data is really there)."""
    wanted = set(keys)
    return [
        (source_class.attribution, source_class.url)
        for source_class, _method in SOURCE_CLASSES
        if source_class.key in wanted and source_class.attribution
    ]


def sources_text(channels: Any) -> str:
    """SOURCES.txt for a generated codeplug: the attribution of every source that
    contributed at least one of `channels` (codeplug.GeneratedChannel). ÖVSV's CC BY 4.0
    requires naming the source wherever its data is passed on - a codeplug file is."""
    used = used_source_keys(channels)
    lines = [f"- {attribution} - https://{url}" for attribution, url in used_attributions(used)]
    if not lines:
        return ""
    text = (
        "Relaisdaten in diesem Codeplug stammen von / Repeater data in this codeplug comes from:\n"
        + "\n".join(lines) + "\n"
    )
    if "repeaterbook" in used:
        text += "\n" + PERSONAL_USE_NOTICE + "\n"
    return text


# RepeaterBook's data-use policy forbids redistribution and offline bundling without its
# written permission, so a codeplug that contains its data is for its builder only.
PERSONAL_USE_NOTICE = (
    "Dieser Codeplug enthält RepeaterBook-Daten: nur zur persönlichen Nutzung, nicht weitergeben.\n"
    "This codeplug contains RepeaterBook data: for personal use only, do not pass it on."
)


def record_links(repeater: Any) -> list[tuple[str, str]]:
    """(source label, web page) for every registry source behind `repeater` - the viewer's
    "Quellen" column. Reuses each source's verified correction route (DECISIONS #431) when
    it is a web page - for most that is the record's own entry - else the source's
    homepage; never a guessed per-record URL. Mail-only routes fall back to the homepage."""
    classes = {source_class.key: source_class for source_class, _method in SOURCE_CLASSES}
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key in getattr(repeater, "sources", None) or {}:
        owner = str(key)
        source_class = classes.get(owner)
        if source_class is None or owner in seen:
            continue
        seen.add(owner)
        correction = source_class(None).correction(repeater)
        if correction is not None and correction.url.startswith(("https://", "http://")):
            links.append((source_class.label, correction.url))
        elif source_class.url:
            links.append((source_class.label, f"https://{source_class.url}"))
    return links


def attributions() -> list[tuple[str, str]]:
    """(attribution text, url) of every source that declares one."""
    return [
        (source_class.attribution, source_class.url)
        for source_class, _method in SOURCE_CLASSES if source_class.attribution
    ]


def source_labels() -> dict[str, str]:
    return {source_class.key: source_class.label for source_class, _method in SOURCE_CLASSES}
