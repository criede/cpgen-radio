"""Operations on the raw config mapping (cpgen-config.yaml as a dict, secrets decrypted) for
the recommendations, the MCP server and later the chat assistant.

Every operation returns a ConfigChange: a description and the new mapping, never writes
anything itself. Writing is config_store.write_config() (file mode) or the GUI's own apply
path (MainWindow._apply_config_change()), each after the user saw the diff - T4 of the
assistant plan: everything a tool builds is an ordinary, visible config entry.

Where a zone setting goes: with expert mode on, a codeplug's own "zones:" block overrides
the global one (config.CpgenConfig.codeplugs(), lists replace rather than merge), so a
change for one codeplug is written there; with expert mode off the per-codeplug blocks are
ignored at generation time, so the change goes into the global "zones:" block, which is
then what every codeplug reads."""

from __future__ import annotations

import copy
import difflib
from dataclasses import dataclass, field
from typing import Any, Callable

import yaml

import codeplug as codeplug_module
import config
import device_models
import i18n

MASK = "***"


@dataclass
class ConfigChange:
    """One proposed change. `summary` is an i18n.message (shown with i18n.render());
    `data` the complete new mapping; `target` where it was written ("global" or a codeplug
    name); `key`/`value` the zone setting it changes, for a short machine-readable form."""

    summary: Any  # an i18n.message, or a list of them for a combined change
    data: dict[str, Any]
    target: str
    key: str = ""
    value: Any = None
    tags: list[str] = field(default_factory=list)

    def summary_text(self, language: Callable[[str], str] | None = None) -> str:
        return i18n.render(self.summary, language, separator="; ")

    def as_dict(self, before: dict[str, Any]) -> dict[str, Any]:
        return {
            "summary": i18n.render(self.summary, i18n.english, separator="; "),
            "target": self.target,
            "key": self.key,
            "value": self.value,
            "diff": config_diff(before, self.data),
        }


def expert_mode(data: dict[str, Any]) -> bool:
    # Same default as config.CpgenConfig: absent means on.
    return bool(data.get("expert_mode", True))


def codeplug_name(entry: dict[str, Any]) -> str:
    return f"{entry.get('callsign') or '?'}-{entry.get('device_id') or '?'}"


def codeplug_names(data: dict[str, Any]) -> list[str]:
    return [codeplug_name(entry) for entry in data.get("codeplugs") or [] if isinstance(entry, dict)]


def find_codeplug(data: dict[str, Any], name: str) -> int:
    for index, entry in enumerate(data.get("codeplugs") or []):
        if isinstance(entry, dict) and codeplug_module.same_codeplug_name(codeplug_name(entry), name):
            return index
    raise KeyError(f"no codeplug named {name!r}")


def masked(data: dict[str, Any]) -> dict[str, Any]:
    """`data` with every secret (config.SECRET_FIELD_PATHS) replaced by MASK - for anything
    shown to a model or written to a log."""
    result = copy.deepcopy(data)
    for section, key in config.SECRET_FIELD_PATHS:
        block = result.get(section)
        if isinstance(block, dict) and block.get(key):
            block[key] = MASK
    return result


def config_diff(before: dict[str, Any], after: dict[str, Any]) -> str:
    """Unified YAML diff of two mappings, secrets masked - what the user confirms."""
    def lines(data: dict[str, Any]) -> list[str]:
        return yaml.safe_dump(masked(data), allow_unicode=True, sort_keys=False).splitlines(keepends=True)

    return "".join(difflib.unified_diff(lines(before), lines(after), "before", "after", n=2))


def _zone_block_for_write(data: dict[str, Any], codeplug: str | None) -> tuple[dict[str, Any], str]:
    if codeplug is not None and expert_mode(data):
        entry = data["codeplugs"][find_codeplug(data, codeplug)]
        if not isinstance(entry.get("zones"), dict):
            entry["zones"] = {}
        return entry["zones"], codeplug
    if not isinstance(data.get("zones"), dict):
        data["zones"] = {}
    return data["zones"], "global"


