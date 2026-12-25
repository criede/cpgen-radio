"""Write a generated RadioFoundry codeplug into the radio over its serial CPS port.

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
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import radiofoundry
import radiofoundry_image as rfimage

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

BAUD = 115200
USB_VID, USB_PID = 0x1FC9, 0x0094
# RadioFoundry streams up to 32768 per read (cps-protocol.md 2.2), OpenGD77 answers at most
# 2045 (open-firmware-cps.md 3); 1024 fits both and keeps retries cheap.
READ_BLOCK = 1024
WRITE_BLOCK = 1024  # data requests are clipped to the 2048-byte request buffer minus 8
# Reads over the VFO pair in 32-byte blocks: a larger read there gets the live VFO (2.2).
SMALL_BLOCK_WINDOW = (0x7500, 0x7600)
TIMEOUT_S = 2.0
RETRIES = 2
BACKUP_SUFFIX = ".bin"

# Type 6 is also what every HR_C7000 board reports (GD-88, DB25-D, ...), open-firmware-cps.md 4.
RADIO_TYPES = {5: "MD-9600", 6: "UV380 layout", 7: "MD-380", 8: "DM-1701", 9: "MD-2017", 10: "DM-1701",
               11: "HR_C7000"}


# The debug link (RadioFoundry docs/spec/debuglink.md 2-3, tools/rfoundry_debug.py).
DEBUG_SOF = b"\xa5\x5a"
DEBUG_HEADER = 6
DEBUG_PING, DEBUG_GET_VIEW, DEBUG_RADIO, DEBUG_APRS, DEBUG_ERROR = 0x01, 0x09, 0x0A, 0x11, 0xFF
DEBUG_OK, DEBUG_BUSY = 0, 3
VIEW_CORE, VIEW_ROAM, VIEW_APRS, VIEW_APRS_SET = 0, 12, 13, 14
# APRS SET (debuglink.md 3.16, debuglink_proto.h DL_APRS_F_*): field 1 region, 2 the custom
# frequency, 9 send via (aprs_via_t), 10 the DMR destination ID. The regions' frequencies as
# the radio's APRS page lists them (aprs.md 13).
APRS_OP_SET, APRS_FIELD_REGION, APRS_FIELD_FREQUENCY = 5, 1, 2
APRS_FIELD_VIA, APRS_FIELD_DMR_DESTINATION = 9, 10
# aprs_via_t in order, as the aprs_set view names them (set.aprs_via).
APRS_VIAS = ("rf", "dmr", "both")
APRS_REGIONS = {144_390_000: 0, 144_800_000: 1, 145_175_000: 2, 144_575_000: 3, 144_660_000: 4, 144_640_000: 5}
APRS_REGION_CUSTOM = 6
OP_ZONE_POS, OP_ZONE, OP_VFO, OP_ROAM = 2, 3, 4, 26
ROAM_ZONE_OFF, ROAM_ZONE_ON = 0, 1
# A radio request is refused busy within 20 ms of the last (debuglink.md 3.8): retried.
DEBUG_BUSY_WAIT_S = 2.0
# Up after the save-and-reboot: the USB port comes back and the codeplug is read again.
REBOOT_WAIT_S = 40.0
# The radio core takes a queued request within a few ticks; the view shows it after that.
SETTLE_WAIT_S = 3.0


class RadioFoundryCpsError(RuntimeError):
    """A transfer failed: no reply, a refused request, a sector that read back different."""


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

    def __init__(self, device: str, offset: int):
        import serial

        if offset % rfimage.SECTOR:
            raise RadioFoundryCpsError(f"offset {offset:#x} is not sector aligned")
        self.offset = offset
        try:
            self._port = serial.Serial(device, BAUD, timeout=0.05)
        except serial.SerialException as exc:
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
        self._send(bytes([0x52, area]) + address.to_bytes(4, "big") + count.to_bytes(2, "big"))
        if self._receive(1) != b"R":
            raise RadioFoundryCpsError(f"read {address:#x}: refused or no reply")
        length = int.from_bytes(self._receive(2), "big")
        if area == 1 and length != count:
            raise RadioFoundryCpsError(f"read {address:#x}: {length} of {count} bytes")
        data = self._receive(length)
        if len(data) != length:
            raise RadioFoundryCpsError(f"read {address:#x}: short reply")
        return data

    def read_range(self, address: int, end: int, step: Callable[[int], None] | None = None) -> bytes:
        """Image bytes [address, end) of area 1, in blocks every firmware answers: READ_BLOCK,
        and 32 bytes inside the VFO window (a larger read there returns the live VFOs).
        Owner's RT3S (OpenGD77): a whole-sector read-back of 3968 bytes came back cut at 2045."""
        data = bytearray()
        while address < end:
            count = _block(address, end)
            data += self.read(1, address + self.offset, count)
            address += count
            if step is not None:
                step(count)
        return bytes(data)

    def info(self) -> RadioInfo:
        data = self.read(9, 0, 0x20)
        if len(data) < 40:
            raise RadioFoundryCpsError("radio info too short - is this a RadioFoundry radio in normal mode?")

        def text(raw: bytes) -> str:
            return raw.split(b"\0")[0].decode("ascii", "replace")

        return RadioInfo(int.from_bytes(data[4:8], "little"), text(data[8:24]), text(data[24:40]))

    def _ack(self, sub: int, what: str) -> None:
        if self._receive(2, TIMEOUT_S * 3) != bytes([0x58, sub]):  # a commit erases and programs a sector
            raise RadioFoundryCpsError(f"{what}: refused or no reply")

    def write_sector(self, image: bytes | bytearray, sector: int, start: int, end: int) -> None:
        """Prepare, data, commit, read back; the whole sector again on any error."""
        error: RadioFoundryCpsError | None = None
        for _attempt in range(RETRIES + 1):
            try:
                self._write_sector_once(image, sector, start, end)
                if rfimage.same_but_vfo(self.read_range(start, end), image[start:end], start):
                    return
                error = RadioFoundryCpsError(f"sector {sector:#x}: read back differs")
            except RadioFoundryCpsError as exc:
                error = exc
            self._drain()
        assert error is not None
        raise error

    def _write_sector_once(self, image: bytes | bytearray, sector: int, start: int, end: int) -> None:
        wire = sector + self.offset // rfimage.SECTOR
        prepare = bytes([0x58, 1]) + wire.to_bytes(3, "big")
        self._send(prepare)
        reply = self._receive(2)
        if reply[:1] == b"-":  # a sector a spoiled attempt left pending: that refusal dropped it
            self._send(prepare)
            reply = self._receive(2)
        if reply != bytes([0x58, 1]):
            raise RadioFoundryCpsError(f"prepare sector {wire:#x}: refused or no reply")
        address = start
        while address < end:
            count = min(WRITE_BLOCK, end - address)
            self._send(bytes([0x58, 2]) + (address + self.offset).to_bytes(4, "big") + count.to_bytes(2, "big")
                       + bytes(image[address:address + count]))
            self._ack(2, f"data {address:#x}")
            address += count
        self._send(bytes([0x58, 3]))
        self._ack(3, f"commit sector {sector:#x}")


