"""Additional qdmr YAML, adapted from the final native tables (no second zone build).

Schema: https://github.com/hmatuschek/qdmr/tree/master/test/data and lib/channel.hh.
The target is selected in qdmr, not stored as an invented YAML property. Explicit
model allowlists prevent new cpgen devices from accidentally inheriting support.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any

import yaml

from anytone import ANYTONE_MODELS, _csv_safe_value, build_radio_id_rows
from ov_frequenzen import latlon_to_maidenhead
from codeplug import (
    Codeplug, DEFAULT_CONTACT_TALKGROUP_ID, DEFAULT_CONTACT_TALKGROUP_NAME,
    aprs_path_hops, build_receive_group_lists,
)


TARGETS = {
    "Anytone": {
        "AT-D868UV": "d868uv",
        "AT-D878UV": "d878uv", "AT-D878UV Plus": "d878uv",
        "AT-D878UV II": "d878uv2", "AT-D878UV II Plus": "d878uv2",
        "AT-D168UV": "d168uv",
        "AT-D578UV": "d578uv", "AT-D578UV Plus": "d578uv",
        "AT-D578UV III": "d578uv", "AT-D578UV III Pro": "d578uv",
        # qdmr has no AT-D890UV-specific target at all (see _UNOFFICIAL_TARGETS below) -
        # explicitly requested anyway: "bau die qdmr datei auch für das 890, obwohl das
        # aktuell noch nicht untestützt wird. bau es wie das 878" - reusing the plain d878uv
        # target on a best-effort basis. The one real column-shape difference this actually
        # needs to survive (AnytoneModel.contact_column_name - the AT-D890UV alone names its
        # digital-contact column "Contact/Talk Group" instead of every other model's plain
        # "Contact") is already handled below via that same per-model field, not hardcoded
        # here - see build_files()'s own comment on it.
        "AT-D890UV": "d878uv",
    },
    "OpenGD77": {
        "GD77": "opengd77", "GD77s": "opengd77", "DM1801": "opengd77",
        "RD5R": "opengd77", "MD9600/RT90": "openuv380",
        "MD-UV380RT/RT3S": "openuv380", "MD-UV380RT GPS/RT3S GPS": "openuv380",
        "DM-1701/RT-84": "openuv380", "MD-2017/RT-82": "openuv380",
    },
}

# Device types mapped to a qdmr target qdmr itself doesn't actually list as supporting that
# exact model (see TARGETS' own comment on AT-D890UV) - build_files() adds an extra warning
# paragraph to qdmr/README.md for these, on top of the normal caveats every export gets,
# since "Target: d878uv" alone would otherwise read as an officially confirmed match.
_UNOFFICIAL_TARGETS = {"AT-D890UV"}

# qdmr's FMAPRSSystem::Icon enum follows the APRS primary-table ASCII order from "!".
# The secondary table has no distinct YAML enum and must fall back to qdmr's None value.
APRS_ICONS = (
    "PoliceStation None Digipeater Phone DXCluster HFGateway SmallPlane MobileSatelliteStation "
    "WheelChair Snowmobile RedCross BoyScout Home X RedDot Circle0 Circle1 Circle2 Circle3 Circle4 "
    "Circle5 Circle6 Circle7 Circle8 Circle9 Fire Campground Motorcycle RailEngine Car FileServer "
    "HCFuture AidStation BBS Canoe Eyeball Tractor GridSquare Hotel TCPIP School Logon MacOS "
    "NTSStation Balloon PoliceCar TBD RV Shuttle SSTV Bus ATV WXService Helo Yacht Windows Jogger "
    "Triangle PBBS LargePlane WXStation DishAntenna Ambulance Bike ICP FireStation Horse FireTruck "
    "Glider Hospital IOTA Jeep SmallTruck Laptop MicE Node EOC Rover Grid Antenna PowerBoat "
    "TruckStop TruckLarge Van Water XAPRS Yagi Shelter"
).split()


# OpenGD77's "Power" column as qdmr names, which its encoder turns back into the same step
# (opengd77base_codeplug.cc setPower(): Min 1, Low 3, Mid 6). "Master" stays High, as before.
POWER_NAMES = {"Master": "High", "P1": "Min", "P3": "Low", "P6": "Mid"}


def _rows(codeplug: Codeplug, filename: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(codeplug.files[filename].decode("utf-8-sig"))))


def _aprs_icon(table: str, code: str) -> str:
    if table != "/" or len(code) != 1:
        return "None"
    index = ord(code) - ord("!")
    return APRS_ICONS[index] if 0 <= index < len(APRS_ICONS) else "None"


def _positioning(codeplug: Codeplug, anytone: bool, rows: list[dict[str, str]], contact) -> tuple[list[dict[str, Any]], dict[int, str]]:
    systems: list[dict[str, Any]] = []
    digital_ids: dict[int, str] = {}
    if anytone:
        aprs_rows = _rows(codeplug, "APRS.CSV")
        if not aprs_rows:
            return systems, digital_ids
        aprs = aprs_rows[0]
        period = int(aprs.get("APRS Auto TX Interval[s]") or 0)
        fm_revert = next((
            f"ch{i}" for i, row in enumerate(rows, 1)
            if row["Channel Type"] == "A-Analog"
            and abs(float(row["Transmit Frequency"]) - float(aprs["Transmission Frequency [MHz]"])) < 0.00001
        ), None)
        fm_system: dict[str, Any] = {
            "id": "aprs_fm", "name": "FM APRS", "period": period,
            "icon": _aprs_icon(aprs.get("APRS Symbol Table", ""), aprs.get("APRS Map Icon", "")),
            "message": aprs.get("Enter Your Sending Text", ""),
            "destination": f"{aprs.get('TOCALL', '')}-{aprs.get('TOCALL SSID', '0')}",
            "source": f"{aprs.get('Your Call Sign', '')}-{aprs.get('Your SSID', '0')}",
            "path": aprs_path_hops(aprs.get("Digipeater Path", ""), strict=False),
            "anytone": {
                "txDelay": f"{int(aprs.get('Transmit Delay[ms]') or 0)} ms",
                "preWaveDelay": f"{int(aprs.get('Prewave Time[ms]') or 0)} ms",
                "passAll": False,
                "reportPosition": aprs.get("POSITION") == "1",
                "reportMicE": aprs.get("MIC-E") == "1",
                "reportObject": aprs.get("OBJECT") == "1",
                "reportItem": aprs.get("ITEM") == "1",
                "reportMessage": aprs.get("MESSAGE") == "1",
                "reportWeather": aprs.get("WX REPORT") == "1",
                "reportNMEA": aprs.get("NMEA REPORT") == "1",
                "reportStatus": aprs.get("STATUS REPORT") == "1",
                "reportOther": aprs.get("OTHER") == "1",
            },
        }
        if fm_revert is not None:
            fm_system["revert"] = fm_revert
        systems.append({"aprs": fm_system})
        for slot in range(1, 9):
            number = int(aprs.get(f"Aprs Tg{slot}") or 0)
            if not number:
                continue
            identifier = f"aprs_dmr{slot}"
            digital_ids[slot] = identifier
            systems.append({"dmr": {
                "id": identifier, "name": f"DMR APRS {slot}", "period": period,
                "contact": contact(number, f"DMR APRS {number}"),
            }})
        return systems, digital_ids

    aprs_rows = _rows(codeplug, "APRS.csv") if "APRS.csv" in codeplug.files else []
    if not aprs_rows:
        return systems, digital_ids
    aprs = aprs_rows[0]
    path = [
        f"{aprs[key]}-{aprs[f'{key} SSID']}"
        for key in ("Via1", "Via2") if aprs.get(key)
    ]
    systems.append({"aprs": {
        "id": "aprs_fm", "name": aprs.get("APRS config Name") or "FM APRS",
        "icon": _aprs_icon(aprs.get("Icon table", ""), aprs.get("Icon", "")),
        "message": aprs.get("Comment text", ""),
        "source": f"{codeplug.callsign}-{aprs.get('SSID', '0')}", "destination": "APRS-0",
        "path": path,
    }})
    return systems, digital_ids


def build_document(codeplug: Codeplug) -> dict[str, Any]:
    """The qdmr 0.15 YAML document of `codeplug`'s final native tables (AnyTone or the
    OpenGD77 table set). Shared by build_files() and radiofoundry.py, whose Codeplug Editor
    opens the same YAML (one writer, not two)."""
    anytone = codeplug.manufacturer == "Anytone"
    rows = _rows(codeplug, "Channel.CSV" if anytone else "Channels.csv")
    # AnytoneModel.contact_column_name - Channel.CSV's own digital-contact column is
    # "Contact" on every model except the AT-D890UV, which alone calls it "Contact/Talk
    # Group" (see anytone.py's own AnytoneModel docstring) - resolved here instead of
    # hardcoded "Contact" so AT-D890UV support (see TARGETS' own comment on it) actually
    # works instead of a guaranteed KeyError on the very first digital channel row.
    contact_column = ANYTONE_MODELS[codeplug.device_type].contact_column_name if anytone else ""
    channels: list[dict[str, Any]] = []
    contacts: list[dict[str, Any]] = []
    contact_ids: dict[tuple[int, bool], str] = {}

    def contact(number: int, name: str, private: bool = False) -> str:
        key = (number, private)
        if key not in contact_ids:
            identifier = f"cont{len(contacts) + 1}"
            contact_ids[key] = identifier
            contacts.append({"dmr": {"id": identifier, "name": name, "number": number,
                                     "type": "PrivateCall" if private else "GroupCall", "ring": False}})
        return contact_ids[key]

    for number, name in codeplug.resolved_talkgroups:
        contact(number, name)
    for name, number in codeplug.resolved_contacts:
        contact(number, name, True)
    groups = [{"id": f"grp{i}", "name": group.name,
               "contacts": [contact(number, name) for number, name in group.members]}
              for i, group in enumerate(build_receive_group_lists(codeplug), 1)]
    group_ids = {group["name"]: group["id"] for group in groups}
    radio_rows, preferred_radio = build_radio_id_rows(codeplug)
    radio_ids = {row["Name"]: f"id{i}" for i, row in enumerate(radio_rows, 1)}
    channel_ids = {row["Channel Name"]: f"ch{i}" for i, row in enumerate(rows, 1)}
    if len(channel_ids) != len(rows):
        names = [row["Channel Name"] for row in rows]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        raise ValueError(
            "qdmr: duplicate native channel names cannot be linked unambiguously: "
            + ", ".join(repr(name) for name in duplicates[:10])
        )
    positioning, digital_aprs_ids = _positioning(codeplug, anytone, rows, contact)
    # Lowest power for license-free channels (GeneratedChannel.non_amateur) on AnyTone, by
    # name like the rows; OpenGD77's rows carry the level themselves (POWER_NAMES).
    non_amateur_names = {channel.name for channel in codeplug.channels if channel.non_amateur}

    def member_id(name: str) -> str:
        # AnyTone escapes a pipe-delimited cell once, whereas channel names are
        # individually escaped. Later members can therefore need that same escape.
        return channel_ids[name if name in channel_ids else _csv_safe_value(name)]

    scans = []
    if anytone:
        for i, row in enumerate(_rows(codeplug, "ScanList.CSV"), 1):
            scans.append({"id": f"scan{i}", "name": row["Scan List Name"],
                          "channels": [member_id(name) for name in row["Scan Channel Member"].split("|") if name]})
    scan_ids = {scan["name"]: scan["id"] for scan in scans}
    talkgroup_numbers = {name: number for number, name in codeplug.resolved_talkgroups}
    default_number, default_name = codeplug.resolved_default_talkgroup or (
        DEFAULT_CONTACT_TALKGROUP_ID, f"{DEFAULT_CONTACT_TALKGROUP_ID}/{DEFAULT_CONTACT_TALKGROUP_NAME}")
    for row in rows:
        digital = row["Channel Type"] == ("D-Digital" if anytone else "Digital")
        channel: dict[str, Any] = {
            "id": channel_ids[row["Channel Name"]], "name": row["Channel Name"],
            "rxFrequency": row["Receive Frequency" if anytone else "Rx Frequency"] + " MHz",
            "txFrequency": row["Transmit Frequency" if anytone else "Tx Frequency"] + " MHz",
            "rxOnly": row["PTT Prohibit" if anytone else "Rx Only"] in ("On", "Yes"),
            "power": ("Min" if row["Channel Name"] in non_amateur_names else "Max") if anytone
            else POWER_NAMES[row["Power"]],
            "admit": "Always",
        }
        if digital:
            # OpenGD77's row names its contact only: its number from the contact list. Before,
            # every OpenGD77/RadioFoundry channel got the default talkgroup here, the DMR
            # calling channel's 99 and business radio contacts included (owner: "die dmr call
            # frequenzen stehen hier auf TG8 senden").
            if anytone:
                number, name = int(row["Contact/Talk Group TG/DMR ID"]), row[contact_column]
            else:
                name = row["Contact"] if row["Contact"] not in ("", "None") else default_name
                number = talkgroup_numbers.get(name, default_number if name == default_name else None)
                if number is None:
                    raise ValueError(f"qdmr: channel {row['Channel Name']!r} names unknown contact {name!r}")
            channel.update({"colorCode": int(row["RX Color Code" if anytone else "Colour Code"]),
                            "timeSlot": "TS" + row["Slot" if anytone else "Timeslot"],
                            "contact": contact(number, name, anytone and row["Contact/Talk Group Call Type"] == "Private Call"),
                            "radioId": radio_ids[row["Radio ID"] if anytone else preferred_radio]})
            group = row["Receive Group List" if anytone else "TG List"]
            if group in group_ids:
                channel["groupList"] = group_ids[group]
        else:
            channel["bandwidth"] = "Wide" if row["Band Width" if anytone else "Bandwidth (kHz)"] in ("25K", "25") else "Narrow"
            for field, column in (("rxTone", "CTCSS/DCS Decode" if anytone else "RX Tone"),
                                  ("txTone", "CTCSS/DCS Encode" if anytone else "TX Tone")):
                tone = row[column]
                if tone[:1] == "D" and tone[1:4].isdigit():
                    # OpenGD77's "D023N"/"D023I" (business radio); qdmr: {dcs: 23}, inverted
                    # negative (radiofoundry_image._tone_word()).
                    channel[field] = {"dcs": -int(tone[1:4]) if tone.endswith("I") else int(tone[1:4])}
                elif tone not in ("", "Off", "None", "0"):
                    channel[field] = {"ctcss": float(tone)}
        if anytone and row["Scan List"] in scan_ids:
            channel["scanListRef"] = scan_ids[row["Scan List"]]
        # qdmr's OpenGD77ChannelExtension, which RadioFoundry's editor reads too.
        extension: dict[str, Any] = {}
        if not anytone and row.get("Zone Skip") == "Yes":
            # A business radio channel is skipped by the radio's zone scan (DECISIONS #617).
            extension.update({"scanZoneSkip": True, "scanAllSkip": True})
        if not anytone and row.get("Use Location") == "Yes":
            # A locator is all the format takes: 8 characters, a square of about 500 m.
            extension["location"] = latlon_to_maidenhead(float(row["Latitude"]), float(row["Longitude"]))
        if extension:
            channel["openGD77"] = extension
        if anytone:
            report_type = row.get("APRS Report Type", "Off")
            if report_type == "Analog":
                channel["aprs"] = "aprs_fm"
            elif report_type == "Digital":
                aprs_id = digital_aprs_ids.get(int(row.get("Digital APRS Report Channel") or 0))
                if aprs_id is not None:
                    channel["aprs"] = aprs_id
            ptt = row.get("Analog APRS PTT Mode" if not digital else "Digital APRS PTT Mode", "Off")
            if ptt in ("On", "Start Of Transmission", "End of Transmission"):
                channel["anytone"] = {"aprsPTT": "End" if ptt.startswith("End") else "Start"}
        elif row.get("APRS") not in (None, "", "None") and positioning:
            channel["aprs"] = "aprs_fm"
        channels.append({"dmr" if digital else "fm": channel})

    zone_file = next(name for name in codeplug.files if name.lower() in ("zone.csv", "dmrzone.csv", "zones.csv"))
    zones = []
    for i, row in enumerate(_rows(codeplug, zone_file), 1):
        names = row["Zone Channel Member"].split("|") if anytone else [
            value for key, value in row.items() if key.startswith("Channel ")]
        members = [member_id(name) for name in names if name]
        # One membership list in CPS; qdmr A/B are separate lists. Avoid duplicating
        # OpenGD77 zones when its encoder splits these lists into physical zones.
        zones.append({"id": f"zone{i}", "name": row["Zone Name"], "A": members, "B": []})
    document: dict[str, Any] = {
        "version": "0.15.1",
        "settings": {"introLine1": codeplug.callsign, "introLine2": codeplug.device_id,
                     "defaultID": radio_ids[preferred_radio]},
        "radioIDs": [{"dmr": {"id": radio_ids[row["Name"]], "name": row["Name"],
                               "number": int(row["Radio ID"])}} for row in radio_rows],
        "contacts": contacts, "groupLists": groups, "channels": channels,
        "zones": zones, "scanLists": scans,
    }
    if positioning:
        document["positioning"] = positioning
    if anytone and codeplug.roaming_channels:
        document["roamingChannels"] = [
            {"id": f"rc{i}", "name": f"Roaming {i}",
             "rxFrequency": f"{ch.rx_frequency:.5f} MHz", "txFrequency": f"{ch.tx_frequency:.5f} MHz",
             "colorCode": ch.color_code, "timeSlot": "TS2"}
            for i, ch in enumerate(codeplug.roaming_channels, 1)]
        document["roamingZones"] = [
            {"id": f"roam{i}", "name": zone.name,
             "channels": [f"rc{index + 1}" for index in zone.channel_indexes]}
            for i, zone in enumerate(codeplug.roaming_zones, 1)]
    return document


def dump_yaml(document: dict[str, Any]) -> bytes:
    return yaml.dump(document, Dumper=getattr(yaml, "CSafeDumper", yaml.SafeDumper),
                     sort_keys=False, allow_unicode=True).encode("utf-8")


def build_files(codeplug: Codeplug) -> dict[str, bytes]:
    target = TARGETS.get(codeplug.manufacturer, {}).get(codeplug.device_type)
    if target is None:
        return {}
    document = build_document(codeplug)
    unofficial_warning = (
        f"**qdmr has no `{codeplug.device_type}`-specific target.** This file was built as "
        f"if for `{target}` on a best-effort basis - verify carefully in qdmr's own device "
        "validation before writing, and expect firmware/feature differences a real "
        f"`{target}` device wouldn't have.\n\n"
    ) if codeplug.device_type in _UNOFFICIAL_TARGETS else ""
    notes = (
        f"# qdmr export: {codeplug.device_type}\n\n"
        f"Open codeplug.yaml in qdmr 0.15.1 or newer. Target: `{target}`.\n"
        "OpenGD77 targets require OpenGD77 firmware, not the original vendor firmware.\n\n"
        f"{unofficial_warning}"
        "Includes the final native FM/DMR channels, tones, RX-only flags, contacts, radio IDs, "
        "receive groups, zones and available scan/DMR roaming lists. Zone membership is in bank A.\n\n"
        "Automatic APRS reporting and supported AnyTone APRS/channel extensions are transferred. "
        "GPS roaming circles, unrelated CPS optional settings and programmable key assignments are not transferred. "
        "Configure these in qdmr before programming. Omitted settings do not guarantee that "
        "existing radio settings survive writing a codeplug. Check qdmr's device validation "
        "before writing; firmware-specific limits can differ from CPS.\n"
    )
    return {"qdmr/codeplug.yaml": dump_yaml(document), "qdmr/README.md": notes.encode("utf-8")}