def effective_zone_value(data: dict[str, Any], codeplug: str | None, key: str, default: Any = None) -> Any:
    """The value generation would use for one zone setting of one codeplug (per-codeplug
    override in expert mode, else global)."""
    if codeplug is not None and expert_mode(data):
        entry = (data.get("codeplugs") or [])[find_codeplug(data, codeplug)]
        own = entry.get("zones") if isinstance(entry.get("zones"), dict) else {}
        if key in own:
            return own[key]
    return (data.get("zones") or {}).get(key, default)


def set_zone_value(
    data: dict[str, Any], codeplug: str | None, key: str, value: Any, summary: dict[str, Any],
    tags: list[str] | None = None,
) -> ConfigChange:
    """Set one zone setting (None removes it). The base for every other zone operation."""
    new = copy.deepcopy(data)
    block, target = _zone_block_for_write(new, codeplug)
    if value is None:
        block.pop(key, None)
    else:
        block[key] = copy.deepcopy(value)
    return ConfigChange(summary=summary, data=new, target=target, key=key, value=value, tags=list(tags or []))


def set_countries(data, codeplug, countries: list[str]) -> ConfigChange:
    return set_zone_value(
        data, codeplug, "countries", list(countries),
        i18n.message("Länder: {countries}", countries=[i18n.country_message(c) for c in countries]), ["countries"],
    )


def remove_country(data, codeplug, country: str) -> ConfigChange:
    current = [c for c in effective_zone_value(data, codeplug, "countries", []) or [] if c != country]
    return set_zone_value(
        data, codeplug, "countries", current,
        i18n.message("Land {country} entfernen", country=i18n.country_message(country)), ["countries", "shrink"],
    )


def set_geo_zone_radius(data, codeplug, zone_name: str, radius_km: float) -> ConfigChange:
    zones = copy.deepcopy(effective_zone_value(data, codeplug, "geo_zones", []) or [])
    for zone in zones:
        if isinstance(zone, dict) and zone.get("name") == zone_name:
            old = zone.get("radius_km")
            zone["radius_km"] = round(float(radius_km), 1)
            return set_zone_value(
                data, codeplug, "geo_zones", zones,
                i18n.message(
                    "Geo-Zone {zone}: Radius {old} km -> {new} km",
                    zone=zone_name, old=old, new=zone["radius_km"],
                ),
                ["geo_radius", "shrink" if float(radius_km) < float(old or 0) else "grow"],
            )
    raise KeyError(f"no geo zone named {zone_name!r}")


def remove_list_entry(data, codeplug, key: str, entry: str, summary: dict[str, Any]) -> ConfigChange:
    current = [v for v in effective_zone_value(data, codeplug, key, []) or [] if v != entry]
    return set_zone_value(data, codeplug, key, current, summary, [key, "shrink"])


def remove_dok_zone(data, codeplug, dok: str) -> ConfigChange:
    return remove_list_entry(
        data, codeplug, "dok_zones", dok, i18n.message("OV-Zone {dok} entfernen", dok=dok)
    )


def remove_distrikt_zone(data, codeplug, distrikt: str) -> ConfigChange:
    return remove_list_entry(
        data, codeplug, "dok_distrikt_zones", distrikt,
        i18n.message("Distrikt-Zone {distrikt} entfernen", distrikt=distrikt),
    )


def set_dok_neighbor_degree(data, codeplug, degree: int) -> ConfigChange:
    import codeplug as codeplug_module

    old = codeplug_module.dok_neighbor_degree({"dok_neighbor_degree": effective_zone_value(data, codeplug, "dok_neighbor_degree")})
    return set_zone_value(
        data, codeplug, "dok_neighbor_degree", int(degree),
        i18n.message("OV-Zonen: Nachbar-OVs bis Grad {old} -> {new}", old=old, new=int(degree)),
        ["dok_neighbor_degree", "shrink" if degree < old else "grow"],
    )


def set_flag(data, codeplug, key: str, value: bool, summary: dict[str, Any], tags: list[str]) -> ConfigChange:
    return set_zone_value(data, codeplug, key, bool(value), summary, tags)


