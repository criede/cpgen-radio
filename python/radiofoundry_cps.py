"""Write a generated RadioFoundry codeplug into the radio over its serial CPS port.
Protocol details follow RadioFoundry's sources (MIT License, Copyright (c) 2026 The
RadioFoundry Authors); credited in THIRD_PARTY_NOTICES.md.

The protocol is the open-firmware CPS protocol RadioFoundry's shim speaks (RadioFoundry
docs/spec/open-firmware-cps.md 1-2, core/cps/cps_openfw.c), the same one its own
tools/cps_client.py and the web editor use:

- STM32 radios: USB CDC serial (VID 0x1FC9, PID 0x0094). Radios without USB (the HR_C7000
  ones: GD-88, DM-32UV, DB25-D, RT10, ...): the programming cable, a USB-serial adapter at
  115200 8N1. Same bytes either way; a request ends after 3 ms without a byte.
- Area 1 reads (`R`) and sector writes (`X` 1 prepare, 2 data, 3 commit) take physical
  flash addresses: image address + the board's openfw_eeprom (RadioFoundryModel.cps_offset).
- A write session opens with `C` 0 (programming mode, needed for the reboot), ends with
  `C` 5 (close) and `C` 6 0 (save settings and reboot, which re-reads zones and channels).

A transfer always reads the radio first and saves that image as a backup (.bin, the flat
image file cps_client.py and the web editor open), then writes only the sectors that
differ, reading every sector back. A write cut short leaves a mixed codeplug; the backup
restores the previous state.

RadioFoundry keeps the zones' roaming flags in its settings, not the codeplug, and the shim
refuses writes to the settings area. So after the write, set_zone_roaming() sets them the
way the radio's own menu does (Tools > Roaming, "Roaming in this zone"), over RadioFoundry's
debug link on the same port (docs/spec/debuglink.md 1-2: frames A5 5A, which the host link
tells from CPS by the first byte): select each zone (RADIO op 3), read its flag (view
section 12, roam.zone_on), switch it only where it differs (RADIO op 26, stored by the
radio), then put the user's zone, channel and VFO back. Each zone's name is checked against
the codeplug first, so a flag never lands on another zone.

The same session reads the APRS frequency the radio uses (view section 13): RadioFoundry
takes the codeplug's frequency only when it differs from the one it last took, and on its
first look keeps its own region, North America by default (docs/spec/aprs.md 11). A radio
left on another frequency is reported, and set_aprs_frequency() sets it as the radio's APRS
page does (debug link APRS SET region, or custom with the frequency). The send-via (FM,
DMR or both, a radio setting like the region) is set from the transfer plan the same way.

So a transfer or a restore changes radio settings outside the image; neither the .bin nor a
restore of it alone would bring them back. Before reading the image, a backup reads them over
the debug link (every zone's roaming flag, the APRS region, frequency, send-via and DMR
destination) into a .settings.json next to the .bin, and a restore sets them again after its
reboot. An older firmware without the debug link still gets its image backup.
"""

from __future__ import annotations

import binascii
import json
import struct
import time
from collections.abc import Callable, Collection
from typing import TypeVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import radio_port
import radiofoundry
from radiofoundry import plan_kinds
import radiofoundry_image as rfimage

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

USB_VID, USB_PID = 0x1FC9, 0x0094
# RadioFoundry streams up to 32768 per read (cps-protocol.md 2.2), OpenGD77 answers at most
# 2045 (open-firmware-cps.md 3); 1024 fits both and keeps retries cheap.
READ_BLOCK = 1024
WRITE_BLOCK = 1024  # data requests are clipped to the 2048-byte request buffer minus 8
# One datagram holds a data request of this size (radio_port.DATAGRAM_MAX).
UDP_WRITE_BLOCK = 512
# Reads over the VFO pair in 32-byte blocks: a larger read there gets the live VFO (2.2).
SMALL_BLOCK_WINDOW = (0x7500, 0x7600)
TIMEOUT_S = 2.0
RETRIES = 2
BACKUP_SUFFIX = ".bin"

# Type 6 is also what every HR_C7000 board reports (GD-88, DB25-D, ...), open-firmware-cps.md 4.
# Types 0-4 as the spec names them: only 3 by its radio, the others as MK22 radios.
_MK22 = "MK22 (GD-77, DM-1801, RD-5R)"
RADIO_TYPES = {0: _MK22, 1: _MK22, 2: _MK22, 3: "RD-5R", 4: _MK22, 5: "MD-9600", 6: "UV380 layout",
               7: "MD-380", 8: "DM-1701", 9: "MD-2017", 10: "DM-1701", 11: "HR_C7000"}
# open-firmware-cps.md 4 and 7.1: types 0-4 are the MK22 family (real EEPROM, `R` 2 / `W` 4).
MK22_RADIO_TYPES = frozenset(range(5))
# The MK22 EEPROM image (open-firmware-cps.md 3, area 2: 0x0000-0xFFFF), and the block every
# MK22 write takes: qdmr writes the MK22 in 32-byte blocks (2); its request buffer is unknown.
MK22_EEPROM_END = 0x10000
MK22_WRITE_BLOCK = 32


# The debug link (RadioFoundry docs/spec/debuglink.md 2-3, tools/rfoundry_debug.py).
DEBUG_SOF = b"\xa5\x5a"
DEBUG_HEADER = 6
DEBUG_PING, DEBUG_GET_VIEW, DEBUG_RADIO, DEBUG_APRS, DEBUG_ERROR = 0x01, 0x09, 0x0A, 0x11, 0xFF
DEBUG_OK, DEBUG_BUSY = 0, 3
# STORAGE INFO (debuglink.md 3.13, debuglink_proto.h DL_STORAGE_OP_INFO): region u8 first.
DEBUG_STORAGE, STORAGE_INFO, STORAGE_READ, STORAGE_CLAIM = 0x0F, 0, 1, 2
STORAGE_REGIONS = {0: "none", 1: "ours", 2: "foreign"}
# STORAGE READ answers at most DL_MEM_READ_MAX (1000, dl_chip.h); 512 keeps each reply well
# inside the 1024-byte frame limit _frame() resyncs on.
STORAGE_READ_MAX = 512
# INFO CHIP (debuglink.md, tools/rfoundry_debug.py decode_chip()): idcode u32, flash KB u16,
# then the chip UID; its low word is the confirmation token STORAGE CLAIM asks for.
DEBUG_INFO_CHIP = 0x0B
# rfoundry_debug.py cmd_storage() waits this long for the erase to finish.
CLAIM_WAIT_S = 20.0
VIEW_CORE, VIEW_ROAM, VIEW_APRS, VIEW_APRS_SET = 0, 12, 13, 14
# APRS SET (debuglink.md 3.16, debuglink_proto.h DL_APRS_F_*): field 1 region, 2 the custom
# frequency, 9 send via (aprs_via_t), 10 the DMR destination ID. The regions' frequencies as
# the radio's APRS page lists them (aprs.md 13).
APRS_OP_SET, APRS_FIELD_REGION, APRS_FIELD_FREQUENCY = 5, 1, 2
APRS_FIELD_VIA, APRS_FIELD_DMR_DESTINATION = 9, 10
# The fixed position (debuglink_proto.h DL_APRS_F_LAT/LON/POS_SRC, position.h): 1e-7 degree,
# signed, both 0 = none; the position service takes these even in a build without APRS, and
# every SET is saved like a menu change. Source position_pref_t: Auto takes a GPS fix younger
# than 60 s, else the fixed position (position.md 4), so cpgen leaves Auto and Fixed alone and
# moves only GPS or Computer to Auto. No altitude field (owner: not needed).
APRS_FIELD_LATITUDE, APRS_FIELD_LONGITUDE, APRS_FIELD_POSITION_SOURCE = 4, 5, 6
POSITION_SOURCE_AUTO, POSITION_SOURCE_FIXED = 0, 3
# aprs_via_t in order, as the aprs_set view names them (set.aprs_via).
APRS_VIAS = ("rf", "dmr", "both")
APRS_REGIONS = {144_390_000: 0, 144_800_000: 1, 145_175_000: 2, 144_575_000: 3, 144_660_000: 4, 144_640_000: 5}
APRS_REGION_CUSTOM = 6
OP_ZONE_POS, OP_ZONE, OP_VFO, OP_ROAM = 2, 3, 4, 26
# debuglink.md 3.12 op 20 (radio_req_scan): 3 dual watch of the current channel and zone
# position pos, 7 select pane (0 A, 1 B), 8 dual watch of VFO A and VFO B; view 7 (features)
# shows the pair as dual.a / dual.b ("vfo", "vfo2" or "zone:pos", "-" off) and dual.sel.
OP_SCAN, SCAN_DUAL, SCAN_SELECT, SCAN_DUAL_VFO = 20, 3, 7, 8
VIEW_FEATURES = 7
# The network link (debuglink.md 3 views 5 and 26, radio op 27; usb-network.md 5.4).
VIEW_HOTSPOT, VIEW_NET_LINK, OP_USB_NET_SETTINGS = 5, 26, 27
VIEW_BOARD = 28  # board.name, board.bands (debuglink.md 3, view version 7)
ROAM_ZONE_OFF, ROAM_ZONE_ON = 0, 1
# A radio request is refused busy within 20 ms of the last (debuglink.md 3.8): retried.
DEBUG_BUSY_WAIT_S = 2.0
# Up after the save-and-reboot: the USB port comes back and the codeplug is read again.
REBOOT_WAIT_S = 40.0
# Over the network the host sets the adapter up again too (DHCP), or pppd dials again.
NETWORK_REBOOT_WAIT_S = 90.0
# Before any reboot a switched-on radio answers at once. Owner's AT-D578UV was on another
# computer: cpgen waited 40 s on the empty cable, then said "not back after the reboot".
ANSWER_WAIT_S = 5.0
# The radio core takes a queued request within a few ticks; the view shows it after that.
SETTLE_WAIT_S = 3.0
# A zone request the radio gets while it transmits is dropped without a reply (RadioFoundry
# radio_sm.c zone_request(): busy = RS_TX or hotspot), and it transmits on its own (debuglink.md
# core `tx_auto`: APRS boot beacon, ARS, roaming probe). Owner's RT3S after the storage claim:
# "radio did not select zone 13 within 3 s". So the request is sent again each
# ZONE_RETRY_S until the view shows the zone, for ZONE_WAIT_S in all.
ZONE_RETRY_S = 1.0
ZONE_WAIT_S = 20.0


class RadioFoundryCpsError(RuntimeError):
    """A transfer failed: no reply, a refused request, a sector that read back different."""


class StorageNotOurs(RadioFoundryCpsError):
    """The radio refuses every write: its settings / journal region holds another
    firmware's data ("foreign", kept until claimed) or it has no usable flash map ("none").
    Owner's RT3S, once on OpenGD77: "prepare sector 0x1 refused" and the satellite store
    "unavailable" both came from this (RadioFoundry 20-troubleshooting.md, "Settings are
    not kept"; cps_openfw.c writable() and satellite store.c sat_map() need storage_ready())."""

    def __init__(self, region: str):
        super().__init__(f"radio storage region is {region}: the radio refuses every write")
        self.region = region


class WrongRadio(RadioFoundryCpsError):
    """The radio on the port is of the other open-firmware family than the codeplug's model
    (MK22: GD-77, DM-1801, RD-5R; STM32: MD-UV380 and the rest): addresses and write
    commands differ (open-firmware-cps.md 7.1). Owner: a codeplug set to MD-UV380RT/RT3S
    sent to a GD-77 stopped at "prepare sector 0x0 refused" and left "cpgen Writing" on its
    screen."""

    def __init__(self, info: RadioInfo):
        super().__init__(f"the radio is a {info.label} (radio type {info.radio_type}), "
                         "of the other open-firmware family than the codeplug's model")
        self.info = info


