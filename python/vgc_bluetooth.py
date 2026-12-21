"""Programming workflow for the VGC VR-N76 over Bluetooth: back up the radio, write
vgc.py's radio image, restore a backup. Transport in benshi_transport.py, bytes in
benshi_protocol.py.

Safety, in this order (all verified against a real VR-N76):
- The radio is checked first (zone and slot count must match the image, no DMR record format).
- Every zone is read and saved as a backup file BEFORE the first write; a record that does
  not re-encode byte-identically (benshi_protocol.channel_roundtrip_ok()) aborts the run
  without writing anything - our layout would not understand that radio.
- Only slots and zone names that differ from what the radio holds are written (_changes()),
  each read back and compared.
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
from benshi_transport import BenshiLink as Link, RadioDevice, open_link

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
    """Progress counter; `total` may grow once the number of writes is known."""

    def __init__(self, total: int, progress: Progress, cancelled: Callable[[], bool]):
        self.done, self.total, self._progress, self._cancelled = 0, total, progress, cancelled

    def step(self, text: str) -> None:
        if self._cancelled():
            raise TransferCancelled("Abgebrochen")
        self._progress(self.done, self.total, text)
        self.done += 1


async def _command(link: Link, message: bytes, parse):
    try:
        return parse(await link.request(message))
    except bp.BenshiProtocolError as exc:
        raise VgcBluetoothError(str(exc)) from exc


async def check_radio(link: Link, zones: int, slots: int) -> bp.DeviceInfo:
    info = await _command(link, bp.device_info_request(), bp.parse_device_info_reply)
    if info.supports_dmr or info.region_count < zones or info.channel_count != slots:
        raise VgcBluetoothError(
            f"Funkgerät passt nicht: {info.region_count} Zonen x {info.channel_count} Plätze"
            f"{', DMR' if info.supports_dmr else ''} - erwartet {zones} x {slots}, kein DMR"
        )
    return info


async def _set_region(link: Link, region: int) -> None:
    await _command(link, bp.set_region_request(region), lambda data: bp.reply_body(data, bp.SET_REGION))


async def read_radio(link: Link, zones: int, slots: int, steps: _Steps) -> RadioBackup:
    info = await check_radio(link, zones, slots)
    active = await _command(link, bp.ht_status_request(), bp.parse_current_region)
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


def _read_steps(zones: int, slots: int) -> int:
    return zones * (slots + 1)


def _changes(target: list[tuple[str, list[bytes]]], current: RadioBackup) -> list[tuple[int, str | None, list[bytes]]]:
    """Per zone that needs writing: (index, new name or None if unchanged, records to
    write). A record counts as unchanged when the radio already holds what it would keep
    after writing it (bp.same_stored_channel()) - so a repeated transfer writes only what
    differs, and a mostly empty codeplug skips its empty slots. This is the main speed-up:
    a write costs two round trips (write + read-back), a skipped slot none."""
    changes = []
    for region, (name, records) in enumerate(target):
        current_name, current_records = current.zones[region]
        new_name = None if current_name == name[: bp.REGION_NAME_BYTES] else name
        writes = [record for record in records if not bp.same_stored_channel(record, current_records[record[0]])]
        if new_name is not None or writes:
            changes.append((region, new_name, writes))
    return changes


async def _write_changes(
    link: Link, changes: list[tuple[int, str | None, list[bytes]]], return_region: int, steps: _Steps
) -> None:
    """Write raw records (a backup goes back byte-exact) and verify each by reading it back;
    afterwards switch to `return_region`."""
    try:
        for region, name, records in changes:
            if name is not None:
                steps.step(f"Zone {region + 1}: Name")
                await _command(link, bp.write_region_name_request(region, name), lambda d: bp.reply_body(d, bp.WRITE_REGION_NAME))
                _, written = await _command(link, bp.read_region_name_request(region), bp.parse_region_name_reply)
                if written != name[: bp.REGION_NAME_BYTES]:
                    raise VgcBluetoothError(f"Zone {region + 1}: Name {written!r} gelesen, {name!r} geschrieben")
            if not records:
                continue
            await _set_region(link, region)
            for record in records:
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


async def _overwrite(
    radio: RadioDevice,
    target: list[tuple[str, list[bytes]]],
    backup_path: Path | None,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> int:
    """Read the radio (saved to `backup_path` before the first write, if given), then write
    what differs from `target`. Returns the number of written slots."""
    slots = len(target[0][1])
    steps = _Steps(_read_steps(len(target), slots), progress, cancelled)
    async with open_link(radio, lambda text: progress(0, 0, text)) as link:
        current = await read_radio(link, len(target), slots, steps)
        if backup_path is not None:
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path.write_bytes(current.to_json())
        changes = _changes(target, current)
        writes = sum(len(records) for _, _, records in changes)
        steps.total += writes + sum(name is not None for _, name, _ in changes)
        await _write_changes(link, changes, current.active_region, steps)
    return writes


def backup_filename(address: str) -> str:
    return f"vr-n76-{address.replace(':', '')}-{time.strftime('%Y%m%d-%H%M%S')}.json"


async def transfer_image(
    radio: RadioDevice,
    zones: list[tuple[str, list[bp.BenshiChannel]]],
    backup_dir: Path,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> tuple[Path, int]:
    """Back up the radio into `backup_dir`, then write `zones` (vgc.load_radio_image()).
    Returns (backup file, written slots) - the backup is written before the first write,
    so it exists even if the transfer fails or is cancelled."""
    path = backup_dir / backup_filename(radio.address)
    records = [(name, [bp.encode_channel(channel) for channel in channels]) for name, channels in zones]
    return path, await _overwrite(radio, records, path, progress, cancelled)


async def backup_radio(radio: RadioDevice, zones: int, slots: int, path: Path, progress: Progress,
                       cancelled: Callable[[], bool]) -> RadioBackup:
    steps = _Steps(_read_steps(zones, slots), progress, cancelled)
    async with open_link(radio, lambda text: progress(0, 0, text)) as link:
        backup = await read_radio(link, zones, slots, steps)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(backup.to_json())
    return backup


async def restore_radio(radio: RadioDevice, backup: RadioBackup, progress: Progress,
                        cancelled: Callable[[], bool]) -> int:
    """Write `backup` back (only what differs, see _changes()); returns written slots."""
    for name, records in backup.zones:
        for record in records:
            if not bp.channel_roundtrip_ok(record):
                raise VgcBluetoothError(f"Sicherung, Zone {name!r}: unbekanntes Kanalformat ({record.hex()})")
    return await _overwrite(radio, backup.zones, None, progress, cancelled)


async def radio_info(radio: RadioDevice) -> tuple[bp.DeviceInfo, str]:
    """Device info and the transport that connected."""
    async with open_link(radio) as link:
        return await _command(link, bp.device_info_request(), bp.parse_device_info_reply), link.transport
