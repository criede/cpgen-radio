"""Central cpgen-config.yaml configuration, read from the user's home directory."""

from __future__ import annotations

import os
import platform
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

import secret_store

CONFIG_FILENAME = "cpgen-config.yaml"
USER_CONFIG_PATH = Path.home() / ".config" / "cpgen" / CONFIG_FILENAME

# config_gui.py's own "Zuletzt geöffnet" recent-files list - GUI bookkeeping, not part of
# cpgen-config.yaml itself (see MainWindow._ensure_settings_loaded()/_add_recent_file()).
# The "Allgemein" tab (callsign/tokens/cache_dir/output_dir/expert_mode/...) is NOT in this
# file - it saves together with whichever cpgen-config.yaml is open, like every other tab
# (see config_gui.py's collect()/_populate()), so a shared/portable config file always
# carries its own complete settings with it. Kept right next to USER_CONFIG_PATH rather than
# a separately-resolved OS-specific location - it already varies by OS exactly as much as
# USER_CONFIG_PATH itself does (both start from Path.home()), and putting it anywhere else
# would just be a second, inconsistent path-resolution scheme for no real benefit.
SETTINGS_FILENAME = "cpgen-settings.yaml"
USER_SETTINGS_PATH = USER_CONFIG_PATH.parent / SETTINGS_FILENAME


def _default_cache_dir() -> Path:
    """OS-appropriate default for cache_dir - unlike USER_CONFIG_PATH/USER_SETTINGS_PATH
    (deliberately the same ~/.config/cpgen-shaped path on every OS, for simplicity), the
    cache itself is large, disposable, and squarely "app cache" in the sense every OS
    already has its own idiomatic location for: %APPDATA% on Windows (there's no separate
    %LOCALAPPDATA%-vs-roaming distinction worth making for a few hundred MB of repeater/
    talkgroup/geocoding JSON), ~/Library/Caches on macOS, and the existing ~/.cache/cpgen
    (the XDG cache convention) everywhere else."""
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "cpgen" / "cache"
    if system == "Darwin":
        return Path.home() / "Library" / "Caches" / "cpgen"
    return Path.home() / ".cache" / "cpgen"


DEFAULT_CACHE_DIR = _default_cache_dir()
DEFAULT_OUTPUT_DIR = Path.home() / "Documents" / "cpgen-Radio"
DEFAULT_MAX_CACHE_AGE_DAYS = 30
# Owner: not adjustable below two weeks, to spare the sources (DECISIONS #704).
MIN_MAX_CACHE_AGE_DAYS = 14
DEFAULT_REQUEST_TIMEOUT = 30.0


def cache_age_days(value: Any) -> int:
    """"max_cache_age_days" as configured: the default when missing, never below the minimum."""
    return DEFAULT_MAX_CACHE_AGE_DAYS if value is None else max(MIN_MAX_CACHE_AGE_DAYS, int(value))


# The one file build_portable.py's own --add-data bundles next to the frozen executable,
# holding just the GitHub release tag (e.g. "v0.0.9") that CI built this exact package
# from - see _detect_app_version()'s own docstring for why this exists at all (there's no
# other way to know the version once packaged - see AGENTS.md's "Versioning and releases":
# the git tag itself is the only version record, and a frozen build has no .git directory).
VERSION_FILENAME = "_version.txt"

def _detect_app_version() -> str:
    """The running app's own version - "vX.Y.Z" from whichever GitHub release tag this
    exact code is (or was built from), used as the default User-Agent identifier for
    every live API client (see *_config()'s own user_agent()) - a client that
    self-identifies which cpgen version is making the request. Two sources, in order:

    1. A frozen build (see build_portable.py's own sys.frozen check): reads
       VERSION_FILENAME, written next to the executable at build
       time from the CPGEN_VERSION environment variable release.yml sets from the pushed
       tag - there's no .git directory to ask once packaged.
    2. A normal source checkout (`python config_gui.py`/`python cpgen.py`): asks git
       directly (`git describe --tags`, run from this file's own directory) - reports
       whatever tag (or "<tag>-<n>-g<hash>" if commits happened since) is actually checked
       out, so a development build never silently claims to be an official release.

    Falls back to "0.0.0-dev" if neither resolves (a shallow clone with no tags, git not
    installed, or a frozen build missing its own version file) - this is only ever used
    for a courtesy User-Agent string, never anything load-bearing, so it deliberately
    never raises."""
    if getattr(sys, "frozen", False):
        version_path = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / VERSION_FILENAME
        if version_path.is_file():
            text = version_path.read_text(encoding="utf-8").strip()
            if text:
                return text
        return "0.0.0-dev"

    import subprocess

    from radiohorizon_worker import child_process_flags

    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True, text=True, timeout=5,
            creationflags=child_process_flags(),
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "0.0.0-dev"


APP_VERSION = _detect_app_version()

# Fixed User-Agent cpgen sends to every live API it talks to (repeaterbook.com/
# repeatermap.de/radioid.net/geoapi.world/BrandMeister/Copernicus DEM on AWS) by default,
# unless overridden (CpgenConfig.user_agent_override, "Allgemein" tab, Expert-Modus only -
# see default_user_agent()). A link to the project itself (so an API operator can see
# what's making the request and why) plus a fixed maintainer contact - deliberately NOT
# each individual installation's own callsign or email (nothing about who's running THIS
# copy of cpgen belongs in a value every installation sends identically), and deliberately
# a single hardcoded literal rather than composed from APP_VERSION - a fixed, predictable
# string an API operator can recognize is simpler to reason about (and to allowlist) than
# one that changes on every tagged release.
DEFAULT_USER_AGENT = "cpgen-radio/1.0 (https://github.com/criede/cpgen-radio;db9cr@darc.de)"


