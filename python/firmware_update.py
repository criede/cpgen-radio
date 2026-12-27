"""Firmware update check for the open-firmware radios, handed over to each project's own tool.

cpgen flashes no firmware itself (owner decision, DECISIONS #612). Each project's own tool
knows things cpgen would have to copy and keep in step:
- RadioFoundry has no release images. Its build service makes every image on request, and
  its web flasher's Update picks the radio's variant, languages and size
  (docs/dev/web-flasher.md "The Update task"). Its `rfoundry` tool refuses the HR_C7000
  radios (GD-88, ...).
- OpenGD77's firmware loader merges the vendor's donor file into the image, which cpgen may
  not ship.
A wrong flash can brick a radio, so cpgen only checks and downloads. It reads the version the
radio reports (radiofoundry_cps.radio_info(), area 9) and compares it with upstream:
RadioFoundry's main branch on GitHub, OpenGD77's newest release folder. Then it opens the web
flasher in update mode, or downloads OpenGD77's firmware zip and donor file from their
original sources for the OpenGD77 CPS's Extras > Firmware Loader.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

import source_cache

RADIOFOUNDRY_REPOSITORY = "radiofoundry/radiofoundry"
# The web flasher's Update task (docs/dev/web-flasher.md: "The Codeplug Editor's Update
# Firmware opens flash/index.html#update"). It needs WebSerial: Chrome or Edge.
RADIOFOUNDRY_FLASHER_URL = "https://radiofoundry.org/flash/index.html#update"
OPENGD77_RELEASES_URL = "https://www.opengd77.com/downloads/releases/"
OPENGD77_SITE_URL = "https://www.opengd77.com"
# Where the OpenGD77 CPS is announced with its download: the CPS section of the forum, now a
# static archive (home page: "the forum ... static archive"). The installer itself sits on
# Proton Drive, and VK3KYY asks other sites to link this section rather than the file
# ("those sites should reference the CPS sectiuon of this forum", archive t=5049, 2025-04-13).
# No portable build is published, so cpgen opens the page instead of fetching an installer.
OPENGD77_CPS_URL = "https://www.opengd77.com/archive/viewforumf979.html?f=12&"
# The donor files the OpenGD77 user guide names ("Download links and other resources"):
# where to get the vendor archive, which file inside it the loader takes.
OPENGD77_DONORS = {
    "MK22": (
        "https://radioddity.s3.amazonaws.com/2021-01-26%20GD-77%20CPS%20%26%20Firmware%20Changelog"
        "%20-%20Ham%20Version.zip",
        "GD-77_V4.3.6.sgl",
    ),
    "STM32": (
        "https://www.passion-radio.com/index.php?controller=attachment&id_attachment=760",
        "MD9600-CSV(2571V5)-V26.45.bin",
    ),
}
# A release folder is dated a day or two after its build (R20260131 holds builds of
# 2026-01-30): a radio built this close before the folder date runs that release.
RELEASE_BUILD_SLACK_DAYS = 3
_TIMEOUT_S = 30.0
_DOWNLOAD_TIMEOUT_S = 120.0

Progress = Callable[[str], None]


class FirmwareUpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class FirmwareChange:
    """One upstream commit the radio's firmware does not have yet. Texts are GitHub's, so
    untrusted: show them as plain text only."""

    git: str
    when: datetime | None
    title: str
    text: str


@dataclass(frozen=True)
class RadioFoundryState:
    """The radio's build against RadioFoundry's main branch. `behind` is None when GitHub
    does not know the radio's commit (a local build). `changes`: newest first; GitHub lists
    at most 250 commits per comparison, so there can be fewer than `behind`."""

    radio_git: str
    latest_git: str
    latest_date: datetime | None
    behind: int | None
    changes: tuple[FirmwareChange, ...] = ()

    @property
    def compare_url(self) -> str:
        return f"https://github.com/{RADIOFOUNDRY_REPOSITORY}/compare/{self.radio_git}...main"


@dataclass(frozen=True)
class OpenGD77Release:
    family: str
    name: str
    released: date
    firmware: tuple[tuple[str, str], ...] = field(default=())  # (file name, URL)


def _get(url: str, timeout: float = _TIMEOUT_S) -> bytes:
    from config import default_user_agent

    try:
        return source_cache.http_get(url, default_user_agent(), timeout, "firmware update")
    except source_cache.SourceFetchError as exc:
        raise FirmwareUpdateError(str(exc)) from exc


def _github(path: str) -> dict:
    try:
        return json.loads(_get(f"https://api.github.com/repos/{RADIOFOUNDRY_REPOSITORY}/{path}"))
    except ValueError as exc:
        raise FirmwareUpdateError(f"GitHub answer for {path} is not JSON") from exc


def _commit_time(commit: dict) -> datetime | None:
    text = str(((commit.get("commit") or {}).get("committer") or {}).get("date") or "")
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _change(commit: dict) -> FirmwareChange:
    title, _, text = str((commit.get("commit") or {}).get("message") or "").replace("\r\n", "\n").partition("\n")
    return FirmwareChange(str(commit.get("sha") or ""), _commit_time(commit), title.strip(), text.strip())


def radiofoundry_state(radio_git: str) -> RadioFoundryState:
    head = _github("commits/main")
    latest_git = str(head.get("sha") or "")
    git = radio_git.strip().lower()
    behind = None
    changes: tuple[FirmwareChange, ...] = ()
    if re.fullmatch(r"[0-9a-f]{7,40}", git):
        if latest_git.startswith(git):
            behind = 0
        else:
            try:
                comparison = _github(f"compare/{git}...main")
                behind = int(comparison.get("ahead_by", 0))
                changes = tuple(_change(commit) for commit in reversed(comparison.get("commits") or []))
            except FirmwareUpdateError:
                behind = None  # GitHub does not know this commit
    return RadioFoundryState(git, latest_git, _commit_time(head), behind, changes)


def build_time(build: str) -> datetime | None:
    """RadioFoundry's build string (area 9): the commit's UTC time as YYYYMMDDhhmmss (its
    Makefile, RFOUNDRY_GIT_STAMP) - the same clock as GitHub's commit dates. OpenGD77's has no
    documented time zone: use build_date() there."""
    try:
        return datetime.strptime(build.strip(), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def build_date(build: str) -> date | None:
    """The date in a radio's build string (area 9): 20260130..., 2026-01-30 or "Jan 30 2026"."""
    found = re.search(r"(20\d\d)-?([01]\d)-?([0-3]\d)", build)
    if found:
        try:
            return date(int(found.group(1)), int(found.group(2)), int(found.group(3)))
        except ValueError:
            return None
    found = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2})\s+(20\d\d)", build)
    if found:
        try:
            return datetime.strptime(" ".join(found.groups()), "%b %d %Y").date()
        except ValueError:
            return None
    return None


