"""Generic Codeplug: one operator's programmed radio, built by a device-specific class such as anytone.Anytone."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field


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
