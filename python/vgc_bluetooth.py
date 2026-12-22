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
- APRS (settings with the APRS channel, BSS settings with callsign/SSID/symbol/comment, the
  digipeater path) is read and backed up with the zones; blocks not in the layout verified
  on firmware 150 (bp.check_aprs_layout()) abort before the first write too. It is written last, on a fresh
  read (the zone switches above may have changed other settings), only the blocks that
  differ, each read back.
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
BACKUP_VERSION = 2  # 2 added the APRS blocks; 1 is still read (restores no APRS)

# (done, total, text) - called for every step; cheap, the GUI only moves its progress bar.
Progress = Callable[[int, int, str], None]


class VgcBluetoothError(RuntimeError):
    """The radio does not match, refused a command or read back something else."""


class TransferCancelled(VgcBluetoothError):
    """The user cancelled; the radio may hold a partly written codeplug."""


@dataclass
class RadioBackup:
    """All zones of one radio as raw records, plus what identifies the radio and its raw
    APRS blocks (settings, BSS settings, path; None in a version-1 backup)."""

    address: str
    created: str
    device: bp.DeviceInfo
    active_region: int
    zones: list[tuple[str, list[bytes]]]
    aprs: tuple[bytes, bytes, bytes] | None = None

    def to_json(self) -> bytes:
        return json.dumps({
            "format": BACKUP_FORMAT, "version": BACKUP_VERSION, "address": self.address,
            "created": self.created, "device": self.device.__dict__,
            "active_region": self.active_region,
            "zones": [{"name": name, "channels": [record.hex() for record in records]} for name, records in self.zones],
            "aprs": None if self.aprs is None else [block.hex() for block in self.aprs],
        }, indent=1).encode("utf-8")

    @classmethod
    def from_json(cls, data: bytes) -> "RadioBackup":
        raw = json.loads(data)
        if raw.get("format") != BACKUP_FORMAT or raw.get("version") not in (1, BACKUP_VERSION):
            raise VgcBluetoothError("Not a cpgen radio backup in a supported format")
        aprs = raw.get("aprs")
        if aprs is not None and len(aprs) != 3:
            raise VgcBluetoothError("Backup: APRS part is not settings, BSS settings and path")
        return cls(
            aprs=None if aprs is None else (bytes.fromhex(aprs[0]), bytes.fromhex(aprs[1]), bytes.fromhex(aprs[2])),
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
            raise TransferCancelled("Cancelled")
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
            f"Radio does not match: {info.region_count} zones x {info.channel_count} slots"
            f"{', DMR' if info.supports_dmr else ''} - expected {zones} x {slots}, no DMR"
        )
    return info


async def _set_region(link: Link, region: int) -> None:
    await _command(link, bp.set_region_request(region), lambda data: bp.reply_body(data, bp.SET_REGION))


async def _read_aprs(link: Link) -> tuple[bytes, bytes, bytes]:
    return (
        await _command(link, bp.read_settings_request(), bp.parse_settings_reply),
        await _command(link, bp.read_bss_settings_request(), bp.parse_bss_settings_reply),
        await _command(link, bp.get_aprs_path_request(), bp.parse_aprs_path_reply),
    )


# What to write for APRS, from what the radio holds right now: (settings, BSS, path).
AprsTarget = Callable[[tuple[bytes, bytes, bytes]], tuple[bytes, bytes, bytes]]


def _aprs_target(target: AprsTarget, current: tuple[bytes, bytes, bytes]) -> tuple[bytes, bytes, bytes]:
    try:
        return target(current)
    except bp.BenshiProtocolError as exc:
        raise VgcBluetoothError(f"APRS: {exc}") from exc


async def _write_aprs(link: Link, target: AprsTarget, steps: _Steps) -> int:
    """Write the APRS blocks that differ from a fresh read, each read back; returns how many."""
    current = await _read_aprs(link)
    wanted = _aprs_target(target, current)
    blocks = [
        ("settings", bp.write_settings_request, bp.WRITE_SETTINGS, bp.read_settings_request, bp.parse_settings_reply),
        ("BSS settings", bp.write_bss_settings_request, bp.WRITE_BSS_SETTINGS, bp.read_bss_settings_request,
         bp.parse_bss_settings_reply),
        ("path", bp.set_aprs_path_request, bp.SET_APRS_PATH, bp.get_aprs_path_request, bp.parse_aprs_path_reply),
    ]
    written = 0
    for (label, write, write_command, read, parse), old, new in zip(blocks, current, wanted):
        if new == old:
            continue
        steps.step(f"APRS {label}")
        await _command(link, write(new), lambda data, command=write_command: bp.reply_body(data, command))
        back = await _command(link, read(), parse)
        same = bp.aprs_path_text(back) == bp.aprs_path_text(new) if label == "path" else back == new
        if not same:
            raise VgcBluetoothError(f"APRS {label}: read-back differs ({back.hex()} instead of {new.hex()})")
        written += 1
    return written