def _debug_frame(command: int, sequence: int, payload: bytes) -> bytes:
    body = bytes([command, sequence]) + len(payload).to_bytes(2, "little") + payload
    return DEBUG_SOF + body + binascii.crc_hqx(body, 0xFFFF).to_bytes(2, "little")  # CRC-16/CCITT-FALSE


class DebugLink:
    """RadioFoundry's debug link on the CPS port: requests, views and radio requests - only
    what set_zone_roaming() needs."""

    def __init__(self, device: str):
        import serial

        try:
            self._port = serial.Serial(device, BAUD, timeout=0.05)
        except serial.SerialException as exc:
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


def _open_debug_link(device: str, progress: Progress) -> DebugLink:
    """The debug link once the radio answers again: after the save-and-reboot its USB port
    goes away for a while, a cable's stays but nothing answers."""
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        try:
            link = DebugLink(device)
        except RadioFoundryCpsError:
            link = None
        if link is not None:
            try:
                link.ping()
                return link
            except (RadioFoundryCpsError, OSError):
                link.close()
        if elapsed > REBOOT_WAIT_S:
            raise RadioFoundryCpsError(f"radio not back on {device} within {REBOOT_WAIT_S:.0f} s after the reboot")
        progress(int(elapsed), int(REBOOT_WAIT_S), "waiting")
        time.sleep(0.5)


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
            link.radio(OP_ZONE, index.to_bytes(2, "little"))
            visit(index, link.wait_view(VIEW_CORE, lambda values, i=index: _number(values, "zone_index") == i,
                                        f"select zone {index}"))
    finally:
        if 0 <= saved_zone < count:
            link.radio(OP_ZONE, saved_zone.to_bytes(2, "little"))
            if saved_pos >= 0:
                link.radio(OP_ZONE_POS, saved_pos.to_bytes(2, "little"))
        if saved_vfo == "1":
            link.radio(OP_VFO, b"\1")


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
    link.opening(False)
    for start, end in areas:
        address = start
        while address < end:
            if cancelled():
                link.control(5)
                raise TransferCancelled("cancelled")
            count = _block(address, end)
            image[address:address + count] = link.read(1, address + link.offset, count)
            address += count
            done += count
            progress(done, total, "reading")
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