def default_user_agent() -> str:
    """The User-Agent every live API client sends by default - see DEFAULT_USER_AGENT's own
    docstring. Each of the six data-source modules' own user_agent() calls this unless
    CpgenConfig.user_agent_override is set."""
    return DEFAULT_USER_AGENT


# Header-name fragments whose values are credentials. Matched case-insensitively.
_SECRET_HEADER_MARKERS = ("token", "authorization", "key", "secret", "cookie")


def headers_for_log(headers: dict[str, str]) -> dict[str, str]:
    """`headers` with every credential masked to its last 4 characters, for the
    "(sent headers: ...)" text every data-source error carries. Those errors land in the
    GUI log, connectivity-check tooltips and bug reports people paste around - a real
    RepeaterBook app token was leaked exactly that way. The last 4 characters still let the
    user tell which of their tokens was sent."""
    masked = {}
    for name, value in headers.items():
        if any(marker in name.lower() for marker in _SECRET_HEADER_MARKERS):
            value = f"***{value[-4:]}" if len(value) > 8 else "***"
        masked[name] = value
    return masked


def api_request(url: str, headers: dict[str, str]) -> urllib.request.Request:
    """A GET request whose credential headers (same markers as headers_for_log()) are
    "unredirected": urllib copies normal headers to wherever a redirect points, so a
    redirect - a compromised server or CDN, or an https->http downgrade - would hand the
    user's token to another host (DECISIONS #518)."""
    request = urllib.request.Request(url)
    for name, value in headers.items():
        if any(marker in name.lower() for marker in _SECRET_HEADER_MARKERS):
            request.add_unredirected_header(name, value)
        else:
            request.add_header(name, value)
    return request


class CpgenConfigError(RuntimeError):
    """Raised when cpgen-config.yaml cannot be read or parsed."""


