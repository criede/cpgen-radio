"""The radios cpgen builds codeplugs for: which manufacturers and models exist, what each can do
and what each holds. The GUI's model selection and the MCP tools both read it, so neither has a
second list of radios (DECISIONS #688). The numbers stay in the manufacturer modules, next to
their sources; nothing here is a copy.
"""

from __future__ import annotations

import dataclasses
import importlib
from typing import Any

import tx_power

MANUFACTURERS = ["Anytone", "OpenGD77", "Hytera", "VGC", "RadioFoundry"]
# No scan-list concept in the generated codeplug.
NO_SCAN_LIST_MANUFACTURERS = frozenset({"OpenGD77", "VGC", "RadioFoundry"})
# No DMR roaming zones. RadioFoundry has them: its zone flags are set by cpgen's own transfer
# (radiofoundry_cps.set_zone_roaming()); it has no GPS roaming.
NO_ROAMING_MANUFACTURERS = frozenset({"OpenGD77", "VGC"})
NO_GPS_ROAMING_MANUFACTURERS = frozenset({"Hytera", "RadioFoundry"})

# Codeplug.manufacturer -> (module, its model registry, its per-codeplug config class).
_REGISTRIES = {
    "Anytone": ("anytone", "ANYTONE_MODELS", "AnytoneConfig"),
    "OpenGD77": ("opengd77", "OPENGD77_MODELS", "OpenGD77Config"),
    "Hytera": ("hytera", "HYTERA_MODELS", "HyteraConfig"),
    "VGC": ("vgc", "VGC_MODELS", "VgcConfig"),
    "RadioFoundry": ("radiofoundry", "RADIOFOUNDRY_MODELS", "RadioFoundryConfig"),
}

# {limit as codeplug_analysis.LimitUsage names it (diagnose), or the part it limits ->
# model attribute}. A model without the attribute has no such limit.
_LIMIT_ATTRIBUTES = {
    "channels": "max_channels", "zones": "max_zones", "channels_per_zone": "max_channels_per_zone",
    "contacts": "max_contacts", "roaming_channels": "max_roaming_channels",
    "roaming_channels_per_zone": "max_roaming_channels_per_zone", "roaming_zones": "max_roaming_zones",
    "gps_roaming_zones": "max_gps_roaming_zones",
    "channels_per_roaming_zone": "max_channels_per_roaming_zone",
    "scan_list_channels": "max_scan_list_channels", "scan_lists": "max_scan_lists",
    "radio_alias": "radio_alias_max_length", "receive_group_lists": "max_tg_lists",
    "contacts_per_receive_group_list": "max_contacts_per_tg_list",
    "channel_name_length": "channel_name_max_length", "zone_name_length": "zone_name_max_length",
    "satellites": "satellite_capacity",
}


def manufacturer_models(manufacturer: str) -> dict[str, Any]:
    """{model name -> model object} of one manufacturer; none for an unknown one."""
    if manufacturer not in _REGISTRIES:
        return {}
    module_name, attribute, _config_class = _REGISTRIES[manufacturer]
    return getattr(importlib.import_module(module_name), attribute)


def device_model(manufacturer: str, model_name: str) -> Any:
    """The model object, None if unknown - so callers read the model's own fields instead of
    branching on the manufacturer."""
    import hytera

    return manufacturer_models(manufacturer).get(
        hytera.resolve_model_name(model_name) if manufacturer == "Hytera" else model_name)


def find_device(manufacturer: str, model_name: str) -> tuple[str, str]:
    """(manufacturer, model) as the config spells them, any case accepted; ValueError naming
    the valid ones otherwise - a misspelled model would only fail at the next generation."""
    maker = next((name for name in MANUFACTURERS if name.lower() == manufacturer.strip().lower()), None)
    if maker is None:
        raise ValueError(f"unknown manufacturer {manufacturer!r}; known: {', '.join(MANUFACTURERS)}")
    models = manufacturer_models(maker)
    model = next((name for name in models if name.lower() == model_name.strip().lower()), None)
    if model is None:
        raise ValueError(f"unknown {maker} model {model_name!r}; known: {', '.join(sorted(models))}")
    return maker, model


def tx_power_values(manufacturer: str, model_name: str) -> list[str]:
    """What a codeplug's "tx_power" may be on this radio: its levels, lowest first, and "auto"
    where their watts are known; none for an unknown radio."""
    model = device_model(manufacturer, model_name)
    return tx_power.level_keys(model) + ([tx_power.AUTOMATIC] if tx_power.supports_automatic(model) else [])


def config_fields(manufacturer: str) -> frozenset[str]:
    """The fields of the manufacturer's own config class: what a "codeplugs:" entry may set
    for its radios. Another manufacturer's class refuses a field it does not have."""
    if manufacturer not in _REGISTRIES:
        return frozenset()
    module_name, _attribute, class_name = _REGISTRIES[manufacturer]
    config_class = getattr(importlib.import_module(module_name), class_name)
    return frozenset(field.name for field in dataclasses.fields(config_class))


def device_info(manufacturer: str, model: Any) -> dict[str, Any]:
    """One radio as data: limits, bands, modes and what it can do."""
    info: dict[str, Any] = {
        "manufacturer": manufacturer, "model": model.name,
        "limits": {
            key: value for key, attribute in _LIMIT_ATTRIBUTES.items()
            if (value := getattr(model, attribute, None)) is not None
        },
        "bands": list(model.bands), "modes": sorted(model.modes),
        "scan_lists": (manufacturer not in NO_SCAN_LIST_MANUFACTURERS
                       and getattr(model, "scan_lists_supported", True)),
        "roaming": manufacturer not in NO_ROAMING_MANUFACTURERS,
        "gps_roaming": manufacturer not in NO_ROAMING_MANUFACTURERS | NO_GPS_ROAMING_MANUFACTURERS,
        # Lowest first; a codeplug's "tx_power" takes one of them, without it the last applies.
        "power_levels": [{"level": level.key, "watts": level.text(model.bands) or None} for level in model.power_levels],
        "automatic_power": tx_power.supports_automatic(model),  # may tx_power be "auto"
        "country_zones": getattr(model, "country_zones", True),
        "analog_aprs": getattr(model, "analog_aprs", True), "dmr_aprs": getattr(model, "dmr_aprs", True),
    }
    if optional := getattr(model, "optional_modes", ()):  # the firmware may lack them: a codeplug's switches
        info["mode_switches"] = {entry.mode: {"key": entry.key, "default": entry.default} for entry in optional}
    if status := getattr(model, "status", None):  # RadioFoundry: state of the firmware port
        info["firmware_status"] = status
    return info