class WrongBoard(RadioFoundryCpsError):
    """The RadioFoundry radio on the port reports another board than the codeplug's model
    (owner: "prüft der radiofoundry installer ob das richtige gerät dran hängt?"). `board`
    is "" when the firmware names none."""

    def __init__(self, board: str):
        super().__init__(f"the radio reports board {board or 'none'!r}, not the codeplug's model")
        self.board = board


class NoRadio(RadioFoundryCpsError):
    """Nothing on `device` answered as a radio when asked for its version. `echo`: the port
    only sent the request back - a programming cable without a switched-on radio, or another
    device. Its bytes `R` 09 00 ... read as a reply of 2304 bytes, so the owner's first try
    ended in "read 0x0: short reply", which names neither the port nor the cause."""

    def __init__(self, device: str, reason: str, echo: bool):
        super().__init__(f"no radio answered on {device}: {reason}")
        self.device = device
        self.echo = echo
        # The radio is there, but the router in between passes on a foreign sender address.
        self.web_server = radio_port.web_server_answers(device)


class _Echo(RadioFoundryCpsError):
    """The port sent the request itself back instead of a reply."""


class TransferCancelled(RuntimeError):
    """The user stopped a read (writes are never stopped half-way)."""


@dataclass(frozen=True)
class SerialPort:
    device: str
    description: str
    # The radio's own USB port (VID/PID of the open-firmware CPS), not a cable.
    radio_usb: bool
    # A USB device at all (a programming cable's USB-serial adapter) - not Bluetooth or a
    # virtual port, which list first otherwise and never are the radio.
    usb: bool


@dataclass(frozen=True)
class RadioInfo:
    radio_type: int
    git: str
    build: str

    @property
    def label(self) -> str:
        return RADIO_TYPES.get(self.radio_type, str(self.radio_type))


def list_ports() -> list[SerialPort]:
    from serial.tools import list_ports as serial_list_ports

    ports = [SerialPort(port.device, port.description or port.device,
                        port.vid == USB_VID and port.pid == USB_PID, port.vid is not None)
             for port in serial_list_ports.comports()]
    return sorted(ports, key=lambda port: (not port.radio_usb, not port.usb, port.device))


# The codeplug document each firmware's generated output holds: RadioFoundry's own qdmr YAML,
# or OpenGD77's qdmr export (qdmr.build_files(), target openuv380). Both are encoded into the
# same open-firmware image (radiofoundry_image): RadioFoundry implements OpenGD77's CPS
# protocol and image layout (open-firmware-cps.md).
DOCUMENT_FILES = {"RadioFoundry": radiofoundry.CODEPLUG_FILENAME, "OpenGD77": "qdmr/codeplug.yaml"}


class PortFinder:
    """Finds the radio's port by watching it go and come back: the user unplugs the cable,
    then plugs it in again. Owner: "Kabel aus- und einstecken, dann schauen, welches Gerät
    verschwindet und neu kommt" - a port name or description alone does not tell a
    programming cable from any other USB serial adapter. Qt-free; the GUI feeds it the
    current port names on a timer."""

    UNPLUG = "unplug"
    PLUG = "plug"
    FOUND = "found"

    def __init__(self, devices: list[str]):
        self.phase = self.UNPLUG
        self._present = set(devices)
        self._gone: set[str] = set()
        self.found: str | None = None

    def already_unplugged(self, devices: list[str]) -> None:
        """The cable was out before the search started: wait for it to come in."""
        self.phase = self.PLUG
        self._present = set(devices)

    def step(self, devices: list[str]) -> str:
        now = set(devices)
        if self.phase == self.UNPLUG:
            gone = self._present - now
            if gone:
                self._gone = gone
                self.phase = self.PLUG
            # A port that came in meanwhile is not the one unplugged: count it as present.
            self._present = now
        elif self.phase == self.PLUG:
            new = now - self._present
            if new:
                # Several new ports (a hub plugged in): the one that went away first.
                self.found = sorted(new & self._gone or new)[0]
                self.phase = self.FOUND
            self._present &= now
        return self.phase


class CpsLink:
    """One open serial port to the radio's CPS shim."""

    def __init__(self, device: str, offset: int, mk22: bool = False):
        """`mk22`: a GD-77, DM-1801 or RD-5R (radio types 0-4). Same image, other wire paths
        (open-firmware-cps.md 7.1): the EEPROM image is a real I2C EEPROM, read with `R` 2
        and written with `W` 4; the flash image sits at its own address without the STM32
        family's 128 KB offset and is written with `W` 1-3 (`X` is STM32 only)."""
        if offset % rfimage.SECTOR:
            raise RadioFoundryCpsError(f"offset {offset:#x} is not sector aligned")
        self.offset = offset
        self.mk22 = mk22
        self._write_command = 0x57 if mk22 else 0x58
        self._write_block = MK22_WRITE_BLOCK if mk22 else UDP_WRITE_BLOCK if radio_port.is_udp(device) else WRITE_BLOCK
        # RadioFoundry with a key assignment from cpgen: the read-back checks the key slots too.
        self.compare_quick_keys = False
        try:
            self._port = radio_port.open_port(device)
        except OSError as exc:
            raise RadioFoundryCpsError(f"cannot open {device}: {exc}") from exc
        self._port.reset_input_buffer()

    def close(self) -> None:
        self._port.close()

    def __enter__(self) -> CpsLink:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _send(self, data: bytes) -> None:
        time.sleep(0.004)  # the radio ends a request after 3 ms of quiet
        self._port.write(data)

    def _receive(self, count: int, timeout: float = TIMEOUT_S) -> bytes:
        end = time.monotonic() + timeout
        out = b""
        while len(out) < count and time.monotonic() < end:
            out += self._port.read(count - len(out))
        return out

    def _drain(self) -> None:
        """Let the radio give up on a spoiled request and drop what still arrives (line noise
        on a programming cable spoils a request now and then - cps_client.py does the same)."""
        time.sleep(0.1)
        while self._receive(4096, 0.1):
            pass

    def control(self, sub: int, args: bytes = b"") -> None:
        self._send(bytes([0x43, sub]) + args)
        if self._receive(1) != b"-":
            raise RadioFoundryCpsError(f"no reply to C {sub}")

    def text(self, y: int, line: str) -> None:
        for _attempt in range(RETRIES + 1):
            self._send(bytes([0x43, 2, 0, y, 1, 1, 0]) + line.encode("ascii", "replace")[:16] + b"\0")
            if self._receive(1) == b"-":
                return
            self._drain()
        raise RadioFoundryCpsError("no reply to C 2")

    def opening(self, writing: bool) -> None:
        self.control(0)
        self.control(1)
        self.text(0, "cpgen")
        self.text(16, "Writing" if writing else "Reading")
        self.control(3)
        self.control(6, bytes([4 if writing else 3]))
        self.control(6, bytes([2]))  # the radio saves its settings and VFOs into the image first

    def read(self, area: int, address: int, count: int) -> bytes:
        error: RadioFoundryCpsError | None = None
        for _attempt in range(RETRIES + 1):
            try:
                return self._read_once(area, address, count)
            except RadioFoundryCpsError as exc:
                error = exc
                self._drain()
        assert error is not None
        raise error

    def _read_once(self, area: int, address: int, count: int) -> bytes:
        request = bytes([0x52, area]) + address.to_bytes(4, "big") + count.to_bytes(2, "big")
        self._send(request)
        if self._receive(1) != b"R":
            raise RadioFoundryCpsError(f"read {address:#x}: refused or no reply")
        header = self._receive(2)
        length = int.from_bytes(header, "big")
        if area in (1, 2) and length != count:
            raise RadioFoundryCpsError(f"read {address:#x}: {length} of {count} bytes")
        data = self._receive(length)
        if len(data) != length:
            if b"R" + header + data == request:
                raise _Echo(f"read {address:#x}: the port only echoes the request")
            raise RadioFoundryCpsError(f"read {address:#x}: short reply")
        return data

    def wire(self, address: int) -> tuple[int, int]:
        """(read area, wire address) of an image address (open-firmware-cps.md 7.1)."""
        if not self.mk22:
            return 1, address + self.offset
        if address < MK22_EEPROM_END:
            return 2, address
        if address >= rfimage.FLASH:
            return 1, address - rfimage.FLASH
        raise RadioFoundryCpsError(f"image address {address:#x} has no place on an MK22 radio")

    def read_range(self, address: int, end: int, step: Callable[[int], None] | None = None) -> bytes:
        """Image bytes [address, end), in blocks every firmware answers: READ_BLOCK, and 32
        bytes inside the VFO window (a larger read there returns the live VFOs).
        Owner's RT3S (OpenGD77): a whole-sector read-back of 3968 bytes came back cut at 2045."""
        data = bytearray()
        while address < end:
            count = _block(address, end)
            data += self.read(*self.wire(address), count)
            address += count
            if step is not None:
                step(count)
        return bytes(data)

    def check_family(self) -> RadioInfo:
        """info(), refused (WrongRadio) before anything is read or written when the radio's
        family is not the one this link was opened for: the other family's addresses and
        write commands would be wrong."""
        info = self.info()
        if (info.radio_type in MK22_RADIO_TYPES) != self.mk22:
            raise WrongRadio(info)
        return info

    def info(self) -> RadioInfo:
        try:
            data = self.read(9, 0, 0x20)
        except RadioFoundryCpsError as exc:
            raise NoRadio(str(self._port.port), str(exc), isinstance(exc, _Echo)) from exc
        if len(data) < 40:
            raise RadioFoundryCpsError("radio info too short - is this a RadioFoundry radio in normal mode?")

        def text(raw: bytes) -> str:
            return raw.split(b"\0")[0].decode("ascii", "replace")

        return RadioInfo(int.from_bytes(data[4:8], "little"), text(data[8:24]), text(data[24:40]))

    def _ack(self, sub: int, what: str) -> None:
        if self._receive(2, TIMEOUT_S * 3) != bytes([self._write_command, sub]):  # a commit erases and programs a sector
            raise RadioFoundryCpsError(f"{what}: refused or no reply")

    def write_sector(self, image: bytes | bytearray, sector: int, start: int, end: int) -> None:
        """Prepare, data, commit, read back; the whole sector again on any error."""
        error: RadioFoundryCpsError | None = None
        for _attempt in range(RETRIES + 1):
            try:
                self._write_sector_once(image, sector, start, end)
                got = self.read_range(start, end)
                if rfimage.same_but_vfo(got, image[start:end], start, self.compare_quick_keys):
                    return
                where = ", ".join(f"{low:#x}-{high - 1:#x}"
                                  for low, high in rfimage.differing_ranges(
                                      got, image[start:end], start, quick_keys=self.compare_quick_keys))
                error = RadioFoundryCpsError(f"sector {sector:#x}: read back differs at {where}")
            except RadioFoundryCpsError as exc:
                error = exc
            self._drain()
        assert error is not None
        raise error

    def _write_sector_once(self, image: bytes | bytearray, sector: int, start: int, end: int) -> None:
        area, wire_start = self.wire(sector * rfimage.SECTOR)
        if area == 2:  # MK22 EEPROM: `W` 4 writes it directly, no sector to prepare
            address = start
            while address < end:
                count = min(MK22_WRITE_BLOCK, end - address)
                self._send(bytes([self._write_command, 4]) + address.to_bytes(4, "big") + count.to_bytes(2, "big")
                           + bytes(image[address:address + count]))
                self._ack(4, f"EEPROM {address:#x}")
                address += count
            return
        wire = wire_start // rfimage.SECTOR
        prepare = bytes([self._write_command, 1]) + wire.to_bytes(3, "big")
        self._send(prepare)
        reply = self._receive(2)
        if reply[:1] == b"-":  # a sector a spoiled attempt left pending: that refusal dropped it
            self._send(prepare)
            reply = self._receive(2)
        if reply != bytes([self._write_command, 1]):
            raise RadioFoundryCpsError(f"prepare sector {wire:#x}: refused or no reply")
        address = start
        while address < end:
            count = min(self._write_block, end - address)
            self._send(bytes([self._write_command, 2]) + self.wire(address)[1].to_bytes(4, "big")
                       + count.to_bytes(2, "big") + bytes(image[address:address + count]))
            self._ack(2, f"data {address:#x}")
            address += count
        self._send(bytes([self._write_command, 3]))
        self._ack(3, f"commit sector {sector:#x}")


