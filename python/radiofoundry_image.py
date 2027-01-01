"""The RadioFoundry codeplug as the radio stores it: cpgen's qdmr YAML written into the
open-firmware codeplug image (RadioFoundry docs/spec/open-firmware-cps.md, section 7).

The radio's CPS shim (core/cps/cps_openfw.c) speaks the open-firmware CPS protocol and keeps
its codeplug in that image, so a transfer is: read the radio's image, write cpgen's records
into it here, write the changed sectors back (radiofoundry_cps.py). Everything cpgen does not
own - calibration, the radio's own settings block, VFOs, boot melody - stays
exactly as read; the key assignment too, unless the plan carries the standard one (put_keys()). The codeplug settings area at 0xE000 (RadioFoundry codeplug-settings.md, a
key-value sector) is read and written only for RadioFoundry (SETTINGS_AREA): there cpgen
replaces the channel tags (they belong to the channels, which cpgen replaces) and kind 103's
YSF callsign record, and keeps every other key byte for byte.

What cpgen owns is replaced as a whole: every channel, zone, contact, RX group list and APRS
configuration. A generator has no notion of "the user's other channels", and the in-use
bitmaps make a leftover record invisible anyway. Channel records start from the web editor's
blank record (site/static/js/codeplug/records.js blankChannel()), not from the old record at
that number: numbers shift between generations, and an old record's vendor bytes belong to a
different channel.

Record layouts and defaults here follow RadioFoundry's sources (MIT License, Copyright (c)
2026 The RadioFoundry Authors, https://github.com/radiofoundry/radiofoundry); credited in
THIRD_PARTY_NOTICES.md.

Addresses here are image addresses: the EEPROM image at 0, the flash image at +0x20000 - the
layout cps_client.py and the web editor keep in their .bin files. A radio whose codeplug sits
elsewhere in its data flash adds its offset on the wire only (radiofoundry_cps.py).
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Collection, Mapping
from typing import Any

from ov_frequenzen import maidenhead_to_latlon

IMAGE_SIZE = 0x120000
SECTOR = 0x1000
FLASH = 0x20000  # the flash image's start in the image file (the STM32 "128 KB offset")

# The regions a transfer reads and writes: EEPROM image parts 1 and 2 and the flash codeplug
# (open-firmware-cps.md 7.1). Not the custom data (boot melody, satellites) and not the
# codeplug settings area (keyed settings, the radio keeps its own). Part 1 stops at 0x604B,
# not at qdmr's 0x6060: 0x604B on is the radio's own settings block (OpenGD77
# settingsStorage.c STORAGE_BASE_ADDRESS; RadioFoundry editor transport.js KEEP_OUT). The
# official CPS never writes it either (segment 1 ends at 0x6000). Written with stale bytes
# and no "save and reboot" after, the radio boots with a bad magic and resets every
# setting (owner's GD-77, "Settings update", DECISIONS #659).
REGIONS = ((0x00080, 0x0604B), (0x07500, 0x0B000), (0x9B000, 0xAEE60))
# RadioFoundry's codeplug settings area (codeplug-settings.md 1-2): one sector, "RFKV".
SETTINGS_AREA = (0x0E000, 0x0F000)
KV_MAGIC = b"RFKV"
KV_VERSION = 1
KV_HEADER = 16
# channel-modes.md 2-4, ysf-codeplug.md: channel n's tag key, kind 103 (YSF) and its
# radio-wide record's key; tag flag bit 0 = transmit allowed.
KV_CHANNEL_TAGS = (0x0400, 0x07FF)
KIND_YSF = 103
# Each kind cpgen writes: (kind id, parameter block). Zeroed is the kind's default, what the
# Codeplug Editor gives a new channel: YSF DG-ID 0 both ways, DN (ysf-codeplug.md); P25
# normal squelch, NAC 0x293 both ways (p25-codeplug.md 2). NXDN differs in one bit: byte 0
# bit 2 = 4800 bit/s (nxdn-codeplug.md 2), because MMDVM - every ham hotspot and the NXDN
# reflector network - runs NXDN at 4800 bit/s only (DECISIONS #676); RAN squelch, every RAN
# received, RAN 1 sent stay the defaults.
NXDN_RATE_4800 = 0x04
KIND_TAGS = {"YSF": (KIND_YSF, bytes(3)), "P25": (2, bytes(5)), "NXDN": (4, bytes([NXDN_RATE_4800, 0, 0]))}
KV_YSF_RECORD = 0x0A00 + KIND_YSF
# nxdn-codeplug.md 1: kind 4's radio-wide record, the 16-bit unit ID at its front.
KV_NXDN_RECORD = 0x0A00 + 4
TAG_NO_SYSTEM = 0xFF
TAG_TX = 0x01


def regions(settings_area: bool) -> tuple[tuple[int, int], ...]:
    """The regions a transfer reads and writes; with RadioFoundry's settings area."""
    return REGIONS + (SETTINGS_AREA,) if settings_area else REGIONS

