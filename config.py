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
    # Manufacturer-independent defaults - AnytoneConfig/OpenGD77Config's own
    # default_contact_id/aprs_digipeater_path/aprs_comment fields (both dataclasses declare
    # them; see codeplugs() below for how this layers under a manufacturer's own "anytone:"/
    # "opengd77:" block). A codeplug's own "generic:" override deep-merges onto this exactly
    # like "zones:" does onto zone_settings.
    generic_settings: dict[str, Any] = field(default_factory=dict)
    zone_settings: dict[str, Any] = field(default_factory=dict)
    # Global default for which DMR talkgroup each network's (or, overriding that, each
    # specific repeater's) synthetic APRS-via-DMR channel uses - see codeplugs()'s own
    # docstring for the merge-with-a-codeplug's-own-override lifecycle, same pattern as
    # zone_settings above.
    aprs_talkgroups_settings: dict[str, Any] = field(default_factory=dict)
    contact_definitions: list[Any] = field(default_factory=list)
    talkgroup_definitions: list[Any] = field(default_factory=list)
    default_talkgroup: Any = None
    # Raw "manual_channels:" entries - see manual_channels.py, validated lazily by
    # manual_channels_config() (ManualChannelSpec.from_dict() per entry) rather than here,
    # same as contact_definitions/talkgroup_definitions above.
    manual_channel_definitions: list[dict[str, Any]] = field(default_factory=list)
    codeplug_definitions: list[dict[str, Any]] = field(default_factory=list)
    # config_gui.py's own "Expert-Modus" checkbox (GeneralTab) - defaults True so an
    # existing config saved before this field existed keeps behaving exactly as before.
    # False makes cpgen.main() build every codeplug as if none of its own per-codeplug
    # overrides existed (see codeplugs()'s own ignore_overrides) - both for the GUI's
    # "Codeplugs generieren" action and for a plain CLI run of this same config file, so
    # the setting means the same thing either way it's used.
    expert_mode: bool = True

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
            generic_settings=dict(data.get("generic") or {}),
            zone_settings=dict(data.get("zones") or {}),
            aprs_talkgroups_settings=_normalize_aprs_talkgroups(data.get("aprs_talkgroups")),
            contact_definitions=list(data.get("contacts") or []),
            talkgroup_definitions=list(data.get("talkgroups") or []),
            default_talkgroup=data.get("default_talkgroup"),
            manual_channel_definitions=list(data.get("manual_channels") or []),
            codeplug_definitions=list(data.get("codeplugs") or []),
            expert_mode=bool(data.get("expert_mode", True)),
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

    def manual_channels_config(self):
        from manual_channels import ManualChannelsConfig

        return ManualChannelsConfig.from_list(self.manual_channel_definitions)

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
        return self.codeplugs()[0][0]

    # Fields that belong to the device-agnostic Codeplug, never to a manufacturer's own config.
    # These are deliberately per-codeplug-entry only - never sourced from a shared settings block.
    # "aprs_talkgroups" is deliberately NOT here - see codeplugs()'s own handling of it,
    # merged with the global "aprs_talkgroups:" block the same way "zones:" is.
    _CODEPLUG_FIELDS = (
        "callsign", "device_id", "manufacturer",
        "aprs_ssid", "aprs_symbol_table", "aprs_symbol_code",
        "dmr_id",
    )

    # The fields codeplugs()'s own `ignore_overrides` strips from a codeplug's own
    # backend_overrides - OpenGD77BackendSettingsEditor's own toggleable "Eigene
    # OpenGD77-Einstellungen" field (config_gui.py), the one genuinely presented as an
    # optional override of the shared "opengd77:" block. Deliberately does NOT include
    # "model" (or "callsign"/"device_id", though those get set explicitly afterward
    # regardless) - the GUI always shows "Modell" as a plain per-codeplug identity field
    # outside any OverridableSection, never as part of the toggleable override section, even
    # though at this raw-YAML level it ends up bucketed into backend_overrides the same way
    # (anything not in _CODEPLUG_FIELDS is). default_contact_id/aprs_digipeater_path/
    # aprs_comment used to live here (as AnyTone-only fields) - see the "generic:"
    # handling below instead, which has its own ignore_overrides reset.
    _BACKEND_OVERRIDE_FIELDS = frozenset({
        "include_gps_columns",  # OpenGD77
    })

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

    def codeplugs(self, ignore_overrides: bool = False):
        """Return (backend_config_or_None, Codeplug) for every "codeplugs:" entry.

        `ignore_overrides` (default False): when True, every entry's own "zones:"/
        "contacts:"/"talkgroups:"/"aprs_talkgroups:"/"default_talkgroup:" and its own
        AnyTone-/OpenGD77-specific override fields (_BACKEND_OVERRIDE_FIELDS - not "model",
        which stays; see that constant's own docstring) are skipped entirely - every
        codeplug is built as if only the global defaults existed, even if the config file
        itself still has local overrides for it. Only ever passed by cpgen.py's own
        GenerationWorker when the GUI's "Expert-Modus" is off - never by the plain CLI or by
        anything that also writes this config back out, since it would otherwise look like
        every override had silently disappeared. Per-codeplug identity fields (callsign, device_id, manufacturer,
        aprs_ssid/aprs_symbol_table/aprs_symbol_code, dmr_id) are unaffected either way -
        they're not overrides of anything global, they're what makes each entry its own
        codeplug in the first place.

        Each entry's fields are split by name: "callsign", "device_id", "manufacturer",
        "aprs_ssid", "aprs_symbol_table", "aprs_symbol_code" and "dmr_id" become the
        Codeplug - taken only from that entry itself, with no shared default
        across codeplugs, since a codeplug's identity and APRS/DMR-ID setup are specific to
        the operator/device it's built for. "callsign"/"device_id" are deliberately NOT
        inherited from this CpgenConfig's own (API-auth) callsign either, so each entry
        must set them explicitly - a missing one surfaces as an error once the codeplug is
        built.

        An entry's own "aprs_talkgroups:" (if present) deep-merges onto the global
        "aprs_talkgroups:" block (self.aprs_talkgroups_settings) - same override-a-shared-
        default pattern as "zones:" - to become that Codeplug's aprs_network_talkgroups/
        aprs_repeater_talkgroups. Shape: {networks: {<network name>: <talkgroup id>},
        repeaters: {<repeater callsign>: <talkgroup id or null>}}. "networks" is the
        default every repeater on that network uses for its network-wide synthetic
        APRS-via-DMR channel (see anytone._aprs_channels()); "repeaters" overrides that for
        one specific repeater if it's the one anytone.py ends up using as a given network's
        APRS channel host - an explicit null there means "no digital APRS for this
        repeater" even if the network itself has a talkgroup configured, distinct from the
        callsign simply not being a key at all (which means "inherit the network's own
        setting"). The older, flat "aprs_talkgroups: {<network>: <id>}" shape (every
        codeplug's own field before this became a global-default-plus-override block) is
        still accepted and migrated to {networks: <that same mapping>} - see
        _normalize_aprs_talkgroups().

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
        generation instead of the device config. In particular, a local ``ov_zone: false``
        explicitly disables a global ``ov_zone: true``. Note "geo_zones"/"hotspot_zones" are lists,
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

        An entry's own "generic:" sub-block (if present) deep-merges onto the global
        "generic:" block (self.generic_settings) - same override-a-shared-default pattern as
        "zones:"/"anytone:"/"opengd77:". Holds manufacturer-independent defaults
        (default_contact_id/aprs_digipeater_path/aprs_comment - both AnytoneConfig and
        OpenGD77Config declare these same field names) that layer UNDER the manufacturer's
        own "anytone:"/"opengd77:" block below, so a manufacturer-specific value (unusual,
        but not forbidden) still wins over the generic default on a name collision.
        """
        from codeplug import Codeplug

        definitions = self.codeplug_definitions or ([{}] if self.anytone_settings else [])

        codeplugs = []
        for entry in definitions:
            raw = dict(entry)
            zone_overrides = raw.pop("zones", None) or {}
            aprs_talkgroups_override = _normalize_aprs_talkgroups(raw.pop("aprs_talkgroups", None))
            contacts_override = raw.pop("contacts", None)
            talkgroups_override = raw.pop("talkgroups", None)
            default_talkgroup_override = raw.pop("default_talkgroup", None)
            generic_override = raw.pop("generic", None) or {}
            codeplug_fields = {key: value for key, value in raw.items() if key in self._CODEPLUG_FIELDS}
            backend_overrides = {key: value for key, value in raw.items() if key not in self._CODEPLUG_FIELDS}

            if ignore_overrides:
                zone_overrides = {}
                aprs_talkgroups_override = {}
                contacts_override = None
                talkgroups_override = None
                default_talkgroup_override = None
                generic_override = {}
                backend_overrides = {
                    key: value for key, value in backend_overrides.items()
                    if key not in self._BACKEND_OVERRIDE_FIELDS
                }

            label = f"{codeplug_fields.get('callsign') or '?'}-{codeplug_fields.get('device_id') or '?'}"
            merged_aprs_talkgroups = _deep_merge(
                _normalize_aprs_talkgroups(self.aprs_talkgroups_settings), aprs_talkgroups_override
            )
            for sub_key in ("networks", "repeaters"):
                sub_value = merged_aprs_talkgroups.get(sub_key)
                if sub_value is not None and not isinstance(sub_value, dict):
                    raise CpgenConfigError(
                        f"codeplug {label}: 'aprs_talkgroups: {sub_key}:' must be a mapping "
                        f"(e.g. {{BrandMeister: 262999}}), got {sub_value!r}."
                    )
            codeplug_fields["aprs_network_talkgroups"] = merged_aprs_talkgroups.get("networks") or {}
            codeplug_fields["aprs_repeater_talkgroups"] = merged_aprs_talkgroups.get("repeaters") or {}

            codeplug_fields.setdefault("callsign", "")
            codeplug_fields.setdefault("device_id", "")
            codeplug_fields.setdefault("manufacturer", "Anytone")
            codeplug_fields["zone_filters"] = _deep_merge(self.zone_settings, zone_overrides)
            # "ov_scan_list" (the OV zone's own manual scan-list toggle) was removed - a geo-
            # zone's own membership now decides scan lists automatically (see codeplug.py's
            # _determine_geo_zone_scan_lists()), and the OV zone itself is never one. Dropped
            # here (rather than left for generate_zones() to reject) so an old saved config
            # that still has it under "zones:" keeps working instead of raising a
            # TypeError - zone_filters is passed straight through as **kwargs.
            codeplug_fields["zone_filters"].pop("ov_scan_list", None)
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
                codeplugs.append((None, codeplug))
                continue

            resolved_generic = _deep_merge(self.generic_settings, generic_override)
            backend_merged = {**resolved_generic, **_deep_merge(shared_settings, backend_overrides)}
            backend_merged.setdefault("model", "")
            backend_merged["callsign"] = codeplug.callsign
            backend_merged["device_id"] = codeplug.device_id

            codeplugs.append((config_class(**backend_merged), codeplug))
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


