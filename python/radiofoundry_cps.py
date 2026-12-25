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
"""

from __future__ import annotations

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


def _block(address: int, end: int) -> int:
    """The next read size at `address` (CpsLink.read_range())."""
    low, high = SMALL_BLOCK_WINDOW
    if low <= address < high:
        return min(32, end - address)
    return min(READ_BLOCK, end - address, low - address if address < low else READ_BLOCK)


def _read_regions(link: CpsLink, progress: Progress, cancelled: Cancelled) -> bytearray:
    image = rfimage.blank_image()
    total = sum(end - start for start, end in rfimage.REGIONS)
    done = 0
    link.opening(False)
    for start, end in rfimage.REGIONS:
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


def backup_filename() -> str:
    return f"radiofoundry-{datetime.now():%Y%m%d-%H%M%S}{BACKUP_SUFFIX}"


def radio_info(device: str, offset: int) -> RadioInfo:
    with CpsLink(device, offset) as link:
        return link.info()


def backup_radio(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled) -> Path:
    with CpsLink(device, offset) as link:
        link.info()
        image = _read_regions(link, progress, cancelled)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(image))
    return path


def _write(link: CpsLink, image: bytes | bytearray, base: bytes | bytearray, progress: Progress) -> int:
    jobs = rfimage.changed_sectors(image, base)
    if not jobs:
        return 0
    link.opening(True)
    for index, (sector, start, end) in enumerate(jobs, 1):
        link.write_sector(image, sector, start, end)
        progress(index, len(jobs), "writing")
    link.control(5)
    link.control(6, bytes([0]))  # save and reboot: the radio re-reads zones and channels
    return len(jobs)


def transfer(device: str, offset: int, document: dict, backup_dir: Path, aprs_frequency_hz: int,
             progress: Progress, cancelled: Cancelled) -> tuple[Path, int]:
    """Back up, encode, write. Returns (backup path, sectors written). The YAML is encoded
    before anything is written, so a broken file never reaches the radio."""
    with CpsLink(device, offset) as link:
        link.info()
        base = _read_regions(link, progress, cancelled)
        backup = backup_dir / backup_filename()
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(bytes(base))
        image = rfimage.encode(document, base, aprs_frequency_hz)
        return backup, _write(link, image, base, progress)


def restore(device: str, offset: int, path: Path, progress: Progress, cancelled: Cancelled) -> int:
    saved = path.read_bytes()
    if len(saved) < rfimage.REGIONS[-1][1]:
        raise RadioFoundryCpsError(f"{path.name} is no RadioFoundry image (too short)")
    with CpsLink(device, offset) as link:
        link.info()
        base = _read_regions(link, progress, cancelled)
        return _write(link, saved, base, progress)