async def read_radio(link: Link, zones: int, slots: int, steps: _Steps) -> RadioBackup:
    info = await check_radio(link, zones, slots)
    aprs = await _read_aprs(link)
    active = await _command(link, bp.ht_status_request(), bp.parse_current_region)
    result: list[tuple[str, list[bytes]]] = []
    try:
        for region in range(info.region_count):
            steps.step(f"Reading zone {region + 1}")
            _, name = await _command(link, bp.read_region_name_request(region), bp.parse_region_name_reply)
            await _set_region(link, region)
            records = []
            for slot in range(info.channel_count):
                steps.step(f"Reading zone {region + 1}, slot {slot + 1}")
                record = await _command(link, bp.read_channel_request(slot), bp.parse_read_channel_reply)
                if not bp.channel_roundtrip_ok(record):
                    raise VgcBluetoothError(
                        f"Zone {region + 1}, slot {slot + 1}: unknown channel format ({record.hex()}) - "
                        "nothing will be written"
                    )
                records.append(record)
            result.append((name, records))
    finally:
        await _set_region(link, active)
    return RadioBackup(link.address, time.strftime("%Y-%m-%d %H:%M:%S"), info, active, result, aprs)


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
                steps.step(f"Zone {region + 1}: name")
                await _command(link, bp.write_region_name_request(region, name), lambda d: bp.reply_body(d, bp.WRITE_REGION_NAME))
                _, written = await _command(link, bp.read_region_name_request(region), bp.parse_region_name_reply)
                if written != name[: bp.REGION_NAME_BYTES]:
                    raise VgcBluetoothError(f"Zone {region + 1}: name {written!r} read back, {name!r} written")
            if not records:
                continue
            await _set_region(link, region)
            for record in records:
                slot = record[0]
                steps.step(f"Zone {region + 1}, slot {slot + 1}")
                await _command(link, bp.write_channel_request(record), bp.parse_write_channel_reply)
                back = await _command(link, bp.read_channel_request(slot), bp.parse_read_channel_reply)
                if not bp.same_stored_channel(record, back):
                    raise VgcBluetoothError(
                        f"Zone {region + 1}, slot {slot + 1}: read-back differs "
                        f"({back.hex()} instead of {record.hex()})"
                    )
    finally:
        await _set_region(link, return_region)


@dataclass(frozen=True)
class Written:
    slots: int  # channel slots written
    aprs: int  # APRS blocks written (0-3)


async def _overwrite(
    radio: RadioDevice,
    target: list[tuple[str, list[bytes]]],
    aprs: AprsTarget | None,
    backup_path: Path | None,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> Written:
    """Read the radio (saved to `backup_path` before the first write, if given), then write
    what differs from `target`, then APRS (`aprs`, None = leave it)."""
    slots = len(target[0][1])
    steps = _Steps(_read_steps(len(target), slots), progress, cancelled)
    async with open_link(radio, lambda text: progress(0, 0, text)) as link:
        current = await read_radio(link, len(target), slots, steps)
        if backup_path is not None:
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path.write_bytes(current.to_json())
        if aprs is not None and current.aprs is not None:
            _aprs_target(aprs, current.aprs)  # refuses an unknown layout before the first write
        changes = _changes(target, current)
        writes = sum(len(records) for _, _, records in changes)
        steps.total += writes + sum(name is not None for _, name, _ in changes) + (3 if aprs else 0)
        await _write_changes(link, changes, current.active_region, steps)
        aprs_written = 0 if aprs is None else await _write_aprs(link, aprs, steps)
    return Written(writes, aprs_written)


def backup_filename(address: str) -> str:
    return f"vr-n76-{address.replace(':', '')}-{time.strftime('%Y%m%d-%H%M%S')}.json"


async def transfer_image(
    radio: RadioDevice,
    zones: list[tuple[str, list[bp.BenshiChannel]]],
    aprs: bp.AprsSettings | None,
    backup_dir: Path,
    progress: Progress,
    cancelled: Callable[[], bool],
) -> tuple[Path, Written]:
    """Back up the radio into `backup_dir`, then write `zones` and `aprs`
    (vgc.load_radio_image()). The backup is written before the first write, so it exists
    even if the transfer fails or is cancelled."""
    path = backup_dir / backup_filename(radio.address)
    records = [(name, [bp.encode_channel(channel) for channel in channels]) for name, channels in zones]
    target = None if aprs is None else (lambda current: bp.apply_aprs(current[0], current[1], current[2], aprs))
    return path, await _overwrite(radio, records, target, path, progress, cancelled)


async def backup_radio(radio: RadioDevice, zones: int, slots: int, path: Path, progress: Progress,
                       cancelled: Callable[[], bool]) -> RadioBackup:
    steps = _Steps(_read_steps(zones, slots), progress, cancelled)
    async with open_link(radio, lambda text: progress(0, 0, text)) as link:
        backup = await read_radio(link, zones, slots, steps)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(backup.to_json())
    return backup


async def restore_radio(radio: RadioDevice, backup: RadioBackup, progress: Progress,
                        cancelled: Callable[[], bool]) -> Written:
    """Write `backup` back (only what differs, see _changes()); the APRS blocks go back
    byte-exact, as they were read."""
    for name, records in backup.zones:
        for record in records:
            if not bp.channel_roundtrip_ok(record):
                raise VgcBluetoothError(f"Backup, zone {name!r}: unknown channel format ({record.hex()})")
    saved = backup.aprs
    if saved is not None:
        try:
            bp.check_aprs_layout(saved[0], saved[1])
        except bp.BenshiProtocolError as exc:
            raise VgcBluetoothError(f"Backup: {exc}") from exc
    target = None if saved is None else (lambda _current: saved)
    return await _overwrite(radio, backup.zones, target, None, progress, cancelled)


async def radio_info(radio: RadioDevice) -> tuple[bp.DeviceInfo, str]:
    """Device info and the transport that connected."""
    async with open_link(radio) as link:
        return await _command(link, bp.device_info_request(), bp.parse_device_info_reply), link.transport
