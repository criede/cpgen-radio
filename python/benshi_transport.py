"""Bluetooth links to a Benshi-platform radio (VGC VR-N76 and relatives), plus finding and
pairing such radios. Byte formats live in benshi_protocol.py; the programming workflow in
vgc_bluetooth.py.

Two transports with the same request()/reply interface (BenshiLink):
- BLE (BenshiBleLink, bleak) - works the same on Windows, Linux and macOS.
- Classic Bluetooth SPP (BenshiSppLink) - Windows only: asyncio's own RFCOMM support cannot
  connect there, so it uses a WinRT StreamSocket to the radio's SPP service (found by SDP,
  no channel number). Over SPP every message is wrapped in a GAIA frame
  (benshi_protocol.gaia_frame()).
open_link() tries the transports a RadioDevice offers in that order. A radio paired both
ways gets SPP first, BLE as the fallback: measured on a real VR-N76, a full read of all
zones took 15 s over SPP against 38 s over BLE (with fast connection parameters; 25-136 s
without), a transfer with 42 written slots 15 s against 68 s. A radio known only over BLE
(the usual case on Linux/macOS, or when only cpgen's own LE pairing exists) uses BLE.

Pairing, verified on Windows 11: the radio's GAIA characteristics need an encrypted LE
link, i.e. an LE bond. bleak's own pair=True fails against this radio, Windows' own
settings dialog only creates a classic-Bluetooth bond (enough for SPP, not for BLE), but
WinRT's custom pairing with CONFIRM_ONLY works (the radio asks for nothing but a
confirmation). Preconditions on the radio: "Pairing" enabled under General Settings ->
Connection, and no phone connected (it holds the radio's single connection).

Speed (measured on a real VR-N76): one request/reply round trip is dominated by the BLE
connection interval, which Windows picks freely (the same full read took 25 s once and
136 s another time). The link therefore asks Windows for throughput-optimized connection
parameters for as long as it is open, and uses write-without-response when the radio's
write characteristic offers it - the reply is awaited either way.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator, Callable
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
# Classic-Bluetooth Serial Port Profile service.
SPP_SERVICE = "00001101-0000-1000-8000-00805f9b34fb"

TRANSPORT_BLE = "ble"
TRANSPORT_SPP = "spp"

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
    address: str  # "AA:BB:CC:DD:EE:FF" - the VR-N76 uses the same address for BLE and SPP
    paired: bool
    transports: tuple[str, ...] = (TRANSPORT_BLE,)


def _format_address(value: int) -> str:
    raw = f"{value:012X}"
    return ":".join(raw[i:i + 2] for i in range(0, 12, 2))


def _parse_address(address: str) -> int:
    return int(address.replace(":", "").replace("-", ""), 16)


def _not_reachable(address: str, error: BaseException | None) -> BenshiTransportError:
    if error is None:
        return BenshiTransportError(
            f"Funkgerät {address} nicht gefunden. Eingeschaltet, in Reichweite und kein Handy mit "
            "ihm verbunden?"
        )
    detail = str(error).rstrip(".") or type(error).__name__
    return BenshiTransportError(
        f"Keine Bluetooth-Verbindung zu {address}: {detail}. Funkgerät an, gekoppelt und kein "
        "Handy mit ihm verbunden?"
    )


class BenshiLink:
    """Request/reply matching shared by both transports: send a message, wait for the reply
    to that command, skip anything else the radio sends meanwhile (status events after a
    button press, for example) - the radio answers in order, one request at a time.
    Subclasses implement _open(), _close() and _send() and pass every received message to
    _received()."""

    transport = ""

    def __init__(self, address: str, reply_timeout: float = DEFAULT_REPLY_TIMEOUT):
        self.address = address
        self.reply_timeout = reply_timeout
        self._replies: asyncio.Queue[bytes] = asyncio.Queue()
        self._open_flag = False

    async def _open(self) -> None:
        raise NotImplementedError

    async def _close(self) -> None:
        raise NotImplementedError

    async def _send(self, message: bytes) -> None:
        raise NotImplementedError

    def _received(self, message: bytes) -> None:
        self._replies.put_nowait(message)

    async def __aenter__(self):
        await self._open()
        self._open_flag = True
        return self

    async def __aexit__(self, *_exc) -> None:
        self._open_flag = False
        await self._close()

    async def request(self, message: bytes, timeout: float | None = None) -> bytes:
        """Send `message`, return the full reply message (pass it to the matching
        benshi_protocol.parse_*() function)."""
        if not self._open_flag:
            raise BenshiTransportError("Link is not open")
        sent = benshi_protocol.decode_message(message)
        while not self._replies.empty():
            self._replies.get_nowait()
        await self._send(message)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (timeout or self.reply_timeout)
        while True:
            remaining = deadline - loop.time()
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


class BenshiBleLink(BenshiLink):
    transport = TRANSPORT_BLE

    def __init__(self, address: str, reply_timeout: float = DEFAULT_REPLY_TIMEOUT):
        super().__init__(address, reply_timeout)
        self._client = None
        self._write_response = True
        self._connection_request = None  # held open: the parameters apply while it lives

    async def _open(self) -> None:
        from bleak import BleakClient, BleakScanner
        from bleak.exc import BleakError

        # The VR-N76 advertises only now and then; bleak's own lookup inside connect() gives
        # up too early ("was not found" with the radio on), so search longer first. Right
        # after a previous session the radio also needs a few seconds before it accepts the
        # next connection (seen as connect timeouts), hence the retries.
        last_error: BaseException | None = None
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
                await client.start_notify(INDICATE_CHARACTERISTIC, lambda _c, data: self._received(bytes(data)))
            except (BleakError, OSError, asyncio.TimeoutError) as exc:
                last_error = exc
                with contextlib.suppress(BleakError, OSError):
                    await client.disconnect()
                continue
            self._client = client
            characteristic = client.services.get_characteristic(WRITE_CHARACTERISTIC)
            if characteristic is not None and "write-without-response" in characteristic.properties:
                self._write_response = False
            await self._request_fast_connection()
            return
        raise _not_reachable(self.address, last_error)

    async def _request_fast_connection(self) -> None:
        """Windows 11: ask for throughput-optimized connection parameters (see the module
        docstring). Best effort - older Windows lacks the API, the radio may refuse."""
        if sys.platform != "win32":
            return
        try:
            from winrt.windows.devices.bluetooth import (
                BluetoothLEDevice,
                BluetoothLEPreferredConnectionParameters,
            )

            device = await BluetoothLEDevice.from_bluetooth_address_async(_parse_address(self.address))
            if device is not None:
                self._connection_request = device.request_preferred_connection_parameters(
                    BluetoothLEPreferredConnectionParameters.throughput_optimized
                )
        except (ImportError, AttributeError, OSError):
            self._connection_request = None

    async def _close(self) -> None:
        from bleak.exc import BleakError

        request, self._connection_request = self._connection_request, None
        if request is not None:
            with contextlib.suppress(OSError):
                request.close()
        client, self._client = self._client, None
        if client is not None:
            with contextlib.suppress(BleakError, OSError):
                await client.disconnect()

    async def _send(self, message: bytes) -> None:
        assert self._client is not None
        await self._client.write_gatt_char(WRITE_CHARACTERISTIC, message, response=self._write_response)


class BenshiSppLink(BenshiLink):
    transport = TRANSPORT_SPP

    def __init__(self, address: str, reply_timeout: float = DEFAULT_REPLY_TIMEOUT):
        super().__init__(address, reply_timeout)
        self._socket = None
        self._writer = None
        self._reader_task: asyncio.Task | None = None
        self._decoder = benshi_protocol.GaiaStreamDecoder()

    async def _open(self) -> None:
        if sys.platform != "win32":
            raise BenshiTransportError("Klassisches Bluetooth (SPP) wird nur unter Windows unterstützt")
        from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothDevice
        from winrt.windows.networking.sockets import StreamSocket
        from winrt.windows.storage.streams import DataReader, DataWriter, InputStreamOptions

        device = await BluetoothDevice.from_bluetooth_address_async(_parse_address(self.address))
        if device is None:
            raise _not_reachable(self.address, None)
        service = None
        for mode in (BluetoothCacheMode.CACHED, BluetoothCacheMode.UNCACHED):
            result = await device.get_rfcomm_services_async(mode)
            service = next((s for s in result.services if _uuid(s.service_id.uuid) == SPP_SERVICE), None)
            if service is not None:
                break
        if service is None:
            raise BenshiTransportError(f"Funkgerät {self.address} bietet keinen SPP-Dienst an")
        # The radio releases a just-closed session only after a few seconds - retry.
        last_error: BaseException | None = None
        for attempt in range(CONNECT_ATTEMPTS):
            if attempt:
                await asyncio.sleep(CONNECT_RETRY_PAUSE)
            sock = StreamSocket()
            try:
                await sock.connect_async(service.connection_host_name, service.connection_service_name)
            except OSError as exc:
                last_error = exc
                sock.close()
                continue
            self._socket = sock
            self._writer = DataWriter(sock.output_stream)
            reader = DataReader(sock.input_stream)
            reader.input_stream_options = InputStreamOptions.PARTIAL
            self._reader_task = asyncio.create_task(self._read_loop(reader))
            return
        raise _not_reachable(self.address, last_error)

    async def _read_loop(self, reader) -> None:
        with contextlib.suppress(OSError, asyncio.CancelledError):
            while self._socket is not None:
                loaded = await reader.load_async(1024)
                if not loaded:
                    return
                for message in self._decoder.feed(bytes(reader.read_buffer(loaded))):
                    self._received(message)

    async def _close(self) -> None:
        sock, self._socket = self._socket, None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()
        task, self._reader_task = self._reader_task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, OSError):
                await task

    async def _send(self, message: bytes) -> None:
        assert self._writer is not None
        self._writer.write_bytes(benshi_protocol.gaia_frame(message))
        await self._writer.store_async()


_TRANSPORT_PREFERENCE = [TRANSPORT_SPP, TRANSPORT_BLE]
_LINKS: dict[str, type[BenshiLink]] = {TRANSPORT_BLE: BenshiBleLink, TRANSPORT_SPP: BenshiSppLink}


@contextlib.asynccontextmanager
async def open_link(radio: RadioDevice, on_status: Callable[[str], None] = lambda _text: None) -> AsyncIterator[BenshiLink]:
    """The first transport of `radio.transports` that connects; a later one is the
    fallback (on_status reports the switch). All failing raises the first error."""
    errors: list[BenshiTransportError] = []
    for transport in radio.transports:
        link = _LINKS[transport](radio.address)
        try:
            await link.__aenter__()
        except BenshiTransportError as exc:
            errors.append(exc)
            continue
        if errors:
            on_status(f"Verbunden über {transport.upper()} (Ausweichweg).")
        try:
            yield link
        finally:
            await link.__aexit__(None, None, None)
        return
    raise errors[0] if errors else BenshiTransportError(f"Kein Übertragungsweg für {radio.address}")


def _uuid(value) -> str:
    return str(value).lower().strip("{}")


async def discover_radios(timeout: float = 8.0) -> list[RadioDevice]:
    """Radios currently advertising over BLE nearby (paired or not). A radio without BLE
    cannot be found this way - it is paired in the operating system's Bluetooth settings
    and then shows up in list_paired_radios()."""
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
    """Paired radios known to the operating system. Only Windows can enumerate them;
    elsewhere this is empty and discover_radios() is the source.

    LE-paired devices count when Windows' cached GATT database holds the GAIA service (read
    without connecting, so the radio may be switched off) - that tells a radio apart from
    mice and other gadgets. Classic-paired devices count when their cached SDP record has
    the SPP service; an address in both lists gets both transports, SPP first."""
    if sys.platform != "win32":
        return []
    from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothDevice, BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation

    radios: dict[str, tuple[str, list[str]]] = {}
    selector = BluetoothLEDevice.get_device_selector_from_pairing_state(True)
    for info in await DeviceInformation.find_all_async(selector, None):
        device = await BluetoothLEDevice.from_id_async(info.id)
        if device is None:
            continue
        services = await device.get_gatt_services_async(BluetoothCacheMode.CACHED)
        if any(_uuid(service.uuid) == GAIA_SERVICE for service in services.services):
            radios[_format_address(device.bluetooth_address)] = (info.name or device.name, [TRANSPORT_BLE])
    try:
        selector = BluetoothDevice.get_device_selector_from_pairing_state(True)
        for info in await DeviceInformation.find_all_async(selector, None):
            device = await BluetoothDevice.from_id_async(info.id)
            if device is None:
                continue
            services = await device.get_rfcomm_services_async(BluetoothCacheMode.CACHED)
            if not any(_uuid(service.service_id.uuid) == SPP_SERVICE for service in services.services):
                continue
            address = _format_address(device.bluetooth_address)
            radios.setdefault(address, (info.name or device.name, []))[1].append(TRANSPORT_SPP)
    except (ImportError, OSError):
        pass  # no RFCOMM projection installed: BLE radios only
    # SPP first where both exist - several times faster (see the module docstring).
    devices = [
        RadioDevice(name, address, True, tuple(sorted(transports, key=_TRANSPORT_PREFERENCE.index)))
        for address, (name, transports) in radios.items()
    ]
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
