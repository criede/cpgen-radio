"""Bluetooth Low Energy link to a Benshi-platform radio (VGC VR-N76 and relatives), plus
finding and pairing such radios. Byte formats live in benshi_protocol.py; the programming
workflow in vgc_bluetooth.py.

Why BLE only (no classic-Bluetooth SPP path): BLE through bleak works the same on Windows,
Linux and macOS, and was verified against a real VR-N76. SPP needed a separate WinRT
RFCOMM socket implementation on Windows (asyncio's own RFCOMM support cannot connect
there) and adds nothing BLE lacks - see TODO.md if a radio without BLE ever turns up.

Pairing, verified on Windows 11: the radio's GAIA characteristics need an encrypted LE
link, i.e. an LE bond. bleak's own pair=True fails against this radio, Windows' own
settings dialog only creates a classic-Bluetooth bond, but WinRT's custom pairing with
CONFIRM_ONLY works (the radio asks for nothing but a confirmation). Preconditions on the
radio: "Pairing" enabled under General Settings -> Connection, and no phone connected (it
holds the radio's single connection).
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from dataclasses import dataclass

import benshi_protocol

# GAIA-over-GATT characteristics: commands are written to one, replies arrive as
# indications on the other (raw messages, no GAIA frame - see benshi_protocol.py).
WRITE_CHARACTERISTIC = "00001101-d102-11e1-9b23-00025b00a5a5"
INDICATE_CHARACTERISTIC = "00001102-d102-11e1-9b23-00025b00a5a5"
# Service the radio advertises (seen on a real VR-N76) - how discovery tells radios apart
# from every other BLE device nearby.
ADVERTISED_SERVICE = "00000001-ba2a-46c9-ae49-01b0961f68bb"
# GATT service holding the two characteristics above.
GAIA_SERVICE = "00001100-d102-11e1-9b23-00025b00a5a5"

DEFAULT_REPLY_TIMEOUT = 5.0
CONNECT_TIMEOUT = 30.0
SCAN_TIMEOUT = 20.0
CONNECT_ATTEMPTS = 3
CONNECT_RETRY_PAUSE = 3.0


class BenshiTransportError(RuntimeError):
    """Bluetooth-level failure (radio not reachable, not paired, no reply)."""


@dataclass(frozen=True)
class RadioDevice:
    name: str
    address: str  # "AA:BB:CC:DD:EE:FF"
    paired: bool


def _format_address(value: int) -> str:
    raw = f"{value:012X}"
    return ":".join(raw[i:i + 2] for i in range(0, 12, 2))


def _parse_address(address: str) -> int:
    return int(address.replace(":", "").replace("-", ""), 16)


class BenshiBleLink:
    """One open BLE connection. request() sends a message and waits for the reply to that
    command, skipping anything else the radio sends meanwhile (status events after a
    button press, for example) - the radio answers in order, one request at a time."""

    def __init__(self, address: str, reply_timeout: float = DEFAULT_REPLY_TIMEOUT):
        self.address = address
        self.reply_timeout = reply_timeout
        self._client = None
        self._replies: asyncio.Queue[bytes] = asyncio.Queue()

    async def __aenter__(self) -> "BenshiBleLink":
        from bleak import BleakClient, BleakScanner
        from bleak.exc import BleakError

        # The VR-N76 advertises only now and then; bleak's own lookup inside connect() gives
        # up too early ("was not found" with the radio on), so search longer first. Right
        # after a previous session the radio also needs a few seconds before it accepts the
        # next connection (seen as connect timeouts), hence the retries.
        last_error: Exception | None = None
        for attempt in range(CONNECT_ATTEMPTS):
            if attempt:
                await asyncio.sleep(CONNECT_RETRY_PAUSE)
            device = await BleakScanner.find_device_by_address(self.address, timeout=SCAN_TIMEOUT)
            if device is None:
                last_error = None
                continue
            client = BleakClient(device, timeout=CONNECT_TIMEOUT)
            try:
                await client.connect()
                await client.start_notify(INDICATE_CHARACTERISTIC, lambda _c, data: self._replies.put_nowait(bytes(data)))
            except (BleakError, OSError, asyncio.TimeoutError) as exc:
                last_error = exc
                try:
                    await client.disconnect()
                except (BleakError, OSError):
                    pass
                continue
            self._client = client
            return self
        if last_error is None:
            raise BenshiTransportError(
                f"Funkgerät {self.address} nicht gefunden. Eingeschaltet, in Reichweite und kein "
                "Handy mit ihm verbunden?"
            )
        detail = str(last_error).rstrip(".") or type(last_error).__name__
        raise BenshiTransportError(
            f"Keine Bluetooth-Verbindung zu {self.address}: {detail}. Funkgerät an, gekoppelt "
            "und kein Handy mit ihm verbunden?"
        ) from last_error

    async def __aexit__(self, *_exc) -> None:
        from bleak.exc import BleakError

        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except (BleakError, OSError):
                pass

    async def request(self, message: bytes, timeout: float | None = None) -> bytes:
        """Send `message`, return the full reply message (pass it to the matching
        benshi_protocol.parse_*() function)."""
        if self._client is None:
            raise BenshiTransportError("Link is not open")
        sent = benshi_protocol.decode_message(message)
        while not self._replies.empty():
            self._replies.get_nowait()
        await self._client.write_gatt_char(WRITE_CHARACTERISTIC, message, response=True)
        deadline = asyncio.get_running_loop().time() + (timeout or self.reply_timeout)
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise BenshiTransportError(f"Funkgerät antwortet nicht auf Befehl {sent.command}")
            try:
                data = await asyncio.wait_for(self._replies.get(), remaining)
            except asyncio.TimeoutError:
                continue
            try:
                reply = benshi_protocol.decode_message(data)
            except benshi_protocol.BenshiProtocolError:
                continue
            if reply.is_reply and reply.group == sent.group and reply.command == sent.command:
                return data


async def discover_radios(timeout: float = 8.0) -> list[RadioDevice]:
    """Radios currently advertising nearby (paired or not)."""
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    radios = [
        RadioDevice(device.name or adv.local_name or address, address, False)
        for address, (device, adv) in found.items()
        if ADVERTISED_SERVICE in (uuid.lower() for uuid in adv.service_uuids)
    ]
    paired = {radio.address for radio in await list_paired_radios()}
    return [RadioDevice(r.name, r.address, r.address in paired) for r in radios]


async def list_paired_radios() -> list[RadioDevice]:
    """LE-paired radios known to the operating system. Only Windows can enumerate them;
    elsewhere this is empty and discover_radios() is the source. A radio is told apart from
    every other paired LE device (mice, other gadgets) by the GAIA service in Windows'
    cached GATT database - read without connecting, so the radio may be switched off."""
    if sys.platform != "win32":
        return []
    from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation

    selector = BluetoothLEDevice.get_device_selector_from_pairing_state(True)
    devices = []
    for info in await DeviceInformation.find_all_async(selector, None):
        device = await BluetoothLEDevice.from_id_async(info.id)
        if device is None:
            continue
        services = await device.get_gatt_services_async(BluetoothCacheMode.CACHED)
        if not any(str(service.uuid).lower() == GAIA_SERVICE for service in services.services):
            continue
        devices.append(RadioDevice(info.name or device.name, _format_address(device.bluetooth_address), True))
    return sorted(devices, key=lambda d: (d.name.lower(), d.address))


async def pair_radio(address: str, on_status: Callable[[str], None] = lambda _text: None) -> None:
    """Create the LE bond (see the module docstring). `on_status` gets short progress
    texts, e.g. a PIN the radio shows. Raises BenshiTransportError on failure."""
    if sys.platform != "win32":
        from bleak import BleakClient
        from bleak.exc import BleakError

        try:
            async with BleakClient(address, timeout=CONNECT_TIMEOUT, pair=True):
                pass
        except (BleakError, OSError, asyncio.TimeoutError) as exc:
            raise BenshiTransportError(f"Koppeln fehlgeschlagen: {exc}") from exc
        return

    from winrt.windows.devices.bluetooth import BluetoothLEDevice
    from winrt.windows.devices.enumeration import (
        DevicePairingKinds,
        DevicePairingProtectionLevel,
        DevicePairingResultStatus,
    )

    device = await BluetoothLEDevice.from_bluetooth_address_async(_parse_address(address))
    if device is None:
        raise BenshiTransportError(f"Funkgerät {address} nicht gefunden - eingeschaltet und in Reichweite?")
    pairing = device.device_information.pairing
    if pairing.is_paired:
        on_status("Bereits gekoppelt.")
        return

    def on_pairing_requested(_sender, args) -> None:
        if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
            on_status("Das Funkgerät verlangt eine PIN-Eingabe - wird nicht unterstützt.")
            return
        if args.pin:
            on_status(f"PIN am Funkgerät: {args.pin} - dort bestätigen.")
        else:
            on_status("Kopplung am Funkgerät bestätigen, falls es fragt.")
        args.accept()

    custom = pairing.custom
    token = custom.add_pairing_requested(on_pairing_requested)
    try:
        result = await custom.pair_async(
            DevicePairingKinds.CONFIRM_ONLY | DevicePairingKinds.CONFIRM_PIN_MATCH | DevicePairingKinds.DISPLAY_PIN,
            DevicePairingProtectionLevel.ENCRYPTION,
        )
    finally:
        custom.remove_pairing_requested(token)
    if result.status not in (DevicePairingResultStatus.PAIRED, DevicePairingResultStatus.ALREADY_PAIRED):
        raise BenshiTransportError(
            f"Koppeln fehlgeschlagen ({result.status.name}). Am Funkgerät Pairing eingeschaltet "
            "und Handy-Bluetooth aus?"
        )