def radio_info(device: str, offset: int) -> RadioInfo:
    with CpsLink(device, offset) as link:
        return link.info()


@dataclass(frozen=True)
class BackupResult:
    path: Path
    # Why the radio settings (settings_path()) were not saved; None when they were or for
    # OpenGD77, which keeps none of them outside the image.
    settings_error: str | None = None


def backup_radio(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled,
                 radiofoundry: bool = False) -> BackupResult:
    """A RadioFoundry backup holds the codeplug settings area too (rfimage.SETTINGS_AREA),
    and the radio settings next to it (settings_path()), read first over the debug link."""
    settings_error = _save_radio_settings(device, path, progress) if radiofoundry else None
    with CpsLink(device, offset) as link:
        link.info()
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
    for index, (sector, start, end) in enumerate(jobs, 1):
        link.write_sector(image, sector, start, end)
        progress(index, len(jobs), "writing")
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
             radiofoundry: bool = False) -> TransferResult:
    """Back up, encode, write. RadioFoundry (`radiofoundry`): the codeplug settings area is
    read and backed up too; `plan` (radiofoundry.transfer_plan()) adds the C4FM tags and
    roaming sites to the image, and after the write the debug link sets the zones' roaming
    flags and the APRS send-via and reads the radio's APRS frequency; the radio settings
    before it are saved with the backup (settings_path()). The YAML is encoded before anything
    is written, so a broken file never reaches the radio."""
    areas = rfimage.regions(radiofoundry)
    backup = backup_dir / backup_filename(radiofoundry)
    settings_error = _save_radio_settings(device, backup, progress) if radiofoundry else None
    with CpsLink(device, offset) as link:
        link.info()
        base = _read_regions(link, progress, cancelled, areas)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(bytes(base))
        ysf = {str(entry["name"]): bool(entry.get("tx")) for entry in plan.get("ysf") or []} if plan else None
        image = rfimage.encode(document, base, aprs_frequency_hz, (plan or {}).get("sites") or (), ysf,
                               str((plan or {}).get("ysf_callsign") or ""))
        sectors = _write(link, image, base, progress, areas)
    if not radiofoundry:
        return TransferResult(backup, sectors)
    try:
        switched, radio_aprs_hz, via_changed = _after_write(device, len(document.get("zones") or []), plan,
                                                            progress)
    except (RadioFoundryCpsError, OSError) as exc:
        return TransferResult(backup, sectors, link_error=str(exc), settings_error=settings_error)
    return TransferResult(backup, sectors, switched, radio_aprs_hz, settings_error=settings_error,
                          aprs_via_changed=via_changed)


@dataclass(frozen=True)
class RestoreResult:
    sectors: int
    # Whether the radio settings saved with the backup went back; None when it has none.
    settings_restored: bool | None = None
    settings_error: str | None = None


def restore(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled,
            radiofoundry: bool = False) -> RestoreResult:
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
    with CpsLink(device, offset) as link:
        link.info()
        base = _read_regions(link, progress, cancelled, areas)
        sectors = _write(link, saved, base, progress, areas)
    if settings is None or (settings.get("zones") is None and not settings.get("aprs")):
        return RestoreResult(sectors)
    zones = settings.get("zones")
    try:
        with _open_debug_link(device, progress) as link:
            if zones is not None:
                _wait_codeplug(link, len(zones))
                set_zone_roaming(link, zones, progress)
            if settings.get("aprs"):
                _restore_aprs_settings(link, settings["aprs"])
    except (RadioFoundryCpsError, OSError) as exc:
        return RestoreResult(sectors, False, str(exc))
    return RestoreResult(sectors, True)