def _debug_frame(command: int, sequence: int, payload: bytes) -> bytes:
    body = bytes([command, sequence]) + len(payload).to_bytes(2, "little") + payload
    return DEBUG_SOF + body + binascii.crc_hqx(body, 0xFFFF).to_bytes(2, "little")  # CRC-16/CCITT-FALSE


class DebugLink:
    """RadioFoundry's debug link on the CPS port: requests, views and radio requests - only
    what set_zone_roaming() needs."""

    def __init__(self, device: str):
        try:
            self._port = radio_port.open_port(device)
        except OSError as exc:
            raise RadioFoundryCpsError(f"cannot open {device}: {exc}") from exc
        self._port.reset_input_buffer()
        self._buffer = bytearray()
        self._sequence = 0

    def close(self) -> None:
        self._port.close()

    def __enter__(self) -> DebugLink:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _frame(self, deadline: float) -> tuple[int, int, bytes] | None:
        while time.monotonic() < deadline:
            self._buffer += self._port.read(max(1, self._port.in_waiting))
            while True:
                start = self._buffer.find(DEBUG_SOF)
                if start < 0:
                    del self._buffer[:-1]
                    break
                del self._buffer[:start]
                if len(self._buffer) < DEBUG_HEADER:
                    break
                length = int.from_bytes(self._buffer[4:6], "little")
                if length > 1024:  # not a reply of ours: resync past this start
                    del self._buffer[:1]
                    continue
                end = DEBUG_HEADER + length + 2
                if len(self._buffer) < end:
                    break
                frame = bytes(self._buffer[:end])
                if binascii.crc_hqx(frame[2:end - 2], 0xFFFF) != int.from_bytes(frame[end - 2:end], "little"):
                    del self._buffer[:1]
                    continue
                del self._buffer[:end]
                return frame[2], frame[3], frame[DEBUG_HEADER:end - 2]
        return None

    def request(self, command: int, payload: bytes = b"", timeout: float = TIMEOUT_S) -> bytes:
        """The reply's data after its status byte; a busy answer is retried."""
        busy_until = time.monotonic() + DEBUG_BUSY_WAIT_S
        while True:
            self._sequence = (self._sequence + 1) & 0xFF
            sequence = self._sequence
            self._port.write(_debug_frame(command, sequence, payload))
            deadline = time.monotonic() + timeout
            while True:
                reply = self._frame(deadline)
                if reply is None:
                    raise RadioFoundryCpsError(f"no debug-link answer to command {command:#04x}")
                reply_command, reply_sequence, data = reply
                if reply_sequence == sequence and reply_command in (command | 0x80, DEBUG_ERROR):
                    break
            status = data[0] if data else None
            if status == DEBUG_BUSY and time.monotonic() < busy_until:
                time.sleep(0.03)
                continue
            if status != DEBUG_OK or reply_command == DEBUG_ERROR:
                raise RadioFoundryCpsError(f"debug-link command {command:#04x} refused (status {status})")
            return data[1:]

    def ping(self) -> None:
        if self.request(DEBUG_PING, b"cpgen", 0.5) != b"cpgen":
            raise RadioFoundryCpsError("debug-link ping echo differs")

    def view(self, section: int) -> dict[str, str]:
        data = self.request(DEBUG_GET_VIEW, bytes([section]))
        values = {}
        for line in data[5:].decode("latin-1").splitlines():  # firmware ms u32, next section u8
            key, sep, value = line.partition("=")
            if sep:
                values[key.strip()] = value
        return values

    def radio(self, op: int, args: bytes) -> None:
        self.request(DEBUG_RADIO, bytes([op]) + args)

    def wait_view(self, section: int, ready: Callable[[dict[str, str]], bool], what: str,
                  timeout: float = SETTLE_WAIT_S) -> dict[str, str]:
        deadline = time.monotonic() + timeout
        while True:
            values = self.view(section)
            if ready(values):
                return values
            if time.monotonic() > deadline:
                raise RadioFoundryCpsError(f"radio did not {what} within {timeout:.0f} s")
            time.sleep(0.05)


def _number(values: dict[str, str], key: str) -> int:
    try:
        return int(values.get(key, ""), 0)
    except ValueError:
        return -1


def _radio_name(name: str) -> str:
    """A zone name as the radio shows it: cut to the record's 16 characters, as encoded."""
    return str(name).encode("latin-1", "replace")[:16].decode("latin-1").rstrip()


def _same_zone_name(shown: str, name: str) -> bool:
    """The radio's zone name is the codeplug's: a character outside ASCII matches anything
    (the view may show a name byte its own way)."""
    shown, expected = shown.rstrip(), _radio_name(name)
    return len(shown) == len(expected) and all(
        a == b or not a.isascii() or not b.isascii() or "?" in (a, b) for a, b in zip(shown, expected))


_Link = TypeVar("_Link", DebugLink, CpsLink)


def _after_reboot(device: str, progress: Progress, open_link: Callable[[], _Link],
                  check: Callable[[_Link], object]) -> _Link:
    """A link once the radio answers again: after the save-and-reboot its USB port goes
    away for a while, a cable's stays but nothing answers."""
    wait = NETWORK_REBOOT_WAIT_S if radio_port.is_network(device) else REBOOT_WAIT_S
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        try:
            link = open_link()
        except RadioFoundryCpsError:
            link = None
        if link is not None:
            try:
                check(link)
                return link
            except (RadioFoundryCpsError, OSError):
                link.close()
        if elapsed > wait:
            raise RadioFoundryCpsError(f"radio not back on {device} within {wait:.0f} s after the reboot")
        progress(int(elapsed), int(wait), "waiting")
        time.sleep(0.5)


def _open_debug_link(device: str, progress: Progress) -> DebugLink:
    return _after_reboot(device, progress, lambda: DebugLink(device), DebugLink.ping)


def _first_debug_link(device: str) -> DebugLink:
    """A job's first link, before anything could have rebooted the radio: NoRadio after
    ANSWER_WAIT_S instead of _open_debug_link()'s wait for a restart."""
    deadline = time.monotonic() + ANSWER_WAIT_S
    while True:
        try:
            link = DebugLink(device)
        except RadioFoundryCpsError as exc:
            raise NoRadio(device, str(exc), False) from exc
        try:
            link.ping()
            return link
        except (RadioFoundryCpsError, OSError) as exc:
            link.close()
            if time.monotonic() >= deadline:
                raise NoRadio(device, str(exc), False) from exc


def hold_network_mode(link: DebugLink) -> bytes | None:
    """Makes the radio start as a network adapter and returns its former settings for
    release_network_mode(); None when nothing was changed. A radio switched to network mode
    only at run time starts as a serial port (usb-network.md 1), so the restart after a write
    would cut the link for good. PPP needs nothing: the host dials again (ppp.md 4)."""
    values = link.view(VIEW_HOTSPOT)
    if values.get("usb.network") != "1" or values.get("usb.boot_network") == "1":
        return None
    if link.view(VIEW_NET_LINK).get("ppp.running") == "1":
        return None
    flags = (2 if values.get("net.passthrough") == "1" else 0) | (4 if values.get("net.fixed_link") == "1" else 0)
    address = int(values.get("net.link_ip") or "0", 16).to_bytes(4, "little")
    link.radio(OP_USB_NET_SETTINGS, bytes([flags | 1]) + address)
    link.wait_view(VIEW_HOTSPOT, lambda now: now.get("usb.boot_network") == "1", "keep USB network mode")
    return bytes([flags]) + address


def release_network_mode(device: str, former: bytes | None, progress: Progress) -> str | None:
    """Puts hold_network_mode()'s setting back; why not, or None."""
    if former is None:
        return None
    try:
        with _open_debug_link(device, progress) as link:
            link.radio(OP_USB_NET_SETTINGS, former)
    except (RadioFoundryCpsError, OSError) as exc:
        return str(exc)
    return None


def _write_keeping_network(device: str, write: Callable[[], int], radiofoundry: bool) -> tuple[int, bytes | None]:
    """(sectors, settings for release_network_mode()) of `write`, which restarts the radio. A
    write that failed leaves the radio running: its setting goes back at once."""
    if not (radiofoundry and radio_port.is_udp(device)):
        return write(), None
    with _first_debug_link(device) as link:
        former = hold_network_mode(link)
    try:
        return write(), former
    except BaseException:
        if former is not None:
            try:
                with _first_debug_link(device) as link:
                    link.radio(OP_USB_NET_SETTINGS, former)
            except (RadioFoundryCpsError, OSError):
                pass  # the write's own error matters
        raise


def device_after_write(device: str, before: bytes | bytearray, image: bytes | bytearray) -> str:
    """The radio's device once it restarted with `image`. Its network address is 12.<DMR ID>
    (usb-network.md 3, 24 bits), so a codeplug with another DMR ID moves it. Any other
    address (a fixed link, a router's port forwarding) stays."""
    old, new = (rfimage.radio_dmr_id(data) for data in (before, image))
    if not radio_port.is_udp(device) or not new or old == new:
        return device
    _kind, host, port = device.split(":")
    for name in ("12." + ".".join(str(byte) for byte in (old & 0xFFFFFF).to_bytes(3, "big")), f"rfoundry-{old}.local"):
        if host == name:
            host = name.replace(str(old), str(new)) if name.endswith(".local") else (
                "12." + ".".join(str(byte) for byte in (new & 0xFFFFFF).to_bytes(3, "big")))
            break
    return f"udp:{host}:{port}"


def storage_region(link: DebugLink) -> str | None:
    """The settings / journal region's state (debuglink.md 3.13 STORAGE INFO): "ours",
    "foreign" or "none"; None from a build that doesn't answer the command."""
    try:
        data = link.request(DEBUG_STORAGE, bytes([STORAGE_INFO]))
    except RadioFoundryCpsError:
        return None
    return STORAGE_REGIONS.get(data[0], str(data[0])) if data else None


@dataclass(frozen=True)
class StorageClaimResult:
    # The region before: only "foreign" is claimed; "ours" needs nothing, "none" can't be.
    region_before: str
    # The saved settings ring, journal and calibration copy (empty when nothing was claimed).
    backup_files: list[Path]
    claimed: bool


def _storage_ranges(data: bytes) -> dict[str, tuple[int, int]]:
    """STORAGE INFO's (address, size) pairs after the region and claim-pending bytes."""
    if len(data) < 26:
        raise RadioFoundryCpsError("malformed storage info reply")
    sa, ss, ja, js, ca, cs = struct.unpack_from("<6I", data, 2)
    return {"settings": (sa, ss), "journal": (ja, js), "calibration": (ca, cs)}


def _storage_read(link: DebugLink, address: int, size: int) -> bytes:
    out = bytearray()
    while len(out) < size:
        count = min(STORAGE_READ_MAX, size - len(out))
        reply = link.request(DEBUG_STORAGE, struct.pack("<BIH", STORAGE_READ, address + len(out), count))
        if len(reply) != 4 + count or int.from_bytes(reply[:4], "little") != address + len(out):
            raise RadioFoundryCpsError(f"storage read at {address + len(out):#x}: malformed reply")
        out += reply[4:]
    return bytes(out)


def claim_storage(device: str, backup_dir: Path, progress: Progress) -> StorageClaimResult:
    """Hands a "foreign" settings region over to RadioFoundry, as `rfoundry_debug.py storage
    claim` does (20-troubleshooting.md, "Settings are not kept"): the settings ring, the
    journal and the calibration copy are read twice, compared and saved to `backup_dir`
    first; then the radio erases the ring and the journal itself (the calibration stays).
    Owner: "knopf für radiofoundry bauen" - his RT3S, once on OpenGD77, refused every write."""
    with _first_debug_link(device) as link:
        info = link.request(DEBUG_STORAGE, bytes([STORAGE_INFO]))
        region = STORAGE_REGIONS.get(info[0], str(info[0])) if info else "none"
        if region != "foreign":
            return StorageClaimResult(region, [], False)
        chip = link.request(DEBUG_INFO_CHIP)
        if len(chip) < 18:
            raise RadioFoundryCpsError("malformed chip info reply")
        uid = struct.unpack_from("<3I", chip, 6)
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        backup_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for name, (address, size) in _storage_ranges(info).items():
            if size == 0:
                continue
            progress(0, 0, f"reading the {name} area ({size} bytes)")
            data = _storage_read(link, address, size)
            if _storage_read(link, address, size) != data:
                raise RadioFoundryCpsError(f"{name} area: two reads differ, nothing erased")
            path = backup_dir / f"radiofoundry-storage-{uid[0]:08X}-{stamp}-{name}-{address:06X}.bin"
            tmp_path = path.with_suffix(".tmp")
            tmp_path.write_bytes(data)
            tmp_path.replace(path)
            files.append(path)
        link.request(DEBUG_STORAGE, struct.pack("<BI", STORAGE_CLAIM, uid[0]))
        progress(0, 0, "the radio erases the settings area")
        deadline = time.monotonic() + CLAIM_WAIT_S
        while time.monotonic() < deadline:
            time.sleep(0.5)
            now = link.request(DEBUG_STORAGE, bytes([STORAGE_INFO]))
            if now and STORAGE_REGIONS.get(now[0]) == "ours":
                return StorageClaimResult(region, files, True)
        raise RadioFoundryCpsError(f"storage region not ours after {CLAIM_WAIT_S:.0f} s")


def check_storage(link: DebugLink) -> None:
    """Raises StorageNotOurs when the radio would refuse every write."""
    region = storage_region(link)
    if region is not None and region != "ours":
        raise StorageNotOurs(region)


def require_own_storage(device: str, progress: Progress) -> None:
    """check_storage() before a write; a radio whose debug link doesn't answer (older
    firmware) goes on - its sector writes say themselves whether they are refused."""
    try:
        with _open_debug_link(device, progress) as link:
            check_storage(link)
    except StorageNotOurs:
        raise
    except (RadioFoundryCpsError, OSError):
        return


def _wait_codeplug(link: DebugLink, zone_count: int) -> dict[str, str]:
    """The core view once the radio shows the written codeplug's zones (it reads them again
    after the reboot, and checks the APRS record at the same time). No stored zone: the
    radio shows its one built-in zone."""
    zone_count = max(zone_count, 1)
    return link.wait_view(VIEW_CORE, lambda values: _number(values, "zone_count") == zone_count,
                          f"show the {zone_count} zones", REBOOT_WAIT_S)


def _walk_zones(link: DebugLink, count: int, visit: Callable[[int, dict[str, str]], None]) -> None:
    """Selects zone 0..count-1 in turn and calls visit(index, core view) in each; the zone,
    its channel and the VFO mode are as before afterwards, also after an error."""
    core = link.view(VIEW_CORE)
    saved_zone, saved_pos, saved_vfo = _number(core, "zone_index"), _number(core, "zone_pos"), core.get("vfo")
    try:
        if saved_vfo == "1":
            link.radio(OP_VFO, b"\0")
            link.wait_view(VIEW_CORE, lambda values: values.get("vfo") == "0", "leave the VFO")
        for index in range(count):
            visit(index, _select_zone(link, index))
    finally:
        if 0 <= saved_zone < count:
            link.radio(OP_ZONE, saved_zone.to_bytes(2, "little"))
            if saved_pos >= 0:
                link.radio(OP_ZONE_POS, saved_pos.to_bytes(2, "little"))
        if saved_vfo == "1":
            link.radio(OP_VFO, b"\1")


def _request_until(link: DebugLink, op: int, args: bytes, section: int,
                   ready: Callable[[dict[str, str]], bool], what: str) -> dict[str, str]:
    """Sends a radio request again each ZONE_RETRY_S until view `section` shows it took
    effect (the radio drops retune requests while it transmits); returns that view."""
    deadline = time.monotonic() + ZONE_WAIT_S
    while True:
        link.radio(op, args)
        try:
            return link.wait_view(section, ready, what, min(ZONE_RETRY_S, max(0.0, deadline - time.monotonic())))
        except RadioFoundryCpsError:
            if time.monotonic() >= deadline:
                state = link.view(VIEW_CORE).get("state", "?")
                raise RadioFoundryCpsError(f"radio did not {what} within {ZONE_WAIT_S:.0f} s "
                                           f"(radio state {state})") from None


def _select_zone(link: DebugLink, index: int) -> dict[str, str]:
    """Selects zone `index`; returns the core view showing it."""
    return _request_until(link, OP_ZONE, index.to_bytes(2, "little"), VIEW_CORE,
                          lambda values: _number(values, "zone_index") == index, f"select zone {index}")


# Owner: "vor dem installieren schauen welche zone und welche kanäle aktiv sind, ob dual watch
# aktiv ist und diesen zustand nach installation des codeplugs wieder herstellen". A write of
# channel bank 0 makes the radio select All Channels (open-firmware-cps.md 2.2) and the zone
# walks end dual watch, so the state is read first (radio_position()), named from the old
# image (rfimage.zone_names(), indexes change with the codeplug) and set again by name.
def radio_position(link: DebugLink) -> dict[str, str]:
    """The raw view values that name what the radio is on: VFO or zone and position, and the
    dual watch pair."""
    core, features = link.view(VIEW_CORE), link.view(VIEW_FEATURES)
    return {key: core.get(key, "") for key in ("vfo", "vfo_index", "zone_index", "zone_pos")} | {
        key: features.get(key, "-") for key in ("dual.a", "dual.b", "dual.sel")}


def _named_ref(ref: str, zones: list[tuple[str, list[str]]]) -> dict | None:
    """A view ref ("vfo", "vfo2", "zone:pos") as {"vfo": 0/1} or {"zone": name, "channel": name}."""
    if ref in ("vfo", "vfo2"):
        return {"vfo": 1 if ref == "vfo2" else 0}
    zone_text, sep, pos_text = ref.partition(":")
    if not sep or not zone_text.isdigit() or not pos_text.isdigit():
        return None
    zone, pos = int(zone_text), int(pos_text)
    if zone >= len(zones) or pos >= len(zones[zone][1]):
        return None
    return {"zone": zones[zone][0], "channel": zones[zone][1][pos]}


def named_position(raw: dict[str, str], image: bytes | bytearray) -> dict | None:
    """radio_position() with names from the image the radio had then: {"selected": ref,
    "dual": [ref A, ref B, "a"/"b"] or None}; None when it can't be named."""
    zones = rfimage.zone_names(image)
    if zones is None:
        return None
    if raw.get("dual.a", "-") != "-" and raw.get("dual.b", "-") != "-":
        a, b = _named_ref(raw["dual.a"], zones), _named_ref(raw["dual.b"], zones)
        if a is None or b is None:
            return None
        sel = "b" if raw.get("dual.sel") == "b" else "a"
        return {"selected": b if sel == "b" else a, "dual": [a, b, sel]}
    if raw.get("vfo") == "1":
        return {"selected": {"vfo": 1 if raw.get("vfo_index") == "1" else 0}, "dual": None}
    selected = _named_ref(f"{raw.get('zone_index')}:{raw.get('zone_pos')}", zones)
    return {"selected": selected, "dual": None} if selected is not None else None


class DualWatchNotSet(RadioFoundryCpsError):
    """The selected channel is set again, the dual watch pair is not."""


def _dual_settable(dual: list) -> bool:
    a, b = dual[0], dual[1]
    if "vfo" in a or "vfo" in b:
        return "vfo" in a and "vfo" in b
    return a["zone"] == b["zone"]


def _locate(ref: dict, zones: list[tuple[str, list[str]]]) -> tuple[int, int]:
    for index, (name, members) in enumerate(zones):
        if name == ref["zone"]:
            if ref["channel"] in members:
                return index, members.index(ref["channel"])
            raise RadioFoundryCpsError(f"channel {ref['channel']!r} is no longer in zone {ref['zone']!r}")
    raise RadioFoundryCpsError(f"zone {ref['zone']!r} is no longer in the codeplug")


def restore_position(link: DebugLink, position: dict, image: bytes | bytearray) -> None:
    """Puts the radio back on named_position()'s channel or VFO and dual watch pair, located
    by name in `image` (the codeplug now in the radio). Over the debug link a dual watch can
    be two channels of one zone or VFO A and B (op 20 3 and 8; debuglink_view_radio.c, the
    UI's own pair setting UI_SET_DUAL_B is not reachable): for another pair only the selected
    channel is set, then DualWatchNotSet names the pair."""
    zones = rfimage.zone_names(image) or []
    selected, dual = position["selected"], position.get("dual")
    if dual is not None and not _dual_settable(dual):
        restore_position(link, {"selected": selected, "dual": None}, image)
        raise DualWatchNotSet("dual watch of two zones or of a VFO and a channel can't be set over the cable")
    if dual is not None and all("vfo" in ref for ref in dual[:2]):
        _request_until(link, OP_SCAN, bytes([SCAN_DUAL_VFO]), VIEW_FEATURES,
                       lambda values: values.get("dual.a") in ("vfo", "vfo2") and values.get("dual.b") in ("vfo", "vfo2"),
                       "start dual watch of the VFOs")
    elif "vfo" in selected:
        _request_until(link, OP_VFO, b"\1", VIEW_CORE, lambda values: values.get("vfo") == "1", "enter the VFO")
    else:
        refs = dual[:2] if dual is not None else [selected]
        places = [_locate(ref, zones) for ref in refs]
        if link.view(VIEW_CORE).get("vfo") == "1":
            _request_until(link, OP_VFO, b"\0", VIEW_CORE, lambda values: values.get("vfo") == "0", "leave the VFO")
        zone, pos = places[0]
        _select_zone(link, zone)
        _request_until(link, OP_ZONE_POS, pos.to_bytes(2, "little"), VIEW_CORE,
                       lambda values: _number(values, "zone_pos") == pos, f"select position {pos}")
        if dual is not None:
            want = (f"{zone}:{pos}", f"{zone}:{places[1][1]}")
            _request_until(link, OP_SCAN, bytes([SCAN_DUAL]) + places[1][1].to_bytes(2, "little"), VIEW_FEATURES,
                           lambda values: (values.get("dual.a"), values.get("dual.b")) == want, "start dual watch")
    if dual is not None and dual[2] == "b":
        _request_until(link, OP_SCAN, bytes([SCAN_SELECT, 1]), VIEW_FEATURES,
                       lambda values: values.get("dual.sel") == "b", "select dual watch pane B")


def set_zone_roaming(link: DebugLink, zones: list[dict], progress: Progress) -> int:
    """Sets every zone's roaming flag as `zones` says ([{"name", "roaming"}], image order,
    radiofoundry.transfer_plan(), or read_radio_settings()'s). Returns the number of flags
    switched. A firmware built without roaming is an error only when a zone should roam."""
    if link.view(VIEW_ROAM).get("roam.built") != "1":
        if any(zone.get("roaming") for zone in zones):
            raise RadioFoundryCpsError("this RadioFoundry build has no DMR roaming (CONFIG_DMR_ROAMING)")
        return 0
    _wait_codeplug(link, len(zones))
    switched = 0

    def visit(index: int, core: dict[str, str]) -> None:
        nonlocal switched
        zone = zones[index]
        if not _same_zone_name(core.get("zone_name", ""), zone["name"]):
            raise RadioFoundryCpsError(f"zone {index} is {core.get('zone_name')!r} on the radio, "
                                       f"{zone['name']!r} in the codeplug")
        wanted = "1" if zone.get("roaming") else "0"
        if link.view(VIEW_ROAM).get("roam.zone_on") != wanted:
            link.radio(OP_ROAM, bytes([ROAM_ZONE_ON if wanted == "1" else ROAM_ZONE_OFF]))
            link.wait_view(VIEW_ROAM, lambda values: values.get("roam.zone_on") == wanted,
                           f"switch roaming in zone {index}")
            switched += 1
        progress(index + 1, len(zones), "roaming")

    _walk_zones(link, len(zones), visit)
    return switched


def _read_zone_roaming(link: DebugLink, progress: Progress) -> list[dict] | None:
    """Every zone's name and roaming flag as the radio has them; None in a build without
    roaming (nothing to keep)."""
    if link.view(VIEW_ROAM).get("roam.built") != "1":
        return None
    count = _number(link.view(VIEW_CORE), "zone_count")
    zones: list[dict] = []

    def visit(index: int, core: dict[str, str]) -> None:
        zones.append({"name": core.get("zone_name", "").rstrip(),
                      "roaming": link.view(VIEW_ROAM).get("roam.zone_on") == "1"})
        progress(index + 1, count, "settings")

    _walk_zones(link, max(count, 0), visit)
    return zones


def _read_aprs_settings(link: DebugLink) -> dict | None:
    """The APRS settings a transfer or a restore may change; None in a build without APRS."""
    values = link.view(VIEW_APRS_SET)
    if values.get("aprs.built") != "1":
        return None
    return {"region": _number(values, "set.aprs_region"),
            "frequency_hz": _number(link.view(VIEW_APRS), "aprs.freq_hz"),
            "via": values.get("set.aprs_via", ""), "dmr_destination": _number(values, "set.aprs_dmr_dst")}


def read_radio_settings(device: str, progress: Progress) -> dict:
    """What the radio keeps outside the codeplug image and a transfer changes: every zone's
    roaming flag, and the APRS region/frequency, send-via and DMR destination. Owner: settings
    outside the codeplug, "wie roaming auch sichern und zurücksichern"."""
    with _open_debug_link(device, progress) as link:
        return {"zones": _read_zone_roaming(link, progress), "aprs": _read_aprs_settings(link)}


def _aprs_set(link: DebugLink, field: int, value: int) -> None:
    link.request(DEBUG_APRS, bytes([APRS_OP_SET, field]) + (value & 0xFFFFFFFF).to_bytes(4, "little"))


def set_aprs_via(link: DebugLink, via: str, dmr_destination: int | None) -> bool:
    """Sets the radio's APRS send-via (and, for DMR, the destination ID) where it differs.
    Returns whether anything changed; False also in a build without APRS."""
    values = link.view(VIEW_APRS_SET)
    if values.get("aprs.built") != "1" or via not in APRS_VIAS:
        return False
    changed = False
    if values.get("set.aprs_via") != via:
        _aprs_set(link, APRS_FIELD_VIA, APRS_VIAS.index(via))
        changed = True
    if dmr_destination and via != "rf" and _number(values, "set.aprs_dmr_dst") != dmr_destination:
        _aprs_set(link, APRS_FIELD_DMR_DESTINATION, dmr_destination)
        changed = True
    if changed:
        link.wait_view(VIEW_APRS_SET, lambda now: now.get("set.aprs_via") == via, "take the APRS send-via")
    return changed


def _degrees_7(text: str | None) -> int | None:
    """A view's "48.1234567" (dl_deg(), exact 1e-7 degree) as the integer the radio keeps."""
    try:
        return round(float(text or "") * 1e7)
    except ValueError:
        return None


def set_radiofoundry_position(link: DebugLink, latitude: float, longitude: float) -> None:
    """Writes the radio's fixed position (Settings > Location > Fixed position) and checks it
    in the aprs_set view."""
    lat, lon = round(latitude * 1e7), round(longitude * 1e7)
    values = link.view(VIEW_APRS_SET)
    if "set.pos_lat" not in values:
        raise RadioFoundryCpsError("radio firmware has no fixed position")
    _aprs_set(link, APRS_FIELD_LATITUDE, lat)
    _aprs_set(link, APRS_FIELD_LONGITUDE, lon)
    source = _number(values, "set.aprs_pos_src")
    if source not in (POSITION_SOURCE_AUTO, POSITION_SOURCE_FIXED):
        _aprs_set(link, APRS_FIELD_POSITION_SOURCE, POSITION_SOURCE_AUTO)
        source = POSITION_SOURCE_AUTO
    link.wait_view(VIEW_APRS_SET, lambda now: (
        _degrees_7(now.get("set.pos_lat")) == lat and _degrees_7(now.get("set.pos_lon")) == lon
        and _number(now, "set.aprs_pos_src") == source), "take the fixed position")


def _restore_aprs_settings(link: DebugLink, saved: dict) -> None:
    region, frequency_hz = int(saved.get("region", -1)), int(saved.get("frequency_hz", 0))
    if region == APRS_REGION_CUSTOM and frequency_hz > 0:
        _aprs_set(link, APRS_FIELD_FREQUENCY, frequency_hz)
    if 0 <= region <= APRS_REGION_CUSTOM:
        _aprs_set(link, APRS_FIELD_REGION, region)
    if int(saved.get("dmr_destination", 0)) > 0:
        _aprs_set(link, APRS_FIELD_DMR_DESTINATION, int(saved["dmr_destination"]))
    if saved.get("via") in APRS_VIAS:
        _aprs_set(link, APRS_FIELD_VIA, APRS_VIAS.index(saved["via"]))


def settings_path(backup: Path) -> Path:
    """The radio settings saved next to a backup image (read_radio_settings())."""
    return backup.with_suffix(".settings.json")


def _save_radio_settings(device: str, backup: Path, progress: Progress) -> str | None:
    """Saves read_radio_settings() next to `backup`; returns why that failed (the backup of
    the image itself goes on then: an older firmware may have no debug link). The file is
    written either way: its "settings_area" says the .bin holds the settings area as read,
    so a blank one there is the radio's real state, not an older backup without it."""
    error = None
    try:
        settings: dict = read_radio_settings(device, progress)
    except (RadioFoundryCpsError, OSError) as exc:
        error, settings = str(exc), {"zones": None, "aprs": None, "error": str(exc)}
    settings["settings_area"] = True
    path = settings_path(backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    return error


def radio_aprs_frequency_hz(link: DebugLink) -> int | None:
    """The frequency the radio sends APRS on; None in a build without APRS."""
    values = link.view(VIEW_APRS)
    return _number(values, "aprs.freq_hz") if values.get("aprs.built") == "1" else None


def set_aprs_frequency(device: str, frequency_hz: int, progress: Progress) -> int:
    """Sets the radio's APRS frequency as its APRS page does: the region with that
    frequency, else Custom with it. Returns the frequency the radio then shows. The radio
    writes it into the codeplug's APRS record as well (aprs.md 11, radio to codeplug)."""
    with _open_debug_link(device, progress) as link:
        region = APRS_REGIONS.get(frequency_hz)
        if region is None:
            link.request(DEBUG_APRS, bytes([APRS_OP_SET, APRS_FIELD_FREQUENCY]) + frequency_hz.to_bytes(4, "little"))
            region = APRS_REGION_CUSTOM
        link.request(DEBUG_APRS, bytes([APRS_OP_SET, APRS_FIELD_REGION]) + region.to_bytes(4, "little"))
        values = link.wait_view(VIEW_APRS, lambda values: _number(values, "aprs.freq_hz") == frequency_hz,
                                "take the APRS frequency")
        return _number(values, "aprs.freq_hz")


def _block(address: int, end: int) -> int:
    """The next read size at `address` (CpsLink.read_range())."""
    low, high = SMALL_BLOCK_WINDOW
    if low <= address < high:
        return min(32, end - address)
    return min(READ_BLOCK, end - address, low - address if address < low else READ_BLOCK)


def _read_regions(link: CpsLink, progress: Progress, cancelled: Cancelled,
                  areas: tuple[tuple[int, int], ...] = rfimage.REGIONS) -> bytearray:
    image = rfimage.blank_image()
    total = sum(end - start for start, end in areas)
    done = 0

    def step(count: int) -> None:
        nonlocal done
        done += count
        progress(done, total, "reading")
        if cancelled():
            link.control(5)
            raise TransferCancelled("cancelled")

    link.opening(False)
    for start, end in areas:
        # read_range() maps through link.wire(): a read of area 1 at address + offset got
        # the MK22 radios' flash where their EEPROM image belongs (owner's GD-77: the backup
        # and the bytes written back as read came from flash, DECISIONS #659).
        image[start:end] = link.read_range(start, end, step)
    link.control(5)
    return image


def aprs_frequency_hz(document: dict) -> int:
    """The transmit frequency of the codeplug's own "APRS 2M" channel (the band plan's APRS
    frequency of the callsign's country), for the APRS record: the radio takes it as its APRS
    region (RadioFoundry docs/spec/aprs.md 11). 0 when the codeplug has none."""
    import bandplan

    for entry in document.get("channels") or []:
        body = next(iter(entry.values()), {})
        if isinstance(body, dict) and body.get("name") == bandplan.APRS_LABELS["2m"]:
            return rfimage.frequency_hz(body["txFrequency"])
    return 0


def backup_filename(radiofoundry: bool = True) -> str:
    """Named after the firmware: an OpenGD77 backup called "radiofoundry-..." misled the
    owner about which radio it came from."""
    firmware = "radiofoundry" if radiofoundry else "opengd77"
    return f"{firmware}-{datetime.now():%Y%m%d-%H%M%S}{BACKUP_SUFFIX}"


def check_radio_type(info: RadioInfo, radio_types: Collection[int]) -> None:
    """WrongRadio unless the radio reports one of the model's `radio_types` (empty: any)."""
    if radio_types and info.radio_type not in radio_types:
        raise WrongRadio(info)


def check_board(device: str, board_names: Collection[str]) -> str:
    """The board the RadioFoundry radio on `device` reports (view 28 `board.name`); WrongBoard
    unless it is one of the model's `board_names`. A firmware that names no board is refused
    too: the cable jobs write flash at the model's own addresses, so an unknown radio is never
    written to."""
    with _first_debug_link(device) as link:
        board = link.view(VIEW_BOARD).get("board.name", "").strip()
    if board not in board_names:
        raise WrongBoard(board)
    return board


def radio_info(device: str, offset: int, mk22: bool = False) -> RadioInfo:
    with CpsLink(device, offset, mk22) as link:
        return link.info()


@dataclass(frozen=True)
class BackupResult:
    path: Path
    # Why the radio settings (settings_path()) were not saved; None when they were or for
    # OpenGD77, which keeps none of them outside the image.
    settings_error: str | None = None


def backup_radio(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled,
                 radiofoundry: bool = False, mk22: bool = False) -> BackupResult:
    """A RadioFoundry backup holds the codeplug settings area too (rfimage.SETTINGS_AREA),
    and the radio settings next to it (settings_path()), read first over the debug link."""
    settings_error = _save_radio_settings(device, path, progress) if radiofoundry else None
    with CpsLink(device, offset, mk22) as link:
        link.check_family()
        image = _read_regions(link, progress, cancelled, rfimage.regions(radiofoundry))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(image))
    return BackupResult(path, settings_error)


def _write(link: CpsLink, image: bytes | bytearray, base: bytes | bytearray, progress: Progress,
           areas: tuple[tuple[int, int], ...] = rfimage.REGIONS) -> int:
    jobs = rfimage.changed_sectors(image, base, areas)
    if not jobs:
        return 0
    link.opening(True)
    try:
        for index, (sector, start, end) in enumerate(jobs, 1):
            link.write_sector(image, sector, start, end)
            progress(index, len(jobs), "writing")
    except BaseException:
        # C 5 leaves the CPS screen: a refused write otherwise left "cpgen Writing" on the
        # radio until it was switched off (owner, GD-77).
        try:
            link.control(5)
        except (RadioFoundryCpsError, OSError):
            pass
        raise
    link.control(5)
    link.control(6, bytes([0]))  # save and reboot: the radio re-reads zones and channels
    return len(jobs)


@dataclass(frozen=True)
class TransferResult:
    backup: Path
    sectors: int
    # Roaming flags switched (set_zone_roaming()), None without a roaming plan.
    roaming_switched: int | None = None
    # The APRS frequency the radio uses after the transfer (debug link), None unchecked.
    radio_aprs_hz: int | None = None
    # Why the debug-link step failed; the codeplug itself is written and verified then.
    link_error: str | None = None
    # Why the radio settings were not saved with the backup (BackupResult.settings_error).
    settings_error: str | None = None
    # Whether the APRS send-via (or its DMR destination) was changed.
    aprs_via_changed: bool = False
    # The channel or VFO and dual watch pair before the transfer (named_position()), set
    # again after it; None when it couldn't be read. position_error: why it wasn't set again.
    position: dict | None = None
    position_error: str | None = None
    # Whether the standard key assignment (plan "keys") changed the radio's own.
    keys_changed: bool = False
    # OpenGD77: each zone's and All Channels' channel before the transfer (rfimage.last_used()),
    # carried into the new codeplug by name; all_channels: the channel list was rewritten, so
    # the firmware switched the radio to All Channels (usb_com.c C 6 0, channelsRewritten).
    last_used: dict | None = None
    all_channels: bool = False
    # Where the radio answers now (device_after_write()); empty: where it did before.
    device: str = ""
    # Why "USB network at start" stayed on (release_network_mode()).
    network_error: str | None = None


def _after_write(device: str, zone_count: int, plan: dict | None,
                 progress: Progress) -> tuple[int | None, int | None, bool]:
    """RadioFoundry's debug-link step after the write: roaming flags, the APRS send-via, then
    the APRS frequency."""
    with _open_debug_link(device, progress) as link:
        _wait_codeplug(link, zone_count)
        switched = set_zone_roaming(link, list(plan.get("zones") or []), progress) if plan is not None else None
        aprs = (plan or {}).get("aprs") or {}
        via_changed = bool(aprs) and set_aprs_via(link, str(aprs.get("via") or ""), aprs.get("dmr_destination"))
        return switched, radio_aprs_frequency_hz(link), via_changed


def transfer(device: str, offset: int, document: dict, backup_dir: Path, aprs_frequency_hz: int,
             progress: Progress, cancelled: Cancelled, plan: dict | None = None,
             radiofoundry: bool = False, mk22: bool = False, boot_melody: bytes | None = None) -> TransferResult:
    """Back up, encode, write. `boot_melody` (OpenGD77, opengd77_boot_melody()) goes into the
    custom data area in the same write, so one save-and-reboot covers both. RadioFoundry (`radiofoundry`): the codeplug settings area is
    read and backed up too; `plan` (radiofoundry.transfer_plan()) adds the channel tags and
    roaming sites to the image, and after the write the debug link sets the zones' roaming
    flags and the APRS send-via and reads the radio's APRS frequency; the radio settings
    before it are saved with the backup (settings_path()). The YAML is encoded before anything
    is written, so a broken file never reaches the radio."""
    areas = rfimage.regions(radiofoundry) + ((OPENGD77_CUSTOM_DATA,) if boot_melody else ())
    backup = backup_dir / backup_filename(radiofoundry)
    raw_position: dict[str, str] | None = None
    if radiofoundry:
        require_own_storage(device, progress)
        try:
            with _open_debug_link(device, progress) as debug:
                raw_position = radio_position(debug)
        except (RadioFoundryCpsError, OSError):
            raw_position = None
    settings_error = _save_radio_settings(device, backup, progress) if radiofoundry else None
    kinds = plan_kinds(plan)
    keys = (plan or {}).get("keys") or [] if radiofoundry else []

    def encode(base: bytearray) -> bytearray:
        image = rfimage.encode(document, base, aprs_frequency_hz, (plan or {}).get("sites") or (), kinds,
                               str((plan or {}).get("ysf_callsign") or ""), (plan or {}).get("nxdn_unit_id"))
        if keys:
            rfimage.put_keys(image, keys)
        if boot_melody:
            start, end = OPENGD77_CUSTOM_DATA
            image[start:end] = opengd77_set_custom_block(base[start:end], OPENGD77_MELODY_BLOCK, boot_melody)
        return image

    link = CpsLink(device, offset, mk22)
    link.compare_quick_keys = bool(keys)
    try:
        link.check_family()
        base = _read_regions(link, progress, cancelled, areas)
        image = encode(base)
        if not radiofoundry and mk22 and rfimage.changed_sectors(image, base, areas):
            link = _fresh_last_used(link, base, device, offset, progress)
            image = encode(base)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(bytes(base))
        jobs = rfimage.changed_sectors(image, base, areas)
        sectors, held = _write_keeping_network(
            device, lambda: _write(link, image, base, progress, areas), radiofoundry and bool(jobs))
    finally:
        link.close()
    if not radiofoundry:
        bank = rfimage.CHANNEL_BANK0
        return TransferResult(backup, sectors, last_used=rfimage.last_used(base) if mk22 else None,
                              all_channels=any(start < bank[1] and bank[0] < end for _, start, end in jobs))
    position = named_position(raw_position, base) if raw_position is not None else None
    device = device_after_write(device, base, image)
    low, high = rfimage.QUICK_KEYS
    keys_changed = bytes(image[low:high]) != bytes(base[low:high])
    try:
        switched, radio_aprs_hz, via_changed = _after_write(device, len(document.get("zones") or []), plan,
                                                            progress)
    except (RadioFoundryCpsError, OSError) as exc:
        return TransferResult(backup, sectors, link_error=str(exc), settings_error=settings_error,
                              keys_changed=keys_changed, position=position,
                              position_error=_set_position(device, position, image, progress), device=device,
                              network_error=release_network_mode(device, held, progress))
    return TransferResult(backup, sectors, switched, radio_aprs_hz, settings_error=settings_error,
                          aprs_via_changed=via_changed, keys_changed=keys_changed, position=position,
                          position_error=_set_position(device, position, image, progress), device=device,
                          network_error=release_network_mode(device, held, progress))


def _fresh_last_used(link: CpsLink, base: bytearray, device: str, offset: int, progress: Progress) -> CpsLink:
    """Puts the radio's own LUCZ into `base` and returns a new link. An OpenGD77 MK22 radio
    keeps each zone's last channel in RAM and writes it to EEPROM only at power off (main.c)
    or at "save and reboot" (usb_com.c C 6 0, codeplugSaveLastUsedChannelInZone()), so the
    LUCZ just read can be days old. C 6 0 here saves it (no channel rewrite yet in this
    session, so the radio stays in its zone), then it is read again. Only before a write: it
    costs a reboot."""
    link.control(6, bytes([0]))
    link.close()
    time.sleep(OPENGD77_RESET_GRACE_S)
    link = _after_reboot(device, progress, lambda: CpsLink(device, offset, True), CpsLink.info)
    link.opening(False)
    base[rfimage.LUCZ:rfimage.LUCZ_END] = link.read_range(rfimage.LUCZ, rfimage.LUCZ_END)
    link.control(5)
    return link


def _set_position(device: str, position: dict | None, image: bytes | bytearray, progress: Progress) -> str | None:
    """restore_position() over a new debug link; why not, or None."""
    if position is None:
        return "the radio's channel before the transfer could not be read"
    try:
        with _open_debug_link(device, progress) as link:
            restore_position(link, position, image)
    except DualWatchNotSet:
        return DUAL_NOT_SET
    except (RadioFoundryCpsError, OSError) as exc:
        return str(exc)
    return None


# TransferResult.position_error when only the dual watch pair is missing (the GUI words it).
DUAL_NOT_SET = "dual watch not set"



@dataclass(frozen=True)
class RestoreResult:
    sectors: int
    # Whether the radio settings saved with the backup went back; None when it has none.
    settings_restored: bool | None = None
    settings_error: str | None = None
    # As in TransferResult.
    device: str = ""
    network_error: str | None = None