GENERAL = 0x00E0
APRS_BASE = 0x1588
APRS_SIZE = 0x40
APRS_COUNT = 8
APRS_MAGIC = 0x4153
BANK0 = 0x3780
BANK1 = FLASH + 0x7B1B0
CHANNEL_SIZE = 56
CHANNELS_PER_BANK = 128
BANK_STRIDE = 16 + CHANNELS_PER_BANK * CHANNEL_SIZE
LUCZ = 0x6000
LUCZ_END = LUCZ + 4 + 68 + 2  # the tag, a byte per zone slot, All Channels (7.3.10)
# Channel bank 0 (EEPROM): a write inside it makes OpenGD77 switch to All Channels at "save and
# reboot" (usb_com.c channelsRewritten, CODEPLUG_ADDR_CHANNEL_HEADER_EEPROM 0x3780, 0x1C10).
CHANNEL_BANK0 = (0x3780, 0x3780 + 0x1C10)
BOOT_TEXT = 0x7540
VFO_A = (0x7590, 0x7590 + CHANNEL_SIZE)
# Quick-key slots (open-firmware-cps.md 7.2, 10 x 2 bytes): the firmware keeps its own values
# there. Owner's GD-77 (OpenGD77 20260202): the slots read back as zeros after cpgen wrote
# the bytes it had read ("sector 0x7: read back differs at 0x7524-0x7537"), the radio
# showing "Settings update". Written as read, never compared.
QUICK_KEYS = (0x7524, 0x7538)
# RadioFoundry's use of the slots (core/input/keyassign.h, layout 2): slot 0 the marker, slot
# 1 + k the board's side_keys[k], press in the low byte, long press in the high byte. The
# keyfn_t numbers are stored values, "append only, never renumbered" there. A function a
# firmware build lacks reads as Default.
KEY_MARKER = 0x4B02
KEY_ROLES = 9
KEY_FUNCTIONS = {"default": 0, "none": 1, "scan": 7, "dual_watch": 15, "ab": 16, "tone_burst": 18,
                 "monitor_toggle": 21}
# Bytes the radio itself may change between the write and the read-back.
_RADIO_OWNED = (VFO_A, QUICK_KEYS)
ZONE_BITMAP = 0x8010
ZONE_DATA = 0x8030
ZONE_RECORD = 0xB0
CONTACTS = FLASH + 0x87620
CONTACT_SIZE = 24
LIST_COUNTS = FLASH + 0x8D620
LISTS = FLASH + 0x8D6A0
LIST_SIZE = 80

MAX_CHANNELS = 1024
MAX_ZONES = 68
MAX_ZONE_CHANNELS = 80
MAX_CONTACTS = 1024
MAX_LISTS = 76
MAX_LIST_CONTACTS = 32

# qdmr's power names and the bytes its encoder writes for them (records.js POWER_NAMES).
POWER_BYTES = {"Min": 1, "Low": 3, "Mid": 6, "High": 9, "Max": 10}
CALL_TYPES = {"GroupCall": 0, "PrivateCall": 1, "AllCall": 2}


class RadioFoundryImageError(ValueError):
    """The YAML cannot be written into the image (too many records, a broken reference)."""


def blank_image() -> bytearray:
    return bytearray(b"\xff" * IMAGE_SIZE)


def _bcd(value: int, digits: int) -> int:
    word = 0
    for index in range(digits):
        word |= (value % 10) << (4 * index)
        value //= 10
    return word


def _put_frequency(record: bytearray, offset: int, hz: int) -> None:
    record[offset:offset + 4] = _bcd(round(hz / 10), 8).to_bytes(4, "little")


def radio_dmr_id(image: bytes | bytearray) -> int:
    """The radio's own DMR ID in an image, 0 when it holds none."""
    digits = bytes(image[GENERAL + 8:GENERAL + 12]).hex()
    return int(digits) if digits.isdecimal() else 0


def _put_bcd_id(record: bytearray, offset: int, number: int) -> None:
    record[offset:offset + 4] = _bcd(number, 8).to_bytes(4, "big")


