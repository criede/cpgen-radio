"""Static, non-amateur license-free channel plans (Marine VHF, PMR446, Freenet, LPD433) -
fixed simplex monitoring frequencies, not sourced from any repeater API. See
codeplug._build_license_free_zones(), which turns these into "listen-only"
(transmit-prohibited) zones when a codeplug's "zones:" config enables them.
"""

from __future__ import annotations

# The Bundesnetzagentur's list of general assignments (Allgemeinzuteilungen): Freenet
# Vfg. 45/2025, PMR446 and LPD433 in the SRD assignment Vfg. 91/2025 (read 2026-12-25).
# The overview page, not the PDFs: their download URLs carry a version that changes.
GENERAL_ASSIGNMENTS_URL = (
    "https://www.bundesnetzagentur.de/DE/Fachthemen/Telekommunikation/Frequenzen/"
    "Allgemeinzuteilungen/start.html"
)

# Radiated power (W ERP) the assignments above allow, for the bands whose channels get a power
# level chosen by it (tx_power.low_power_step()); every other one gets the radio's lowest.
MAX_ERP_W: dict[str, float] = {"pmr": 0.5, "lpd": 0.01}

# Antenna assumed for these channels: a 40 cm rubber whip (owner). 2.15 dBi, the gain sellers
# state for the usual one (Nagoya NA-771, 39 cm, bridgecomsystems.com, read 2026-12-29; BTECH
# writes "2.15 - 3 dBi"). No independent measurement found; it makes the whip a half-wave
# dipole, so ERP equals the power at the radio.
WHIP_GAIN_DBI = 2.15

# International Marine VHF channels 1-28/60-88 (ITU Appendix 18, 25 kHz spacing), each using
# its ship-transmit frequency - the one to tune to hear ship/coast traffic on that channel,
# regardless of whether it's simplex or ship/shore duplex. Source: US Coast Guard Navigation
# Center's published international channel table (navcen.uscg.gov), cross-checked for
# channels 27/28 (157.350/157.400 MHz) against their newer "1027"/"1028" simplex
# redesignation. Omits the digital-only AIS/DSC/VDES sub-allocations (channel 70 and the
# "10xx"/"20xx"/"AIS"/"ASM" entries) - those carry data bursts, not voice, so they're not
# useful in a zone meant for monitoring by ear.
MARINE_CHANNELS: list[tuple[str, float]] = [
    ("60", 156.025), ("01", 156.050), ("61", 156.075), ("02", 156.100),
    ("62", 156.125), ("03", 156.150), ("63", 156.175), ("04", 156.200),
    ("64", 156.225), ("05", 156.250), ("65", 156.275), ("06", 156.300),
    ("66", 156.325), ("07", 156.350), ("67", 156.375), ("08", 156.400),
    ("68", 156.425), ("09", 156.450), ("69", 156.475), ("10", 156.500),
    ("70", 156.525), ("11", 156.550), ("71", 156.575), ("12", 156.600),
    ("72", 156.625), ("13", 156.650), ("73", 156.675), ("14", 156.700),
    ("74", 156.725), ("15", 156.750), ("75", 156.775), ("16", 156.800),
    ("76", 156.825), ("17", 156.850), ("77", 156.875), ("18", 156.900),
    ("78", 156.925), ("19", 156.950), ("79", 156.975), ("20", 157.000),
    ("80", 157.025), ("21", 157.050), ("81", 157.075), ("22", 157.100),
    ("82", 157.125), ("23", 157.150), ("83", 157.175), ("24", 157.200),
    ("84", 157.225), ("25", 157.250), ("85", 157.275), ("26", 157.300),
    ("86", 157.325), ("27", 157.350), ("87", 157.375), ("28", 157.400),
    ("88", 157.425),
]

# Short names saying what a marine channel is for, at most 10 characters (the VR-N76's name
# field). Owner: "Beim Seefunk die Kanalnamen vorab füllen mit den offiziellen Namen und dem
# Verwendungszweck ... kurze sprechende Namen, die in die Felder der Funkgeräte passen".
# Uses from de.wikipedia "Mobiler Seefunkdienst (Ultrakurzwelle)" (retrieved 2026-12-25:
# Küstenfunkstellen, Verkehrszentralen, Sportschifffahrt, VDES), else en.wikipedia "Marine
# VHF radio" (SAR, port operations, public correspondence). A coast-station or traffic
# centre channel names its first station or sector.
MARINE_CHANNEL_NAMES: dict[str, str] = {
    "16": "16 NOTRUF", "70": "70 DSC",
    "06": "06 SCHIFF", "08": "08 SCHIFF", "77": "77 SCHIFF", "88": "88 SCHIFF",
    "69": "69 SPORT", "72": "72 SPORT", "15": "15 BORD", "17": "17 BORD",
    "10": "10 SAR", "11": "11 HAFEN", "14": "14 HAFEN", "87": "87 HAFEN",
    "75": "75 NAVIG", "76": "76 NAVIG",
    "01": "01 HAMBURG", "21": "21 FLENSB", "23": "23 BREMEN", "60": "60 ROSTOCK",
    "61": "61 BORKUM", "62": "62 ACCUM", "83": "83 ELBEWES",
    "09": "09 WOLGAST", "12": "12 WISMAR", "13": "13 TRAVE", "67": "67 KIEL",
    "68": "68 BRUNSB", "71": "71 ELBE", "73": "73 KIELBGT", "74": "74 HAFENHH",
    **{channel: f"{channel} VDES" for channel in ("24", "25", "26", "27", "28", "84", "85", "86")},
    **{channel: f"{channel} KUESTE" for channel in ("02", "03", "04", "05", "07", "18", "19", "20", "22",
                                                    "63", "64", "65", "66", "78", "79", "80", "81", "82")},
}

# PMR446 (European license-free UHF), 16 channels, 12.5 kHz spacing:
# 446.00625 + (n-1) * 0.0125 MHz. Channels 1-8 are the original 2004 allocation; 9-16 were
# added in the 2018 expansion.
PMR446_CHANNELS: list[tuple[str, float]] = [
    (f"{n:02d}", round(446.00625 + (n - 1) * 0.0125, 5)) for n in range(1, 17)
]

# Freenet/"Jedermannfunk" (German-only license-free VHF), 6 analog FM channels - not evenly
# spaced (12.5/37.5/12.5/12.5/12.5 kHz gaps), so listed explicitly rather than by formula.
# Source: jedermannfunk.de / Wikipedia "Freenet (radio)".
FREENET_CHANNELS: list[tuple[str, float]] = [
    ("01", 149.0250),
    ("02", 149.0375),
    ("03", 149.0500),
    ("04", 149.0875),
    ("05", 149.1000),
    ("06", 149.1125),
]

# LPD433 (European license-free UHF), 69 channels, 25 kHz spacing:
# 433.075 + (n-1) * 0.025 MHz, per Wikipedia's LPD433 article (channel 1 = 433.075 MHz,
# channel 69 = 434.775 MHz).
LPD433_CHANNELS: list[tuple[str, float]] = [
    (f"{n:02d}", round(433.075 + (n - 1) * 0.025, 5)) for n in range(1, 70)
]