def restore(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled,
            radiofoundry: bool = False, mk22: bool = False) -> RestoreResult:
    """The settings area goes back only from a backup that holds one (its magic, or the
    saved settings say it was read: a blank area is then the radio's real state, and keys a
    transfer added since, such as C4FM tags, must go). An older backup, made without it, has
    blank bytes there, which would wipe the radio's keys. A blank area read that way goes
    back as a valid area with no entries: the radio keeps its own sector against a blank one
    (codeplug-settings.md 6, so old tools never erase keys) and the verify would fail. The
    radio settings saved with it (settings_path()) go back after the reboot."""
    saved: bytes | bytearray = path.read_bytes()
    if len(saved) < rfimage.REGIONS[-1][1]:
        raise RadioFoundryCpsError(f"{path.name} is no RadioFoundry image (too short)")
    settings = None
    if radiofoundry and settings_path(path).is_file():
        settings = json.loads(settings_path(path).read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        settings = None
    start = rfimage.SETTINGS_AREA[0]
    has_area = saved[start:start + 4] == rfimage.KV_MAGIC
    read_blank = radiofoundry and not has_area and bool(settings and settings.get("settings_area"))
    if read_blank:
        saved = bytearray(saved)
        rfimage.write_settings_area(saved, [])
    areas = rfimage.regions(radiofoundry and (has_area or read_blank))
    if radiofoundry:
        require_own_storage(device, progress)
    with CpsLink(device, offset, mk22) as link:
        link.check_family()
        base = _read_regions(link, progress, cancelled, areas)
        sectors, held = _write_keeping_network(
            device, lambda: _write(link, saved, base, progress, areas),
            radiofoundry and bool(rfimage.changed_sectors(saved, base, areas)))
    device = device_after_write(device, base, saved)
    settings_restored, error = _restore_settings(device, settings, progress)
    return RestoreResult(sectors, settings_restored, error, device, release_network_mode(device, held, progress))


def _restore_settings(device: str, settings: dict | None, progress: Progress) -> tuple[bool | None, str | None]:
    """(restored, why not) of the radio settings saved with a backup; (None, None): none saved."""
    if settings is None or (settings.get("zones") is None and not settings.get("aprs")):
        return None, None
    zones = settings.get("zones")
    try:
        with _open_debug_link(device, progress) as link:
            if zones is not None:
                _wait_codeplug(link, len(zones))
                set_zone_roaming(link, zones, progress)
            if settings.get("aprs"):
                _restore_aprs_settings(link, settings["aprs"])
    except (RadioFoundryCpsError, OSError) as exc:
        return False, str(exc)
    return True, None


# Satellites (satellites.py). RadioFoundry: debug-link command 0x26 (docs/spec/satellite.md 6,
# tools/satellite_tle.py): INFO (protocol u8, capacity u16, installed u16), LIST, a replacing
# transaction (REPLACE_BEGIN, DATA <= 59 bytes, PROFILE_STAGE_CHUNK, COMMIT with the CRC-32),
# then a read-back of every ID and epoch. TLE records and frequency profiles go in one commit,
# so the radio never holds a TLE without its frequencies.
DEBUG_SATELLITE = 0x26
SAT_INFO, SAT_LIST, SAT_DATA, SAT_COMMIT, SAT_ABORT = 0, 1, 3, 4, 5
SAT_REPLACE_BEGIN, SAT_PROFILE_STAGE, SAT_PROFILE_VALUES_GET, SAT_PROFILE_STAGE_CHUNK = 9, 10, 11, 12
SAT_DATA_CHUNK = 59
SAT_PROFILES_PER_STAGE = 4
SAT_REPLACE_MIN_PROTOCOL, SAT_VALUES_MIN_PROTOCOL, SAT_CHUNK_MIN_PROTOCOL = 4, 5, 6
SAT_NAME_MAX_BYTES = 48

# OpenGD77: the custom data area (qdmr opengd77base_codeplug: AdditionalSettingsElement,
# SatelliteBankElement, SatelliteElement) - "OpenGD77", u32 version 1, then blocks (u32 type,
# u32 size, data) up to type 0xFFFFFFFF; type 3 holds 25 satellites of 0x64 bytes. On the STM32
# radios it is the flash image's first 0x11A0 bytes (image address rfimage.FLASH), outside the
# codeplug regions a transfer writes. The radio needs the UTC clock for its passes: CPS command
# C 6 7 with the Unix time (qdmr OpenGD77Interface::initSetDateTime), set with every install.
OPENGD77_CUSTOM_DATA = (rfimage.FLASH, rfimage.FLASH + 0x11A0)
OPENGD77_CUSTOM_MAGIC = b"OpenGD77"
OPENGD77_SATELLITE_BLOCK = 3
OPENGD77_SATELLITE_BLOCK_SIZE = 0x9D8
OPENGD77_SATELLITES = 25
OPENGD77_SATELLITE_RECORD = 0x64
OPENGD77_SATELLITE_NAME = 8
OPENGD77_SET_CLOCK = 7
# Read from the official CPS's records on the owner's RT3S (qdmr has 0x38 as one u32 and no
# path): 0x38 u16 CTCSS, 0x3A u16 the arming tone (SO-50: 670 and 744), 0x44 the beacon (the
# downlink), 0x4C the APRS path as AX.25 hops of 6 characters and an SSID digit (the CPS
# wrote "ARISS 0" "WIDE2 1"; cpgen writes satellites.APRS_PATHS, one hop, no WIDE).
OPENGD77_ARM_TONES = {27607: 744}  # SO-50: 74.4 Hz for 2 s arms its timer (satellite.md 5)
OPENGD77_PATH_HOPS = 2


def opengd77_aprs_path(hops: tuple[str, ...]) -> bytes:
    """Hops as the record keeps them: the call padded to 6 characters, then the SSID digit
    ("ARISS" -> "ARISS 0", "W3ADO-1" -> "W3ADO 1")."""
    out = b""
    for hop in hops[:OPENGD77_PATH_HOPS]:
        call, _sep, ssid = hop.upper().partition("-")
        out += call[:6].ljust(6).encode("ascii") + str(int(ssid or 0) % 10).encode("ascii")
    return out


class SatelliteUnsupported(RadioFoundryCpsError):
    """The firmware has no satellite store (RadioFoundry built without it, or too old)."""


@dataclass(frozen=True)
class SatelliteResult:
    installed: list[int]
    # Where the radio's previous satellite data went (OpenGD77: the custom data area;
    # RadioFoundry: its inventory, IDs and epochs only - the radio gives no TLE back).
    backup: Path | None = None
    clock_set: bool | None = None
    clock_error: str | None = None
    # RadioFoundry: the fixed position written with the satellites (None: none given).
    position_set: bool | None = None
    position_error: str | None = None


def _sat(link: DebugLink, operation: int, payload: bytes = b"") -> bytes:
    return link.request(DEBUG_SATELLITE, bytes([operation]) + payload)


def _sat_info(link: DebugLink) -> tuple[int, int, int]:
    try:
        info = _sat(link, SAT_INFO)
    except RadioFoundryCpsError as exc:
        check_storage(link)  # the store is "unavailable" on a radio whose storage is not ours
        raise SatelliteUnsupported(f"radio firmware has no satellite store: {exc}") from exc
    if len(info) != 5:
        raise RadioFoundryCpsError("malformed satellite capability reply")
    version, capacity, count = int(info[0]), int.from_bytes(info[1:3], "little"), int.from_bytes(info[3:5], "little")
    if capacity == 0 or count > capacity:
        raise RadioFoundryCpsError("invalid satellite capability reply")
    return version, capacity, count


def radiofoundry_satellite_inventory(link: DebugLink) -> tuple[int, int, dict[int, int]]:
    """(protocol, capacity, {catalog ID: epoch Unix seconds}) of the installed TLEs."""
    version, capacity, count = _sat_info(link)
    inventory: dict[int, int] = {}
    while len(inventory) < count:
        page = _sat(link, SAT_LIST, len(inventory).to_bytes(2, "little"))
        if not page or page[0] == 0 or len(page) != 1 + page[0] * 8:
            raise RadioFoundryCpsError("malformed satellite list page")
        for index in range(page[0]):
            at = 1 + index * 8
            inventory[int.from_bytes(page[at:at + 4], "little")] = int.from_bytes(page[at + 4:at + 8], "little")
    return version, capacity, inventory


def _radiofoundry_profiles(link: DebugLink) -> list[dict]:
    reply = _sat(link, SAT_PROFILE_VALUES_GET)
    if not reply or len(reply) != 1 + reply[0] * 14:
        return []
    rows = []
    for index in range(reply[0]):
        at = 1 + index * 14
        rows.append({"catalog_id": int.from_bytes(reply[at:at + 4], "little"),
                     "rx_hz": int.from_bytes(reply[at + 4:at + 8], "little"),
                     "tx_hz": int.from_bytes(reply[at + 8:at + 12], "little"),
                     "tx_tone_tenths": int.from_bytes(reply[at + 12:at + 14], "little")})
    return rows


def radiofoundry_satellite_records(choices: list, tles: dict) -> bytes:
    """The serialized TLE set: ascending catalog ID, u32 ID, u8 name length, name, two lines."""
    stream = bytearray()
    for choice in sorted(choices, key=lambda c: c.catalog_id):
        tle = tles[choice.catalog_id]
        name = choice.name.encode("utf-8")[:SAT_NAME_MAX_BYTES].decode("utf-8", "ignore").encode("utf-8") or b"?"
        stream += choice.catalog_id.to_bytes(4, "little") + bytes([len(name)]) + name
        stream += tle.line1.encode("ascii") + tle.line2.encode("ascii")
    return bytes(stream)


def _profile_record(choice) -> bytes:
    # RX is the satellite's downlink, TX its uplink; the radio corrects both for Doppler.
    return (choice.catalog_id.to_bytes(4, "little") + choice.pair.downlink_hz.to_bytes(4, "little")
            + choice.pair.uplink_hz.to_bytes(4, "little") + choice.pair.tone_tenths.to_bytes(2, "little"))


def install_radiofoundry_satellites(device: str, choices: list, tles: dict, backup_dir: Path,
                                    progress: Progress, position=None) -> SatelliteResult:
    """Replaces the radio's satellite set with `choices` (satellites.Choice, their TLEs in
    `tles`) and their frequency profiles; the previous inventory and profiles are saved to a
    .satellites.json in `backup_dir` first. `position` (satellites.ObserverPosition) becomes
    the radio's fixed position after the satellites are in; a failure there is reported, the
    installed satellites stay."""
    import zlib

    if not choices:
        raise RadioFoundryCpsError("no satellite selected")
    stream = radiofoundry_satellite_records(choices, tles)
    checksum = zlib.crc32(stream) & 0xFFFFFFFF
    profiles = sorted(choices, key=lambda c: c.catalog_id)
    with _open_debug_link(device, progress) as link:
        version, capacity, before = radiofoundry_satellite_inventory(link)
        if version < SAT_VALUES_MIN_PROTOCOL or (len(profiles) > SAT_PROFILES_PER_STAGE
                                                 and version < SAT_CHUNK_MIN_PROTOCOL):
            raise SatelliteUnsupported(f"satellite protocol {version} too old for frequency profiles")
        if len(choices) > capacity:
            raise RadioFoundryCpsError(f"radio holds {capacity} satellites, {len(choices)} selected")
        backup = backup_dir / f"radiofoundry-{datetime.now():%Y%m%d-%H%M%S}.satellites.json"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps({"inventory": before, "profiles": _radiofoundry_profiles(link)}, indent=1),
                          encoding="utf-8")
        begin = _sat(link, SAT_REPLACE_BEGIN, len(choices).to_bytes(2, "little") + len(stream).to_bytes(2, "little")
                     + checksum.to_bytes(4, "little"))
        if len(begin) != 2:
            raise RadioFoundryCpsError("malformed satellite transaction reply")
        transaction = begin
        committed = False
        try:
            for offset in range(0, len(stream), SAT_DATA_CHUNK):
                chunk = stream[offset:offset + SAT_DATA_CHUNK]
                reply = _sat(link, SAT_DATA, transaction + offset.to_bytes(2, "little") + chunk)
                if int.from_bytes(reply[:2], "little") != offset + len(chunk):
                    raise RadioFoundryCpsError("satellite transfer offset did not advance")
                progress(offset + len(chunk), len(stream), "writing")
            for start in range(0, len(profiles), SAT_PROFILES_PER_STAGE):
                chunk = profiles[start:start + SAT_PROFILES_PER_STAGE]
                records = b"".join(_profile_record(choice) for choice in chunk)
                if version >= SAT_CHUNK_MIN_PROTOCOL:
                    _sat(link, SAT_PROFILE_STAGE_CHUNK,
                         transaction + bytes([len(profiles), start, len(chunk)]) + records)
                else:
                    _sat(link, SAT_PROFILE_STAGE, transaction + bytes([len(chunk)]) + records)
            _sat(link, SAT_COMMIT, transaction + checksum.to_bytes(4, "little"))
            committed = True
        finally:
            if not committed:
                try:
                    _sat(link, SAT_ABORT, transaction)
                except (RadioFoundryCpsError, OSError):
                    pass
        _version, _capacity, after = radiofoundry_satellite_inventory(link)
        expected = {c.catalog_id: int(tles[c.catalog_id].epoch.timestamp()) for c in choices}
        if after != expected:
            raise RadioFoundryCpsError("satellite inventory read back differs from the selection")
        if [(p["catalog_id"], p["rx_hz"], p["tx_hz"]) for p in _radiofoundry_profiles(link)] != [
                (c.catalog_id, c.pair.downlink_hz, c.pair.uplink_hz) for c in profiles]:
            raise RadioFoundryCpsError("satellite frequency profiles read back differ")
        position_set, position_error = None, None
        if position is not None:
            try:
                set_radiofoundry_position(link, position.latitude, position.longitude)
                position_set = True
            except RadioFoundryCpsError as exc:
                position_set, position_error = False, str(exc)
    return SatelliteResult(sorted(expected), backup, position_set=position_set, position_error=position_error)


def _nibbles(text: str) -> list[int]:
    """A TLE field as the OpenGD77 record keeps it, one character a nibble: digits, 0xA the
    decimal point, 0xB a blank (or plus), 0xC a minus - as the official OpenGD77 CPS writes it
    (read from the owner's RT3S: " 98.7858" is B9 8A 78 58). qdmr writes a leading zero and
    no sign instead."""
    out = []
    for char in text:
        if char.isdigit():
            out.append(int(char))
        elif char == ".":
            out.append(0xA)
        elif char == "-":
            out.append(0xC)
        else:
            out.append(0xB)
    return out