def exclude_repeater(data, codeplug, callsign: str) -> ConfigChange:
    current = list(effective_zone_value(data, codeplug, "exclude_repeaters", []) or [])
    if callsign.upper() not in {str(c).upper() for c in current}:
        current.append(callsign.upper())
    return set_zone_value(
        data, codeplug, "exclude_repeaters", sorted(current),
        i18n.message("Relais {callsign} nie aufnehmen", callsign=callsign.upper()), ["pin"],
    )


def reset_radio_parameters(data: dict[str, Any], codeplug: str) -> ConfigChange:
    """Radio Horizon parameters of `codeplug` back to a new user's defaults, so the shipped
    DOK list can serve its DOK zones (radiohorizon_zones.shipped_list_mismatches()). Expert
    mode writes explicit defaults into the codeplug only - other codeplugs keep their own
    stations; without expert mode the global values are the codeplug's, so those change."""
    import dataclasses

    import radiohorizon
    import radiohorizon_zones

    new = copy.deepcopy(data)
    repeater_station = dataclasses.asdict(radiohorizon.REPEATER_PRESET)
    radio_station = dataclasses.asdict(radiohorizon.HANDHELD_PRESET)
    radio_height = radiohorizon.DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M["handheld"]
    device = {"antenna_height_preset": "handheld", "antenna_height_m": radio_height,
              "radio_power": True, "station": radio_station}
    # Owner: each value goes where the codeplug takes it from. Writing into a codeplug
    # whose own settings are off switched them on ("eigene Zoneneinstellungen sind wieder
    # an", DECISIONS #574): a codeplug without its own value inherits the global one.
    entry = new["codeplugs"][find_codeplug(new, codeplug)]
    expert = expert_mode(new)
    targets = set()
    if expert and isinstance(entry.get("radiohorizon_device"), dict):
        entry["radiohorizon_device"] = device
        targets.add(codeplug)
    else:
        new["radiohorizon_device"] = device
        targets.add("global")
    if expert and isinstance(entry.get("radiohorizon_repeater"), dict):
        entry["radiohorizon_repeater"] = {"antenna_height_m": 20.0, "station": repeater_station}
        targets.add(codeplug)
    else:
        general: dict[str, Any] = new["radiohorizon"] if isinstance(new.get("radiohorizon"), dict) else {}
        general["repeater_antenna_height_m"] = 20.0
        general["repeater"] = repeater_station
        presets = general.get("radio_antenna_height_presets_m")
        if isinstance(presets, dict):
            presets["handheld"] = radio_height
        new["radiohorizon"] = general
        targets.add("global")
    own_zones = entry.get("zones") if isinstance(entry.get("zones"), dict) else {}
    if expert and "coverage_min_quality_percent" in own_zones:
        block = own_zones
        targets.add(codeplug)
    else:
        block, _target = _zone_block_for_write(new, None)
        targets.add("global")
    target = codeplug if targets == {codeplug} else "global"
    block["coverage_min_quality_percent"] = radiohorizon_zones.DEFAULT_MIN_DIRECTION_QUALITY_PERCENT
    return ConfigChange(
        summary=i18n.message("Funkparameter auf Standard zurückgesetzt: {codeplug}", codeplug=codeplug),
        data=new, target=target, key="radiohorizon", tags=["radiohorizon"],
    )


# Codeplug.generate_zones() arguments that cpgen fills itself, never from the "zones:" block.
_COMPUTED_ZONE_ARGUMENTS = frozenset({
    "self", "model", "repeaters", "ov_channels", "ov_sites", "cept_frequencies_data",
    "geo_zone_extra_repeaters", "dok_zone_extra_repeaters", "dok_distrikt_zone_extra_repeaters",
    "included_global_coverage", "no_country_zone_countries", "zone_ranking",
    "global_geo_zone_contents", "global_dok_zone_contents", "global_dok_distrikt_zone_contents",
})
# "zones:" keys cpgen reads before generate_zones() (pins, imported global zones).
_EXTRA_ZONE_OPTIONS = ("exclude_repeaters", "include_global_geo_zones", "include_global_dok_zones",
                       "include_global_dok_distrikt_zones")


