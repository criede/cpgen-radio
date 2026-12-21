"""Programming workflow for the VGC VR-N76 over Bluetooth: back up the radio, write
vgc.py's radio image, restore a backup. Transport in benshi_transport.py, bytes in
benshi_protocol.py.

Safety, in this order (all verified against a real VR-N76):
- The radio is checked first (zone and slot count must match the image, no DMR record format).
- Every zone is read and saved as a backup file BEFORE the first write; a record that does
  not re-encode byte-identically (benshi_protocol.channel_roundtrip_ok()) aborts the run
  without writing anything - our layout would not understand that radio.
- Every written channel and zone name is read back and compared.
- Cancelling stops between two channels, never inside one; the radio then holds a mix of
  old and new zones, and the backup restores it.
- The zone active before the run is switched back to at the end.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import benshi_protocol as bp
from benshi_transport import BenshiBleLink

BACKUP_FORMAT = "cpgen-benshi-backup"
BACKUP_VERSION = 1

# (done, total, text) - called for every step; cheap, the GUI only moves its progress bar.
Progress = Callable[[int, int, str], None]


class VgcBluetoothError(RuntimeError):
    """The radio does not match, refused a command or read back something else."""


class TransferCancelled(VgcBluetoothError):
    """The user cancelled; the radio may hold a partly written codeplug."""


@dataclass
class RadioBackup:
    """All zones of one radio as raw records, plus what identifies the radio."""

    address: str
    created: str
    device: bp.DeviceInfo
    active_region: int
    zones: list[tuple[str, list[bytes]]]

    def to_json(self) -> bytes:
        return json.dumps({
            "format": BACKUP_FORMAT, "version": BACKUP_VERSION, "address": self.address,
            "created": self.created, "device": self.device.__dict__,
            "active_region": self.active_region,
            "zones": [{"name": name, "channels": [record.hex() for record in records]} for name, records in self.zones],
        }, indent=1).encode("utf-8")

    @classmethod
    def from_json(cls, data: bytes) -> "RadioBackup":
        raw = json.loads(data)
        if raw.get("format") != BACKUP_FORMAT or raw.get("version") != BACKUP_VERSION:
            raise VgcBluetoothError("Keine cpgen-Funkgerätesicherung in einem unterstützten Format")
        return cls(
            address=raw["address"], created=raw["created"], device=bp.DeviceInfo(**raw["device"]),
            active_region=raw["active_region"],
            zones=[(zone["name"], [bytes.fromhex(h) for h in zone["channels"]]) for zone in raw["zones"]],
        )


class _Steps:
    def __init__(self, total: int, progress: Progress, cancelled: Callable[[], bool]):
        self.done, self.total, self._progress, self._cancelled = 0, total, progress, cancelled

    def step(self, text: str) -> None:
        if self._cancelled():
            raise TransferCancelled("Abgebrochen")
        self._progress(self.done, self.total, text)
        self.done += 1


async def _command(link: BenshiBleLink, message: bytes, parse):
    try:
        return parse(await link.request(message))
    except bp.BenshiProtocolError as exc:
        raise VgcBluetoothError(str(exc)) from exc


async def check_radio(link: BenshiBleLink, zones: int, slots: int) -> bp.DeviceInfo:
    info = await _command(link, bp.device_info_request(), bp.parse_device_info_reply)
    if info.supports_dmr or info.region_count < zones or info.channel_count != slots:
        raise VgcBluetoothError(
            f"Funkgerät passt nicht: {info.region_count} Zonen x {info.channel_count} Plätze"
            f"{', DMR' if info.supports_dmr else ''} - erwartet {zones} x {slots}, kein DMR"
        )
    return info


async def _set_region(link: BenshiBleLink, region: int) -> None:
    await _command(link, bp.set_region_request(region), lambda data: bp.reply_body(data, bp.SET_REGION))


async def read_radio(
    link: BenshiBleLink, zones: int, slots: int, progress: Progress, cancelled: Callable[[], bool]
) -> RadioBackup:
    info = await check_radio(link, zones, slots)
    active = await _command(link, bp.ht_status_request(), bp.parse_current_region)
    steps = _Steps(info.region_count * (slots + 1), progress, cancelled)
    result: list[tuple[str, list[bytes]]] = []
    try:
        for region in range(info.region_count):
            steps.step(f"Lese Zone {region + 1}")
            _, name = await _command(link, bp.read_region_name_request(region), bp.parse_region_name_reply)
            await _set_region(link, region)
            records = []
            for slot in range(info.channel_count):
                steps.step(f"Lese Zone {region + 1}, Platz {slot + 1}")
                record = await _command(link, bp.read_channel_request(slot), bp.parse_read_channel_reply)
                if not bp.channel_roundtrip_ok(record):
                    raise VgcBluetoothError(
                        f"Zone {region + 1}, Platz {slot + 1}: unbekanntes Kanalformat ({record.hex()}) - "
                        "es wird nichts geschrieben"
                    )
                records.append(record)
            result.append((name, records))
    finally:
        await _set_region(link, active)
    return RadioBackup(link.address, time.strftime("%Y-%m-%d %H:%M:%S"), info, active, result)


async def write_zones(
    link: BenshiBleLink,
    zones: list[tuple[str, list[bytes]]],
    return_region: int,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> None:
    """Write raw records and verify every zone; afterwards switch to `return_region`.
    Raw, so a backup goes back byte-exact."""
    steps = _Steps(sum(len(channels) + 1 for _, channels in zones), progress, cancelled)
    try:
        for region, (name, channels) in enumerate(zones):
            steps.step(f"Zone {region + 1}: Name")
            await _command(link, bp.write_region_name_request(region, name), lambda d: bp.reply_body(d, bp.WRITE_REGION_NAME))
            _, written = await _command(link, bp.read_region_name_request(region), bp.parse_region_name_reply)
            if written != name[: bp.REGION_NAME_BYTES]:
                raise VgcBluetoothError(f"Zone {region + 1}: Name {written!r} gelesen, {name!r} geschrieben")
            await _set_region(link, region)
            for record in channels:
                slot = record[0]
                steps.step(f"Zone {region + 1}, Platz {slot + 1}")
                await _command(link, bp.write_channel_request(record), bp.parse_write_channel_reply)
                back = await _command(link, bp.read_channel_request(slot), bp.parse_read_channel_reply)
                if not bp.same_stored_channel(record, back):
                    raise VgcBluetoothError(
                        f"Zone {region + 1}, Platz {slot + 1}: Rücklesen weicht ab "
                        f"({back.hex()} statt {record.hex()})"
                    )
    finally:
        await _set_region(link, return_region)


async def transfer_image(
    address: str,
    zones: list[tuple[str, list[bp.BenshiChannel]]],
    backup_dir: Path,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> Path:
    """Back up the radio into `backup_dir`, then write `zones` (vgc.load_radio_image()).
    Returns the backup file - written before the first write, so it exists even if the
    transfer fails or is cancelled."""
    slots = len(zones[0][1])
    async with BenshiBleLink(address) as link:
        backup = await read_radio(link, len(zones), slots, progress, cancelled)
        backup_dir.mkdir(parents=True, exist_ok=True)
        path = backup_dir / f"vr-n76-{address.replace(':', '')}-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_bytes(backup.to_json())
        records = [(name, [bp.encode_channel(channel) for channel in channels]) for name, channels in zones]
        await write_zones(link, records, backup.active_region, progress, cancelled)
    return path


async def backup_radio(address: str, zones: int, slots: int, path: Path, progress: Progress,
                       cancelled: Callable[[], bool]) -> RadioBackup:
    async with BenshiBleLink(address) as link:
        backup = await read_radio(link, zones, slots, progress, cancelled)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(backup.to_json())
    return backup


async def restore_radio(address: str, backup: RadioBackup, progress: Progress, cancelled: Callable[[], bool]) -> None:
    for name, records in backup.zones:
        for record in records:
            if not bp.channel_roundtrip_ok(record):
                raise VgcBluetoothError(f"Sicherung, Zone {name!r}: unbekanntes Kanalformat ({record.hex()})")
    async with BenshiBleLink(address) as link:
        await check_radio(link, len(backup.zones), len(backup.zones[0][1]))
        await write_zones(link, backup.zones, backup.active_region, progress, cancelled)


async def radio_info(address: str) -> bp.DeviceInfo:
    async with BenshiBleLink(address) as link:
        return await _command(link, bp.device_info_request(), bp.parse_device_info_reply)