def load_raw_config() -> dict[str, Any]:
    """The raw, unparsed cpgen-config.yaml tree (a plain nested dict, exactly what
    config_gui.py's own load_yaml() reads for editing) - unlike CpgenConfig.load(), this
    keeps the full "codeplugs:"/"zones:" structure intact rather than resolving it into
    typed fields, so a caller can locate and edit one specific entry (see
    cpgen._write_back_geo_zone_radius()) and write the whole tree back unchanged
    otherwise."""
    return _read_yaml(USER_CONFIG_PATH)


def save_raw_config(data: dict[str, Any]) -> None:
    """Writes `data` back to cpgen-config.yaml, first backing up whatever was there as
    "cpgen-config.yaml.bak" (overwriting a previous backup - only the most recent pre-
    change version is kept) - PyYAML's own load/dump round-trip doesn't preserve comments
    or formatting (see config_gui.py's own module docstring for the same, longer-standing
    tradeoff there), so this is the only safety net against losing them, not a full undo
    history."""
    path = USER_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup_path = path.with_name(path.name + ".bak")
        shutil.copyfile(path, backup_path)
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)


def _normalize_aprs_talkgroups(value: Any) -> dict[str, Any]:
    """Accepts the current "aprs_talkgroups: {networks: {...}, repeaters: {...}}" shape
    as-is, and migrates the older flat "aprs_talkgroups: {<network>: <id>, ...}" shape
    (every codeplug's own field before it became a global-default-plus-override block,
    like "zones:") into {"networks": <that same dict>} - so an existing config's per-
    codeplug mapping keeps meaning exactly what it always did, network name to talkgroup
    ID, rather than being silently reinterpreted as repeater callsigns. Distinguished by
    key: only "networks"/"repeaters" (or nothing at all) means it's already the new
    shape; any other key present means it's the old flat shape."""
    if not value:
        # "aprs_talkgroups: []" is an easy typo for an empty mapping - both mean "no
        # network/repeater has a configured talkgroup", so treat them the same rather
        # than raising over it.
        return {}
    if not isinstance(value, dict):
        raise CpgenConfigError(
            "'aprs_talkgroups:' must be a mapping - either {networks: {...}, repeaters: {...}} "
            "or, for backward compatibility, a flat {<network>: <id>} mapping, got "
            f"{value!r}."
        )
    if set(value) <= {"networks", "repeaters"}:
        return dict(value)
    return {"networks": dict(value)}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged
