"""Byte-level protocol of Benshi-platform radios (VGC VR-N76 and relatives): messages,
channel records, device info, region (zone) names. Pure functions, no I/O - see
benshi_transport.py for BLE/SPP and vgc_bluetooth.py for the programming workflow.

Why our own code instead of the benlink library (https://github.com/khusmann/benlink,
Apache-2.0, used here only as the reference for command numbers and the channel bit
layout): benlink 0.1.1 rejects the VR-N76's real replies (non-zero padding bits and extra
bytes in device info/status/settings), its RFCOMM transport cannot connect on Windows,
and it has no region commands at all. Everything below was verified against raw replies
captured from a real VR-N76 (firmware 150): device info, 32 channel records of the active
region, region names.

Message layout (big-endian): command group (16 bit, BASIC=2), reply flag (1 bit) + command
(15 bit), body. Over BLE a message is sent as-is; over classic Bluetooth (SPP) it is wrapped
in a GAIA frame (gaia_frame()/GaiaStreamDecoder).

The pre-write safety rule lives here too: channel_roundtrip_ok() - a channel read from the
radio must re-encode to exactly the same bytes before anything is written, so an error in
this layout can never silently corrupt a channel. The one tolerated difference: bytes after
the name's NUL terminator. A real VR-N76 had such leftovers (2 bytes, e.g. "S-") in five
otherwise empty slots of an unused zone, stable over repeated reads - they carry no meaning,
so they don't block a transfer; a backup keeps them byte-exact anyway (raw records).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

BASIC = 2
REPLY_FLAG = 0x8000

GET_DEV_INFO = 4
READ_STATUS = 5
READ_SETTINGS = 10
READ_RF_CH = 13
WRITE_RF_CH = 14
GET_HT_STATUS = 20
WRITE_REGION_NAME = 59
SET_REGION = 60
READ_REGION_NAME = 73

REPLY_SUCCESS = 0
REPLY_STATUS_NAMES = {
    0: "SUCCESS", 1: "NOT_SUPPORTED", 2: "NOT_AUTHENTICATED", 3: "INSUFFICIENT_RESOURCES",
    4: "AUTHENTICATING", 5: "INVALID_PARAMETER", 6: "INCORRECT_STATE", 7: "IN_PROGRESS",
}

CHANNEL_RECORD_BYTES = 25
NAME_BYTES = 10
REGION_NAME_BYTES = 10

MOD_FM, MOD_AM, MOD_DMR = 0, 1, 2

# DCS codes and CTCSS tones share one 16-bit field: 0 = none, < 6700 = DCS code,
# otherwise the CTCSS tone in 1/100 Hz (benlink's SubAudioMap).
_CTCSS_THRESHOLD = 6700


class BenshiProtocolError(RuntimeError):
    """A reply that does not match what was asked, or a radio-side failure status."""


# --------------------------------------------------------------------------------------
# Messages and GAIA framing
# --------------------------------------------------------------------------------------


def encode_message(command: int, body: bytes = b"", *, group: int = BASIC) -> bytes:
    return group.to_bytes(2, "big") + command.to_bytes(2, "big") + body


@dataclass(frozen=True)
class Message:
    group: int
    is_reply: bool
    command: int
    body: bytes


def decode_message(data: bytes) -> Message:
    if len(data) < 4:
        raise BenshiProtocolError(f"message too short: {data.hex()}")
    raw_command = int.from_bytes(data[2:4], "big")
    return Message(
        group=int.from_bytes(data[0:2], "big"),
        is_reply=bool(raw_command & REPLY_FLAG),
        command=raw_command & ~REPLY_FLAG,
        body=bytes(data[4:]),
    )


def reply_body(data: bytes, command: int) -> bytes:
    """Body of a reply to `command` after its status byte; raises on a failure status."""
    message = decode_message(data)
    if not message.is_reply or message.command != command or message.group != BASIC:
        raise BenshiProtocolError(f"unexpected reply {data.hex()} for command {command}")
    if not message.body:
        raise BenshiProtocolError(f"reply without status for command {command}")
    status = message.body[0]
    if status != REPLY_SUCCESS:
        raise BenshiProtocolError(
            f"radio refused command {command}: {REPLY_STATUS_NAMES.get(status, status)}"
        )
    return message.body[1:]


_GAIA_START, _GAIA_VERSION = 0xFF, 0x01


def gaia_frame(message: bytes) -> bytes:
    """SPP wrapping: start byte, version, flags, payload length (excludes the 4 group/command
    bytes), then the message - matches the radio's own SPP replies."""
    payload_length = len(message) - 4
    return bytes([_GAIA_START, _GAIA_VERSION, 0x00, payload_length]) + message


class GaiaStreamDecoder:
    """Reassembles GAIA frames from an SPP byte stream (a frame may arrive split across
    reads, or several frames in one read)."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer.extend(data)
        messages = []
        while True:
            start = self._buffer.find(_GAIA_START)
            if start < 0:
                self._buffer.clear()
                break
            del self._buffer[:start]
            if len(self._buffer) < 4:
                break
            if self._buffer[1] != _GAIA_VERSION:
                del self._buffer[:1]
                continue
            total = 4 + 4 + self._buffer[3]
            if len(self._buffer) < total:
                break
            messages.append(bytes(self._buffer[4:total]))
            del self._buffer[:total]
        return messages


# --------------------------------------------------------------------------------------
# Bit packing
# --------------------------------------------------------------------------------------


def _unpack_bits(data: bytes, widths: list[tuple[str, int]]) -> dict[str, int]:
    value = int.from_bytes(data, "big")
    remaining = len(data) * 8
    out = {}
    for name, width in widths:
        remaining -= width
        out[name] = (value >> remaining) & ((1 << width) - 1)
    return out


def _pack_bits(fields: dict[str, int], widths: list[tuple[str, int]], total_bytes: int) -> bytes:
    value = 0
    used = 0
    for name, width in widths:
        field = fields[name]
        if field < 0 or field >= (1 << width):
            raise ValueError(f"{name}={field} does not fit in {width} bits")
        value = (value << width) | field
        used += width
    if used != total_bytes * 8:
        raise ValueError(f"layout is {used} bits, expected {total_bytes * 8}")
    return value.to_bytes(total_bytes, "big")


# --------------------------------------------------------------------------------------
# Channel record (25 bytes)
# --------------------------------------------------------------------------------------

_CHANNEL_FLAGS = (
    "scan", "tx_at_max_power", "talk_around", "bandwidth_wide", "pre_de_emph_bypass", "sign",
    "tx_at_med_power", "tx_disable", "fixed_freq", "fixed_bandwidth", "fixed_tx_power", "mute",
)
_CHANNEL_LAYOUT: list[tuple[str, int]] = [
    ("channel_id", 8),
    ("tx_mod", 2), ("tx_freq_hz", 30),
    ("rx_mod", 2), ("rx_freq_hz", 30),
    ("tx_sub_audio", 16), ("rx_sub_audio", 16),
    *((flag, 1) for flag in _CHANNEL_FLAGS),
    ("pad", 4),
    ("name", NAME_BYTES * 8),
]


@dataclass(frozen=True)
class BenshiChannel:
    """One channel slot. Frequencies in Hz; sub-audio as the radio's raw 16-bit value
    (see ctcss_raw()/dcs_raw()). `pad` is kept verbatim so a round trip is exact even if a
    firmware uses those bits."""

    channel_id: int
    tx_mod: int
    tx_freq_hz: int
    rx_mod: int
    rx_freq_hz: int
    tx_sub_audio: int
    rx_sub_audio: int
    scan: bool
    tx_at_max_power: bool
    talk_around: bool
    bandwidth_wide: bool
    pre_de_emph_bypass: bool
    sign: bool
    tx_at_med_power: bool
    tx_disable: bool
    fixed_freq: bool
    fixed_bandwidth: bool
    fixed_tx_power: bool
    mute: bool
    pad: int
    name: str

    def with_id(self, channel_id: int) -> "BenshiChannel":
        return replace(self, channel_id=channel_id)


def ctcss_raw(tone_hz: float | None) -> int:
    if not tone_hz:
        return 0
    raw = round(tone_hz * 100)
    if raw < _CTCSS_THRESHOLD or raw > 25410:
        raise ValueError(f"CTCSS tone {tone_hz} Hz out of range")
    return raw


def dcs_raw(code: int) -> int:
    if not 0 < code < _CTCSS_THRESHOLD:
        raise ValueError(f"DCS code {code} out of range")
    return code


def describe_sub_audio(raw: int) -> str:
    if raw == 0:
        return ""
    if raw < _CTCSS_THRESHOLD:
        return f"D{raw:03d}"
    return f"{raw / 100:.1f}"


def _encode_name(name: str, length: int) -> bytes:
    encoded = name.encode("ascii", errors="replace")[:length]
    return encoded + b"\x00" * (length - len(encoded))


def _decode_name(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")


def decode_channel(record: bytes) -> BenshiChannel:
    if len(record) != CHANNEL_RECORD_BYTES:
        raise BenshiProtocolError(
            f"channel record is {len(record)} bytes, expected {CHANNEL_RECORD_BYTES} "
            "(a DMR radio's longer record is not supported)"
        )
    fields = _unpack_bits(record, _CHANNEL_LAYOUT)
    name = _decode_name(fields.pop("name").to_bytes(NAME_BYTES, "big"))
    flags = {flag: bool(fields.pop(flag)) for flag in _CHANNEL_FLAGS}
    return replace(
        BenshiChannel(
            channel_id=fields["channel_id"], tx_mod=fields["tx_mod"], tx_freq_hz=fields["tx_freq_hz"],
            rx_mod=fields["rx_mod"], rx_freq_hz=fields["rx_freq_hz"],
            tx_sub_audio=fields["tx_sub_audio"], rx_sub_audio=fields["rx_sub_audio"],
            pad=fields["pad"], name=name, **dict.fromkeys(_CHANNEL_FLAGS, False),
        ),
        **flags,
    )


def encode_channel(channel: BenshiChannel) -> bytes:
    fields: dict[str, int] = {
        "channel_id": channel.channel_id,
        "tx_mod": channel.tx_mod, "tx_freq_hz": channel.tx_freq_hz,
        "rx_mod": channel.rx_mod, "rx_freq_hz": channel.rx_freq_hz,
        "tx_sub_audio": channel.tx_sub_audio, "rx_sub_audio": channel.rx_sub_audio,
        "pad": channel.pad,
        "name": int.from_bytes(_encode_name(channel.name, NAME_BYTES), "big"),
    }
    fields.update({flag: int(getattr(channel, flag)) for flag in _CHANNEL_FLAGS})
    return _pack_bits(fields, _CHANNEL_LAYOUT, CHANNEL_RECORD_BYTES)


_NAME_OFFSET = CHANNEL_RECORD_BYTES - NAME_BYTES


def _without_name_tail(record: bytes) -> bytes:
    """`record` with every byte after the name's NUL terminator zeroed."""
    name = record[_NAME_OFFSET:]
    end = name.find(0)
    if end < 0:
        return record
    return record[:_NAME_OFFSET] + name[:end] + bytes(len(name) - end)


def channel_roundtrip_ok(record: bytes) -> bool:
    """The pre-write safety rule (see the module docstring)."""
    try:
        return encode_channel(decode_channel(record)) == _without_name_tail(record)
    except (BenshiProtocolError, ValueError):
        return False


def same_stored_channel(written: bytes, read_back: bytes) -> bool:
    """Whether `read_back` is what the radio keeps after `written` was written: equal
    except a name tail and what the radio changes on its own (_stored_comparable()); any
    two empty slots are equal (is_empty_slot())."""
    try:
        before, after = decode_channel(_without_name_tail(written)), decode_channel(_without_name_tail(read_back))
    except (BenshiProtocolError, ValueError):
        return False
    if is_empty_slot(before) and is_empty_slot(after):
        return True
    return _stored_comparable(before) == _stored_comparable(after)


def is_empty_slot(channel: BenshiChannel) -> bool:
    """No frequency and no name: an unused slot. A real VR-N76 keeps such a slot's other
    bits in no predictable way (the same written empty slot read back later as wide+sign in
    some zones and all zero in others), so every empty slot counts as the same."""
    return channel.rx_freq_hz == 0 and channel.tx_freq_hz == 0 and not channel.name


def empty_channel(channel_id: int) -> BenshiChannel:
    """A cleared slot, exactly as the radio stores an unused slot from the factory (read
    from a real VR-N76: wide + `sign`)."""
    return BenshiChannel(
        channel_id=channel_id, tx_mod=MOD_FM, tx_freq_hz=0, rx_mod=MOD_FM, rx_freq_hz=0,
        tx_sub_audio=0, rx_sub_audio=0, scan=False, tx_at_max_power=False, talk_around=False,
        bandwidth_wide=True, pre_de_emph_bypass=False, sign=True, tx_at_med_power=False,
        tx_disable=False, fixed_freq=False, fixed_bandwidth=False, fixed_tx_power=False,
        mute=False, pad=0, name="",
    )


def _stored_comparable(channel: BenshiChannel) -> BenshiChannel:
    """`channel` without what a real VR-N76 changes on its own when storing it: the `sign`
    bit (forced on for some records, kept off for others - an all-zero record stays all
    zero) and the transmit frequency of a transmit-disabled channel (stored as 0)."""
    comparable = replace(channel, sign=True)
    if channel.tx_disable:
        comparable = replace(comparable, tx_freq_hz=0)
    return comparable


