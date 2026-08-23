"""Central cpgen-config.yaml configuration, read from the user's home directory."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CONFIG_FILENAME = "cpgen-config.yaml"
USER_CONFIG_PATH = Path.home() / ".config" / "cpgen" / CONFIG_FILENAME

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "cpgen"
DEFAULT_MAX_CACHE_AGE_DAYS = 90
DEFAULT_REQUEST_TIMEOUT = 30.0

_cache_bootstrapped_from: set[Path] = set()


def bootstrap_cache_from_bundle(cache_dir: Path) -> None:
    """If `cache_dir` doesn't exist yet or is completely empty, and this process is a
    PyInstaller-frozen portable build (see build_portable.py) shipping a pre-seeded
    "cache/" folder next to the executable, copy that seed data in before any live API
    client (brandmeister.py/repeaterbook.py/radioid.py/geoapi_world.py) ever touches
    `cache_dir` - so a portable install starts out with whatever repeater/talkgroup/
    geocoding data the machine it was built on already had cached, rather than needing a
    full live fetch (slow, and RepeaterBook rate-limits it) the very first time each data
    source is used elsewhere. A no-op for a normal `python config_gui.py`/`python
    cpgen.py` run (sys.frozen is only ever set by PyInstaller), when there's no bundled
    "cache/" folder to copy from, or when `cache_dir` already has real content - an
    existing install's own cache is never touched or overwritten. Runs at most once per
    `cache_dir` per process (see _cache_bootstrapped_from) - CpgenConfig.from_dict() calls
    this on every load, including several times per GUI session, and repeatedly
    re-checking an already-populated real cache dir on every one of those would be pure
    overhead."""
    if cache_dir in _cache_bootstrapped_from:
        return
    _cache_bootstrapped_from.add(cache_dir)
    if not getattr(sys, "frozen", False):
        return
    if cache_dir.exists() and any(cache_dir.iterdir()):
        return
    bundled_cache = Path(sys.executable).parent / "cache"
    if not bundled_cache.is_dir():
        return
    shutil.copytree(bundled_cache, cache_dir, dirs_exist_ok=True)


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
    repeatermap_api_token: str = ""
    radioid_api_token: str = ""
    geoapi_world_api_key: str = ""
    anytone_settings: dict[str, Any] = field(default_factory=dict)
    opengd77_settings: dict[str, Any] = field(default_factory=dict)
    zone_settings: dict[str, Any] = field(default_factory=dict)
    contact_definitions: list[Any] = field(default_factory=list)
    talkgroup_definitions: list[Any] = field(default_factory=list)
    default_talkgroup: Any = None
    codeplug_definitions: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls) -> "CpgenConfig":
        """Load cpgen-config.yaml from USER_CONFIG_PATH (missing file -> every field's own
        default, same as an empty config)."""
        return cls.from_dict(_read_yaml(USER_CONFIG_PATH))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CpgenConfig":
        repeaterbook = data.get("repeaterbook") or {}
        repeatermap = data.get("repeatermap") or {}
        radioid = data.get("radioid") or {}
        geoapi_world = data.get("geoapi_world") or {}
        cache_dir = Path(data["cache_dir"]).expanduser() if "cache_dir" in data else DEFAULT_CACHE_DIR
        bootstrap_cache_from_bundle(cache_dir)
        return cls(
            callsign=data.get("callsign", ""),
            contact_email=data.get("contact_email", ""),
            cache_dir=cache_dir,
            max_cache_age_days=data.get("max_cache_age_days", DEFAULT_MAX_CACHE_AGE_DAYS),
            request_timeout=data.get("request_timeout", DEFAULT_REQUEST_TIMEOUT),
            repeaterbook_api_token=repeaterbook.get("api_token", ""),
            repeaterbook_user_agent=repeaterbook.get("user_agent", ""),
            repeatermap_api_token=repeatermap.get("api_token", ""),
            radioid_api_token=radioid.get("api_token", ""),
            geoapi_world_api_key=geoapi_world.get("api_key", ""),
            anytone_settings=dict(data.get("anytone") or {}),
            opengd77_settings=dict(data.get("opengd77") or {}),
            zone_settings=dict(data.get("zones") or {}),
            contact_definitions=list(data.get("contacts") or []),
            talkgroup_definitions=list(data.get("talkgroups") or []),
            default_talkgroup=data.get("default_talkgroup"),
            codeplug_definitions=list(data.get("codeplugs") or []),
        )

    def repeatermap_config(self):
        from repeatermapde import RepeaterMapConfig

        return RepeaterMapConfig(
            callsign=self.callsign,
            contact_email=self.contact_email,
            api_token=self.repeatermap_api_token,
            cache_dir=self.cache_dir / "repeatermap",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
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

    def geoapi_world_config(self):
        from geoapi_world import GeoApiWorldConfig

        return GeoApiWorldConfig(
            api_key=self.geoapi_world_api_key,
            cache_dir=self.cache_dir / "geoapiworld",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def first_codeplug_config(self):
        """Return the single backend codeplug config (the first one, if several are defined)."""
        return self.codeplugs()[0][1]

    # Fields that belong to the device-agnostic Codeplug, never to a manufacturer's own config.
    # These are deliberately per-codeplug-entry only - never sourced from a shared settings block.
    _CODEPLUG_FIELDS = (
        "callsign", "device_id", "manufacturer",
        "aprs_ssid", "aprs_symbol_table", "aprs_symbol_code", "aprs_talkgroups",
        "dmr_id",
    )

    # Maps Codeplug.manufacturer to (its config class, the shared-settings CpgenConfig attribute
    # its "codeplugs:" entries layer onto - e.g. "anytone" entries onto self.anytone_settings).
    def _manufacturer_backend(self, manufacturer: str):
        if manufacturer == "Anytone":
            from anytone import AnytoneConfig

            return AnytoneConfig, self.anytone_settings
        if manufacturer == "OpenGD77":
            from opengd77 import OpenGD77Config

            return OpenGD77Config, self.opengd77_settings
        return None, None

    def codeplugs(self):
        """Return (output_path_or_None, backend_config_or_None, Codeplug) for every "codeplugs:" entry.

        Each entry's fields (all but "output") are split by name: "callsign", "device_id",
        "manufacturer", "aprs_ssid", "aprs_symbol_table", "aprs_symbol_code",
        "aprs_talkgroups" and "dmr_id" become the Codeplug - taken only from that entry
        itself, with no shared default across codeplugs, since a codeplug's identity and
        APRS/DMR-ID setup are specific to the operator/device it's built for. "callsign"/
        "device_id" are deliberately NOT inherited from this CpgenConfig's own (API-auth)
        callsign either, so each entry must set them explicitly - a missing one surfaces as
        an error once the codeplug is built.

        "manufacturer" (default "Anytone") selects both which builder class cpgen.py uses and
        which shared settings block ("anytone:" or "opengd77:") the entry's remaining fields
        layer onto to become that manufacturer's own config object. For an unrecognized
        manufacturer, that config object is None instead of raising - validated by cpgen.py, not
        here, so one bad entry doesn't abort loading every other codeplug. With no "codeplugs:"
        list, a lone top-level "anytone:" block is treated as a single Anytone definition (with
        no Codeplug fields set, so it will fail that same validation).

        An entry's own "zones:" sub-block (Codeplug.generate_zones()'s countries/bands/modes/
        networks/split_zones_by/geo_zones/hotspot_zones) deep-merges onto the global "zones:"
        block (self.zone_settings) to become that Codeplug's zone_filters - the same
        override-a-shared-default pattern as "anytone:"/"opengd77:", just scoped to zone
        generation instead of the device config. Note "geo_zones"/"hotspot_zones" are lists,
        and _deep_merge only merges nested dicts - a codeplug's own list entirely replaces
        the global one rather than appending to it, same as any other non-dict value would.
        "hotspot_zones"' callsigns are additionally looked up live against BrandMeister
        before generate_zones() is even called - see cpgen.py's main(). If neither the
        global nor this entry's own "zones:" sets "hotspot_zones", it defaults to a single
        "My Hotspots" entry for the codeplug's own callsign.

        An entry's own "contacts:" list (if present) replaces the global "contacts:" list
        (self.contact_definitions) entirely to become that Codeplug's `contacts` - same
        replace-not-merge behavior as "geo_zones"/"hotspot_zones", since it's a list too.
        Each entry is either a plain callsign string or a {"dmr_id"/"callsign", "name"}
        dict - resolved into Codeplug.resolved_contacts by cpgen.py before generate_zones().

        An entry's own "talkgroups:" list (if present) replaces the global "talkgroups:"
        list (self.talkgroup_definitions) entirely to become that Codeplug's `talkgroups` -
        same replace-not-merge behavior as "contacts". Each entry is a talkgroup ID, pinned
        at the very start of the generated talkgroup list (see anytone.py's DMRTalkGroups.CSV) -
        resolved into Codeplug.resolved_talkgroups by cpgen.py before generate_zones().

        An entry's own "default_talkgroup" (if present, i.e. not None) overrides the global
        "default_talkgroup" (self.default_talkgroup) to become that Codeplug's
        `default_talkgroup` - a talkgroup ID or name every digital channel's Channel.CSV
        "Contact/Talk Group" ends up set to, resolved into Codeplug.resolved_default_talkgroup
        by cpgen.py before generate_zones(). Unset (the default) leaves the manufacturer's own
        built-in default contact in place (e.g. AnyTone's "XLX"/7).
        """
        from codeplug import Codeplug

        definitions = self.codeplug_definitions or ([{}] if self.anytone_settings else [])

        codeplugs = []
        for entry in definitions:
            raw = {key: value for key, value in entry.items() if key != "output"}
            zone_overrides = raw.pop("zones", None) or {}
            contacts_override = raw.pop("contacts", None)
            talkgroups_override = raw.pop("talkgroups", None)
            default_talkgroup_override = raw.pop("default_talkgroup", None)
            codeplug_fields = {key: value for key, value in raw.items() if key in self._CODEPLUG_FIELDS}
            backend_overrides = {key: value for key, value in raw.items() if key not in self._CODEPLUG_FIELDS}

            aprs_talkgroups = codeplug_fields.get("aprs_talkgroups")
            if aprs_talkgroups is not None and not isinstance(aprs_talkgroups, dict):
                if not aprs_talkgroups:
                    # "aprs_talkgroups: []" is an easy typo for an empty mapping - both
                    # mean "no network has a mapped talkgroup", so treat them the same
                    # rather than crashing deep inside anytone.py's own .get() call on it.
                    codeplug_fields["aprs_talkgroups"] = {}
                else:
                    label = f"{codeplug_fields.get('callsign') or '?'}-{codeplug_fields.get('device_id') or '?'}"
                    raise CpgenConfigError(
                        f"codeplug {label}: 'aprs_talkgroups' must be a mapping of network name to talkgroup ID "
                        f"(e.g. {{BrandMeister: 262999}}), got {aprs_talkgroups!r}."
                    )

            codeplug_fields.setdefault("callsign", "")
            codeplug_fields.setdefault("device_id", "")
            codeplug_fields.setdefault("manufacturer", "Anytone")
            codeplug_fields["zone_filters"] = _deep_merge(self.zone_settings, zone_overrides)
            codeplug_fields["contacts"] = contacts_override if contacts_override is not None else list(
                self.contact_definitions
            )
            codeplug_fields["talkgroups"] = talkgroups_override if talkgroups_override is not None else list(
                self.talkgroup_definitions
            )
            codeplug_fields["default_talkgroup"] = (
                default_talkgroup_override if default_talkgroup_override is not None else self.default_talkgroup
            )
            codeplug = Codeplug(**codeplug_fields)
            if not codeplug.zone_filters.get("hotspot_zones"):
                # No "hotspot_zones:" configured (globally or for this entry) - default to
                # a "My Hotspots" zone for the codeplug's own callsign, so a personal
                # hotspot shows up automatically without needing to be spelled out.
                codeplug.zone_filters["hotspot_zones"] = [{"name": "My Hotspots", "callsigns": [codeplug.callsign]}]

            config_class, shared_settings = self._manufacturer_backend(codeplug.manufacturer)
            if config_class is None:
                codeplugs.append((entry.get("output"), None, codeplug))
                continue

            backend_merged = _deep_merge(shared_settings, backend_overrides)
            backend_merged.setdefault("model", "")
            backend_merged["callsign"] = codeplug.callsign
            backend_merged["device_id"] = codeplug.device_id

            codeplugs.append((entry.get("output"), config_class(**backend_merged), codeplug))
        return codeplugs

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