@dataclass
class CpgenConfig:
    """Access data and cache settings shared across cpgen's data-source modules."""

    callsign: str = ""
    # "operator_name:"/"operator_email:" - the operator's own name and address, only for the
    # correction mails and web-form comments to repeater database operators
    # (source_corrections.py). Never sent to any API: DEFAULT_USER_AGENT stays fixed.
    operator_name: str = ""
    operator_email: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR
    # Base for each generated <callsign>-<device_id>/ directory and zip, unless a caller
    # passes cpgen.main(output_dir=...) explicitly.
    output_dir: Path = DEFAULT_OUTPUT_DIR
    max_cache_age_days: int = DEFAULT_MAX_CACHE_AGE_DAYS
    request_timeout: float = DEFAULT_REQUEST_TIMEOUT
    repeaterbook_api_token: str = ""
    # Overrides default_user_agent() for EVERY live API client (repeaterbook.com/
    # repeatermap.de/radioid.net/geoapi.world/BrandMeister/Copernicus DEM on AWS) - see
    # each module's own user_agent(). Shared across all six rather than one override per
    # source (as it used to be, repeaterbook-only) - the identifying string sent to an API
    # isn't really a per-source setting, it's "who is this app pretending to be" as a whole.
    user_agent_override: str = ""
    # map_tiles.TILE_PROVIDERS key for every map, the codeplug PDF included ("Allgemein" tab).
    map_provider: str = "OpenStreetMap"
    repeatermap_api_token: str = ""
    openrepeater_api_token: str = ""
    radioid_api_token: str = ""
    geoapi_world_api_key: str = ""
    radiohorizon_settings: dict[str, Any] = field(default_factory=dict)
    radiohorizon_device_settings: dict[str, Any] = field(default_factory=dict)
    anytone_settings: dict[str, Any] = field(default_factory=dict)
    opengd77_settings: dict[str, Any] = field(default_factory=dict)
    hytera_settings: dict[str, Any] = field(default_factory=dict)
    vgc_settings: dict[str, Any] = field(default_factory=dict)
    radiofoundry_settings: dict[str, Any] = field(default_factory=dict)
    # "bandplans:" - additions/overrides to data/bandplans.yaml (see bandplan.py), same
    # shape: {regions: {<n>: {...}}, countries: {<name>: {...}}}.
    bandplan_settings: dict[str, Any] = field(default_factory=dict)
    # Manufacturer-independent defaults - AnytoneConfig/OpenGD77Config's own
    # aprs_digipeater_path/aprs_comment fields (both dataclasses declare them; see
    # codeplugs() below for how this layers under a manufacturer's own "anytone:"/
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
    # Global default for Codeplug.receive_group_list_enabled - see codeplugs()'s own
    # docstring for the merge-with-a-codeplug's-own-override lifecycle, same pattern as
    # default_talkgroup above. Defaults True (today's only, previously unconditional
    # behavior - see codeplug.py's own field), so an existing config saved before this field
    # existed keeps behaving exactly as before.
    receive_group_list_enabled: bool = True
    # Raw "manual_channels:" entries - see manual_channels.py, validated lazily by
    # manual_channels_config() (ManualChannelSpec.from_dict() per entry) rather than here,
    # same as contact_definitions/talkgroup_definitions above.
    manual_channel_definitions: list[dict[str, Any]] = field(default_factory=list)
    # "business_radio:" - {enabled: bool, frequencies: [row, ...]} (business_radio.py). A
    # codeplug's own "business_radio: {frequencies: [...]}" replaces the global rows; nothing
    # reaches generation while "enabled" is off (expert mode only, DECISIONS #624).
    business_radio_settings: dict[str, Any] = field(default_factory=dict)
    codeplug_definitions: list[dict[str, Any]] = field(default_factory=list)
    # config_gui.py's own "Expert-Modus" checkbox (GeneralTab) - defaults True so an
    # existing config saved before this field existed keeps behaving exactly as before.
    # False makes cpgen.main() build every codeplug as if none of its own per-codeplug
    # overrides existed (see codeplugs()'s own ignore_overrides) - both for the GUI's
    # "Codeplugs generieren" action and for a plain CLI run of this same config file, so
    # the setting means the same thing either way it's used.
    # DEBUG/INFO/WARNING/ERROR (log_levels.LOG_LEVELS) - config_gui.py's own "Allgemein" tab
    # Log-Level combo (Expert-Modus only). Replaces the old plain verbose_generation_log
    # boolean toggle (DEBUG is that same verbosity, now one tier among four instead of a
    # single on/off switch) - still read as a fallback below for a config saved before this
    # field existed.
    log_level: str = "INFO"
    expert_mode: bool = True
    # "Allgemein" tab / Cache-Management: whether the Radio Horizon background planner runs at
    # all, and how many worker threads it may use (None = default, half the logical cores -
    # see radiohorizon_background.default_workers()).
    radiohorizon_background_enabled: bool = True
    radiohorizon_background_workers: int | None = None
    # Toolbar switch: "all_doks" (default) also precomputes every DARC OV cell with the
    # local sources, API-key ones included; "codeplugs" only the zones of the codeplugs
    # (radiohorizon_background.SCOPES).
    radiohorizon_background_scope: str = "all_doks"
    # "auto" (default) or "off": whether finished results stay in RAM between zones,
    # codeplugs and runs (memory_store.MODES, DECISIONS #691). Only speed, never the result.
    memory_cache: str = "auto"
    # "repeater_sources:" - {source key: enabled} (repeater_sources.SOURCE_CLASSES); a key
    # missing here is enabled, so a new source is used without editing old configs.
    repeater_source_enabled: dict[str, bool] = field(default_factory=dict)

    def repeater_source_is_enabled(self, key: str) -> bool:
        return bool(self.repeater_source_enabled.get(key, True))

    @classmethod
    def load(cls, path: Path = USER_CONFIG_PATH) -> "CpgenConfig":
        """Load cpgen-config.yaml from `path` (default USER_CONFIG_PATH; missing file ->
        every field's own default, same as an empty config). `path` lets a caller load a
        DIFFERENT config file than the default - see cpgen.main()'s own `config_path`
        parameter, which config_gui.py's GenerationWorker passes as whichever file is
        actually open in the editor, not always USER_CONFIG_PATH."""
        return cls.from_dict(_read_yaml(path))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CpgenConfig":
        import business_radio

        # An old config's license-free marine zone becomes receive-only business radio rows
        # (owner 2026-12-25) - in memory here, written by config_tools on the next save.
        data = business_radio.migrate_marine_config(data) or data
        repeaterbook = data.get("repeaterbook") or {}
        repeatermap = data.get("repeatermap") or {}
        radioid = data.get("radioid") or {}
        geoapi_world = data.get("geoapi_world") or {}
        cache_dir = Path(data["cache_dir"]).expanduser() if "cache_dir" in data else DEFAULT_CACHE_DIR
        output_dir_value = data.get("output_dir")
        output_dir = Path(output_dir_value).expanduser() if output_dir_value else DEFAULT_OUTPUT_DIR
        return cls(
            callsign=data.get("callsign", ""),
            operator_name=str(data.get("operator_name") or ""),
            operator_email=str(data.get("operator_email") or ""),
            cache_dir=cache_dir,
            output_dir=output_dir,
            max_cache_age_days=cache_age_days(data.get("max_cache_age_days")),
            request_timeout=data.get("request_timeout", DEFAULT_REQUEST_TIMEOUT),
            repeaterbook_api_token=repeaterbook.get("api_token", ""),
            # "repeaterbook: user_agent:" was this field's own old, repeaterbook-only
            # location (before it became shared across every source) - honored as a
            # fallback only for a config that still has it there and nothing at the new,
            # top-level key yet, never written back to that old location again.
            user_agent_override=data.get("user_agent_override") or repeaterbook.get("user_agent", ""),
            map_provider=str(data.get("map_provider") or "OpenStreetMap"),
            repeatermap_api_token=repeatermap.get("api_token", ""),
            openrepeater_api_token=(data.get("openrepeater") or {}).get("api_token", ""),
            radioid_api_token=radioid.get("api_token", ""),
            geoapi_world_api_key=geoapi_world.get("api_key", ""),
            radiohorizon_settings=dict(data.get("radiohorizon") or {}),
            radiohorizon_device_settings=dict(data.get("radiohorizon_device") or {}),
            anytone_settings=dict(data.get("anytone") or {}),
            opengd77_settings=dict(data.get("opengd77") or {}),
            hytera_settings=dict(data.get("hytera") or {}),
            vgc_settings=dict(data.get("vgc") or {}),
            radiofoundry_settings=dict(data.get("radiofoundry") or {}),
            bandplan_settings=dict(data.get("bandplans") or {}),
            generic_settings=dict(data.get("generic") or {}),
            zone_settings=_migrate_dok_zone_keys(dict(data.get("zones") or {})),
            aprs_talkgroups_settings=_normalize_aprs_talkgroups(data.get("aprs_talkgroups")),
            contact_definitions=list(data.get("contacts") or []),
            talkgroup_definitions=list(data.get("talkgroups") or []),
            default_talkgroup=data.get("default_talkgroup"),
            receive_group_list_enabled=bool(data.get("receive_group_list_enabled", True)),
            manual_channel_definitions=list(data.get("manual_channels") or []),
            business_radio_settings=dict(data.get("business_radio") or {}),
            codeplug_definitions=list(data.get("codeplugs") or []),
            expert_mode=bool(data.get("expert_mode", True)),
            radiohorizon_background_enabled=bool(data.get("radiohorizon_background_enabled", True)),
            repeater_source_enabled={
                str(key): bool(value) for key, value in (data.get("repeater_sources") or {}).items()
            },
            radiohorizon_background_workers=(
                int(data["radiohorizon_background_workers"])
                if data.get("radiohorizon_background_workers") else None
            ),
            radiohorizon_background_scope=(
                "codeplugs" if data.get("radiohorizon_background_scope") == "codeplugs" else "all_doks"
            ),
            # YAML reads a bare off as false.
            memory_cache="off" if data.get("memory_cache") in ("off", False) else "auto",
            # "verbose_generation_log: true" was this field's own old, boolean-only shape -
            # honored as a fallback only for a config saved before "log_level" existed at
            # all, never written back to that old key again (see GeneralTab.values()).
            log_level=data.get("log_level") or ("DEBUG" if data.get("verbose_generation_log") else "INFO"),
        )

    def repeatermap_config(self):
        from repeatermapde import RepeaterMapConfig

        return RepeaterMapConfig(
            callsign=self.callsign,
            api_token=self.repeatermap_api_token,
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "repeatermap",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def source_config(self, max_cache_age_hours: float):
        """Config of a keyless single-file source (repeater_sources._SingleFileSource) -
        the source adds its own cache subdirectory below cache_dir."""
        from source_cache import SourceConfig

        return SourceConfig(
            cache_dir=self.cache_dir,
            max_cache_age_hours=max_cache_age_hours,
            request_timeout=self.request_timeout,
            user_agent_override=self.user_agent_override,
        )

    def openrepeater_config(self):
        """Open Repeater: keyed, fetched per country, cached as long as the other per-country
        sources (its 30 requests a day must not run out)."""
        config = self.source_config(self.max_cache_age_days * 24)
        config.api_token = self.openrepeater_api_token
        return config

    def repeater_sources(self, include_disabled: bool = False) -> list:
        """Every enabled repeater data source with its config - see repeater_sources.py, the
        one place the sources are registered. `include_disabled`: also the ones switched off
        under "repeater_sources:" (cache management still lists their caches)."""
        import repeater_sources

        return repeater_sources.build_sources(self, include_disabled)

    def _business_radio_filters(self, override: Any, device: dict[str, Any]) -> dict[str, Any]:
        """generate_zones() keywords for the business radio zone: the rows (a codeplug's own
        "business_radio: frequencies:" replaces the global ones) and the radio's antenna gain
        and cable loss from its Radio Horizon station (owner: TX power = max ERP - antenna
        gain + cable loss). Empty while the global switch is off - the rows stay saved."""
        if not self.business_radio_settings.get("enabled"):
            return {}
        rows = self.business_radio_settings.get("frequencies") or []
        if isinstance(override, dict) and override.get("frequencies") is not None:
            rows = override.get("frequencies") or []
        station = device.get("station") if isinstance(device.get("station"), dict) else {}
        components = (station or {}).get("power_mode", "components") == "components"
        return {
            "business_radio": [dict(row) for row in rows if isinstance(row, dict)],
            "business_radio_antenna_gain_dbi": float((station or {}).get("antenna_gain_dbi", 0.0)) if components else 0.0,
            "business_radio_cable_loss_db": float((station or {}).get("cable_loss_db", 0.0)) if components else 0.0,
        }

    def manual_channels_config(self):
        from manual_channels import ManualChannelsConfig

        return ManualChannelsConfig.from_list(self.manual_channel_definitions)

    def repeaterbook_config(self):
        from repeaterbook import RepeaterBookConfig

        return RepeaterBookConfig(
            callsign=self.callsign,
            api_token=self.repeaterbook_api_token,
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "repeaterbook",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def radioid_config(self):
        from radioid import RadioidConfig

        return RadioidConfig(
            callsign=self.callsign,
            api_token=self.radioid_api_token,
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "radioid",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def geoapi_world_config(self):
        from geoapi_world import GeoApiWorldConfig

        return GeoApiWorldConfig(
            callsign=self.callsign,
            api_key=self.geoapi_world_api_key,
            user_agent_override=self.user_agent_override,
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
        "dmr_id", "nxdn_id", "tx_power",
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
        if manufacturer == "Hytera":
            from hytera import HyteraConfig

            return HyteraConfig, self.hytera_settings
        if manufacturer == "VGC":
            from vgc import VgcConfig

            return VgcConfig, self.vgc_settings
        if manufacturer == "RadioFoundry":
            from radiofoundry import RadioFoundryConfig

            return RadioFoundryConfig, self.radiofoundry_settings
        return None, None

    def codeplugs(self, ignore_overrides: bool = False):
        """Return (backend_config_or_None, Codeplug) for every "codeplugs:" entry.

        `ignore_overrides` (default False): when True, every entry's own "zones:"/
        "contacts:"/"talkgroups:"/"aprs_talkgroups:"/"default_talkgroup:"/"generic:" are
        skipped entirely - every codeplug is built as if only the global defaults existed,
        even if the config file
        itself still has local overrides for it. Only ever passed by cpgen.py's own
        GenerationWorker when the GUI's "Expert-Modus" is off - never by the plain CLI or by
        anything that also writes this config back out, since it would otherwise look like
        every override had silently disappeared. Per-codeplug identity fields (callsign, device_id, manufacturer,
        aprs_ssid/aprs_symbol_table/aprs_symbol_code, dmr_id, nxdn_id) are unaffected either way -
        they're not overrides of anything global, they're what makes each entry its own
        codeplug in the first place.

        Each entry's fields are split by name: "callsign", "device_id", "manufacturer",
        "aprs_ssid", "aprs_symbol_table", "aprs_symbol_code", "dmr_id", "nxdn_id" and "tx_power" become the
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
        which shared settings block ("anytone:", "opengd77:" or "hytera:") the entry's
        remaining fields layer onto to become that manufacturer's own config object. For an
        unrecognized
        manufacturer, that config object is None instead of raising - validated by cpgen.py, not
        here, so one bad entry doesn't abort loading every other codeplug. With no "codeplugs:"
        list, a lone top-level "anytone:" block is treated as a single Anytone definition (with
        no Codeplug fields set, so it will fail that same validation).

        An entry's own "zones:" sub-block (Codeplug.generate_zones()'s countries/bands/modes/
        networks/split_zones_by/geo_zones/hotspot_zones) deep-merges onto the global "zones:"
        block (self.zone_settings) to become that Codeplug's zone_filters - the same
        override-a-shared-default pattern as "anytone:"/"opengd77:", just scoped to zone
        generation instead of the device config. Note "geo_zones"/"hotspot_zones"/"dok_zones"/
        "dok_distrikt_zones" (the last two: selected DOK codes/Distrikt names - see
        Codeplug.generate_zones()) are lists, and _deep_merge only merges nested dicts - a
        codeplug's own list entirely replaces the global one rather than appending to it,
        same as any other non-dict value would.
        Three further "zones:" keys let a codeplug that HAS its own local zone set
        ADDITIONALLY pull in specific global zones by name, without inheriting the whole
        global set (the whole point: local zones active, plus a few chosen global ones).
        "include_global_geo_zones" (a list of global geo_zones entry NAMES),
        "include_global_dok_zones" (global DOK codes) and
        "include_global_dok_distrikt_zones" (global Distrikt names) are resolved against
        self.zone_settings by _add_included_global_zones() right after the deep-merge above
        and appended to this codeplug's own effective geo_zones/dok_zones/dok_distrikt_zones
        - after which generate_zones() consumes the imported entries EXACTLY like any locally
        configured zone (same roaming/scan/enabled/coverage treatment, since roaming & scan
        selection are name-based and coverage is computed over the final merged list). Only a
        name that actually exists globally is imported, and a zone already present locally is
        never duplicated. The three keys themselves are stripped before generate_zones() sees
        the mapping (see _add_included_global_zones()'s own docstring).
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

        An entry's own "manual_channels:" list (if present) replaces the global
        "manual_channels:" list (self.manual_channel_definitions) entirely to become that
        Codeplug's `manual_channels` - same replace-not-merge behavior as "contacts"/
        "talkgroups". Each entry is a manual_channels.ManualChannelSpec (see that module's
        own docstring) - turned into a manual_channels.ManualChannelsConfig by
        cpgen.build_codeplug_channels(), per codeplug, right before it's added to that
        codeplug's own country repeater pool.

        An entry's own "default_talkgroup" (if present, i.e. not None) overrides the global
        "default_talkgroup" (self.default_talkgroup) to become that Codeplug's
        `default_talkgroup` - a talkgroup ID or name every digital channel's Channel.CSV
        "Contact/Talk Group" ends up set to, resolved into Codeplug.resolved_default_talkgroup
        by cpgen.py before generate_zones(). Unset (the default) leaves the manufacturer's own
        built-in default contact in place (e.g. AnyTone's "XLX"/7).

        An entry's own "receive_group_list_enabled" (if present, i.e. not None) overrides the
        global "receive_group_list_enabled" (self.receive_group_list_enabled, default True)
        to become that Codeplug's own field of the same name - whether every digital
        channel's own "Receive Group List"/"TG List"/Hytera's "rxgroup2" gets set to the
        "Brandmeister Pinned" receive-group list (anytone.py/opengd77.py/cpsprogrammer.py
        all read this the same way) or left empty/"None" so the radio only ever receives that
        channel's own configured contact - the more common shape of a hand-built codeplug.

        An entry's own "generic:" sub-block (if present) deep-merges onto the global
        "generic:" block (self.generic_settings) - same override-a-shared-default pattern as
        "zones:"/"anytone:"/"opengd77:". Holds manufacturer-independent defaults
        (aprs_digipeater_path/aprs_comment - both AnytoneConfig and OpenGD77Config declare
        these same field names) that layer UNDER the manufacturer's
        own "anytone:"/"opengd77:" block below, so a manufacturer-specific value (unusual,
        but not forbidden) still wins over the generic default on a name collision.

        A codeplug's own "radiohorizon_device:" and "radiohorizon_repeater:" are GUI
        calculation metadata rather than backend/codeplug-generation fields, so they are
        consumed before backend construction. RadioHorizonDialog resolves them separately
        against their shared top-level defaults.
        """
        import bandplan
        from codeplug import Codeplug

        definitions = self.codeplug_definitions or ([{}] if self.anytone_settings else [])
        bandplan_data = bandplan.load(self.bandplan_settings)

        codeplugs = []
        for entry in definitions:
            raw = dict(entry)
            zone_overrides = _migrate_dok_zone_keys(raw.pop("zones", None) or {})
            # "countries" used to live directly on a codeplug entry, before it was folded
            # into the "zones:" override block - migrated here the same way config_gui.py's
            # own CodeplugsEditor.set_values() already does for the GUI form (only when the
            # entry's own "zones:" doesn't already set its own "countries", which wins),
            # rather than left to fall through into backend_overrides below, where it would
            # reach AnytoneConfig/OpenGD77Config/HyteraConfig's own constructor as an
            # unexpected keyword and raise a raw TypeError instead of just working like the
            # GUI's own resave of the same file already would.
            legacy_countries = raw.pop("countries", None)
            if legacy_countries and "countries" not in zone_overrides:
                zone_overrides["countries"] = legacy_countries
            aprs_talkgroups_override = _normalize_aprs_talkgroups(raw.pop("aprs_talkgroups", None))
            contacts_override = raw.pop("contacts", None)
            talkgroups_override = raw.pop("talkgroups", None)
            manual_channels_override = raw.pop("manual_channels", None)
            business_radio_override = raw.pop("business_radio", None)
            radiohorizon_device_override = raw.get("radiohorizon_device") or {}
            default_talkgroup_override = raw.pop("default_talkgroup", None)
            receive_group_list_override = raw.pop("receive_group_list_enabled", None)
            generic_override = raw.pop("generic", None) or {}
            raw.pop("radiohorizon_device", None)
            raw.pop("radiohorizon_repeater", None)
            raw.pop("ui_expanded_sections", None)  # GUI-only fold state (config_gui.py)
            raw.pop("satellites", None)  # what the GUI installs on the radio (satellites.py)
            raw.pop("satellite_position", None)  # shown for entry on the radio (satellites.py)
            codeplug_fields = {key: value for key, value in raw.items() if key in self._CODEPLUG_FIELDS}
            backend_overrides = {key: value for key, value in raw.items() if key not in self._CODEPLUG_FIELDS}

            if ignore_overrides:
                zone_overrides = {}
                aprs_talkgroups_override = {}
                contacts_override = None
                talkgroups_override = None
                manual_channels_override = None
                business_radio_override = None
                radiohorizon_device_override = {}
                default_talkgroup_override = None
                receive_group_list_override = None
                generic_override = {}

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
            codeplug_fields["zone_filters"] = _deep_merge(_global_zone_view(self.zone_settings), zone_overrides)
            codeplug_fields["zone_filters"] = _add_included_global_zones(
                codeplug_fields["zone_filters"], self.zone_settings
            )
            # Removed zone settings are discarded here so older saved configurations remain
            # loadable even though zone_filters is passed directly to generate_zones().
            # "ov_scan_list" (the OV zone's own manual scan-list toggle) was removed when
            # scan-list assignment briefly became automatic/fit-based (since replaced again by
            # the current opt-in "scan_dok_zones" selection - see codeplug.py's
            # Codeplug.generate_zones()). Dropped
            # here (rather than left for generate_zones() to reject) so an old saved config
            # that still has it under "zones:" keeps working instead of raising a
            # TypeError - zone_filters is passed straight through as **kwargs.
            codeplug_fields["zone_filters"].pop("ov_scan_list", None)
            codeplug_fields["zone_filters"].pop("ov_zone_buffer_km", None)
            codeplug_fields["zone_filters"].pop("coverage_max_distance_km", None)
            codeplug_fields["zone_filters"].update(self._business_radio_filters(
                business_radio_override, {**self.radiohorizon_device_settings, **radiohorizon_device_override},
            ))
            codeplug_fields["contacts"] = contacts_override if contacts_override is not None else list(
                self.contact_definitions
            )
            codeplug_fields["talkgroups"] = talkgroups_override if talkgroups_override is not None else list(
                self.talkgroup_definitions
            )
            codeplug_fields["manual_channels"] = (
                manual_channels_override if manual_channels_override is not None
                else list(self.manual_channel_definitions)
            )
            codeplug_fields["default_talkgroup"] = (
                default_talkgroup_override if default_talkgroup_override is not None else self.default_talkgroup
            )
            codeplug_fields["receive_group_list_enabled"] = (
                receive_group_list_override
                if receive_group_list_override is not None
                else self.receive_group_list_enabled
            )
            if codeplug_fields.get("nxdn_id") is not None:
                try:
                    codeplug_fields["nxdn_id"] = int(codeplug_fields["nxdn_id"])
                except (TypeError, ValueError):
                    raise CpgenConfigError(
                        f"codeplug {label}: 'nxdn_id' must be a number, got {codeplug_fields['nxdn_id']!r}."
                    ) from None
            codeplug = Codeplug(**codeplug_fields)
            codeplug.bandplan = bandplan.for_callsign(codeplug.callsign, bandplan_data)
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
            backend_merged = {**resolved_generic, **_deep_merge(shared_settings or {}, backend_overrides)}
            # Removed backend fields discarded here so an older saved configuration remains
            # loadable even though backend_merged is passed straight through as **kwargs -
            # same reasoning as zone_filters' own pops above. default_contact_id/-name/
            # -call_type (AnyTone's/Hytera's own GUI-editable "Default-DMR-Kontakt-ID" plus
            # two YAML-only fields) duplicated codeplug.default_talkgroup ("Talkgroups"
            # tab) itself - removed in favor of one shared hardcoded fallback every builder
            # now uses unconditionally (see codeplug.DEFAULT_CONTACT_TALKGROUP_ID), not a
            # per-manufacturer config field anymore.
            backend_merged.pop("default_contact_id", None)
            backend_merged.pop("default_contact_name", None)
            backend_merged.pop("default_contact_call_type", None)
            backend_merged.setdefault("model", "")
            backend_merged["callsign"] = codeplug.callsign
            backend_merged["device_id"] = codeplug.device_id

            codeplugs.append((config_class(**backend_merged), codeplug))
        return codeplugs

    def brandmeister_config(self):
        from brandmeister import BrandmeisterConfig

        return BrandmeisterConfig(
            callsign=self.callsign,
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "brandmeister",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )

    def copernicus_dem_config(self):
        from copernicus_dem import CopernicusDemConfig

        return CopernicusDemConfig(
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "copernicus_dem",
        )


# Every API token/key field this app ever writes into cpgen-config.yaml, as
# (top-level section, key-within-section) pairs - the only values encrypt_secret_fields()/
# decrypt_secret_fields() (see secret_store.py) ever touch. Everything else in the file
# (callsign, zone/codeplug definitions, ...) is never a secret and stays
# plain YAML.
SECRET_FIELD_PATHS = (
    ("repeaterbook", "api_token"),
    ("repeatermap", "api_token"),
    ("radioid", "api_token"),
    ("geoapi_world", "api_key"),
    ("openrepeater", "api_token"),
)


def _transform_secret_fields(data: dict[str, Any], transform: Any) -> dict[str, Any]:
    """Returns a copy of `data` with every SECRET_FIELD_PATHS value run through
    `transform` (secret_store.encrypt when writing to disk, secret_store.decrypt when
    reading from it). Only the touched top-level/nested dicts are copied - `data` itself
    (and any nested dict not holding a secret field) is never mutated, so a caller that
    keeps its own copy around afterward (e.g. config_gui.py's own plaintext dirty-check
    snapshot, taken right after saving) is unaffected by what this returns."""
    result = dict(data)
    for section, key in SECRET_FIELD_PATHS:
        block = result.get(section)
        if not isinstance(block, dict) or not isinstance(block.get(key), str):
            continue
        new_block = dict(block)
        new_block[key] = transform(block[key])
        result[section] = new_block
    return result


def encrypt_secret_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Returns a copy of `data` with every API token/key (SECRET_FIELD_PATHS) replaced by
    its at-rest encrypted form (see secret_store.py's own docstring for exactly what this
    does and doesn't protect against) - call right before writing `data` out as YAML."""
    return _transform_secret_fields(data, secret_store.encrypt)


def decrypt_secret_fields(data: dict[str, Any]) -> dict[str, Any]:
    """The inverse of encrypt_secret_fields() - call right after reading `data` in from
    YAML, before anything else looks at it."""
    return _transform_secret_fields(data, secret_store.decrypt)


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.load(handle, Loader=yaml.CSafeLoader if hasattr(yaml, "CSafeLoader") else yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise CpgenConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise CpgenConfigError(f"{path} must contain a YAML mapping at the top level")
    return decrypt_secret_fields(data)


def load_raw_config(path: Path = USER_CONFIG_PATH) -> dict[str, Any]:
    """The raw, unparsed cpgen-config.yaml tree (a plain nested dict, exactly what
    config_gui.py's own load_yaml() reads for editing) - unlike CpgenConfig.load(), this
    keeps the full "codeplugs:"/"zones:" structure intact rather than resolving it into
    typed fields, so a caller can locate and edit one specific entry (see
    cpgen._write_back_geo_zone_radius()) and write the whole tree back unchanged
    otherwise. `path` defaults to USER_CONFIG_PATH but should be whichever file a run
    actually loaded its config from (cpgen.main()'s own `config_path` - see CpgenConfig.load())
    so a write-back always targets the same file generation just read."""
    return _read_yaml(path)


def save_raw_config(data: dict[str, Any], path: Path = USER_CONFIG_PATH) -> None:
    """Writes `data` back to `path` (default USER_CONFIG_PATH), first backing up whatever
    was there as "<path>.bak" (overwriting a previous backup - only the most recent pre-
    change version is kept) - PyYAML's own load/dump round-trip doesn't preserve comments
    or formatting (see config_gui.py's own module docstring for the same, longer-standing
    tradeoff there), so this is the only safety net against losing them, not a full undo
    history. Delegates to config_store.write_config(), the one config writer (lock, backup,
    atomic replace)."""
    import config_store

    config_store.write_config(path, data)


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


_DOK_ZONE_KEY_MIGRATIONS = {
    "ov_zones": "dok_zones",
    "ov_distrikt_zones": "dok_distrikt_zones",
    "coverage_for_ov_zones": "coverage_for_dok_zones",
    "coverage_for_ov_distrikt_zones": "coverage_for_dok_distrikt_zones",
    "roaming_ov_zones": "roaming_dok_zones",
}


def _migrate_dok_zone_keys(raw: dict[str, Any]) -> dict[str, Any]:
    """Reads a still-saved old ov_zones/ov_distrikt_zones/coverage_for_ov_* key (from
    before the OV-zone feature was renamed to DOK-zone) as its renamed equivalent, so an
    existing saved config keeps its zone selection instead of silently losing it - the old
    key is never written back, and is always dropped here so it never reaches
    generate_zones() as an unexpected **kwargs entry (zone_filters is passed straight
    through - see the "ov_scan_list" precedent right below this call)."""
    migrated = dict(raw)
    for old_key, new_key in _DOK_ZONE_KEY_MIGRATIONS.items():
        if old_key in migrated:
            migrated.setdefault(new_key, migrated[old_key])
            del migrated[old_key]
    return migrated


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


# A codeplug's "zones:" block normally REPLACES the global zone lists wholesale (see
# _deep_merge()'s own list behavior) - turning on "Eigene Zonen-Einstellung (statt der
# globalen)" in the GUI means this codeplug's geo_zones/dok_zones/dok_distrikt_zones no
# longer come from global at all. These three keys let a codeplug that HAS its own local
# zone set ADDITIONALLY pull in specific global zones by name, without inheriting the whole
# global set (see CpgenConfig.codeplugs()'s own docstring). They are names of global
# geo_zones entries / DOK codes / Distrikt names - resolved against the global "zones:"
# block at load time, appended to this codeplug's effective list, and then consumed by
# Codeplug.generate_zones() like any locally configured zone - except that DMR/GPS roaming
# and the external-repeater coverage of an imported zone follow the GLOBAL setting (see
# _add_included_global_zones()); scan lists and zone contents stay per codeplug.
_INCLUDED_GLOBAL_ZONE_KEYS = (
    "include_global_geo_zones",
    "include_global_dok_zones",
    "include_global_dok_distrikt_zones",
)


# Per-zone content mappings (codeplug.ZONE_CONTENTS). The global block's values are passed on
# under "global_*" so generate_zones() can tell them from the codeplug's own: owner - a
# device with its own default (VR-N76) ignores the global value, the codeplug's own wins.
_ZONE_CONTENT_KEYS = ("geo_zone_contents", "dok_zone_contents", "dok_distrikt_zone_contents")


def _global_zone_view(global_zone_settings: dict[str, Any]) -> dict[str, Any]:
    view = dict(global_zone_settings)
    for key in _ZONE_CONTENT_KEYS:
        if key in view:
            view["global_" + key] = view.pop(key)
    return view


def _add_included_global_zones(
    zone_filters: dict[str, Any], global_zone_settings: dict[str, Any]
) -> dict[str, Any]:
    """Append the globally-defined zones a codeplug opted into (see _INCLUDED_GLOBAL_ZONE_KEYS)
    to that codeplug's own effective `zone_filters`, then strip the include-keys themselves
    (they are config-level bookkeeping, not a key Codeplug.generate_zones() accepts). Only
    a name that actually exists in the global block is imported - a typo or a global zone
    that was deleted since never creates a phantom zone, and a zone the codeplug already
    has locally (same name / DOK / Distrikt) is never duplicated."""
    geo_include = [str(name) for name in (zone_filters.get("include_global_geo_zones") or [])]
    dok_include = [str(value) for value in (zone_filters.get("include_global_dok_zones") or [])]
    distrikt_include = [
        str(value) for value in (zone_filters.get("include_global_dok_distrikt_zones") or [])
    ]
    # The include-keys are config-level bookkeeping, not a key Codeplug.generate_zones()
    # accepts - strip them once their values are captured above.
    for key in _INCLUDED_GLOBAL_ZONE_KEYS:
        zone_filters.pop(key, None)
    # (wanted, list key in this codeplug, list key in the global block) - dok_zones and
    # dok_distrikt_zones are lists of plain strings (matched by value); geo_zones (handled
    # separately below) is a list of dicts (matched by their own "name").
    imported: dict[str, set[str]] = {"geo": set(), "dok": set(), "distrikt": set()}
    for kind, wanted, local_key, global_key in (
        ("dok", dok_include, "dok_zones", "dok_zones"),
        ("distrikt", distrikt_include, "dok_distrikt_zones", "dok_distrikt_zones"),
    ):
        if not wanted:
            continue
        wanted_set = set(wanted)
        global_values = [str(value) for value in (global_zone_settings.get(global_key) or [])]
        local_values = list(zone_filters.get(local_key) or [])
        local_set = set(local_values)
        for value in global_values:
            if value in wanted_set and value not in local_set:
                local_values.append(value)
                local_set.add(value)
                imported[kind].add(value)
        zone_filters[local_key] = local_values
    if geo_include:
        wanted_set = set(geo_include)
        global_geo = global_zone_settings.get("geo_zones") or []
        local_geo = [dict(entry) for entry in (zone_filters.get("geo_zones") or [])]
        local_names = {str(entry.get("name")) for entry in local_geo}
        for entry in global_geo:
            name = str(entry.get("name"))
            if name in wanted_set and name not in local_names:
                # An explicit pick turns the zone on (DECISIONS #553): "enabled: false" in the
                # global block only keeps it out of the GLOBAL set, it must not silently drop a
                # zone the codeplug named - the preview map drew it, the radio got none.
                local_geo.append({**entry, "enabled": True})
                local_names.add(name)
                imported["geo"].add(name)
        zone_filters["geo_zones"] = local_geo
    # An imported zone keeps its GLOBAL DMR-/GPS-roaming setting (owner: shown, not editable
    # in the codeplug): its membership in the codeplug's roaming lists is replaced by the
    # global one. A same-named local zone was not imported and keeps the local setting.
    for kind, roaming_keys in _INCLUDED_ROAMING_KEYS.items():
        names = imported[kind]
        if not names:
            continue
        for key in roaming_keys:
            global_on = {str(n) for n in (global_zone_settings.get(key) or [])} & names
            local = [str(n) for n in (zone_filters.get(key) or []) if str(n) not in names]
            zone_filters[key] = local + sorted(global_on)
    # Same owner rule for "Funkabdeckung außerhalb der Zonengrenzen": an imported zone uses the
    # global on/off and minimum quality, not the codeplug's own (whose zones block, once
    # local, always carries explicit values that would otherwise win for every zone).
    global_quality = float(global_zone_settings.get("coverage_min_quality_percent", 50.0))
    coverage = {
        kind: {
            name: (global_quality if global_zone_settings.get(_COVERAGE_KEYS[kind], True) else None)
            for name in names
        }
        for kind, names in imported.items() if names
    }
    if coverage:
        zone_filters["included_global_coverage"] = coverage
    return zone_filters


# Roaming lists whose entries for an imported global zone come from the global block.
_INCLUDED_ROAMING_KEYS = {
    "geo": ("roaming_zone_names", "gps_roaming_zone_names"),
    "dok": ("roaming_dok_zones", "gps_roaming_dok_zones"),
    "distrikt": ("roaming_distrikt_zones", "gps_roaming_distrikt_zones"),
}

_COVERAGE_KEYS = {
    "geo": "coverage_for_geo_zones",
    "dok": "coverage_for_dok_zones",
    "distrikt": "coverage_for_dok_distrikt_zones",
}


def zone_coverage_quality(zone_filters: dict[str, Any], kind: str, name: str) -> float | None:
    """Minimum quality for one zone's external-repeater coverage, or None when coverage is
    off for it. kind: "geo", "dok" or "distrikt". An imported global zone follows the global
    setting (see _add_included_global_zones()); every other zone the codeplug's own. Shared
    by cpgen.build_codeplug_channels() and the background planner so both pick the same zones.

    A fixed-station geo zone never has any: it already takes the nearest repeaters until the
    device's zone is full, and "reachable from somewhere in its 300 km area" says nothing
    about the one place it is used from (DECISIONS #717)."""
    if kind == "geo":
        from codeplug import is_fixed_station_entry

        if any(str(entry.get("name")) == name and is_fixed_station_entry(entry)
               for entry in zone_filters.get("geo_zones") or []):
            return None
    imported =(zone_filters.get("included_global_coverage") or {}).get(kind) or {}
    if name in imported:
        return imported[name]
    if not zone_filters.get(_COVERAGE_KEYS[kind], True):
        return None
    return float(zone_filters.get("coverage_min_quality_percent", 50.0))