def _links(page: bytes, prefix: str) -> list[str]:
    """The autoindex page's own links below `prefix`, names only (nothing outside the folder)."""
    names = []
    for href in re.findall(rb'href="([^"]+)"', page):
        text = href.decode("ascii", "ignore")
        path = "/" + text.split("://", 1)[-1].split("/", 1)[-1] if "://" in text else text
        if path.startswith(prefix) and path != prefix:
            name = path[len(prefix):].strip("/")
            if name and "/" not in name and ".." not in name:
                names.append(name)
    return names


def opengd77_release(family: str, bases: tuple[str, ...]) -> OpenGD77Release:
    """The newest release folder of a radio family (R<yyyymmdd>) and its firmware zips for
    the model's base names (OpenMDUV380 matches OpenMDUV380_10W_PLUS, not OpenMDUV380X)."""
    folder = f"/downloads/releases/{family}/"
    releases = sorted(
        name for name in _links(_get(OPENGD77_RELEASES_URL + family + "/"), folder)
        if re.fullmatch(r"R20\d{6}", name)
    )
    if not releases:
        raise FirmwareUpdateError(f"no OpenGD77 release found for {family}")
    name = releases[-1]
    firmware_folder = f"{folder}{name}/firmware/"
    files = [
        file for file in _links(_get(f"{OPENGD77_SITE_URL}{firmware_folder}"), firmware_folder)
        if file.endswith(".zip") and any(file[:-4] == base or file.startswith(base + "_") for base in bases)
    ]
    return OpenGD77Release(
        family, name, date(int(name[1:5]), int(name[5:7]), int(name[7:9])),
        tuple((file, f"{OPENGD77_SITE_URL}{firmware_folder}{file}") for file in sorted(files)),
    )


@dataclass(frozen=True)
class FirmwareVariant:
    """What an OpenGD77 firmware zip's name says (owner: "Erklärungen, was hier die richtige
    Datei ist"). The suffixes as on opengd77.com's release folders; "Japanese": "Versions with
    JA in the name are localised for Japanese users and only support Japanese and English
    languages" (OpenGD77 user guide). No file is GPS-specific: a radio with or without GPS
    takes the same one."""
    base: str
    ten_watt_plus: bool
    japanese: bool


def firmware_variant(file: str, bases: tuple[str, ...]) -> FirmwareVariant:
    stem = file[:-4] if file.endswith(".zip") else file
    base = max((b for b in bases if stem == b or stem.startswith(b + "_")), key=len, default=stem)
    suffix = stem[len(base):]
    return FirmwareVariant(base, "_10W_PLUS" in suffix, "_Japanese" in suffix)


def opengd77_up_to_date(radio_build: date | None, release: OpenGD77Release) -> bool | None:
    if radio_build is None:
        return None
    return (release.released - radio_build).days <= RELEASE_BUILD_SLACK_DAYS


def donor_kind(family: str) -> str:
    return "MK22" if family == "MK22" else "STM32"


def download_opengd77(release: OpenGD77Release, file: str, target_dir: Path, progress: Progress) -> tuple[Path, Path]:
    """The firmware zip (as published, the loader takes the zip) and the donor file (taken out
    of the vendor's archive) into `target_dir`; a donor already there is kept."""
    url = dict(release.firmware).get(file)
    if url is None:
        raise FirmwareUpdateError(f"{file} is not part of release {release.name}")
    target_dir.mkdir(parents=True, exist_ok=True)
    progress(f"Downloading {file} ({release.name}) ...")
    data = _get(url, _DOWNLOAD_TIMEOUT_S)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise FirmwareUpdateError(f"{file}: not a zip file")
    firmware_path = target_dir / f"{release.name}-{file}"
    source_cache.write_atomic(firmware_path, data)
    archive_url, member = OPENGD77_DONORS[donor_kind(release.family)]
    donor_path = target_dir / member
    if donor_path.is_file() and donor_path.stat().st_size > 0:
        progress(f"Donor file already there: {donor_path}")
        return firmware_path, donor_path
    progress(f"Downloading the donor file {member} from its original source ...")
    archive = _get(archive_url, _DOWNLOAD_TIMEOUT_S)
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened:
            # Matched by its file name only and written under that name: no path from the
            # archive is used (zip-slip).
            entry = next((info for info in opened.infolist() if Path(info.filename).name == member), None)
            if entry is None:
                raise FirmwareUpdateError(f"{member} not found in the donor archive {archive_url}")
            source_cache.write_atomic(donor_path, opened.read(entry))
    except zipfile.BadZipFile as exc:
        raise FirmwareUpdateError(f"donor archive {archive_url} is not a zip file") from exc
    return firmware_path, donor_path
