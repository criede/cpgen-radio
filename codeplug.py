"""Generic Codeplug: one operator's programmed radio, built by a device-specific class such as anytone.Anytone."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field

# A conservative default character set for channel/zone names on these 16-character-LCD
# DMR handhelds. Neither AnyTone's nor OpenGD77's docs specify their firmware's exact
# character set, so this sticks to what's safe to display and round-trip through a CSV
# import on either radio family, rather than claiming a verified vendor-specific set.
DEFAULT_NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -/_."


def sanitize_channel_name(name: str, allowed_chars: str, max_length: int) -> str:
    """Uppercase `name`, drop any character not in `allowed_chars`, and truncate to `max_length`."""
    cleaned = "".join(char for char in name.upper() if char in allowed_chars)
    return cleaned[:max_length]


@dataclass
class Codeplug:
    """Named output files for one callsign/device combination, ready to zip and hand to the radio's CPS."""

    callsign: str  # the operator using this radio - not necessarily cpgen's own API-auth callsign
    device_id: str  # distinguishes this codeplug from others the same callsign owns, e.g. "HT1", "Mobile"
    manufacturer: str = "Anytone"  # selects which builder class (e.g. anytone.Anytone) generates this codeplug
    device_type: str = ""  # concrete model, e.g. "AT-D890UV"; filled in once the device-specific builder runs
    aprs_ssid: str = "0"
    aprs_symbol_table: str = "/"
    aprs_symbol_code: str = "["
    aprs_talkgroups: dict[str, int] = field(default_factory=dict)  # network name -> DMR APRS/GPS talkgroup id
    files: dict[str, bytes] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.callsign}-{self.device_id}"

    def to_zip_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for filename, content in self.files.items():
                zip_file.writestr(filename, content)
        return buffer.getvalue()