def read_channel_request(channel_id: int) -> bytes:
    return encode_message(READ_RF_CH, bytes([channel_id]))


def parse_read_channel_reply(data: bytes) -> bytes:
    """The raw 25-byte record (kept raw so callers can apply channel_roundtrip_ok())."""
    return reply_body(data, READ_RF_CH)


def write_channel_request(channel: BenshiChannel | bytes) -> bytes:
    """A channel, or a raw record (a backup is restored byte-exact, name tail included)."""
    record = channel if isinstance(channel, bytes) else encode_channel(channel)
    return encode_message(WRITE_RF_CH, record)


def parse_write_channel_reply(data: bytes) -> int:
    body = reply_body(data, WRITE_RF_CH)
    if not body:
        raise BenshiProtocolError(f"write reply without channel id: {data.hex()}")
    return body[0]


# --------------------------------------------------------------------------------------
# Device info
# --------------------------------------------------------------------------------------

_DEV_INFO_LAYOUT: list[tuple[str, int]] = [
    ("vendor_id", 8), ("product_id", 16), ("hw_ver", 8), ("soft_ver", 16),
    ("support_radio", 1), ("support_medium_power", 1), ("fixed_loc_speaker_vol", 1),
    ("not_support_soft_power_ctrl", 1), ("have_no_speaker", 1), ("have_hm_speaker", 1),
    ("region_count", 6), ("support_noaa", 1), ("gmrs", 1), ("support_vfo", 1),
    ("support_dmr", 1), ("channel_count", 8), ("freq_range_count", 4), ("unknown", 4),
]
_DEV_INFO_BYTES = 11


@dataclass(frozen=True)
class DeviceInfo:
    vendor_id: int
    product_id: int
    hardware_version: int
    firmware_version: int
    region_count: int
    channel_count: int
    supports_dmr: bool


def device_info_request() -> bytes:
    # The one body byte (3) is what benlink and the official app send.
    return encode_message(GET_DEV_INFO, bytes([3]))


def parse_device_info_reply(data: bytes) -> DeviceInfo:
    """Tolerant of extra trailing bytes and the non-zero low nibble the VR-N76 sends
    (exactly what benlink 0.1.1 rejects)."""
    body = reply_body(data, GET_DEV_INFO)
    if len(body) < _DEV_INFO_BYTES:
        raise BenshiProtocolError(f"device info too short: {data.hex()}")
    fields = _unpack_bits(body[:_DEV_INFO_BYTES], _DEV_INFO_LAYOUT)
    return DeviceInfo(
        vendor_id=fields["vendor_id"], product_id=fields["product_id"],
        hardware_version=fields["hw_ver"], firmware_version=fields["soft_ver"],
        region_count=fields["region_count"], channel_count=fields["channel_count"],
        supports_dmr=bool(fields["support_dmr"]),
    )


# --------------------------------------------------------------------------------------
# Status (current region) and regions
# --------------------------------------------------------------------------------------


def ht_status_request() -> bytes:
    return encode_message(GET_HT_STATUS)


def parse_current_region(data: bytes) -> int:
    """Current region from the extended HT status: bits 20..25 of the status body
    (benlink's StatusExt layout; the VR-N76 appends 2 more bytes, ignored here)."""
    body = reply_body(data, GET_HT_STATUS)
    if len(body) < 4:
        raise BenshiProtocolError(f"status without region: {data.hex()}")
    return (int.from_bytes(body[:4], "big") >> 6) & 0x3F


def read_region_name_request(region: int) -> bytes:
    return encode_message(READ_REGION_NAME, bytes([region]))


def parse_region_name_reply(data: bytes) -> tuple[int, str]:
    """(region, name); an unnamed region replies with no name bytes at all."""
    body = reply_body(data, READ_REGION_NAME)
    if not body:
        raise BenshiProtocolError(f"region name reply without region: {data.hex()}")
    return body[0], _decode_name(body[1:1 + REGION_NAME_BYTES])


def write_region_name_request(region: int, name: str) -> bytes:
    """Region byte + 10-byte name, the mirror of the READ_REGION_NAME reply (verified on a
    real VR-N76; afterwards an emptied name reads back as 10 zero bytes, not as no bytes)."""
    return encode_message(WRITE_REGION_NAME, bytes([region]) + _encode_name(name, REGION_NAME_BYTES))


def set_region_request(region: int) -> bytes:
    """Switch the active region (zone); READ_RF_CH/WRITE_RF_CH act on the active region only.
    Body: the region index as one byte (verified on a real VR-N76 via the HT status)."""
    return encode_message(SET_REGION, bytes([region]))