def _put_name(record: bytearray, offset: int, size: int, text: str) -> None:
    raw = str(text).encode("latin-1", "replace")[:size]
    record[offset:offset + size] = raw + b"\xff" * (size - len(raw))


def _tone_word(tone: Any) -> int:
    """open-firmware-cps.md 7.3.3: CTCSS as BCD tenths of Hz; DCS with bit 15, bit 14 inverted,
    the octal digits written as hex digits. qdmr writes {ctcss: 88.5} / {dcs: -754}."""
    if not isinstance(tone, dict):
        return 0xFFFF
    if "ctcss" in tone:
        return _bcd(round(float(str(tone["ctcss"]).split()[0]) * 10), 4)
    if "dcs" in tone:
        code = int(tone["dcs"])
        return 0x8000 | (0x4000 if code < 0 else 0) | int(str(abs(code)), 16)
    return 0xFFFF


def frequency_hz(text: Any) -> int:
    match = re.match(r"\s*([0-9.]+)\s*(MHz|kHz|Hz)?", str(text))
    if not match:
        raise RadioFoundryImageError(f"unreadable frequency {text!r}")
    value = float(match.group(1))
    return round(value * {"MHz": 1e6, "kHz": 1e3, "Hz": 1.0}[match.group(2) or "MHz"])


def _blank_channel() -> bytearray:
    record = bytearray(CHANNEL_SIZE)
    record[0:16] = b"\xff" * 16
    record[0x20:0x24] = b"\xff\xff\xff\xff"
    record[0x28] = 0x16  # the vendor default of the per-channel DMR ID bytes (00 16 00)
    record[0x2A] = 0x00  # SFR byte B: no tone burst, CRC check on - never 0xFF (7.3.3)
    return record


def _coordinate(degrees: float) -> bytes:
    """Little-endian 24 bit: sign (bit 23), whole degrees (22-15), 1/10000 degree (14-0)."""
    whole, fraction = divmod(round(abs(degrees) * 10000), 10000)
    return ((0x800000 if degrees < 0 else 0) | whole << 15 | fraction).to_bytes(3, "little")


def _put_position(record: bytearray, latitude: float, longitude: float) -> None:
    """The repeater's position (open-firmware-cps.md 7.3.3) and its flag, 0x26 bit 3."""
    record[0x1A], record[0x1C], record[0x1D] = _coordinate(latitude)
    record[0x1E], record[0x1F], record[0x24] = _coordinate(longitude)
    record[0x26] |= 0x08


def name_check(stored: bytes) -> int:
    """channel-modes.md 2.2: FNV-1a 32 over the 16 stored name octets, everything from the
    first 0x00 or 0xFF on taken as 0, the halves XORed."""
    octets = bytearray(stored[:16].ljust(16, b"\0"))
    for index, octet in enumerate(octets):
        if octet in (0x00, 0xFF):
            octets[index:] = bytes(16 - index)
            break
    value = 2166136261
    for octet in octets:
        value = ((value ^ octet) * 16777619) & 0xFFFFFFFF
    return (value ^ (value >> 16)) & 0xFFFF


def read_settings_area(image: bytes | bytearray) -> list[tuple[int, bytes]] | None:
    """The area's entries in order; [] for an empty or bad area (codeplug-settings.md 2.3);
    None for a newer version, which nobody may write."""
    start, end = SETTINGS_AREA
    area = bytes(image[start:end])
    if area[:4] != KV_MAGIC:
        return []
    version, header, length = area[4], area[5], int.from_bytes(area[6:8], "little")
    if version > KV_VERSION:
        return None
    if version != KV_VERSION or header < KV_HEADER or header + length > len(area):
        return []
    data = area[header:header + length]
    if zlib.crc32(data) != int.from_bytes(area[8:12], "little"):
        return []
    entries, at = [], 0
    while at < len(data):
        if at + 4 > len(data):
            return []
        key, size = int.from_bytes(data[at:at + 2], "little"), int.from_bytes(data[at + 2:at + 4], "little")
        if at + 4 + size > len(data):
            return []
        entries.append((key, data[at + 4:at + 4 + size]))
        at += 4 + size
    return entries