# (TLE line, start, end, first nibble of the record): the record's fields are the TLE text
# itself (qdmr's offsets: epoch 0x08 high nibble ... revolution number 0x2D high nibble).
_OPENGD77_TLE_FIELDS = ((1, 18, 32, 16), (1, 33, 43, 30), (2, 8, 16, 40), (2, 17, 25, 48), (2, 26, 33, 56),
                        (2, 34, 42, 63), (2, 43, 51, 71), (2, 52, 63, 79), (2, 63, 68, 90))


def opengd77_satellite_record(choice, tle) -> bytes:
    record = bytearray(OPENGD77_SATELLITE_RECORD)
    name = "".join(c for c in choice.name.upper() if c.isascii() and c.isprintable())[:OPENGD77_SATELLITE_NAME]
    record[0:len(name)] = name.encode("ascii")
    for line, start, end, nibble in _OPENGD77_TLE_FIELDS:
        for digit in _nibbles((tle.line1 if line == 1 else tle.line2)[start:end]):
            byte, high = divmod(nibble, 2)
            if high:
                record[byte] = (record[byte] & 0xF0) | digit
            else:
                record[byte] = (record[byte] & 0x0F) | (digit << 4)
            nibble += 1
    record[0x2F] = (record[0x2F] & 0xF0) | 0xB  # the official CPS ends the revolution field so
    for at, value in ((0x30, choice.pair.downlink_hz), (0x34, choice.pair.uplink_hz), (0x3C, choice.aprs_hz),
                      (0x40, choice.aprs_hz), (0x44, choice.pair.downlink_hz)):
        record[at:at + 4] = int(value).to_bytes(4, "little")
    record[0x38:0x3A] = choice.pair.tone_tenths.to_bytes(2, "little")
    record[0x3A:0x3C] = OPENGD77_ARM_TONES.get(choice.catalog_id, 0).to_bytes(2, "little")
    if choice.aprs_hz:
        import satellites

        path = opengd77_aprs_path(satellites.APRS_PATHS.get(choice.catalog_id, ()))
        record[0x4C:0x4C + len(path)] = path
    return bytes(record)


def opengd77_custom_data(area: bytes | bytearray, choices: list, tles: dict) -> bytearray:
    """The custom data area with its satellite block set to `choices`; every other block
    (boot melody, boot image) stays."""
    block = bytearray(OPENGD77_SATELLITE_BLOCK_SIZE)
    for index, choice in enumerate(choices[:OPENGD77_SATELLITES]):
        block[index * OPENGD77_SATELLITE_RECORD:(index + 1) * OPENGD77_SATELLITE_RECORD] = \
            opengd77_satellite_record(choice, tles[choice.catalog_id])
    return opengd77_set_custom_block(area, OPENGD77_SATELLITE_BLOCK, bytes(block))


def opengd77_set_custom_block(area: bytes | bytearray, kind: int, payload: bytes) -> bytearray:
    """The custom data area with block `kind` set to `payload`, every other block kept in
    its order. OpenGD77 walks the chain from offset 12 to the first type 0xFFFFFFFF
    (codeplug.c, codeplugGetOpenGD77CustomDataStartAddressForType()), so a block whose
    size changes moves the ones after it; the radio's own writer refuses a size change, the
    CPS rewrites the area. The satellite block keeps its fixed size. An area without the
    header becomes an empty one."""
    size = OPENGD77_CUSTOM_DATA[1] - OPENGD77_CUSTOM_DATA[0]
    blocks: list[tuple[int, bytes]] = []
    if area[:8] == OPENGD77_CUSTOM_MAGIC and int.from_bytes(area[8:12], "little") == 1:
        offset = 12
        while offset + 8 <= size:
            have, length = int.from_bytes(area[offset:offset + 4], "little"), int.from_bytes(area[offset + 4:offset + 8], "little")
            if have == 0xFFFFFFFF or length in (0, 0xFFFFFFFF):
                break
            if offset + 8 + length > size:
                raise RadioFoundryCpsError(f"custom data block {have} at {offset:#x} runs past the area")
            if have == OPENGD77_SATELLITE_BLOCK and length != OPENGD77_SATELLITE_BLOCK_SIZE:
                raise RadioFoundryCpsError(f"satellite block of unexpected size {length:#x}")
            blocks.append((have, bytes(area[offset + 8:offset + 8 + length])))
            offset += 8 + length
    if any(have == kind for have, _ in blocks):
        blocks = [(have, payload if have == kind else data) for have, data in blocks]
    else:
        blocks.append((kind, payload))
    data = bytearray(b"\xff" * size)
    data[:8] = OPENGD77_CUSTOM_MAGIC
    data[8:12] = (1).to_bytes(4, "little")
    offset = 12
    for have, block in blocks:
        if offset + 8 + len(block) > size:
            raise RadioFoundryCpsError(f"no room for custom data block {have} in the custom data area")
        data[offset:offset + 8] = have.to_bytes(4, "little") + len(block).to_bytes(4, "little")
        data[offset + 8:offset + 8 + len(block)] = block
        offset += 8 + len(block)
    return data


# OpenGD77's boot melody (MK22 firmware 20260131): custom data block 2 (CODEPLUG_CUSTOM_DATA_
# TYPE_BEEP), read into a 512 byte buffer (uiSplashScreen.c) as pairs of a tone index into
# sound.c's freqs[] (0 is silence) and a duration in units of 27 ms, ended by a duration 0;
# a first pair (0, 0) means no melody at all (soundCreateSong()). The block is always 512 bytes,
# zero padded, as the official CPS left it on the owner's GD-77: the blocks after it don't move.
OPENGD77_MELODY_BLOCK = 2
OPENGD77_MELODY_MAX = 512
OPENGD77_MELODY_UNIT_MS = 27
MORSE_TONE = 37  # freqs[37] = 784 Hz
MORSE_WPM = 25  # owner: "das Rufzeichen in 25 WPM morsen"
MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.", "/": "-..-.",
}


def morse_melody(text: str, wpm: int = MORSE_WPM) -> bytes:
    """`text` in Morse as an OpenGD77 boot melody. A dot is 1200/wpm ms (PARIS), on the
    radio's 27 ms grid: 25 WPM (48 ms) becomes 2 units, 54 ms, so it plays at about 22 WPM;
    the next step, 1 unit, would be 44 WPM. Dash 3, gaps 1/3/7 dots. Characters without a
    Morse code are left out."""
    dot = max(1, round(1200 / wpm / OPENGD77_MELODY_UNIT_MS))
    pairs: list[list[int]] = []

    def pause(units: int) -> None:
        if pairs and pairs[-1][0] == 0:
            pairs[-1][1] = max(pairs[-1][1], units)
        elif pairs:
            pairs.append([0, units])

    for word in text.upper().split():
        pause(7 * dot)
        for char in word:
            code = MORSE.get(char)
            if code is None:
                continue
            pause(3 * dot)
            for index, element in enumerate(code):
                if index:
                    pause(dot)
                pairs.append([MORSE_TONE, dot if element == "." else 3 * dot])
    if pairs and pairs[-1][0] == 0:
        pairs.pop()
    data = bytes(value for pair in pairs for value in pair) + bytes(2)
    if len(data) > OPENGD77_MELODY_MAX:
        raise RadioFoundryCpsError(f"Morse melody for {text!r} is longer than {OPENGD77_MELODY_MAX} bytes")
    return data.ljust(OPENGD77_MELODY_MAX, b"\0")


def opengd77_boot_melody(document: dict) -> bytes | None:
    """The codeplug's callsign in Morse, None for a codeplug without one (SWL)."""
    from codeplug import is_swl_callsign

    callsign = str((document.get("settings") or {}).get("introLine1") or "").strip()
    if not callsign or is_swl_callsign(callsign):
        return None
    return morse_melody(callsign) if any(char in MORSE for char in callsign.upper()) else None


def _set_opengd77_clock(link: CpsLink) -> None:
    import struct

    link.control(6, bytes([OPENGD77_SET_CLOCK]) + struct.pack("<I", int(time.time())) + bytes(16))


# The save-and-reboot is acknowledged before the radio resets: a link opened at once could
# still reach the old session (a cable's port never goes away).
OPENGD77_RESET_GRACE_S = 2.0


def _set_opengd77_clock_after_reboot(device: str, offset: int, progress: Progress, mk22: bool = False) -> str | None:
    """Sets the clock again once the radio is back: the GD-77 family keeps time only while
    it runs (OpenGD77 user guide, Time clock), so a clock set before the save-and-reboot
    may be gone. None when it was set, else why not."""
    time.sleep(OPENGD77_RESET_GRACE_S)
    try:
        with _after_reboot(device, progress, lambda: CpsLink(device, offset, mk22), CpsLink.info) as link:
            _set_opengd77_clock(link)
    except RadioFoundryCpsError as exc:
        return str(exc)
    return None


def wait_for_opengd77(device: str, offset: int, progress: Progress, mk22: bool = False) -> None:
    """Returns once an OpenGD77 radio answers again after a write's save-and-reboot - the
    satellites installed right after a codeplug transfer need it (the RadioFoundry debug
    link waits by itself, _open_debug_link())."""
    time.sleep(OPENGD77_RESET_GRACE_S)
    _after_reboot(device, progress, lambda: CpsLink(device, offset, mk22), CpsLink.info).close()


def install_opengd77_satellites(device: str, offset: int, choices: list, tles: dict, backup_dir: Path,
                                progress: Progress, cancelled: Cancelled, mk22: bool = False) -> SatelliteResult:
    """Writes the satellites into an OpenGD77 radio's custom data area and sets its clock;
    the area as read goes to an opengd77-...satellites.bin in `backup_dir` first
    (restore_opengd77_satellites() writes it back)."""
    if not choices:
        raise RadioFoundryCpsError("no satellite selected")
    start, end = OPENGD77_CUSTOM_DATA
    with CpsLink(device, offset, mk22) as link:
        link.check_family()
        base = _read_regions(link, progress, cancelled, (OPENGD77_CUSTOM_DATA,))
        backup = backup_dir / f"opengd77-{datetime.now():%Y%m%d-%H%M%S}.satellites.bin"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(bytes(base[start:end]))
        clock_error = None
        try:
            _set_opengd77_clock(link)
        except RadioFoundryCpsError as exc:
            clock_error = str(exc)
        image = bytearray(base)
        image[start:end] = opengd77_custom_data(base[start:end], choices, tles)
        written = _write(link, image, base, progress, (OPENGD77_CUSTOM_DATA,))
    if written:
        clock_error = _set_opengd77_clock_after_reboot(device, offset, progress, mk22)
    return SatelliteResult([c.catalog_id for c in choices[:OPENGD77_SATELLITES]], backup,
                           clock_error is None, clock_error)


def restore_opengd77_satellites(device: str, offset: int, path: Path, progress: Progress,
                                cancelled: Cancelled, mk22: bool = False) -> int:
    """Writes a saved custom data area back; returns the sectors written."""
    saved = path.read_bytes()
    start, end = OPENGD77_CUSTOM_DATA
    if len(saved) != end - start:
        raise RadioFoundryCpsError(f"{path.name} is no OpenGD77 custom data area")
    with CpsLink(device, offset, mk22) as link:
        link.check_family()
        base = _read_regions(link, progress, cancelled, (OPENGD77_CUSTOM_DATA,))
        image = bytearray(base)
        image[start:end] = saved
        return _write(link, image, base, progress, (OPENGD77_CUSTOM_DATA,))