def zone_options() -> dict[str, Any]:
    """Every key of a "zones:" block with its default - Codeplug.generate_zones()'s own
    keyword arguments, so a new option is settable here the moment generation knows it
    (owner: "Per MCP maximale Kontrolle über inhalte generierte Zonen")."""
    import inspect

    options = {
        name: (None if parameter.default is inspect.Parameter.empty else parameter.default)
        for name, parameter in inspect.signature(codeplug_module.Codeplug.generate_zones).parameters.items()
        if name not in _COMPUTED_ZONE_ARGUMENTS
    }
    options.update({name: None for name in _EXTRA_ZONE_OPTIONS})
    return {name: list(value) if isinstance(value, tuple) else value for name, value in options.items()}


def _check_option_value(key: str, value: Any, default: Any) -> None:
    """The value's type matches the option's default (None takes anything but keeps None =
    remove): a wrong type would only fail later, inside generation."""
    if value is None or default is None:
        return
    if isinstance(default, bool):
        ok = isinstance(value, bool)
    elif isinstance(default, (int, float)):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    else:
        ok = isinstance(value, type(default))
    if not ok:
        raise ValueError(f"{key} takes a {type(default).__name__}, not {type(value).__name__}")


def set_zone_option(data, codeplug, key: str, value: Any) -> ConfigChange:
    """Any "zones:" option (zone_options()); None removes it, so the default applies."""
    options = zone_options()
    if key not in options:
        raise KeyError(f"unknown zone option {key!r}; known: {', '.join(sorted(options))}")
    _check_option_value(key, value, options[key])
    return set_zone_value(
        data, codeplug, key, value,
        i18n.message("Zoneneinstellung {key}: {value}", key=key, value="-" if value is None else str(value)),
        ["zone_option"],
    )


def add_list_entry(data, codeplug, key: str, entry: str, summary: dict[str, Any]) -> ConfigChange:
    current = list(effective_zone_value(data, codeplug, key, []) or [])
    if entry not in current:
        current.append(entry)
    return set_zone_value(data, codeplug, key, current, summary, [key, "grow"])


def add_dok_zone(data, codeplug, dok: str) -> ConfigChange:
    return add_list_entry(data, codeplug, "dok_zones", str(dok).upper(),
                          i18n.message("OV-Zone {dok} hinzufügen", dok=str(dok).upper()))


def add_distrikt_zone(data, codeplug, distrikt: str) -> ConfigChange:
    return add_list_entry(data, codeplug, "dok_distrikt_zones", str(distrikt).upper(),
                          i18n.message("Distrikt-Zone {distrikt} hinzufügen", distrikt=str(distrikt).upper()))


# Which list names a zone for DMR/GPS roaming and the scan list, by zone kind (config keys).
_ZONE_FLAG_KEYS = {
    ("roaming", "geo"): "roaming_zone_names", ("roaming", "dok"): "roaming_dok_zones",
    ("roaming", "distrikt"): "roaming_distrikt_zones",
    ("gps_roaming", "geo"): "gps_roaming_zone_names", ("gps_roaming", "dok"): "gps_roaming_dok_zones",
    ("gps_roaming", "distrikt"): "gps_roaming_distrikt_zones",
    ("scan_list", "geo"): "scan_zone_names", ("scan_list", "dok"): "scan_dok_zones",
    ("scan_list", "distrikt"): "scan_distrikt_zones",
}