def write_settings_area(image: bytearray, entries: list[tuple[int, bytes]]) -> None:
    """A version 1 area with `entries`; the reserved continuation bytes kept as found."""
    start, end = SETTINGS_AREA
    data = b"".join(key.to_bytes(2, "little") + len(value).to_bytes(2, "little") + value for key, value in entries)
    if KV_HEADER + len(data) > end - start:
        raise RadioFoundryImageError(f"codeplug settings area full ({KV_HEADER + len(data)} of {end - start} bytes)")
    reserved = bytes(image[start + 12:start + 16]) if image[start:start + 4] == KV_MAGIC else bytes(4)
    header = (KV_MAGIC + bytes([KV_VERSION, KV_HEADER]) + len(data).to_bytes(2, "little")
              + zlib.crc32(data).to_bytes(4, "little") + reserved)
    image[start:end] = (header + data).ljust(end - start, b"\xff")


def _ysf_record(old: bytes | None, callsign: str) -> bytes | None:
    """Kind 103's radio-wide record (ysf-codeplug.md 1) with `callsign` over its front, the
    bytes past it kept; None (removed) when empty and nothing else is in it."""
    rest = old[10:] if old else b""
    if not callsign and not rest:
        return None
    return callsign.encode("ascii")[:10].ljust(10, b"\0") + rest


def _nxdn_record(old: bytes | None, unit_id: int) -> bytes:
    """Kind 4's radio-wide record with `unit_id` over its front, the bytes past it kept."""
    return unit_id.to_bytes(2, "little") + (old[2:] if old else b"")


def _set_settings_area(image: bytearray, tags: dict[int, bytes], ysf_callsign: str,
                       nxdn_unit_id: int | None = None) -> None:
    entries = read_settings_area(image)
    if entries is None:
        raise RadioFoundryImageError("the radio's codeplug settings area is of a newer version - cpgen does not "
                                     "write it (update cpgen)")
    low, high = KV_CHANNEL_TAGS
    old = dict(entries)
    replaced = {KV_YSF_RECORD} | ({KV_NXDN_RECORD} if nxdn_unit_id is not None else set())
    kept = [(key, value) for key, value in entries if not low <= key <= high and key not in replaced]
    record = _ysf_record(old.get(KV_YSF_RECORD), ysf_callsign)
    new = kept + sorted(tags.items()) + ([(KV_YSF_RECORD, record)] if record is not None else [])
    if nxdn_unit_id is not None:
        new.append((KV_NXDN_RECORD, _nxdn_record(old.get(KV_NXDN_RECORD), nxdn_unit_id)))
    if new != entries:
        write_settings_area(image, new)


def channel_address(number: int) -> tuple[int, int]:
    """(bank bitmap address, record address) of channel `number` (1..1024)."""
    index = number - 1
    bank = index // CHANNELS_PER_BANK
    bitmap = BANK0 if bank == 0 else BANK1 + (bank - 1) * BANK_STRIDE
    return bitmap, bitmap + 16 + (index % CHANNELS_PER_BANK) * CHANNEL_SIZE


def _ids(items: list[dict], kind: str | None = None) -> dict[str, int]:
    """id -> 1-based number, in file order; `kind` picks one variant of a [{kind: {...}}] list."""
    numbers: dict[str, int] = {}
    for entry in items:
        body = entry.get(kind) if kind else next(iter(entry.values()), None) if len(entry) == 1 else entry
        if isinstance(body, dict) and "id" in body:
            numbers[str(body["id"])] = len(numbers) + 1
    return numbers


def _aprs_path(text: str) -> tuple[bytes, int]:
    call, _, ssid = str(text).upper().partition("-")
    return call.encode("ascii", "replace")[:6].ljust(6, b" "), int(ssid) if ssid.isdigit() and 1 <= int(ssid) <= 15 else 0


def _aprs_symbol(icon: str) -> tuple[int, int] | None:
    """The primary-table symbol behind qdmr's icon name (qdmr._QDMR_APRS_ICONS is that table's
    ASCII order from "!"), or None for qdmr's "None" - the radio's symbol is kept then."""
    import qdmr

    if icon == "None" or icon not in qdmr.APRS_ICONS:
        return None
    return ord("/"), ord("!") + qdmr.APRS_ICONS.index(icon)


def put_keys(image: bytearray, keys: Collection[Collection[str]]) -> None:
    """The first keys' (press, long press) functions, KEY_FUNCTIONS names in the board's
    side_keys order. Keys after them keep the radio's own assignment; slots without
    RadioFoundry's marker are another firmware's and start empty, as keyassign_set() does."""
    start, end = QUICK_KEYS
    slots = [int.from_bytes(image[at:at + 2], "little") for at in range(start, end, 2)]
    if slots[0] != KEY_MARKER:
        slots = [KEY_MARKER] + [0] * KEY_ROLES
    for role, (press, hold) in enumerate(keys):
        slots[1 + role] = KEY_FUNCTIONS[press] | KEY_FUNCTIONS[hold] << 8
    image[start:end] = b"".join(slot.to_bytes(2, "little") for slot in slots)


