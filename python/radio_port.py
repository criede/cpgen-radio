"""The byte link to a radio: a serial port, or the same bytes over the network
(RadioFoundry docs/spec/usb-network.md 1, ppp.md 4). radiofoundry_cps.py speaks its
protocols over whatever open_port() returns.

Three ways over the network, as RadioFoundry's own tools name them:

- `udp:HOST[:PORT]`: the radio itself is on the network - its USB network adapter (CDC-NCM,
  Linux cdc_ncm/cdc_ether) or PPP over the programming cable. It takes the serial protocols
  in UDP datagrams on port 3334 and answers the sender.
- `socket://HOST:PORT`: a router or small computer holds the radio's serial port and hands
  its bytes over TCP (ser2net raw, p910nd, a serial device server).
- `rfc2217://HOST:PORT`: the same with Telnet COM port control (ser2net "telnet(rfc2217)")."""

from __future__ import annotations

import json
import re
import socket
import time
import urllib.request
from typing import Any

BAUD = 115200
UDP_PORT = 3334  # ipGateway.h IPGW_SERIAL_PORT
# The radio drops IP fragments and frames over 600 bytes (ipGateway.c, IPGW_MAX_FRAME). 548 is
# what every IPv4 host must take in one piece (RFC 791: 576 bytes less IP and UDP header). A
# request the radio holds part of goes on in the next datagram (hostlink.c dispatch(), cps_mid).
DATAGRAM_MAX = 548
# A serial server often takes one client at a time and frees the last one's place only after
# a moment; every step of a transfer opens its own connection.
TCP_RETRY_S = 5.0

_ADDRESS = re.compile(
    r"(?:(?P<kind>udp|tcp|socket|rfc2217):(?://)?)?"
    r"(?P<host>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)(?::(?P<port>\d{1,5}))?/?", re.IGNORECASE)


def network_device(text: str) -> str:
    """The device string for an address a user typed; ValueError when it is none. Without a
    prefix the port decides: none or 3334 is the radio itself (UDP), any other a serial
    server (TCP)."""
    match = _ADDRESS.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"no network address: {text!r}")
    host, kind = match["host"].lower(), (match["kind"] or "").lower()
    port = int(match["port"]) if match["port"] else None
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"no network port: {port}")
    if re.fullmatch(r"[\d.]+", host):
        try:
            socket.inet_pton(socket.AF_INET, host)
        except OSError:
            raise ValueError(f"no IPv4 address: {host}") from None
    if not kind:
        kind = "udp" if port in (None, UDP_PORT) else "tcp"
    if kind == "udp":
        return f"udp:{host}:{port or UDP_PORT}"
    if port is None:
        raise ValueError("a serial server needs its TCP port")
    return f"{'rfc2217' if kind == 'rfc2217' else 'socket'}://{host}:{port}"


def is_udp(device: str) -> bool:
    return device.startswith("udp:")


def is_network(device: str) -> bool:
    return is_udp(device) or "://" in device


def web_server_answers(device: str) -> bool:
    """Whether the radio's HTTP status server (tcp-services.md 5) answers at a UDP address. The
    radio takes TCP from everyone, but port 3334 only from its own link partner (ipGateway.c: "Only
    what the host itself sends"): then the router in between must put its own address on the
    datagrams."""
    if not is_udp(device):
        return False
    try:
        with urllib.request.urlopen(f"http://{device.split(':')[1]}/status", timeout=3) as response:
            status = json.loads(response.read(65536))
        return isinstance(status, dict) and {"radio", "version"} <= status.keys()
    except (OSError, ValueError):
        return False


class UdpPort:
    """The radio's serial byte stream over UDP with the pyserial calls the links use."""

    def __init__(self, device: str, timeout: float = 0.05):
        _kind, host, port = device.split(":")
        self.port = device
        self._address = (socket.gethostbyname(host), int(port))
        self._timeout = timeout
        self._pending = bytearray()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind(("", 0))  # Windows refuses to receive on a socket not bound yet

    def _pull(self, wait: float) -> None:
        self._socket.settimeout(wait)
        while True:
            try:
                data, source = self._socket.recvfrom(2048)
            except ConnectionResetError:  # Windows: an earlier datagram's "port unreachable"
                return
            except (TimeoutError, BlockingIOError):
                return
            if source[0] == self._address[0]:
                self._pending += data
            self._socket.settimeout(0)

    @property
    def in_waiting(self) -> int:
        self._pull(0)
        return len(self._pending)

    def read(self, count: int = 1) -> bytes:
        if not self._pending:
            self._pull(self._timeout)
        data = bytes(self._pending[:count])
        del self._pending[:count]
        return data

    def write(self, data: bytes) -> int:
        for start in range(0, len(data), DATAGRAM_MAX):
            self._socket.sendto(data[start:start + DATAGRAM_MAX], self._address)
        return len(data)

    def reset_input_buffer(self) -> None:
        self._pull(0)
        self._pending.clear()

    def close(self) -> None:
        self._socket.close()


def open_port(device: str) -> Any:
    """An open port for a serial device name or a network_device() string; OSError when it
    does not open (pyserial's SerialException is one)."""
    if is_udp(device):
        return UdpPort(device)
    import serial

    if not is_network(device):
        return serial.Serial(device, BAUD, timeout=0.05)
    deadline = time.monotonic() + TCP_RETRY_S
    while True:
        try:
            return serial.serial_for_url(device, baudrate=BAUD, timeout=0.05)
        except serial.SerialException:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)