def set_zone_flag(data, codeplug, flag: str, kind: str, zone: str, on: bool) -> ConfigChange:
    """Switch DMR roaming, GPS roaming or the scan list on/off for one geo zone (by name),
    OV zone (DOK) or Distrikt zone. Whether the device has the feature shows in the
    simulation (a device without it ignores the list)."""
    key = _ZONE_FLAG_KEYS.get((flag, kind))
    if key is None:
        raise ValueError(f"flag must be roaming, gps_roaming or scan_list and kind geo, dok or distrikt, "
                         f"not {flag!r}/{kind!r}")
    current = [str(value) for value in effective_zone_value(data, codeplug, key, []) or []]
    current = [value for value in current if value != zone] + ([zone] if on else [])
    return set_zone_value(
        data, codeplug, key, current,
        i18n.message("{flag} für Zone {zone} an", flag=flag, zone=zone) if on
        else i18n.message("{flag} für Zone {zone} aus", flag=flag, zone=zone),
        [key, "zone_flag"],
    )


def set_geo_zone(data, codeplug, zone: dict[str, Any]) -> ConfigChange:
    """Add a geo zone or replace the one with the same name (a "geo_zones" entry, as in
    cpgen-config.yaml.example: name, mode, points, radius_km, ...)."""
    if not isinstance(zone, dict) or not str(zone.get("name") or "").strip():
        raise ValueError("a geo zone is a mapping with at least a name")
    zones = [z for z in copy.deepcopy(effective_zone_value(data, codeplug, "geo_zones", []) or [])
             if not (isinstance(z, dict) and z.get("name") == zone["name"])]
    zones.append(copy.deepcopy(zone))
    return set_zone_value(data, codeplug, "geo_zones", zones,
                          i18n.message("Geo-Zone {zone} setzen", zone=zone["name"]), ["geo_zone", "grow"])


def remove_geo_zone(data, codeplug, zone_name: str) -> ConfigChange:
    zones = copy.deepcopy(effective_zone_value(data, codeplug, "geo_zones", []) or [])
    kept = [z for z in zones if not (isinstance(z, dict) and z.get("name") == zone_name)]
    if len(kept) == len(zones):
        raise KeyError(f"no geo zone named {zone_name!r}")
    return set_zone_value(data, codeplug, "geo_zones", kept,
                          i18n.message("Geo-Zone {zone} entfernen", zone=zone_name), ["geo_zone", "shrink"])


def set_geo_zone_enabled(data, codeplug, zone_name: str, on: bool) -> ConfigChange:
    """Switch one geo zone on/off and keep it (its "enabled", as the GUI's check box)."""
    zones = copy.deepcopy(effective_zone_value(data, codeplug, "geo_zones", []) or [])
    for zone in zones:
        if isinstance(zone, dict) and zone.get("name") == zone_name:
            zone["enabled"] = bool(on)
            break
    else:
        raise KeyError(f"no geo zone named {zone_name!r}")
    return set_zone_value(
        data, codeplug, "geo_zones", zones,
        i18n.message("Geo-Zone {zone} an", zone=zone_name) if on else i18n.message("Geo-Zone {zone} aus", zone=zone_name),
        ["geo_zone", "grow" if on else "shrink"],
    )


# Codeplug identity and per-radio settings a tool may set, with their type. Others (zones,
# talkgroups, contacts, business radio) have their own operations or none.
CODEPLUG_FIELDS: dict[str, type] = {
    "dmr_id": int, "nxdn_id": int, "aprs_ssid": str, "aprs_symbol_table": str, "aprs_symbol_code": str, "aprs_via": str,
    "tx_power": str,
    "dmr_channels": bool, "c4fm_channels": bool, "p25_channels": bool, "nxdn_channels": bool,
}
# Those of CODEPLUG_FIELDS that belong to a manufacturer's own config class: any other class
# refuses the whole file for them.
_BACKEND_FIELDS = frozenset({"aprs_via"} | {key for key, kind in CODEPLUG_FIELDS.items() if kind is bool})
APRS_VIAS = ("rf", "dmr", "both")