def encode(document: dict[str, Any], base: bytes | bytearray, aprs_frequency_hz: int = 0,
           roaming_sites: Collection[str] = (), kinds: Mapping[str, tuple[str, bool]] | None = None,
           ysf_callsign: str = "", nxdn_unit_id: int | None = None) -> bytearray:
    """`base` (the radio's image as read) with cpgen's records from the qdmr `document`.
    `aprs_frequency_hz`: the band plan's APRS frequency for the APRS record (0 = none, the
    radio keeps its own region). RadioFoundry only (radiofoundry.transfer_plan()):
    `roaming_sites` are the channel names that get the Roaming flag (0x26 bit 0); `kinds`, the
    channels of a kind by name (value: KIND_TAGS key, may transmit), also means the settings
    area is written: their tags, no other channel tag, the YSF callsign and, unless None,
    the NXDN unit ID."""
    image = bytearray(base)
    if len(image) < IMAGE_SIZE:
        image.extend(b"\xff" * (IMAGE_SIZE - len(image)))
    channels = list(document.get("channels") or [])
    zones = list(document.get("zones") or [])
    contacts = list(document.get("contacts") or [])
    lists = list(document.get("groupLists") or [])
    positioning = [entry["aprs"] for entry in document.get("positioning") or [] if "aprs" in entry][:APRS_COUNT]
    for label, items, limit in (("channels", channels, MAX_CHANNELS), ("zones", zones, MAX_ZONES),
                                ("contacts", contacts, MAX_CONTACTS), ("RX group lists", lists, MAX_LISTS)):
        if len(items) > limit:
            raise RadioFoundryImageError(f"{len(items)} {label}, the radio holds {limit}")
    channel_ids = _ids(channels)
    contact_ids = _ids(contacts)
    list_ids = {str(entry["id"]): number for number, entry in enumerate(lists, 1)}
    aprs_ids = {str(entry["id"]): number for number, entry in enumerate(positioning, 1)}

    def ref(table: dict[str, int], key: Any, what: str) -> int:
        if key in (None, ""):
            return 0
        if str(key) not in table:
            raise RadioFoundryImageError(f"unknown {what} {key!r}")
        return table[str(key)]

    tags: dict[int, bytes] = {}
    # Channels: every bank bitmap cleared, then each channel from a blank record.
    for bank in range(MAX_CHANNELS // CHANNELS_PER_BANK):
        bitmap = BANK0 if bank == 0 else BANK1 + (bank - 1) * BANK_STRIDE
        image[bitmap:bitmap + 16] = bytes(16)
    for number, entry in enumerate(channels, 1):
        mode, body = next(iter(entry.items()))
        record = _blank_channel()
        _put_name(record, 0, 16, body.get("name", ""))
        _put_frequency(record, 0x10, frequency_hz(body["rxFrequency"]))
        _put_frequency(record, 0x14, frequency_hz(body["txFrequency"]))
        record[0x18] = 1 if mode == "dmr" else 0
        record[0x19] = POWER_BYTES.get(str(body.get("power", "")), 0)
        flag4 = 0x04 if body.get("rxOnly") else 0
        if mode == "dmr":
            record[0x2C] = int(body.get("colorCode", 1)) & 0x0F
            record[0x31] = 0x40 if str(body.get("timeSlot", "TS1")).upper() == "TS2" else 0
            record[0x2E:0x30] = ref(contact_ids, body.get("contact"), "contact").to_bytes(2, "little")
            record[0x2B] = ref(list_ids, body.get("groupList"), "RX group list")
        else:
            flag4 |= 0x02 if str(body.get("bandwidth", "Narrow")) == "Wide" else 0
            record[0x20:0x22] = _tone_word(body.get("rxTone")).to_bytes(2, "little")
            record[0x22:0x24] = _tone_word(body.get("txTone")).to_bytes(2, "little")
        record[0x33] = flag4
        record[0x26] |= 0x01 if body.get("name") in roaming_sites else 0
        position = maidenhead_to_latlon(str((body.get("openGD77") or {}).get("location") or ""))
        if position:
            _put_position(record, *position)
        if kinds is not None and body.get("name") in kinds:
            # The safe stand-in (channel-modes.md 2.3): receive-only DMR, then the live tag.
            mode, transmit = kinds[body["name"]]
            if mode not in KIND_TAGS:
                raise RadioFoundryImageError(f"channel {body.get('name')!r}: unknown kind {mode!r}")
            kind, block = KIND_TAGS[mode]
            record[0x18], record[0x33] = 1, record[0x33] | 0x04
            tags[KV_CHANNEL_TAGS[0] + number - 1] = (
                bytes([kind, TAG_NO_SYSTEM]) + name_check(bytes(record[0:16])).to_bytes(2, "little")
                + bytes([TAG_TX if transmit else 0]) + block)
        record[0x2D] = aprs_ids.get(str(body.get("aprs", "")), 0)
        bitmap, address = channel_address(number)
        image[address:address + CHANNEL_SIZE] = record
        image[bitmap + (number - 1) % CHANNELS_PER_BANK // 8] |= 1 << ((number - 1) % 8)

    # Zones: the whole table zeroed (also a 16-channel layout another tool left), then packed.
    image[ZONE_BITMAP:ZONE_DATA + MAX_ZONES * ZONE_RECORD] = bytes(ZONE_DATA + MAX_ZONES * ZONE_RECORD - ZONE_BITMAP)
    for slot, zone in enumerate(zones):
        members = [ref(channel_ids, member, "channel") for member in zone.get("A") or []]
        if len(members) > MAX_ZONE_CHANNELS:
            raise RadioFoundryImageError(f"zone {zone.get('name')!r} has {len(members)} channels, the radio holds 80")
        record = bytearray(ZONE_RECORD)
        _put_name(record, 0, 16, zone.get("name", ""))
        for index, member in enumerate(members):
            record[16 + 2 * index:18 + 2 * index] = member.to_bytes(2, "little")
        image[ZONE_DATA + slot * ZONE_RECORD:ZONE_DATA + (slot + 1) * ZONE_RECORD] = record
        image[ZONE_BITMAP + slot // 8] |= 1 << (slot % 8)

    # Contacts: all erased (0xFF), then cpgen's.
    image[CONTACTS:CONTACTS + MAX_CONTACTS * CONTACT_SIZE] = b"\xff" * (MAX_CONTACTS * CONTACT_SIZE)
    for number, entry in enumerate(contacts, 1):
        body = next(iter(entry.values()))
        record = bytearray(b"\xff" * CONTACT_SIZE)
        _put_name(record, 0, 16, body.get("name", ""))
        call_type = CALL_TYPES.get(str(body.get("type", "GroupCall")), 0)
        _put_bcd_id(record, 0x10, 0xFFFFFF if call_type == 2 else int(body.get("number", 0)))
        record[0x14] = call_type
        record[0x15] = 0
        record[0x16] = 0
        record[0x17] = 0x01  # no timeslot override
        address = CONTACTS + (number - 1) * CONTACT_SIZE
        image[address:address + CONTACT_SIZE] = record

    # RX group lists: the counts make a list visible (0 = unused).
    image[LIST_COUNTS:LIST_COUNTS + MAX_LISTS] = bytes(MAX_LISTS)
    for number, group in enumerate(lists, 1):
        members = [ref(contact_ids, member, "contact") for member in group.get("contacts") or []][:MAX_LIST_CONTACTS]
        record = bytearray(LIST_SIZE)
        _put_name(record, 0, 16, group.get("name", ""))
        for index, member in enumerate(members):
            record[16 + 2 * index:18 + 2 * index] = member.to_bytes(2, "little")
        image[LISTS + (number - 1) * LIST_SIZE:LISTS + number * LIST_SIZE] = record
        image[LIST_COUNTS + number - 1] = len(members) + 1

    # APRS configurations (7.3.8): the unused ones marked empty.
    for number in range(1, APRS_COUNT + 1):
        address = APRS_BASE + (number - 1) * APRS_SIZE
        old = image[address:address + APRS_SIZE]
        if number > len(positioning):
            image[address] = 0xFF
            continue
        aprs = positioning[number - 1]
        record = bytearray(APRS_SIZE)
        _put_name(record, 0, 8, aprs.get("name", ""))
        _, _, ssid = str(aprs.get("source", "")).partition("-")
        record[0x08] = int(ssid) & 0x0F if ssid.isdigit() else 0
        path = list(aprs.get("path") or [])[:2]
        for offset, hop in zip((0x0F, 0x16), path + [""] * (2 - len(path))):
            call, hop_ssid = _aprs_path(hop) if hop else (b" " * 6, 0)
            record[offset:offset + 6] = call
            record[offset + 6] = hop_ssid
        symbol = _aprs_symbol(str(aprs.get("icon", "None")))
        if symbol is None and int.from_bytes(old[0x3E:0x40], "little") in (APRS_MAGIC, APRS_MAGIC - 1):
            symbol = (old[0x1D], old[0x1E])
        record[0x1D], record[0x1E] = symbol or (ord("/"), ord("["))
        _put_name(record, 0x1F, 24, str(aprs.get("message", ""))[:23])
        if aprs_frequency_hz:
            _put_frequency(record, 0x37, aprs_frequency_hz)
        record[0x3D] = 0
        record[0x3E:0x40] = APRS_MAGIC.to_bytes(2, "little")
        image[address:address + APRS_SIZE] = record

    # General settings: the callsign (radio name, 8) and the DMR ID; boot text.
    settings = document.get("settings") or {}
    _put_name(image, GENERAL, 8, str(settings.get("introLine1", ""))[:8])
    radio_ids = {str(entry["dmr"]["id"]): int(entry["dmr"]["number"])
                 for entry in document.get("radioIDs") or [] if "dmr" in entry}
    dmr_id = radio_ids.get(str(settings.get("defaultID", "")), 0)
    if dmr_id:
        _put_bcd_id(image, GENERAL + 8, dmr_id)
    _put_name(image, BOOT_TEXT, 16, settings.get("introLine1", ""))
    _put_name(image, BOOT_TEXT + 16, 16, settings.get("introLine2", ""))

    # LUCZ (7.3.10): each zone and All Channels stay on the channel they were on, by name.
    put_last_used(image, last_used(base))
    if kinds is not None:
        _set_settings_area(image, tags, ysf_callsign, nxdn_unit_id)
    return image


ZONE_LAYOUT = 0x806F  # 0x00-0x04: 80 channels per zone, else the old 16-channel layout


def _stored_name(raw: bytes | bytearray) -> str:
    return bytes(raw).split(b"\xff")[0].split(b"\0")[0].decode("latin-1").rstrip()


def _channel_in_use(image: bytes | bytearray, number: int) -> bool:
    if not 1 <= number <= MAX_CHANNELS:
        return False
    bitmap, record = channel_address(number)
    bit = (number - 1) % CHANNELS_PER_BANK
    return bool(image[bitmap + bit // 8] >> (bit % 8) & 1) and image[record] not in (0x00, 0xFF)


def channel_name(image: bytes | bytearray, number: int) -> str | None:
    if not _channel_in_use(image, number):
        return None
    record = channel_address(number)[1]
    return _stored_name(image[record:record + 16])


def _zone_slots(image: bytes | bytearray) -> list[tuple[int, str, list[int]]] | None:
    """(slot, zone name, member channel numbers) of every slot whose bitmap bit is set, the
    members up to the first 0: the zones as OpenGD77 numbers them and the positions its LUCZ
    index counts (codeplug.c codeplugZoneGetDataForNumber(), codeplugGetLastUsedChannelInZone()).
    None for the old 16-channel layout."""
    if image[ZONE_LAYOUT] > 0x04:
        return None
    slots = []
    for slot in range(MAX_ZONES):
        if not image[ZONE_BITMAP + slot // 8] >> (slot % 8) & 1:
            continue
        record = ZONE_DATA + slot * ZONE_RECORD
        members = []
        for index in range(MAX_ZONE_CHANNELS):
            number = int.from_bytes(image[record + 16 + 2 * index:record + 18 + 2 * index], "little")
            if number == 0:
                break
            members.append(number)
        slots.append((slot, _stored_name(image[record:record + 16]), members))
    return slots


def last_used(image: bytes | bytearray) -> dict | None:
    """The LUCZ by name: {"zones": {zone name: channel name}, "all": channel name or None};
    None without the "LUCZ" tag (every zone then starts at its first channel anyway)."""
    slots = _zone_slots(image)
    if slots is None or bytes(image[LUCZ:LUCZ + 4]) != b"LUCZ":
        return None
    zones = {}
    for slot, name, members in slots:
        index = image[LUCZ + 4 + slot]
        if index < len(members):
            channel = channel_name(image, members[index])
            if channel is not None:
                zones.setdefault(name, channel)
    all_channels = int.from_bytes(image[LUCZ + 4 + MAX_ZONES:LUCZ + 6 + MAX_ZONES], "little") + 1
    return {"zones": zones, "all": channel_name(image, all_channels)}


def put_last_used(image: bytearray, last: dict | None) -> None:
    """Writes last_used()'s channels into the LUCZ of `image`, found by name in its zones
    and channels; a zone or channel no longer there starts at the first. The write itself
    matters too: a LUCZ written over the cable is kept, else the radio saves its own copy
    over it at "save and reboot" (usb_com.c luczRewritten), whose indexes name other
    channels once the codeplug moved them."""
    slots = _zone_slots(image)
    if last is None or slots is None:
        return
    lucz = bytearray(b"LUCZ" + bytes(MAX_ZONES + 2))
    for slot, name, members in slots:
        wanted = last["zones"].get(name)
        names = [channel_name(image, number) for number in members]
        lucz[4 + slot] = names.index(wanted) if wanted in names else 0
    numbers = {}
    for number in range(MAX_CHANNELS, 0, -1):
        found = channel_name(image, number)
        if found is not None:
            numbers[found] = number
    number = numbers.get(last["all"] or "", 1)
    lucz[4 + MAX_ZONES:6 + MAX_ZONES] = (number - 1).to_bytes(2, "little")
    image[LUCZ:LUCZ + len(lucz)] = lucz


def zone_names(image: bytes | bytearray) -> list[tuple[str, list[str]]] | None:
    """(zone name, its members' channel names) in the radio's zone order, as RadioFoundry
    counts them (core/codeplug/codeplug.c): a zone index counts the slots whose bitmap bit is
    set and whose name is not blank (index_zones()), a position the members that are in use
    (codeplug_zone()). The radio's zone_index and zone_pos name these. None for the old
    16-channel layout."""
    if image[ZONE_LAYOUT] > 0x04:
        return None
    zones = []
    for slot in range(MAX_ZONES):
        record = ZONE_DATA + slot * ZONE_RECORD
        if not image[ZONE_BITMAP + slot // 8] >> (slot % 8) & 1 or image[record] in (0x00, 0xFF):
            continue
        members = []
        for index in range(MAX_ZONE_CHANNELS):
            number = int.from_bytes(image[record + 16 + 2 * index:record + 18 + 2 * index], "little")
            if number == 0:
                break
            if _channel_in_use(image, number):
                members.append(_stored_name(image[channel_address(number)[1]:channel_address(number)[1] + 16]))
        zones.append((_stored_name(image[record:record + 16]), members))
    return zones


def changed_sectors(image: bytes | bytearray, base: bytes | bytearray,
                    areas: tuple[tuple[int, int], ...] = REGIONS) -> list[tuple[int, int, int]]:
    """(sector, start, end) for every sector part of `areas` whose bytes differ from `base`."""
    jobs = []
    for start, end in areas:
        for sector in range(start // SECTOR, (end + SECTOR - 1) // SECTOR):
            low, high = max(start, sector * SECTOR), min(end, (sector + 1) * SECTOR)
            if bytes(image[low:high]) != bytes(base[low:high]):
                jobs.append((sector, low, high))
    return jobs


def differing_ranges(got: bytes | bytearray, want: bytes | bytearray, at: int,
                     limit: int = 4, quick_keys: bool = False) -> list[tuple[int, int]]:
    """[start, end) image address ranges where `got` differs from `want` (_RADIO_OWNED left
    out, as in same_but_vfo()), at most `limit`: a read-back error names them (owner's GD-77:
    "sector 0x7: read back differs" said nothing about where)."""
    ranges: list[tuple[int, int]] = []
    start = None
    for i in range(len(want) + 1):
        differs = i < len(want) and got[i:i + 1] != want[i:i + 1] and not _radio_owned(at + i, quick_keys)
        if differs and start is None:
            start = i
        elif not differs and start is not None:
            ranges.append((at + start, at + i))
            start = None
            if len(ranges) >= limit:
                break
    return ranges


def _radio_owned(address: int, quick_keys: bool = False) -> bool:
    """`quick_keys`: cpgen wrote the key slots (put_keys()), so they count as written."""
    return any(low <= address < high for low, high in _RADIO_OWNED
               if not (quick_keys and (low, high) == QUICK_KEYS))


def same_but_vfo(got: bytes | bytearray, want: bytes | bytearray, at: int, quick_keys: bool = False) -> bool:
    """got == want at image address `at`, except what the radio owns: the VFO A record (a
    read there can show the live VFO, open-firmware-cps.md 2.2) and the quick-key slots."""
    return all(got[i] == want[i] for i in range(len(want)) if not _radio_owned(at + i, quick_keys))