def set_codeplug_field(data, codeplug, key: str, value: Any) -> ConfigChange:
    """One per-codeplug setting of CODEPLUG_FIELDS; None removes it (the default applies)."""
    kind = CODEPLUG_FIELDS.get(key)
    if kind is None:
        raise KeyError(f"unknown codeplug setting {key!r}; known: {', '.join(CODEPLUG_FIELDS)}")
    if value is not None and key in _BACKEND_FIELDS:
        manufacturer = data["codeplugs"][find_codeplug(data, codeplug)].get("manufacturer") or "Anytone"
        if key not in device_models.config_fields(manufacturer):
            raise ValueError(f"{key} is no setting of a {manufacturer} radio")
    if value is not None and kind is bool:
        if not isinstance(value, bool):
            raise ValueError(f"{key} takes true or false")
    elif value is not None and kind is int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 16_777_215:
            raise ValueError(f"{key} takes a DMR ID (1-16777215)")
    elif value is not None:
        text = str(value).strip()
        if key == "aprs_via" and text not in APRS_VIAS:
            raise ValueError(f"aprs_via takes one of {', '.join(APRS_VIAS)}")
        if key == "tx_power":
            entry = data["codeplugs"][find_codeplug(data, codeplug)]
            levels = device_models.tx_power_values(entry.get("manufacturer") or "Anytone", entry.get("model") or "")
            if text not in levels:
                raise ValueError(f"tx_power takes one of {', '.join(levels)} on this radio")
        if key == "aprs_ssid" and not (text.isdigit() and 0 <= int(text) <= 15):
            raise ValueError("aprs_ssid takes 0-15")
        if key in ("aprs_symbol_table", "aprs_symbol_code") and len(text) != 1:
            raise ValueError(f"{key} takes one character")
        value = text
    new = copy.deepcopy(data)
    entry = new["codeplugs"][find_codeplug(new, codeplug)]
    if value is None:
        entry.pop(key, None)
    else:
        entry[key] = value
    return ConfigChange(
        summary=i18n.message("{codeplug}: {key} = {value}", codeplug=codeplug, key=key,
                             value="-" if value is None else str(value)),
        data=new, target=codeplug, key=key, value=value, tags=["codeplug_field"],
    )


def set_device(data, codeplug, manufacturer: str, model: str) -> ConfigChange:
    """The radio a codeplug is built for. Its name (callsign-device_id) and zones stay; a
    setting only the old manufacturer has is removed, because the new one's config class
    would refuse the whole file for it."""
    manufacturer, model = device_models.find_device(str(manufacturer), str(model))
    new = copy.deepcopy(data)
    entry = new["codeplugs"][find_codeplug(new, codeplug)]
    obsolete = (device_models.config_fields(entry.get("manufacturer") or "Anytone")
                - device_models.config_fields(manufacturer))
    for key in obsolete & entry.keys():
        del entry[key]
    entry["manufacturer"], entry["model"] = manufacturer, model
    if entry.get("tx_power") not in device_models.tx_power_values(manufacturer, model):
        entry.pop("tx_power", None)  # the new radio has no such level: its highest applies
    return ConfigChange(
        summary=i18n.message("{codeplug}: Gerät {manufacturer} {model}", codeplug=codeplug,
                             manufacturer=manufacturer, model=model),
        data=new, target=codeplug, key="model", value=model, tags=["codeplug_field"],
    )


def _new_codeplug_entry(data: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    name = codeplug_name(entry)
    if any(codeplug_module.same_codeplug_name(name, other) for other in codeplug_names(data)):
        raise ValueError(f"a codeplug named {name!r} exists already")
    new = copy.deepcopy(data)
    new.setdefault("codeplugs", []).append(entry)
    return new


def add_codeplug(data, _codeplug, callsign: str, device_id: str, manufacturer: str, model: str) -> ConfigChange:
    """A new codeplug with the same fields as NewCodeplugWizard's add mode: identity only,
    so it uses the global zones. (`_codeplug` keeps the operations' common signature.)"""
    callsign, device_id = str(callsign).strip().upper(), str(device_id).strip()
    if not callsign or not device_id:
        raise ValueError("add_codeplug needs callsign and device_id")
    manufacturer, model = device_models.find_device(str(manufacturer), str(model))
    entry = {"callsign": callsign, "device_id": device_id, "manufacturer": manufacturer, "model": model}
    name = codeplug_name(entry)
    return ConfigChange(summary=i18n.message("Neuer Codeplug {name}", name=name),
                        data=_new_codeplug_entry(data, entry), target=name, tags=["codeplug", "grow"])


def copy_codeplug(data, codeplug, device_id: str) -> ConfigChange:
    """A copy of `codeplug` under a new device ID (as "Codeplug klonen"). Without its own
    business radio block: a tool never configures business radio (DECISIONS #627), and a
    copied block would be a new one."""
    entry = copy.deepcopy(data["codeplugs"][find_codeplug(data, codeplug)])
    entry["device_id"] = str(device_id).strip()
    if not entry["device_id"]:
        raise ValueError("copy_codeplug needs a device_id")
    entry.pop("business_radio", None)
    name = codeplug_name(entry)
    return ConfigChange(summary=i18n.message("Codeplug {source} kopiert als {name}", source=codeplug, name=name),
                        data=_new_codeplug_entry(data, entry), target=name, tags=["codeplug", "grow"])


def remove_codeplug(data, codeplug) -> ConfigChange:
    new = copy.deepcopy(data)
    del new["codeplugs"][find_codeplug(new, codeplug)]
    return ConfigChange(summary=i18n.message("Codeplug {name} entfernen", name=codeplug),
                        data=new, target=codeplug, tags=["codeplug", "shrink"])


# Settings that switch a radio to transmit outside amateur radio: the GUI asks first
# (license-free bands, "Senden erlauben (in DL verboten)"), so a tool may only switch them off.
TRANSMIT_CONFIRM_ZONE_OPTIONS = frozenset({"pmr_tx", "freenet_tx", "lpd_tx"})


def set_business_radio_enabled(data, enabled: bool) -> ConfigChange:
    """The global business radio switch (expert mode only in the GUI). Off keeps the rows
    saved; generation ignores them."""
    new = copy.deepcopy(data)
    block = new.get("business_radio") if isinstance(new.get("business_radio"), dict) else {}
    block["enabled"] = bool(enabled)
    new["business_radio"] = block
    summary = i18n.message("Betriebsfunk einschalten") if enabled else i18n.message("Betriebsfunk ausschalten")
    return ConfigChange(summary=summary, data=new, target="global", key="business_radio.enabled",
                        value=bool(enabled), tags=["business_radio"])


def set_business_radio_rows(data, codeplug: str | None, rows: list[dict[str, Any]] | None) -> ConfigChange:
    """The business radio rows (business_radio.py) - global, or a codeplug's own override in
    expert mode; None removes that override so the codeplug takes the global rows again."""
    new = copy.deepcopy(data)
    target = "global"
    if codeplug is not None and expert_mode(new):
        entry = new["codeplugs"][find_codeplug(new, codeplug)]
        target = codeplug
        if rows is None:
            entry.pop("business_radio", None)
        else:
            own = entry.get("business_radio") if isinstance(entry.get("business_radio"), dict) else {}
            entry["business_radio"] = {**own, "frequencies": copy.deepcopy(list(rows))}
    else:
        block = new.get("business_radio") if isinstance(new.get("business_radio"), dict) else {}
        block["frequencies"] = copy.deepcopy(list(rows or []))
        new["business_radio"] = block
    count = sum(1 for row in rows or [] if isinstance(row, dict) and row.get("active"))
    return ConfigChange(
        summary=i18n.message("Betriebsfunk: {count} aktive Kanäle", count=count), data=new,
        target=target, key="business_radio.frequencies", value=rows, tags=["business_radio"],
    )


class BusinessRadioLockedError(ValueError):
    """A change from the MCP server/assistant would configure business radio."""


def _business_radio_view(data: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """What business radio generation would use: the global block and each codeplug's own,
    after the marine migration - so setting an old `marine:` zone flag counts as well."""
    import business_radio

    effective = business_radio.migrate_marine_config(data) or data
    own = {codeplug_name(entry): entry.get("business_radio")
           for entry in effective.get("codeplugs") or [] if isinstance(entry, dict)}
    return effective.get("business_radio"), own


def _tx_power_view(data: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    return {codeplug_name(entry): ((entry.get("manufacturer"), entry.get("model")), entry.get("tx_power"))
            for entry in data.get("codeplugs") or [] if isinstance(entry, dict)}


def ensure_business_radio_untouched(before: dict[str, Any], after: dict[str, Any]) -> None:
    """Owner, unchangeable (DECISIONS #627): business radio is never configured over MCP.
    Raises when `after` changes the global block, a kept codeplug's own block, or gives a new
    codeplug one - or changes the transmit power level (tx_power) on a radio with business radio
    switched on, whose channels it caps too. Reading it stays allowed; only the GUI (and the
    user's own editor) set it."""
    global_before, own_before = _business_radio_view(before)
    global_after, own_after = _business_radio_view(after)
    changed = global_before != global_after or any(
        own_before.get(name) != block if name in own_before else block is not None
        for name, block in own_after.items()
    )
    levels_before = _tx_power_view(before)
    for name, (radio, level) in _tx_power_view(after).items():
        block = own_after.get(name) if own_after.get(name) is not None else global_after
        if name in levels_before and isinstance(block, dict) and block.get("enabled"):
            changed = changed or (levels_before[name][0] == radio and levels_before[name][1] != level)
    if changed:
        raise BusinessRadioLockedError(
            "business radio (Betriebsfunk) is never configured through the assistant or MCP - "
            "only by the user in the cpgen GUI (owner rule, DECISIONS #627)"
        )


def migrate_marine_to_business_radio(data) -> ConfigChange | None:
    """The license-free marine zone moved into business radio (business_radio.
    migrate_marine_config()); None when the config has no marine flag left."""
    import business_radio

    new = business_radio.migrate_marine_config(data)
    if new is None:
        return None
    return ConfigChange(
        summary=i18n.message("Seefunkkanäle in den Betriebsfunk übernommen (nur Empfang)"),
        data=new, target="global", key="business_radio", value=None, tags=["business_radio", "migration"],
    )


def summarize_intent(data: dict[str, Any], codeplug: str | None = None) -> list[dict[str, Any]]:
    """What the configuration is evidently meant to do, as i18n.messages - the basis for
    recommendations that keep the user's intent ("keep the home area, drop the far
    country zones") instead of only counting channels."""
    names = [codeplug] if codeplug else codeplug_names(data)
    result: list[dict[str, Any]] = []
    for name in names:
        index = find_codeplug(data, name)
        entry = data["codeplugs"][index]
        result.append(i18n.message(
            "{name}: {manufacturer} {model}", name=name,
            manufacturer=entry.get("manufacturer") or "Anytone", model=entry.get("model") or "?",
        ))
        countries = effective_zone_value(data, name, "countries", []) or []
        if countries:
            result.append(i18n.message(
                "Länder (alle Relais als Länderzonen): {countries}",
                countries=[i18n.country_message(c) for c in countries],
            ))
        if effective_zone_value(data, name, "generate_country_zones", True) is False:
            result.append(i18n.message("Keine Länderzonen - nur gezielte Zonen"))
        for zone in effective_zone_value(data, name, "geo_zones", []) or []:
            if isinstance(zone, dict):
                result.append(i18n.message(
                    "Geo-Zone {zone}: {mode}, {radius} km um {points}",
                    zone=zone.get("name"), mode=zone.get("mode") or "area", radius=zone.get("radius_km"),
                    points=", ".join(str(p) for p in zone.get("points") or []),
                ))
        doks = effective_zone_value(data, name, "dok_zones", []) or []
        if doks:
            result.append(i18n.message("OV-Zonen: {doks}", doks=", ".join(doks)))
        distrikte = effective_zone_value(data, name, "dok_distrikt_zones", []) or []
        if distrikte:
            result.append(i18n.message("Distrikt-Zonen: {distrikte}", distrikte=", ".join(distrikte)))
        excluded = effective_zone_value(data, name, "exclude_repeaters", []) or []
        if excluded:
            result.append(i18n.message("Nie aufnehmen: {callsigns}", callsigns=", ".join(excluded)))
    return result
