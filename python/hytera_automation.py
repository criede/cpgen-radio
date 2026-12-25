"""Drives Hytera's real desktop "Customer Programming Software" (CPS.exe) via Win32 GUI
automation - syncs radio identity, Contact, Rx Group List, Digital/Analog Channel, and Zone screens to an already-generated
Hytera codeplug (see hytera.py/cpsprogrammer.py), the same "click it into the real CPS" step
CPSProgrammer (DL5MCC) exists to do for OTHER Hytera-adjacent CPS targets, but doesn't cover
this specific app.

Everything in this module was reverse-engineered live against a real, running CPS instance
(v2.06.01.001.EM5, model PD755) - not guessed from documentation, since none exists publicly
for this app's own UI automation surface. Two real crashes happened during that exploration,
both immediately after calling pywinauto's own `print_control_identifiers()` (which queries
`automation_id` for every control, internally allocating memory *inside* the target process
via `RemoteMemoryBlock`) - this module deliberately NEVER does that. Every interaction here
uses either genuine simulated mouse input (`pywinauto`'s `click_input()`, backend="win32") for
clicking, or plain `win32gui`/`win32api` message-based calls (`WM_SETTEXT`, `CB_SELECTSTRING`,
`BM_SETCHECK`, `EnumChildWindows`/`GetWindowText`/`GetClassName`/`GetWindowRect`) for reading
structure and setting values - none of which need cross-process memory allocation at all, and
none of which caused any instability across extensive live testing.

CRITICAL, VERIFIED-LIVE FACTS this module's own logic depends on:

- The app is a 32-bit MFC/MDI application (window class "Afx:...", title "Customer
  Programming Software"). `pywinauto`'s UIA backend cannot see this window's own top-level
  frame at all (legacy MFC apps often don't expose a UIA provider tree) - only backend="win32"
  works. Despite being 32-bit against this project's own 64-bit Python, no bitness-crossing
  problem was ever observed for plain window messages/win32gui calls (only pywinauto's own
  RemoteMemoryBlock-based automation_id lookup was ever a problem, and that's the one thing
  avoided here).
- Navigation is a tree (SysTreeView32, left pane): "<model> > Conventional > Channel >
  Digital Channel > <individual channel node>". A SINGLE click on ANY tree node - including
  an individual channel leaf - does NOTHING to the content pane (confirmed by the radio's own
  owner clicking manually) beyond updating an unrelated HTML help panel at the bottom of the
  window. Only a genuine DOUBLE-click on an individual channel leaf node opens its own record
  editor. `pywinauto`'s own two-separate-`click_input()`-calls technique does NOT reliably
  register as a real double-click to this app (confirmed: produced no effect) - only
  `click_input(double=True)` (a single call with that parameter) reliably works.
- The opened record editor is a FORM, not a spreadsheet grid: one channel's fields at a time,
  with First/Previous/Next/Last navigation, an editable "N of M" record-index Edit control,
  and separate Add ("+") / Delete ("X") buttons - confirmed via a real screenshot of the
  DM0BT-DL channel's own Digital Channel form. There is no bulk "delete all" anywhere (checked
  the tree's own right-click context menu on both the "Digital Channel" category node - just
  "Add" - and an individual channel leaf - "Copy"/"Paste"/"Insert"/"Delete", nothing bulk).
- The form's own fields live in a CHILD DIALOG (class "#32770") whose own window TEXT is the
  active category's name ("Digital Channel", presumably "Analog Channel" for that screen,
  unverified) - a second, separate "#32770" child (empty title) hosts the
  Close/Print/Help/record-index/navigation/Add/Delete button row below it. Every field's own
  Static label and its associated Edit/ComboBox/Button control share ONE internal coordinate
  space (NOT actual screen pixels - values go well past the window's own 1920px width) that's
  self-consistent for proximity matching: a label's own value control starts a few units to
  its right, in the same Y band (see _find_value_control()). Every hidden/inactive sibling
  page's own controls stay parked at the exact same corner position (258, 123) until their
  own page becomes active - since this module scopes every lookup to the ONE currently-named
  "#32770" content dialog specifically (never the whole top-level window), those parked
  siblings are never even visible to it, so no separate filtering for that was needed.

LIVE-TESTED WRITE PATH, WITH A CRITICAL CAVEAT: WM_SETTEXT/CB_SELECTSTRING/BM_SETCHECK do
correctly change a field's own VISIBLE content (confirmed live, repeatedly) - but that alone
is NOT enough for the edit to actually stick. Confirmed live, by the operator's own manual
testing of this application, that a record's edited fields only get committed into the
underlying data when you navigate away from it via a genuine tree double-click, or via the
"Digital Channel" category's own right-click "Add" (which commits the record being left AND
creates the next one in one action) - NOT via the nav-bar's own "+"/First/Previous/Next/Last/
Close buttons, all of which were confirmed live to leave a WM_SETTEXT'd value un-committed
(it reverts to whatever the record had before, invisibly, the moment you navigate away
through one of those instead). add_channel() and commit_current_channel() are built around
this - see their own docstrings - and every other function in this module that adds/fills
records goes through them rather than the nav-bar's own Add button.

Field coverage: only what cpgen's own Codeplug/GeneratedChannel model actually has data for,
PLUS 5 fixed-for-every-channel fields with no per-channel cpgen concept at all (Slot
Operation/Pseudo Trunk Designated TX/IP Multi-site Connect - see
DIGITAL_CHANNEL_SLOT_OPERATION's own module-level docstring for why those specifically are
worth setting anyway: standard BrandMeister/IPSC2-style multi-site DMR repeater-link
configuration, confirmed live to NOT already be a freshly-Added record's own factory default -
plus Location Info Revert Channel/RRS Revert Channel, see
DIGITAL_CHANNEL_LOCATION_INFO_REVERT_CHANNEL's own module-level docstring, GPS/RRS
position-reporting support).
Digital Channel: Channel Alias, Color Code, Receive/Transmit Frequency, Power Level, Rx Only,
Rx Group List, Tx Contact Name, Scan List/Roam List, Auto Start Roam, Slot Operation, Pseudo
Trunk Designated TX, IP Multi-site Connect, Location Info Revert Channel, RRS Revert Channel.
Analog Channel: Channel Alias, Receive/Transmit
Frequency, Power Level, Rx+Tx CTCSS Type/Tone (see HyteraAnalogChannelValues' own docstring on
why a single CSV-sourced tone applies to both). The combined "Scan List/Roam List" combo is
only ever driven with a ROAM list name (a channel's own membership in a
codeplug.zones/roaming_zone=True-flagged Hytera zone - see hytera.py's own module docstring and
load_channels_from_csv()'s "_load_roam_list_membership()" helper for how that's derived from
RoamList.csv) - this combo is left at its "None" default for a channel that isn't any roaming
zone's member; "Auto Start Roam" likewise only ever gets set (confirmed live: greyed out/
un-settable otherwise) when a Roam List is also being set. Every other field visible on either
real form (Digital: VOX, Option Board, Emergency System, Phone System, Tx Admit, Tx Time-out
Time, encryption, Mix Receive's own analog-style squelch sub-fields, ...; Analog: CDCSS,
Signaling Type, Squelch modes, Auto Reset, encryption, ...) is deliberately left untouched at
whatever default a freshly-Added record gets - cpgen has no config concept mapping to any of
them, matching this project's own established convention elsewhere (see e.g. hytera.py's own
module docstring on cpsprogrammer.py leaving fields it has no data for at the manufacturer
default). The Digital Channel combo's own SCAN option is one such field left untouched
(Digital Channels only ever get a Roam List, never a Scan List - see below), but Analog
Channel's own separate "Scan List" field is NOT one of them: codeplug.py's own opt-in
"scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones" mechanism (see
Codeplug.generate_zones()'s own docstring) reconciles real Scan List aliases and each Scan
List's own Available/Members into CPS (sync_scan_list_aliases()/sync_scan_lists() - see
clear_and_fill_from_csv()'s own docstring), AND each Analog Channel's own "Scan List" field is
set to the Scan List it's a member of (HyteraAnalogChannelValues.scan_list,
_load_scan_list_membership()/set_analog_channel_fields()) - the clarified end goal: "Digitale
Kanäle im Kanaleditor die Roam List und Analoge Kanäle die Scan List." Reconciled via
correct_analog_channel_service_fields() - a narrower structural mirror of
correct_digital_channel_service_fields(), called from the main clear_and_fill_from_csv()
pipeline right after the Channel XLS round-trip for Analog - which also re-verifies/repairs
rx_frequency_mhz/tx_frequency_mhz there, since Analog's own frequencies otherwise get no
post-import read-after-write check at all (unlike Digital's own correction pass, which already
covers its own two frequency fields incidentally while fixing up its other nine XLS-uncovered
fields).

Digital Channel's own record-editor form is a TALL, SCROLLABLE page (confirmed live - "Channel
Alias"/"Color Code" sit far above the visible viewport once scrolled down to, e.g., the "Mix
Receive" section's own CTCSS sub-fields) - this does NOT affect _find_value_control() at all:
every control's own GetWindowRect() stays fixed in this app's own internal coordinate space
regardless of current scroll position (unlike the Contact grid's own real screen-pixel
coordinates - see that section's own header comment), so a field can be found and written
whether or not it's currently scrolled into view.
"""

from __future__ import annotations
# pywin32's stubs omit verified live APIs such as win32gui.PyMakeBuffer.
# pyright: reportAttributeAccessIssue=false

import contextlib
import csv
import os
import shutil
import tempfile
import threading
import time
import warnings
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import ctypes

import win32api
import win32con
import win32gui
import win32process
from pywinauto import Application
from pywinauto.controls.common_controls import ListViewWrapper
from pywinauto.keyboard import send_keys
from cpsprogrammer import decode_channel_text

WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
CB_SELECTSTRING = 0x014D
CB_GETCOUNT = 0x0146
CB_GETCURSEL = 0x0147
CB_SETCURSEL = 0x014E
CB_GETLBTEXT = 0x0148
CB_GETLBTEXTLEN = 0x0149
BM_SETCHECK = 0x00F1
BM_GETCHECK = 0x00F0
BST_CHECKED = 1
BST_UNCHECKED = 0

MAIN_WINDOW_TITLE = "Customer Programming Software"

# How many times clear_and_fill_from_csv() retries writing+committing ONE overwritten channel
# before giving up on it and reporting it as a real failure - confirmed live (twice, across
# two separate full runs) that a single navigate/set-fields/navigate-away-to-commit attempt
# silently fails roughly 1 in 4 times, with no error of any kind. See that function's own
# verify-and-retry loop.
_MAX_COMMIT_ATTEMPTS = 3

# export_channel_list()/import_channel_list()'s own default _wait_for_window() timeout (20s,
# fine for Contact and for a small Channel roster) proved too short for a large real codeplug
# (160+ Digital Channels alone) - confirmed live: "Timeout beim Warten auf ein erwartetes
# Dialogfenster." while waiting on the "Import Conventional Channel"/"CPS" success dialog, or
# the post-import re-verification export's own dialogs, CPS genuinely needing longer than 20s
# to finish validating/reconciling that many rows at once. sync_channels_via_import() passes
# this explicitly to all three of its own Export/Import calls instead of raising the module-
# wide default - Contact's own sync_contacts_via_import() keeps the original 20s, since a
# contact list this large hasn't been reported as an issue. Explicitly requested: "hier länger
# warten" - no live-confirmed exact duration this needs, so generously sized rather than tuned
# to the one failure observed; raise further if a real run still times out at this value.
_CHANNEL_IMPORT_TIMEOUT = 90.0

# The real Start Menu shortcut this application installs, confirmed live (v2.06.01.001.EM5) -
# NOT the raw CPS.exe path under Program Files: an earlier version of this module guessed at
# that path directly, which turned out to point at a DIFFERENT, wrong CPS install entirely
# (this application ships several differently-named variants - "...IS", "...iM", ... - not
# just one), silently launching the wrong one instead of finding the real, already-running
# instance. Launched via os.startfile() (see ensure_main_window()), the same as double-
# clicking it - a .lnk shortcut isn't a real executable, so subprocess.Popen() can't launch it
# directly without going through the shell.
CPS_LAUNCH_PATH = Path(
    r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Hytera RCPs\Customer Programming Software iM\Customer Programming Software.lnk"
)


class HyteraAutomationError(RuntimeError):
    """Raised for anything this module can't recover from on its own - the caller (see
    config_gui.py's own "Actions" tab button) is expected to show this to the operator
    directly rather than swallow it, since a half-completed clear/fill against a real device
    profile needs a human to look at the actual CPS window and decide what to do next."""


class _SettingsValidationError(HyteraAutomationError):
    """A settings-page write rejected when navigation moves focus away from its field."""


@dataclass(frozen=True)
class HyteraChannelValues:
    """The subset of a digital channel's own fields this module actually sets - see the
    module docstring's own "Field coverage" note for why the rest are left at whatever a
    freshly-Added record defaults to."""

    name: str
    color_code: str
    rx_frequency_mhz: str
    tx_frequency_mhz: str
    power_level: str  # "High" or "Low" - must match the ComboBox's own real item text exactly
    rx_only: bool
    rx_group_list: str | None  # None = leave unset; must already exist as a real RX Group List
    tx_contact_name: str | None  # None = leave unset; must already exist as a real Contact
    roam_list: str | None  # None = leave unset (channel isn't a roaming-zone member); must
    # already exist as a real Roam List. Real form field is the COMBINED "Scan List/Roam List"
    # ComboBox (confirmed live, real screenshot) - a single dropdown shared by both list kinds,
    # not two separate fields as the module docstring's older "Scan List/Roam List" phrasing
    # (written before this was confirmed) could be misread to suggest. Derived from
    # RoamList.csv - see load_channels_from_csv()'s own docstring.
    auto_start_roam: bool  # "Auto Start Roam" checkbox (confirmed live, real screenshot,
    # separate from the Scan List/Roam List combo above) - activates roaming for this channel;
    # set True whenever roam_list is not None, False otherwise (see load_channels_from_csv()).
    # Confirmed live: greyed out/un-settable until a real Roam List is already chosen in the
    # combo above - set_digital_channel_fields()/correct_digital_channel_service_fields() only
    # ever touch this checkbox when roam_list is not None, and always write the combo first.
    # Fixed for every digital channel this module generates - see DIGITAL_CHANNEL_SLOT_OPERATION
    # et al.'s own module-level docstring for why. Real ComboBox item text, confirmed live:
    # slot_operation is one of "Slot 1"/"Slot 2"/"Pseudo Trunk";
    # pseudo_trunk_designated_tx is one of "None"/"Slot 1"/"Slot 2".
    slot_operation: str
    pseudo_trunk_designated_tx: str
    ip_multi_site_connect: bool
    # "Location Info Revert Channel"/"RRS Revert Channel" - confirmed live, real screenshot:
    # both a custom combo (same colored-circle-icon control type as Scan List/Roam List, not
    # a plain checkbox) whose only real value seen so far is "Selected". Fixed for every
    # digital channel this module generates, same "no per-channel cpgen config concept, just
    # the one value every real GPS/RRS-enabled channel needs" reasoning as slot_operation/
    # pseudo_trunk_designated_tx/ip_multi_site_connect above - see
    # DIGITAL_CHANNEL_LOCATION_INFO_REVERT_CHANNEL/DIGITAL_CHANNEL_RRS_REVERT_CHANNEL's own
    # module-level docstring.
    location_info_revert_channel: str
    rrs_revert_channel: str


@dataclass(frozen=True)
class HyteraAnalogChannelValues:
    """The subset of an analog (FM) channel's own fields this module actually sets - see the
    module docstring's own "Field coverage" note. Narrower than HyteraChannelValues: an FM
    channel has no color code/slot/contact/receive-group concept at all, and
    cpsprogrammer.py's own Channels.csv only ever carries ONE ctcss value per row (see
    load_channels_from_csv()'s own docstring) - applied to BOTH Rx and Tx CTCSS here, since a
    real repeater's own uplink/downlink tone are the same in the overwhelming majority of
    real-world deployments and cpgen has no separate source for the two."""

    name: str
    rx_frequency_mhz: str
    tx_frequency_mhz: str
    power_level: str  # "High" or "Low" - must match the ComboBox's own real item text exactly
    ctcss_tone: str | None  # e.g. "88.5" (matches the CTCSS ComboBox's own real item text exactly); None = leave "None" (no CTCSS)
    rx_only: bool = False  # SWL/no-DMR-ID/license-free/marine - see load_channels_from_csv()'s own docstring
    scan_list: str | None = None  # None = leave unset (channel isn't a scan-list member); must
    # already exist as a real Scan List. Real form field is Analog Channel's own standalone
    # "Scan List" ComboBox (confirmed live, real screenshot - NOT combined with anything else
    # the way Digital's own "Scan List/Roam List" combo is, since roaming doesn't apply to
    # analog channels at all). Derived from ScanList.csv - see load_channels_from_csv()'s own
    # docstring/_load_scan_list_membership().


@dataclass(frozen=True)
class HyteraRxGroupListValues:
    """One "Rx Group List" record's own Alias and ordered Members - see
    set_rx_group_list_fields()'s own docstring for the exact member-name matching convention
    this requires (each entry must already exist, verbatim, as a real Contact - see
    load_contacts_from_csv()/set_contact_fields())."""

    name: str
    members: list[str]  # exact "Available" listbox item text, in the desired final order


@dataclass(frozen=True)
class HyteraZoneValues:
    """One CPS Zone Alias and its ordered regular Digital/Analog channel members."""

    name: str
    members: list[str]


@dataclass(frozen=True)
class HyteraContactValues:
    """One "Contact" record's own fields - a DMR Group Call contact, the only kind this
    module builds (see set_contact_fields()'s own docstring on why: every pinned talkgroup
    cpgen tracks is a Group Call by definition)."""

    name: str
    call_id: str


def find_main_window(timeout: float = 5.0) -> int:
    """Returns the HWND of the one visible "Customer Programming Software" top-level window -
    raises HyteraAutomationError if none is found (not running) or more than one is (the
    operator needs to close the extra one manually first - picking one automatically risks
    driving a stale/duplicate process, which is exactly what produced a confusing double-
    window state during this module's own live development).

    Matches by PREFIX, not exact equality - confirmed live: the window's own title grows a
    " - [<channel name>]" suffix whenever a record editor is open (e.g. "Customer Programming
    Software - [DM0BT-DL]"), and an earlier, exact-equality version of this check missed a
    real, already-running instance entirely because of exactly this suffix - it went on to
    launch a second, wrong instance instead (see CPS_LAUNCH_PATH's own docstring for that same
    incident's other half)."""
    deadline = time.monotonic() + timeout
    while True:
        found: list[int] = []

        def _enum(hwnd: int, _: None) -> None:
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd).startswith(MAIN_WINDOW_TITLE):
                found.append(hwnd)

        win32gui.EnumWindows(_enum, None)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise HyteraAutomationError(
                f"{len(found)} \"{MAIN_WINDOW_TITLE}\" windows are open at once - close all "
                "but the one you want automated, then try again."
            )
        if time.monotonic() >= deadline:
            raise HyteraAutomationError(
                f"No \"{MAIN_WINDOW_TITLE}\" window found - start Hytera CPS and open/read a "
                "codeplug first."
            )
        time.sleep(0.2)


def ensure_main_window(launch_timeout: float = 30.0, progress: Callable[[str], None] | None = None) -> int:
    """Like find_main_window(), but if no CPS window is running yet, launches CPS_LAUNCH_PATH
    itself first and waits up to `launch_timeout` seconds for its own main window to appear,
    instead of immediately raising - explicitly requested, so a caller doesn't have to make
    the operator start the application by hand first every time.

    A freshly launched CPS starts with no project open at all (confirmed live - see the
    module docstring's own crash-recovery notes: a manual restart after a crash left "ein
    leeres Fenster", with none of the tree structure clear_all_channels()/
    open_first_channel() depend on until a codeplug is actually opened or read from a
    connected radio). This function only gets the APPLICATION itself running - it does NOT
    open or read anything into it, so a caller further down this module still raises its own
    clear HyteraAutomationError once it tries to navigate a tree that isn't there yet; the
    operator needs to open/read a codeplug in the newly-started window themselves before
    re-running the actual clear/fill."""
    try:
        hwnd = find_main_window(timeout=2.0)
        _ensure_maximized(hwnd)
        return hwnd
    except HyteraAutomationError:
        pass
    if not CPS_LAUNCH_PATH.exists():
        raise HyteraAutomationError(
            f"Hytera CPS is not running and its shortcut was not found at "
            f"{CPS_LAUNCH_PATH} - please start it manually."
        )
    if progress:
        progress(f"Hytera CPS is not running - starting {CPS_LAUNCH_PATH.name} ...")
    os.startfile(str(CPS_LAUNCH_PATH))  # noqa: S606 - Windows-only, a .lnk needs shell resolution
    hwnd = find_main_window(timeout=launch_timeout)
    if progress:
        progress("Hytera CPS started.")
    _ensure_maximized(hwnd)
    return hwnd


def _ensure_maximized(main_hwnd: int) -> None:
    """Maximizes the real CPS main window if it isn't already - explicitly requested, on the
    hypothesis that a non-maximized/oddly-sized window could be part of why some real
    coordinate-based clicks (the ComboBoxEx32 dropdown row click, every native Export/
    Import dialog button, the error-dialog dismiss - see this module's own docstring on
    why those need real clicks at all) sometimes miss. Most of this module's own automation
    is message-based (SendMessage to a specific control HWND) and genuinely doesn't care
    about window size/position at all, but every real click still resolves its target from
    a freshly-read GetWindowRect/GetDroppedControlRect right before clicking, not a
    hardcoded screen coordinate - so this isn't a CONFIRMED fix for any specific past
    failure, just a cheap, low-risk consistency improvement: a maximized window is always
    at a known, on-screen, unclipped size, removing "the content this run needs to click on
    might be scrolled out of view or straddling a second monitor's edge" as a variable
    entirely. Called once per ensure_main_window() (both the "already running" and
    "freshly launched" path), not before every single automation call - cheap enough that
    doing it more than once per run would just be pointless repetition, not a real cost."""
    # win32gui has no IsZoomed() (confirmed live: AttributeError, breaking every single
    # automation call since this runs at the very start of ensure_main_window() - pywin32's
    # own win32gui binding just doesn't expose it) - GetWindowPlacement()'s own showCmd
    # (index 1 of its 5-tuple) is the standard alternative, SW_SHOWMAXIMIZED (3) meaning
    # "already maximized".
    if win32gui.GetWindowPlacement(main_hwnd)[1] != win32con.SW_SHOWMAXIMIZED:
        win32gui.ShowWindow(main_hwnd, win32con.SW_MAXIMIZE)
        time.sleep(0.3)


TVM_GETCOUNT = 0x1105  # TV_FIRST (0x1100) + 5
BM_CLICK = 0x00F5
LB_GETCOUNT = 0x018B
LB_GETTEXT = 0x0189
LB_GETTEXTLEN = 0x018A
LB_FINDSTRINGEXACT = 0x01A2
LB_SETCURSEL = 0x0186
LB_SETSEL = 0x0185
LBN_SELCHANGE = 1


def _find_descendants_by_class(hwnd: int, class_name: str) -> list[int]:
    """Every descendant of `hwnd` (at ANY depth - win32gui.EnumChildWindows() recurses by
    default) with class `class_name`. Unlike _child_windows() (used to scope a lookup to one
    dialog's own DIRECT children only, e.g. one already-identified content dialog's own field
    controls - see its own docstring on why), this is deliberately unscoped: confirmed live
    that both the navigation tree and the "#32770" field/nav-bar dialogs sit nested a few
    levels deep under the main frame (inside an MDI client window), not as main_hwnd's own
    direct children - an earlier, direct-children-only version of these lookups found nothing
    at all against a real, already-open window. Still just plain win32gui, no automation_id
    involved."""
    found: list[int] = []

    def _enum(candidate: int, _: None) -> None:
        if win32gui.GetClassName(candidate) == class_name:
            found.append(candidate)

    win32gui.EnumChildWindows(hwnd, _enum, None)
    return found


def _find_descendant_by_class(hwnd: int, class_name: str) -> int | None:
    found = _find_descendants_by_class(hwnd, class_name)
    return found[0] if found else None


def _find_tree_view(main_hwnd: int) -> int:
    """The SysTreeView32 navigation tree - found via _find_descendant_by_class(), NOT
    _child_windows()'s own direct-children-only scoping: confirmed live that it sits nested a
    few levels deep (inside an MDI client window), not as main_hwnd's own direct child."""
    tree_hwnd = _find_descendant_by_class(main_hwnd, "SysTreeView32")
    if tree_hwnd is None:
        raise HyteraAutomationError("Navigation tree (SysTreeView32) not found.")
    return tree_hwnd


def has_codeplug_loaded(main_hwnd: int) -> bool:
    """True if the left navigation tree has at least one item - i.e. a codeplug/project is
    actually open. A freshly launched CPS (see ensure_main_window()) starts with this tree
    completely empty until the operator opens a file or reads one from a connected radio - a
    real, confirmed-live state (see the module docstring's own crash-recovery notes: a manual
    restart left "ein leeres Fenster"). Uses a single TVM_GETCOUNT SendMessage against the
    tree control directly, not pywinauto - see the module docstring on why every check here
    avoids pywinauto's own automation_id-querying calls."""
    tree_hwnd = _find_tree_view(main_hwnd)
    return win32gui.SendMessage(tree_hwnd, TVM_GETCOUNT, 0, 0) > 0


def _find_owned_dialog(main_hwnd: int, exclude: int | None = None) -> int | None:
    """A currently visible top-level "#32770" window OWNED by main_hwnd (e.g. the modal
    "Communication Port"/"Read" dialogs the toolbar's own Read button opens) - these are real
    top-level windows, not EnumChildWindows-visible children of main_hwnd, so they're found by
    their own GW_OWNER relationship instead (a direct property lookup, same safety class as
    everything else here - no automation_id involved). `exclude`, if given, skips that one
    specific hwnd (used to tell the "Communication Port" dialog apart from the "Read" progress
    dialog that replaces it, without depending on either one's own window title)."""
    found: list[int] = []

    def _enum(hwnd: int, _: None) -> None:
        if (
            hwnd != exclude
            and win32gui.IsWindowVisible(hwnd)
            and win32gui.GetClassName(hwnd) == "#32770"
            and win32gui.GetWindow(hwnd, win32con.GW_OWNER) == main_hwnd
        ):
            found.append(hwnd)

    win32gui.EnumWindows(_enum, None)
    return found[0] if found else None


def _dismiss_error_dialog_if_any(main_hwnd: int, exclude: int | None = None) -> str | None:
    """Checks for (and safely dismisses, via OK) an unexpected error dialog owned by
    main_hwnd - e.g. Hytera CPS's own "The alias exist!" validation popup, confirmed live to
    appear when a Channel Alias write would collide with another channel that already has the
    exact same name, and to BLOCK THE WHOLE APP until dismissed: nothing else in this module
    was checking for it, so it silently hung the automation until the operator noticed and
    clicked OK by hand (confirmed live, twice). Returns the dialog's own message text if one
    was found and dismissed, else None. A no-op, single EnumWindows pass in the near-certain
    case that no such dialog is open - cheap enough to call after every Channel Alias write
    without meaningfully slowing a normal run down.

    `exclude` (default None), passed straight through to _find_owned_dialog(), skips one
    specific hwnd - used by read_from_radio() to tell CPS's own separate "Read successfully!"
    success alert apart from the "Read" progress dialog underneath it, both owned by
    main_hwnd at once: without this, a plain _find_owned_dialog(main_hwnd) call could return
    either one (EnumWindows order, not z-order) - and while the "Read" dialog is still the
    one found, its own OK button never actually dismisses the alert sitting on top of it, so
    nothing here would ever make progress.

    Dismisses via a REAL coordinate click (_real_click()), NOT BM_CLICK - confirmed live, the
    hard way, that BM_CLICK does NOT reliably dismiss this specific dialog (unlike most other
    buttons this module clicks via BM_CLICK successfully): a real, live sync run left this
    dialog genuinely still open after a BM_CLICK "dismissal", and the very next call in that
    same run (navigate_to_channel(), via Application(...).top_window()) picked up the leftover
    dialog as the app's own "top window" instead of the real main frame, crashing with a
    completely unrelated-looking ElementNotFoundError ("SysTreeView32 ... parent: 'CPS'
    #32770") - a real error dialog left open cascades into failures far away from where it
    actually came from. Polls briefly afterward to confirm the dialog is REALLY gone before
    returning, rather than assuming one real click was enough."""
    dialog = _find_owned_dialog(main_hwnd, exclude=exclude)
    if dialog is None:
        return None
    message = ""
    ok_button = None
    for hwnd in _child_windows(dialog):
        cls = win32gui.GetClassName(hwnd)
        text = win32gui.GetWindowText(hwnd)
        if cls == "Static" and text:
            message = text
        elif cls == "Button" and text == "OK":
            ok_button = hwnd
    if ok_button is not None:
        deadline = time.monotonic() + 5.0
        while win32gui.IsWindow(dialog) and time.monotonic() < deadline:
            rect = win32gui.GetWindowRect(ok_button)
            click_x, click_y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
            current_tid, target_tid = _attach_foreground(dialog)
            try:
                _real_click(click_x, click_y, double=False)
            finally:
                _detach_foreground(current_tid, target_tid)
            time.sleep(0.2)
    return message or "Unknown error dialog"


@contextlib.contextmanager
def _watch_for_alias_error(main_hwnd: int, timeout: float = 6.0):
    """Context manager that runs _dismiss_error_dialog_if_any() on a SEPARATE daemon thread for
    the duration of the `with` block, polling continuously - exists to break a real, confirmed-
    live DEADLOCK: CPS's own EM_SETMODIFY message handler can show a genuinely BLOCKING native
    message box ("The alias exist!") SYNCHRONOUSLY, INSIDE the very win32gui.SendMessage() call
    that triggers it (_set_edit_text()'s own Channel Alias write) - meaning the CALLING thread
    can't run ANY of its own subsequent code, including its own sequential "check for and
    dismiss a stray dialog" call, until something ELSE dismisses it first. Confirmed live, the
    hard way: a real sync run sat with this dialog open indefinitely, needing a SEPARATE
    process to click it, because the script's own single-threaded dismiss logic never got a
    chance to run at all - it was queued right after the very SendMessage() call that was
    itself still blocked.

    A second Python thread genuinely gets to run concurrently here because pywin32's own
    SendMessage() (a well-behaved C extension wrapping a blocking Win32 call) releases the GIL
    while waiting on it - confirmed live, this second thread's own call to the exact same
    dismiss logic DOES successfully find and click the dialog while the main thread is still
    stuck inside its own SendMessage() call.

    Yields a single-item list; if the watcher dismisses a dialog during the `with` block, its
    own message text is appended to that list - the caller checks it after the block ends (see
    set_digital_channel_fields()/set_analog_channel_fields()'s own call sites) and raises
    accordingly."""
    result: list[str] = []
    stop_event = threading.Event()

    def _poll() -> None:
        deadline = time.monotonic() + timeout
        while not stop_event.is_set() and time.monotonic() < deadline:
            msg = _dismiss_error_dialog_if_any(main_hwnd)
            if msg is not None:
                result.append(msg)
                return
            time.sleep(0.1)

    watcher = threading.Thread(target=_poll, daemon=True)
    watcher.start()
    try:
        yield result
    finally:
        stop_event.set()
        watcher.join(timeout=2.0)


def read_from_radio(
    main_hwnd: int, timeout: float = 90.0, progress: Callable[[str], None] | None = None
) -> None:
    """Drives the toolbar's own "Read" button through both of its own resulting dialogs -
    "Communication Port" (clicks OK on whatever port is already pre-selected) then the "Read"
    progress dialog (polls until its own OK button becomes enabled at 100%, then clicks it) -
    the exact sequence used live to recover this application after a crash earlier in this
    project's own development (see the module docstring). Raises HyteraAutomationError if the
    toolbar's own "Read" button, or either dialog, isn't found within `timeout` seconds - most
    likely because no radio is actually connected, or a dialog needs a different port than
    whatever was already pre-selected (this function never touches the port ComboBox itself,
    only clicks OK on whatever the app already had chosen)."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    toolbar = win.child_window(class_name="ToolbarWindow32")
    read_index = None
    for i in range(toolbar.button_count()):
        if toolbar.button(i).text() == "Read":
            read_index = i
            break
    if read_index is None:
        raise HyteraAutomationError("Read button not found in the toolbar.")
    if progress:
        progress("Reading codeplug from the radio ...")
    toolbar.press_button(read_index)

    deadline = time.monotonic() + 10.0
    port_dialog = None
    while port_dialog is None and time.monotonic() < deadline:
        port_dialog = _find_owned_dialog(main_hwnd)
        if port_dialog is None:
            time.sleep(0.2)
    if port_dialog is None:
        raise HyteraAutomationError('"Communication Port" dialog not found.')
    _click_dialog_button(port_dialog, "OK")

    deadline = time.monotonic() + timeout
    read_dialog = None
    while read_dialog is None and time.monotonic() < deadline:
        read_dialog = _find_owned_dialog(main_hwnd, exclude=port_dialog)
        if read_dialog is None:
            time.sleep(0.2)
    if read_dialog is None:
        raise HyteraAutomationError('Read progress dialog ("Read") not found.')

    while time.monotonic() < deadline:
        # CPS shows a SEPARATE "CPS" success alert ("Read successfully!") once the read
        # actually finishes - CONFIRMED LIVE, the hard way: it is owned by the "Read"
        # DIALOG ITSELF (GW_OWNER == read_dialog), NOT by main_hwnd. An earlier version of
        # this fix only ever checked for a dialog owned by main_hwnd (exclude=read_dialog)
        # and consequently never found this alert at all in a real run - it sat there
        # unaddressed while this loop kept re-checking read_dialog's own (permanently
        # disabled at 100%, confirmed live) OK button and eventually declared premature
        # "success" the moment read_dialog itself happened to close for an unrelated
        # reason, leaving has_codeplug_loaded() still reporting an empty tree afterward.
        # Checked against BOTH main_hwnd (in case some other CPS build owns it there
        # instead) and read_dialog (the confirmed-live case) every iteration, since a
        # second alert can appear after the first is dismissed (also confirmed live).
        if (
            _dismiss_error_dialog_if_any(main_hwnd, exclude=read_dialog) is not None
            or _dismiss_error_dialog_if_any(read_dialog) is not None
        ):
            time.sleep(0.3)
            continue
        if not win32gui.IsWindow(read_dialog):
            # Dismissing the alert above closed the "Read" dialog right along with it -
            # confirmed live: that's the NORMAL case, not just a fallback - the "Read"
            # dialog's own OK/Cancel never actually become enabled at all here, ever.
            break
        ok_hwnd = None
        for hwnd in _child_windows(read_dialog):
            if win32gui.GetClassName(hwnd) == "Button" and win32gui.GetWindowText(hwnd) == "OK":
                ok_hwnd = hwnd
                break
        if ok_hwnd is not None and win32gui.IsWindowEnabled(ok_hwnd):
            # Kept as a fallback for a CPS build/flow where this dialog's own OK genuinely
            # does become clickable (the ORIGINAL, pre-fix behavior this whole function
            # was written around) - never actually observed to fire during the live
            # session that found the bug above, but harmless to keep trying.
            win32gui.SendMessage(ok_hwnd, BM_CLICK, 0, 0)
        time.sleep(0.3)
    else:
        raise HyteraAutomationError("Reading from the radio timed out.")

    # The visible dialogs are gone, but confirmed live that alone isn't a reliable enough
    # signal on its own to report success: CPS's own internal tree-rebuild can lag a
    # moment behind its dialogs actually closing (the same class of asynchronous-reload
    # lag _navigate_to_channel_resilient()'s own docstring already documents for a CSV
    # import) - wait for has_codeplug_loaded() to actually agree before returning, rather
    # than trusting "the popups are gone" alone the way an earlier version of this fix did.
    tree_deadline = time.monotonic() + 10.0
    while time.monotonic() < tree_deadline:
        if has_codeplug_loaded(main_hwnd):
            if progress:
                progress("Reading from the radio finished.")
            return
        time.sleep(0.3)
    raise HyteraAutomationError(
        "Reading from the radio: CPS reported success, but the navigation tree stayed empty."
    )


def _child_windows(hwnd: int) -> list[int]:
    """Direct children only (not recursive) - win32gui.EnumChildWindows() is otherwise
    recursive by default, which is what makes _find_content_dialog()/_find_nav_bar() need to
    scope every further lookup to a specific child dialog rather than the whole top-level
    window (see the module docstring's own note on parked, inactive sibling pages)."""
    children: list[int] = []
    win32gui.EnumChildWindows(hwnd, lambda h, _: children.append(h), None)
    direct = [h for h in children if win32gui.GetParent(h) == hwnd]
    return direct


def _find_content_dialog(main_hwnd: int, title: str, timeout: float = 5.0) -> int:
    """The "#32770" descendant dialog whose own window text is `title` (e.g. "Digital
    Channel") - hosts every field's own Static label and Edit/ComboBox/Button control for
    whichever record is currently open. Searched at any depth (_find_descendants_by_class()),
    not main_hwnd's own direct children - see that helper's own docstring. Polls briefly since
    the dialog only exists once a record editor is actually open (right after a double-click),
    not instantly."""
    deadline = time.monotonic() + timeout
    while True:
        for hwnd in _find_descendants_by_class(main_hwnd, "#32770"):
            if win32gui.GetWindowText(hwnd) == title:
                return hwnd
        if time.monotonic() >= deadline:
            raise HyteraAutomationError(
                f"No open \"{title}\" record editor found - double-click a channel in the "
                "tree first (see open_first_channel())."
            )
        time.sleep(0.2)


def _navigate_to_channel_resilient(
    main_hwnd: int, model_name: str, category: str, index: int, parent: str = "Channel",
    attempts: int = 15, settle: float = 1.0,
) -> str:
    """navigate_to_channel() with a retry-and-wait-longer fallback if the double-click
    didn't actually open anything - CONFIRMED LIVE: the very first navigation
    _sync_channel_category() does right after sync_contacts_via_import() returns can land
    on a tree CPS hasn't actually finished rebuilding yet - that function's own docstring
    already notes CPS "briefly still holds its own file handle open... for a moment" after
    its own "Import successfully" dialog's OK click already returned control to this
    process, i.e. the import's own internal reload runs a little asynchronously past that
    point. A double-click that lands during that window silently opens nothing (confirmed
    live: the CPS title bar stayed a bare "Customer Programming Software", no
    "[<channel>]" suffix).

    CRITICAL bug in an earlier version of this function, also confirmed live (the hard
    way - the exact failure this function exists to prevent still reproduced with it in
    place): navigate_to_channel() ITSELF never raises in that silent-failure case - it just
    returns the tree node's own text as if the click had worked, with nothing to catch.
    Retrying only on navigate_to_channel() raising an exception therefore never actually
    retried anything; the real, later failure (some other call assuming a channel editor is
    already open, e.g. read_fields(), raising the confusing "Record navigation bar not
    found - is a channel editor open?") still went straight through uncaught. Fixed by
    verifying with _find_nav_bar() itself after every attempt - the same check that error
    message's own raiser does - and retrying the WHOLE navigate-then-verify cycle, not just
    the click, whenever that verification fails.

    Contact/Channel XLS imports rebuild the tree asynchronously after their success dialog
    has already closed. Three increasingly delayed attempts (the old default) were still too
    short in a real 58-contact import and escaped as "Record navigation bar not found".
    Poll for up to roughly 15 seconds instead, at a fixed cadence, and verify BOTH the
    requested content dialog and its navigation bar: an unrelated editor left open from a
    previous category must not count as a successful navigation."""
    last_error: Exception | None = None
    for _attempt in range(1, attempts + 1):
        try:
            name = navigate_to_channel(main_hwnd, model_name, category, index, parent)
            content_hwnd = _find_content_dialog(main_hwnd, category, timeout=0.2)
            _find_nav_bar(main_hwnd, content_hwnd)
            return name
        except Exception as exc:
            # Not narrowed to HyteraAutomationError - confirmed live that a still-settling
            # window-activation state right after a ComboBoxEx32 dropdown interaction
            # elsewhere (see _set_comboex_by_text()'s own docstring) can make pywinauto's own
            # top_window() resolution briefly latch onto an unrelated, invisible popup,
            # raising its own ElementNotFoundError/TimeoutError instead - a transient
            # condition exactly like the ones this function already retries, not a real,
            # permanent failure worth ending the whole run over on the very first hit.
            last_error = exc
            time.sleep(settle)
    assert last_error is not None
    raise last_error


def _find_nav_bar(main_hwnd: int, content_hwnd: int | None = None) -> int:
    """The OTHER "#32770" descendant (empty title, visible) holding Close/Print/Help/record-
    index/First/Previous/Next/Last/Add/Delete - identified by NOT having the content dialog's
    own title. Searched at any depth, same as _find_content_dialog().

    CONFIRMED LIVE, a real bug: a STALE nav bar from a previously-visited, now-inactive category
    (e.g. Rx Group List, parked per the module docstring's own "hidden/inactive sibling pages"
    note) can sit alongside the CURRENT category's own nav bar, both empty-titled and both
    win32gui.IsWindowVisible() == True - this function's old, only behavior ("the first one
    EnumChildWindows happens to return") could silently return the WRONG one. Concretely: Roam
    List Phase 1 (sync_roam_list_aliases(), running right after Rx Group List sync) clicked
    Delete with no error shown, but the Roam List's own record count never changed - direct
    live win32gui inspection showed it was actually clicking the stale Rx Group List nav bar's
    own Delete button instead, several categories away.

    `content_hwnd` (the caller's own just-found content dialog for the category actually being
    worked on) first disambiguates via exact GetParent(), then by the nearest non-main common
    ancestor for Zone's deeper sibling-container layout. An unrelated stale pair from another
    category is more distant or meets only at the main window. Falls back to the old "first
    visible, empty-titled dialog" behavior only when `content_hwnd` isn't given."""
    candidates = [
        hwnd
        for hwnd in _find_descendants_by_class(main_hwnd, "#32770")
        if win32gui.GetWindowText(hwnd) == "" and win32gui.IsWindowVisible(hwnd)
    ]
    if not candidates:
        raise HyteraAutomationError("Record navigation bar not found - is a channel editor open?")
    if content_hwnd is None:
        return candidates[0]
    parent = win32gui.GetParent(content_hwnd)
    matching = [hwnd for hwnd in candidates if win32gui.GetParent(hwnd) == parent]
    if len(matching) == 1:
        return matching[0]

    # Zone can nest its content and nav dialogs below separate sibling containers of the same
    # active page. Pick the candidate with the nearest non-main common ancestor; stale category
    # pages meet only at the main window (or at a more distant container).
    def ancestor_distances(hwnd: int) -> dict[int, int]:
        result: dict[int, int] = {}
        distance = 0
        current = hwnd
        while current and current != main_hwnd:
            current = win32gui.GetParent(current)
            distance += 1
            if current and current != main_hwnd:
                result[current] = distance
        return result

    content_ancestors = ancestor_distances(content_hwnd)
    scored: list[tuple[int, int]] = []
    for candidate in candidates:
        candidate_ancestors = ancestor_distances(candidate)
        common = set(content_ancestors) & set(candidate_ancestors)
        if common:
            score = min(content_ancestors[ancestor] + candidate_ancestors[ancestor] for ancestor in common)
            scored.append((score, candidate))
    if not scored:
        raise HyteraAutomationError(
            "Record navigation bar not found for the currently open record editor (only "
            "stale sibling nav bars from other categories are visible) - is a channel editor "
            "open?"
        )
    scored.sort()
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        raise HyteraAutomationError(
            "Record navigation bar is ambiguous for the currently open record editor "
            "(multiple equally close visible bars)."
        )
    return scored[0][1]


def _rect(hwnd: int) -> tuple[int, int, int, int]:
    return win32gui.GetWindowRect(hwnd)


def _find_value_control(content_hwnd: int, label_text: str, *, min_x: int | None = None, max_x: int | None = None) -> int:
    """Finds `label_text`'s own Static control among content_hwnd's direct children, then the
    nearest Edit/ComboBox/ComboBoxEx32/Button to its right in the same Y band - see the
    module docstring's own verified-live coordinate-space note. Raises HyteraAutomationError
    (not a silent None) if either the label or a plausible value control can't be found -
    this project's own convention is to refuse rather than silently skip a field that should
    have been set (see AGENTS.md's "never silently trim/skip" precedent elsewhere).

    `min_x`/`max_x` (both None by default) disambiguate a label that appears MORE THAN ONCE on
    the same form - confirmed live on Analog Channel specifically, whose own "CTCSS"/"CDCSS"
    labels each appear twice (once under the Rx group, once under Tx) with no other way to
    tell them apart by text alone. Only a label candidate whose own left edge (in this app's
    internal coordinate space) falls within [min_x, max_x] is considered - the Rx group's own
    labels sit around x=273, Tx's around x=762 (see set_analog_channel_fields()'s own
    _RX_MAX_X/_TX_MIN_X constants), confirmed live and stable across every field pair checked
    this way.

    Prefers a VISIBLE label match over an invisible one when both exist - see
    _find_row_value_controls()'s own docstring for why: a currently-inactive sibling section's
    controls (a PD755's much larger "Accessories" page can have several, alongside GPS - not
    something a PD985's own simpler page ever exercises) stay "parked" at a fixed corner
    position rather than being absent, so an UNqualified (no min_x/max_x) label search could
    otherwise silently anchor on a parked, wrong-section duplicate instead of the real, active
    one. No effect on a page where the label is genuinely unique, or where min_x/max_x already
    disambiguates it - a strict refinement of "the first candidate that reaches here", not a
    behavior change for either of those already-working cases."""
    children = _child_windows(content_hwnd)
    label_candidates = []
    for hwnd in children:
        if win32gui.GetClassName(hwnd) != "Static" or win32gui.GetWindowText(hwnd) != label_text:
            continue
        label_x = _rect(hwnd)[0]
        if min_x is not None and label_x < min_x:
            continue
        if max_x is not None and label_x > max_x:
            continue
        label_candidates.append(hwnd)
    visible_label_candidates = [h for h in label_candidates if win32gui.IsWindowVisible(h)]
    label_hwnd = (visible_label_candidates or label_candidates)[0] if label_candidates else None
    if label_hwnd is None:
        raise HyteraAutomationError(f"Field label {label_text!r} not found on the current form.")

    lx1, ly1, lx2, ly2 = _rect(label_hwnd)
    label_mid_y = (ly1 + ly2) / 2

    # Tracks the best (nearest) candidate overall AND the best VISIBLE one separately - the
    # visible one wins if any exists (same parked-sibling-section reasoning as the label
    # search above), falling back to the overall best only if literally nothing in the row
    # is visible, so a page that never had this ambiguity keeps its exact previous behavior.
    best_hwnd = None
    best_dx = None
    best_visible_hwnd = None
    best_visible_dx = None
    for hwnd in children:
        if hwnd == label_hwnd:
            continue
        cls = win32gui.GetClassName(hwnd)
        if cls not in ("Edit", "ComboBox", "ComboBoxEx32", "Button"):
            continue
        vx1, vy1, vx2, vy2 = _rect(hwnd)
        value_mid_y = (vy1 + vy2) / 2
        # Same row (generous tolerance - labels/controls aren't pixel-aligned) and strictly
        # to the right of the label's own right edge.
        if abs(value_mid_y - label_mid_y) > 15 or vx1 < lx2:
            continue
        dx = vx1 - lx2
        if best_dx is None or dx < best_dx:
            best_dx, best_hwnd = dx, hwnd
        if win32gui.IsWindowVisible(hwnd) and (best_visible_dx is None or dx < best_visible_dx):
            best_visible_dx, best_visible_hwnd = dx, hwnd
    best_hwnd = best_visible_hwnd or best_hwnd
    if best_hwnd is None:
        raise HyteraAutomationError(f"No value control found to the right of field {label_text!r}.")
    return best_hwnd


def _navigate_to_settings_page(
    main_hwnd: int, model_name: str, tree_path: list[str], page_title: str,
    attempts: int = 10, settle: float = 0.5,
) -> int:
    """Open a non-record settings page whose edits commit when another tree page opens.

    Rejects any stray error dialog owned by main_hwnd BEFORE each attempt - confirmed live:
    a validation dialog left open by an earlier step (e.g. set_radio_identity()'s own Radio ID
    write, or its own re-validation firing again on THIS navigation's focus-loss) makes
    Application(...).top_window() pick up that dialog itself as the "top window" instead of
    the real main frame (both are class "#32770", both can be titled "CPS"), so the very next
    child_window(class_name="SysTreeView32") lookup fails with a confusing, unrelated-looking
    ElementNotFoundError ("SysTreeView32 ... parent: 'CPS' #32770") - exactly the class of
    cascading failure _dismiss_error_dialog_if_any()'s own docstring already warns a leftover
    dialog causes elsewhere in this module. The dialog is dismissed, but its message must be
    raised rather than silently discarded: settings validation runs on focus loss, so the tree
    click itself can be the operation that rejects the preceding field write."""
    last_error: Exception | None = None
    for _attempt in range(attempts):
        validation_error = _dismiss_error_dialog_if_any(main_hwnd)
        if validation_error is not None:
            raise _SettingsValidationError(f"Hytera CPS rejected the setting value: {validation_error}")
        try:
            app = Application(backend="win32").connect(handle=main_hwnd)
            win = app.window(handle=main_hwnd)
            win.set_focus()
            win.child_window(class_name="SysTreeView32").get_item(
                [model_name, *tree_path]
            ).click_input(double=True)
            validation_error = _dismiss_error_dialog_if_any(main_hwnd)
            if validation_error is not None:
                raise _SettingsValidationError(f"Hytera CPS rejected the setting value: {validation_error}")
            return _find_content_dialog(main_hwnd, page_title, timeout=0.2)
        except Exception as exc:
            if isinstance(exc, _SettingsValidationError):
                raise
            last_error = exc
            time.sleep(settle)
    raise HyteraAutomationError(
        f"CPS page {' > '.join(tree_path)!r} could not be opened: {last_error}"
    )


HYTERA_RADIO_ALIAS_MAX_LENGTH = 16


def set_radio_identity(main_hwnd: int, model_name: str, radio_id: str, radio_alias: str) -> None:
    """Set both identity pages and force each edit to commit by navigating to the other page.

    Both tree paths and field labels are confirmed from real PD755 CPS screenshots; notably,
    the ID label includes the otherwise easy-to-miss literal ``[Digital]`` suffix.

    CONFIRMED LIVE: "Radio Alias" caps at HYTERA_RADIO_ALIAS_MAX_LENGTH (16) characters, same
    as Channel Alias/Contact Alias (see HYTERA_CONTACT_ALIAS_MAX_LENGTH's own docstring) - hit
    live after renaming a device_id long enough that codeplug.Codeplug.name
    (f"{callsign}-{device_id}", this function's own `radio_alias`) passed 16 characters.
    cpgen._check_device_limits() now also catches this early, as a pre-generation error via
    HyteraModel.radio_alias_max_length - this is a second, defensive check at the point of the
    actual live write, for a codeplug directory generated before that check existed."""
    if len(radio_alias) > HYTERA_RADIO_ALIAS_MAX_LENGTH:
        raise HyteraAutomationError(
            f"Radio Alias {radio_alias!r} has {len(radio_alias)} characters, Hytera CPS allows "
            f"at most {HYTERA_RADIO_ALIAS_MAX_LENGTH}. Fix: shorten 'device_id' in the config "
            "('<callsign>-<device_id>' forms the Radio Alias)."
        )
    basic_path = ["Conventional", "Digital Common", "Basic"]
    setting_path = ["Common", "Setting"]
    radio_id_label = "Radio ID [Digital]"

    setting: int | None = None
    last_id_error: HyteraAutomationError | None = None
    for attempt in range(1, _MAX_COMMIT_ATTEMPTS + 1):
        basic = _navigate_to_settings_page(main_hwnd, model_name, basic_path, "Basic")
        radio_id_ctrl = _find_value_control(basic, radio_id_label)
        if _get_control_text(radio_id_ctrl).strip() == str(radio_id):
            setting = _navigate_to_settings_page(main_hwnd, model_name, setting_path, "Setting")
            break
        _set_edit_text(basic, radio_id_ctrl, str(radio_id))
        try:
            # CPS validates this field only when focus leaves the Basic page.
            setting = _navigate_to_settings_page(main_hwnd, model_name, setting_path, "Setting")
            break
        except HyteraAutomationError as exc:
            last_id_error = exc
            if attempt == _MAX_COMMIT_ATTEMPTS:
                raise HyteraAutomationError(
                    f"Hytera CPS rejected Radio ID {radio_id!r} after {_MAX_COMMIT_ATTEMPTS} "
                    f"write/validation attempts: {exc}"
                ) from exc
            time.sleep(0.3)
    if setting is None:
        assert last_id_error is not None
        raise last_id_error

    radio_alias_ctrl = _find_value_control(setting, "Radio Alias")
    if _get_control_text(radio_alias_ctrl) != radio_alias:
        _set_edit_text(setting, radio_alias_ctrl, radio_alias)
        error = _dismiss_error_dialog_if_any(main_hwnd)
        if error is not None:
            raise HyteraAutomationError(f"Hytera CPS rejected Radio Alias {radio_alias!r}: {error}")

    basic = _navigate_to_settings_page(main_hwnd, model_name, basic_path, "Basic")
    radio_id_ctrl = _find_value_control(basic, radio_id_label)
    actual_id = ""
    for _attempt in range(10):
        actual_id = _get_control_text(radio_id_ctrl).strip()
        if actual_id:
            break
        time.sleep(0.1)
    setting = _navigate_to_settings_page(main_hwnd, model_name, setting_path, "Setting")
    actual_alias = _get_control_text(_find_value_control(setting, "Radio Alias"))
    if actual_id != str(radio_id) or actual_alias != radio_alias:
        raise HyteraAutomationError(
            "Radio identity did not read back correctly after writing: "
            f"Radio ID actual={actual_id!r}, expected={str(radio_id)!r}; "
            f"Radio Alias actual={actual_alias!r}, expected={radio_alias!r}."
        )


EM_GETMODIFY = 0x00B8
EM_SETMODIFY = 0x00B9
CBN_SELCHANGE = 1


def _get_control_text(hwnd: int) -> str:
    """A control's own current text, via WM_GETTEXTLENGTH + WM_GETTEXT with a real buffer -
    deliberately NOT win32gui.GetWindowText(), which was confirmed live to unreliably return
    an empty string for a cross-process Edit control's own text even when WM_GETTEXTLENGTH
    correctly reports its real length (a genuine pywin32 cross-process quirk, not specific to
    this app) - this exact pattern is what record_count_text() already used correctly before
    this helper existed to share it."""
    length = win32gui.SendMessage(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = win32gui.PyMakeBuffer(2 * (length + 1))
    win32gui.SendMessage(hwnd, WM_GETTEXT, length + 1, buf)
    return bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00")


def _get_checkbox_checked(hwnd: int) -> bool:
    return win32gui.SendMessage(hwnd, BM_GETCHECK, 0, 0) == BST_CHECKED


def _get_combo_text(hwnd: int) -> str:
    """A ComboBox/ComboBoxEx32's own currently SELECTED item text, via CB_GETCURSEL +
    CB_GETLBTEXT - NOT _get_control_text() (WM_GETTEXT-based), which was confirmed live to NOT
    reflect a ComboBoxEx32's own current selection at all (returned "" even right after a real,
    confirmed-live-successful selection - see _set_comboex_by_text()'s own docstring for the
    matching write-side quirk on the very same control type; verified independently via
    CB_GETCURSEL/CB_GETLBTEXT that the real selection WAS there the whole time). CB_GETCURSEL/
    CB_GETLBTEXT are standard, universally-supported combo messages that work correctly for a
    plain ComboBox too, so this is safe to use for any combo field, not just Tx Contact Name.
    Returns "" if nothing is currently selected (CB_GETCURSEL's own CB_ERR, -1)."""
    index = win32gui.SendMessage(hwnd, CB_GETCURSEL, 0, 0)
    if ctypes.c_int32(index).value < 0:
        return ""
    length = win32gui.SendMessage(hwnd, CB_GETLBTEXTLEN, index, 0)
    buf = win32gui.PyMakeBuffer(2 * (length + 1))
    win32gui.SendMessage(hwnd, CB_GETLBTEXT, index, buf)
    return bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00")


def _get_combo_or_control_text(hwnd: int) -> str:
    """Falls back for editable Hytera combos that expose text but no selected-list index."""
    return _get_combo_text(hwnd) or _get_control_text(hwnd)


def _floats_close(a: str, b: str, tol: float = 1e-4) -> bool:
    """Whether two frequency/CTCSS-tone strings represent the same number within `tol` -
    confirmed live that this app always reformats a written frequency to 6 decimal places on
    display regardless of how many the written string had (e.g. writing "445.12500" reads
    back as "445.125000"), so a plain string comparison between a freshly-loaded CSV value
    and a read-back field would spuriously mismatch even when nothing actually needs
    rewriting. Returns False (not an exception) if either string doesn't parse as a float -
    "not equal" is the safe default for a genuinely unexpected value, not a crash."""
    try:
        return abs(float(a) - float(b)) < tol
    except (ValueError, TypeError):
        return False


# A written frequency never reads back bit-exact: this app stores it as a 32-bit float, so
# e.g. "439.05000" comes back as "439.050018" and "431.45000" as "431.449982" (both confirmed
# live on real 70cm channels). That round-trip error grows with the frequency itself
# (~2^-23 relative, i.e. ~30 Hz at 439 MHz, ~150 Hz at 1.2 GHz), so any comparison tighter than
# it can never succeed - an earlier 1e-5 (10 Hz) here made EVERY Analog Channel's own frequency
# re-check fail, rewrite the identical value three times and then report the record as failed
# with Ist/Soll printing two numbers that are the same channel. 1 kHz is comfortably above the
# round-trip error and still far below the tightest channel raster in use (6.25 kHz), so a
# genuinely wrong frequency is still caught.
_FREQUENCY_TOL_MHZ = 1e-3


def _frequencies_match(a: str, b: str) -> bool:
    """Whether two frequency strings (MHz) mean the same channel - _floats_close() at
    _FREQUENCY_TOL_MHZ. Every frequency comparison in this module goes through here, so the
    float32 round-trip above is handled in exactly one place."""
    return _floats_close(a, b, tol=_FREQUENCY_TOL_MHZ)


def _send_message_text(hwnd: int, message: int, wparam: int, text: str) -> int:
    """win32gui.SendMessage() with a string lparam - WM_SETTEXT, CB_SELECTSTRING,
    LB_FINDSTRINGEXACT, or any other message whose lparam is documented as an LPCTSTR.
    pywin32's own stub types SendMessage()'s lparam as ReadableBuffer | float | None, but
    its actual runtime implementation marshals a plain Python str to LPCTSTR for exactly
    these well-documented text-carrying messages - a verified stub gap, not a real type
    error, so this is the one place that narrowly suppresses it rather than every call
    site repeating the same suppression."""
    return win32gui.SendMessage(hwnd, message, wparam, text)  # pyright: ignore[reportArgumentType]


def _focus_control(content_hwnd: int, control_hwnd: int) -> None:
    """Moves keyboard focus to `control_hwnd` via WM_NEXTDLGCTL - the standard MFC/dialog
    technique for programmatically focusing one specific control, used instead of a
    coordinate-based click_input() because this app's own field controls live in an internal
    coordinate space that doesn't reliably match real screen pixels (see the module
    docstring's own coordinate-space note)."""
    win32gui.SendMessage(content_hwnd, win32con.WM_NEXTDLGCTL, control_hwnd, 1)


def _set_edit_text(content_hwnd: int, control_hwnd: int, value: str) -> None:
    """Replaces `control_hwnd`'s own current text with `value` via WM_SETTEXT, then marks the
    control as user-modified via EM_SETMODIFY(TRUE) - confirmed live that plain WM_SETTEXT
    alone, even paired with add_channel()'s/commit_current_channel()'s own commit step, never
    actually gets written back into the record: the field visibly shows the new text right
    after WM_SETTEXT, but silently reverts to its old value the moment you navigate away, as
    if the edit never really happened at all. A real Win32 Edit control normally sets its own
    internal "modified" flag automatically as a side effect of the user actually typing
    (WM_CHAR reaching it) - many apps' own commit-on-navigate logic checks EM_GETMODIFY before
    bothering to read a field back at all, which would explain exactly this symptom, since
    WM_SETTEXT alone never touches that flag. EM_SETMODIFY sets it directly and safely
    (a plain SendMessage to this ONE specific control, no risk of landing anywhere else).

    Real simulated keystrokes (pywinauto.keyboard.send_keys()) were tried here first and
    REMOVED after repeatedly misfiring live: SendInput-injected keyboard input goes to
    whatever window the OS considers the real foreground window at that instant, and a
    background automation process reliably getting Hytera CPS into that state turned out to
    be unreliable (Windows' own foreground-lock protection) - confirmed live, more than once,
    that the injected keystrokes instead reached the app's own global menu accelerator table
    and triggered "Save As" unexpectedly (safely cancelled every time, nothing was ever
    actually saved, but this is exactly the kind of side effect this module's own
    crash-avoidance philosophy exists to avoid). WM_NEXTDLGCTL/WM_SETTEXT/EM_SETMODIFY are all
    plain SendMessage calls targeted at one specific, already-known-valid HWND - they cannot
    land anywhere else the way global keyboard injection can."""
    _focus_control(content_hwnd, control_hwnd)
    _send_message_text(control_hwnd, WM_SETTEXT, 0, value)
    win32gui.SendMessage(control_hwnd, EM_SETMODIFY, 1, 0)


def _set_combo_by_text(content_hwnd: int, control_hwnd: int, value: str) -> None:
    """Selects `value` in a ComboBox by exact (case-insensitive) text match (CB_SELECTSTRING),
    focuses it (_focus_control()), and sends a synthetic CBN_SELCHANGE notification (WM_COMMAND
    to `content_hwnd`, the standard way a ComboBox's own parent dialog finds out its selection
    changed) - the ComboBox equivalent of _set_edit_text()'s own EM_SETMODIFY: CB_SELECTSTRING
    alone changes which item LOOKS selected but doesn't, by itself, notify the parent the way a
    real click/keystroke-driven selection would. Raises HyteraAutomationError if `value` isn't
    one of the combo's own existing items (e.g. a Rx Group List/Contact name that hasn't been
    created in this codeplug yet) rather than silently leaving the field at whatever it was.

    CONFIRMED LIVE, the hard way: comparing the raw win32gui.SendMessage() return value against
    literal -1 NEVER actually detects CB_ERR - pywin32's own generic SendMessage() wrapper
    returns an UNSIGNED 32-bit value (4294967295, not -1) for this message, so `result == -1`
    silently never matched, meaning this function has been swallowing every genuinely failed
    match without ever raising, for as long as it's existed - discovered only because Tx
    Contact Name kept coming out empty/unset with no error anywhere in a real sync run.
    ctypes.c_int32(result).value re-interprets the same 32 bits as signed, matching LRESULT's
    own real, documented signedness, so CB_ERR (-1) actually compares equal to -1 now.

    Delegates to _set_comboex_by_text() for a ComboBoxEx32 control (Tx Contact Name is the only
    one in this module) - confirmed live that CB_SELECTSTRING doesn't work on that control type
    at all (see that function's own docstring)."""
    if win32gui.GetClassName(control_hwnd) == "ComboBoxEx32":
        _set_comboex_by_text(content_hwnd, control_hwnd, value)
        return
    result = _send_message_text(control_hwnd, CB_SELECTSTRING, -1, value)
    if ctypes.c_int32(result).value == -1:  # CB_ERR
        raise HyteraAutomationError(
            f"{value!r} isn't one of this ComboBox's own existing items - it needs to already "
            "exist in the CPS (e.g. under DMR Services > Rx Group List, or DMR Services > "
            "Contact) before a channel can reference it."
        )
    _focus_control(content_hwnd, control_hwnd)
    ctrl_id = win32gui.GetDlgCtrlID(control_hwnd)
    wparam = (CBN_SELCHANGE << 16) | (ctrl_id & 0xFFFF)
    win32gui.SendMessage(content_hwnd, win32con.WM_COMMAND, wparam, control_hwnd)


# Fallback only, and only if the popup itself ever refuses to answer LB_GETITEMHEIGHT:
# confirmed live, real screen pixels, as the vertical spacing between adjacent item centers in
# a ComboBoxEx32's own dropdown list. The real row height is asked of the open popup now
# (_dropdown_row_click_point()), since a hardcoded one silently mis-clicks on any machine whose
# DPI/theme/font makes a row taller or shorter than whatever it was first measured against.
_COMBOEX_DROPDOWN_ROW_HEIGHT = 17
CB_GETDROPPEDSTATE = 0x0157
LB_GETTOPINDEX = 0x018E
LB_SETTOPINDEX = 0x0197
LB_GETITEMHEIGHT = 0x01A1


def _find_dropdown_popup(control_hwnd: int) -> int:
    """The open dropdown's own popup list window for combo `control_hwnd` - a real TOP-LEVEL
    window (class "ComboLBox", desktop-parented, so EnumWindows finds it but EnumChildWindows
    on the combo never would), scoped to the combo's own owning thread so a stray popup from
    some other process can't be picked up by mistake.

    Raises unless there's exactly one - the same refuse-to-click-blind rule the F4 open check
    follows: every ComboLBox this app ever opened stays around HIDDEN after closing (which is
    also why IsWindowVisible() is the filter that matters here), so "none visible" means the
    dropdown isn't really open despite CB_GETDROPPEDSTATE, and "more than one" means some
    earlier interaction left one open."""
    owner_tid = win32process.GetWindowThreadProcessId(control_hwnd)[0]
    found: list[int] = []

    def _enum(hwnd: int, _: None) -> None:
        if not win32gui.IsWindowVisible(hwnd):
            return
        if win32gui.GetClassName(hwnd) != "ComboLBox":
            return
        if win32process.GetWindowThreadProcessId(hwnd)[0] != owner_tid:
            return
        found.append(hwnd)

    win32gui.EnumWindows(_enum, None)
    if len(found) != 1:
        raise HyteraAutomationError(
            f"Expected exactly one open ComboLBox dropdown popup for this combo, found "
            f"{len(found)} - refusing to click blind."
        )
    return found[0]


def _dropdown_row_click_point(popup_hwnd: int, target_index: int) -> tuple[int, int]:
    """Real SCREEN coordinates of item `target_index`'s own row center inside open dropdown
    popup `popup_hwnd`, scrolling the list with LB_SETTOPINDEX first if that item isn't among
    the currently visible rows (a real codeplug's own Rx Group List/Scan List easily has 20-30+
    entries, well past the ~14 rows visible without scrolling).

    Everything here is asked of the popup live rather than assumed: LB_GETITEMHEIGHT for the row
    height, LB_GETTOPINDEX for which item is actually at the top (a dropdown does NOT necessarily
    open with item 0 at the top - it positions itself around whichever item is currently selected,
    a real, live-confirmed source of clicking a completely different, wrong item), and
    LB_GETTOPINDEX AGAIN after scrolling, because LB_SETTOPINDEX clamps at the list's own end and
    silently leaves the target somewhere below the top row whenever it's within the last
    screenful. If the row still doesn't land inside the visible area, this raises rather than
    returning a point that would click a wrong item or fall through onto the form underneath.

    X is a third of the way in from the left edge, deliberately not the middle: it clears both
    the item's own icon on the left and the vertical scroll bar on the right."""
    row_height = win32gui.SendMessage(popup_hwnd, LB_GETITEMHEIGHT, 0, 0) or _COMBOEX_DROPDOWN_ROW_HEIGHT
    client_left, client_top, client_right, client_bottom = win32gui.GetClientRect(popup_hwnd)
    visible_rows = (client_bottom - client_top) // row_height
    top_index = win32gui.SendMessage(popup_hwnd, LB_GETTOPINDEX, 0, 0)
    if not top_index <= target_index < top_index + visible_rows:
        win32gui.SendMessage(popup_hwnd, LB_SETTOPINDEX, target_index, 0)
        time.sleep(0.15)
        top_index = win32gui.SendMessage(popup_hwnd, LB_GETTOPINDEX, 0, 0)
    row = target_index - top_index
    if not 0 <= row < visible_rows:
        raise HyteraAutomationError(
            f"Item {target_index} still isn't among the dropdown's own {visible_rows} visible "
            f"rows after scrolling (top item is {top_index}) - refusing to click blind."
        )
    screen_left, screen_top = win32gui.ClientToScreen(popup_hwnd, (client_left, client_top))
    screen_right, _ = win32gui.ClientToScreen(popup_hwnd, (client_right, client_bottom))
    return (
        screen_left + (screen_right - screen_left) // 3,
        screen_top + row * row_height + row_height // 2,
    )


def _set_comboex_by_text(content_hwnd: int, control_hwnd: int, value: str) -> None:
    """The _set_combo_by_text() equivalent for a ComboBoxEx32 control (Tx Contact Name and Rx
    Group List on the Digital Channel form both use this control type) - CONFIRMED LIVE that
    neither CB_SELECTSTRING nor CB_SETCURSEL
    work on this control type at all: CB_SELECTSTRING (sent to the ComboBoxEx32 wrapper's own
    hwnd, or to its own embedded plain-ComboBox child found via EnumChildWindows - NOT
    CBEM_GETCOMBOCONTROL, which returned a bare 0/unsupported through pywin32's own
    SendMessage() wrapper here) always returned CB_ERR regardless of the target string.
    CB_SETCURSEL by explicit index "succeeded" (returned the index back) but left the
    control's own visible text completely unchanged. Real simulated keyboard type-ahead
    (pywinauto.keyboard.send_keys() while genuinely focused/foreground) was ALSO tried and
    dropped - confirmed live, twice, to land on a wrong, unrelated item (once "ECHO" instead
    of "!Regional", once "!Europe" instead of "!Regional" - i.e. only the first character or
    two actually registered before the control's own incremental-search state seemingly
    reset), even with a `{HOME}` reset and a retry loop.

    The only mechanism confirmed live to work RELIABLY: open the dropdown for real (F4) and
    real-click the target item's own row directly, by SCREEN position, inside the dropdown's
    own popup window - a real, top-level "ComboLBox" listbox owned by the combo's own thread
    (_find_dropdown_popup()), whose GetWindowRect()/ClientToScreen() geometry is in genuine
    screen coordinates (a documented Win32 guarantee, unlike this app's OWN internal coordinate
    space most other forms in this module use - see the module docstring). The target's own
    index comes from a plain CB_GETLBTEXT scan (exact text match, case-sensitive, matching
    _select_listbox_item()'s own convention); the popup itself answers LB_GETITEMHEIGHT/
    LB_GETTOPINDEX/LB_SETTOPINDEX, so _dropdown_row_click_point() can scroll the target into
    view and compute its row center with no assumption at all about where the list opens, which
    item happens to be selected, or how tall a row is.

    A target beyond the first screenful used to be reached by `target_index` {DOWN} keystrokes
    plus {ENTER} instead - REMOVED after a full live run in which that {ENTER} failed to commit
    and close the dropdown for EVERY affected Digital Channel (474+ in a row, all aborted by the
    still-open-dropdown guard below). Screenshot-confirmed during that run: the {DOWN} presses
    landed on exactly the right item and the list highlighted it correctly - only {ENTER} was
    swallowed, so the ONE step that failed is precisely the one a real mouse click on the row
    doesn't need at all. Scrolling with LB_SETTOPINDEX and clicking the row is the same proven
    mechanism the short-list case always used, and now the only one.

    Raises HyteraAutomationError if `value` isn't a real item at all.

    Verifies the result via _get_combo_text() afterward (CB_GETCURSEL/CB_GETLBTEXT - NOT
    _get_control_text()/WM_GETTEXT, which was ALSO confirmed live to not reflect this control's
    own current selection at all, a second, independent quirk of this same control type)."""
    count = win32gui.SendMessage(control_hwnd, CB_GETCOUNT, 0, 0)
    target_index = None
    for i in range(count):
        length = win32gui.SendMessage(control_hwnd, CB_GETLBTEXTLEN, i, 0)
        buf = win32gui.PyMakeBuffer(2 * (length + 1))
        win32gui.SendMessage(control_hwnd, CB_GETLBTEXT, i, buf)
        if bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00") == value:
            target_index = i
            break
    if target_index is None:
        raise HyteraAutomationError(
            f"{value!r} isn't one of this ComboBox's own existing items - it needs to already "
            "exist in the CPS (e.g. under DMR Services > Contact) before a channel can "
            "reference it."
        )

    main_hwnd = win32gui.GetAncestor(content_hwnd, win32con.GA_ROOT)
    _focus_control(content_hwnd, control_hwnd)
    current_tid, target_tid = _attach_foreground(main_hwnd)
    try:
        is_open = False
        open_attempt = 0
        for open_attempt in range(3):
            send_keys("{F4}", pause=0.1)
            time.sleep(0.4)
            is_open = bool(win32gui.SendMessage(control_hwnd, CB_GETDROPPEDSTATE, 0, 0))
            if is_open:
                break
            # F4 can toggle - if it was already open from a stray previous state, this press
            # would have CLOSED it instead of opening it. Confirmed live this whole mechanism
            # is timing-sensitive enough (a click that lands before the dropdown is genuinely
            # open falls through onto whatever real screen position is underneath instead -
            # confirmed live, the hard way, that this can land on and focus a totally
            # unrelated NEIGHBOURING field a couple rows below) that skipping this check and
            # just hoping a fixed sleep was long enough is not good enough to click blind.
            time.sleep(0.2)
        if not is_open:
            raise HyteraAutomationError(
                f"Dropdown for this ComboBoxEx32 never actually opened after {open_attempt + 1} "
                "F4 attempts - refusing to click blind."
            )
        click_x, click_y = _dropdown_row_click_point(_find_dropdown_popup(control_hwnd), target_index)
        _real_click(click_x, click_y, double=False)
        time.sleep(0.2)
        # A still-open ComboLBox popup left behind gets mistaken for the real main window by
        # pywinauto's own top_window() resolution in EVERY later call, corrupting far more than
        # just this one field (confirmed live). Force it shut and fail loudly rather than ever
        # return with it left open.
        if win32gui.SendMessage(control_hwnd, CB_GETDROPPEDSTATE, 0, 0):
            send_keys("{ESC}", pause=0.05)
            time.sleep(0.2)
            raise HyteraAutomationError(
                f"Dropdown for this ComboBoxEx32 did not close after selecting {value!r} - "
                "aborted before it could corrupt later window resolution."
            )
        # The dropdown's own now-hidden ComboLBox popup can still be what Windows itself
        # considers the process's "last active" top-level window for a moment after it
        # closes (confirmed live: pywinauto's own top_window() resolution then latched onto
        # that invisible popup instead of the real main window for the NEXT, unrelated
        # navigation call, which failed looking for a tree control under it). Explicitly
        # re-assert the real main window now, rather than trusting that settles in time on
        # its own before the caller's very next call.
        win32gui.BringWindowToTop(main_hwnd)
        try:
            win32gui.SetForegroundWindow(main_hwnd)
        except Exception:
            pass
        time.sleep(0.2)
    finally:
        _detach_foreground(current_tid, target_tid)

    actual = _get_combo_text(control_hwnd)
    if actual != value:
        raise HyteraAutomationError(
            f"{value!r} isn't one of this ComboBox's own existing items (landed on {actual!r} "
            "instead) - it needs to already exist in the CPS (e.g. under DMR Services > "
            "Contact) before a channel can reference it."
        )


def _set_checkbox(content_hwnd: int, control_hwnd: int, checked: bool) -> None:
    """Sets a checkbox to `checked` via BM_SETCHECK, then sends a synthetic BN_CLICKED
    notification (WM_COMMAND to `content_hwnd`) so the parent dialog is told about the change
    the same way a real click would announce it - same reasoning as _set_edit_text()'s own
    EM_SETMODIFY/_set_combo_by_text()'s own CBN_SELCHANGE. Not currently exercised in practice
    (every HyteraChannelValues built from Channels.csv has rx_only=False - see
    load_channels_from_csv()'s own docstring - and a freshly Added record's own
    factory default is already unchecked)."""
    current = win32gui.SendMessage(control_hwnd, BM_GETCHECK, 0, 0)
    if (current == BST_CHECKED) == checked:
        return
    _focus_control(content_hwnd, control_hwnd)
    win32gui.SendMessage(control_hwnd, BM_SETCHECK, BST_CHECKED if checked else BST_UNCHECKED, 0)
    BN_CLICKED = 0
    ctrl_id = win32gui.GetDlgCtrlID(control_hwnd)
    wparam = (BN_CLICKED << 16) | (ctrl_id & 0xFFFF)
    win32gui.SendMessage(content_hwnd, win32con.WM_COMMAND, wparam, control_hwnd)


def _find_row_value_controls(content_hwnd: int, label_text: str, count: int, *, occurrence: int = 1) -> list[int]:
    """Finds the first `count` Edit/ComboBox/ComboBoxEx32 controls in the SAME row as
    `label_text`'s own Static control, ordered left to right - for a multi-part row sharing
    one leading label (e.g. "Report Interval Time [day] [hour] [minute] [second]", four
    separate Edit-with-spinner controls; or "Radio Control Station IP", four separate octet
    Edits; or "RRS Port"/"Identifier", two controls) where `_find_value_control()`'s own
    single-nearest-control shape can't tell the parts apart, and the short bracketed/repeated
    sub-labels ("[hour]", "Identifier") aren't unique enough on their own to search by text
    (the same short label can appear once per row, several rows down the same page). Anchors
    on `label_text` instead, which only needs to be unique for ITS OWN row. Same row-band
    tolerance as `_find_value_control()`.

    `occurrence` (1-based, default 1) picks which match of `label_text` itself to anchor on
    when the WHOLE PAGE has more than one row sharing that exact label (e.g. "Netmask" under
    both "Radio to PC Network" and "Radio to Radio Network" on the Network page) - matches are
    ordered top to bottom (ascending Y), VISIBLE ones first (see below). Raises
    HyteraAutomationError if the label isn't found (at all, or `occurrence` times), or fewer
    than `count` value controls share its row.

    VISIBLE matches only, unless that yields none at all: confirmed live on a PD755's much
    larger "Accessories" page (GPIO Pins/Multi-PTT Buttons/Telemetry-style "Periodical
    Report"/Ignition Sense/... alongside GPS, none of which exist on a PD985's own simpler
    Accessories page - see module docstring on why a PD985-only assumption bit here) that
    "Report Interval Time [day]" is NOT unique to the GPS section at all - a "Periodical
    Report"/"Smart Battery Report" telemetry section elsewhere on the SAME page reuses the
    exact same label text for its own, unrelated day/hour/minute/second fields. Every
    currently-inactive sibling section's own controls stay "parked" at the exact same corner
    position (258, 123) - see the module docstring's own note - which, being a very SMALL Y
    value, sorts BEFORE any real, further-down-the-page active row, so the previous plain
    ascending-Y sort could silently anchor on a parked, wrong-section copy instead of the real
    one (observed live as "Nur 0 Wertefelder ... gefunden" - the parked copy's own value
    controls are ALSO parked at that same corner, well outside this row-band/x-position check
    once real coordinates are involved). Filtering to win32gui.IsWindowVisible() first, same
    as _navigate_to_channel_resilient()'s own established "only a visible empty-titled
    control counts" precedent, resolves this without weakening anything: a page that never
    had this ambiguity in the first place only ever produced visible matches anyway."""
    children = _child_windows(content_hwnd)
    all_label_matches = [
        h for h in children if win32gui.GetClassName(h) == "Static" and win32gui.GetWindowText(h) == label_text
    ]
    visible_label_matches = [h for h in all_label_matches if win32gui.IsWindowVisible(h)]
    label_matches = sorted(visible_label_matches or all_label_matches, key=lambda h: _rect(h)[1])
    if len(label_matches) < occurrence:
        raise HyteraAutomationError(
            f"Field label {label_text!r} found {len(label_matches)}x on the current form, "
            f"occurrence {occurrence} requested."
        )
    label_hwnd = label_matches[occurrence - 1]
    _, ly1, lx2, ly2 = _rect(label_hwnd)
    label_mid_y = (ly1 + ly2) / 2
    # Same "prefer visible, fall back to all if none" symmetry as the label search above -
    # a page that never had a parked duplicate in the first place only ever produced visible
    # candidates anyway, so this changes nothing there.
    candidates: list[tuple[int, int]] = []
    visible_candidates: list[tuple[int, int]] = []
    for hwnd in children:
        if hwnd == label_hwnd:
            continue
        if win32gui.GetClassName(hwnd) not in ("Edit", "ComboBox", "ComboBoxEx32"):
            continue
        vx1, vy1, vx2, vy2 = _rect(hwnd)
        if abs(((vy1 + vy2) / 2) - label_mid_y) > 15 or vx1 < lx2:
            continue
        candidates.append((vx1, hwnd))
        if win32gui.IsWindowVisible(hwnd):
            visible_candidates.append((vx1, hwnd))
    candidates = visible_candidates or candidates
    candidates.sort(key=lambda pair: pair[0])
    if len(candidates) < count:
        # Kept as a defensive diagnostic (this is what actually revealed the visibility-
        # filtering gap fixed above, live, on a PD755) even though the visible-match
        # preference should make this unreachable for the known "duplicate label across an
        # active and a parked sibling section" cause now - includes invisible controls too
        # (unlike the `candidates` search above) so any FUTURE mismatch still surfaces every
        # class name/text/coordinate available to fix it from, in one round trip.
        same_row_any = [
            (win32gui.GetClassName(h), win32gui.GetWindowText(h), _rect(h), win32gui.IsWindowVisible(h))
            for h in children
            if h != label_hwnd and abs(((_rect(h)[1] + _rect(h)[3]) / 2) - label_mid_y) <= 15
        ]
        raise HyteraAutomationError(
            f"Only {len(candidates)} value fields found in the same row as {label_text!r}, {count} expected. "
            f"All controls in this row (class, text, rect, visible): {same_row_any!r}"
        )
    return [hwnd for _, hwnd in candidates[:count]]


def _set_static_field(content_hwnd: int, label: str, target: bool | str) -> None:
    """Sets one labeled field on a non-record settings page (Accessories/Network - see
    set_general_accessories_settings()/set_general_network_settings()) to `target`, detecting
    the control's own class to decide how: a checkbox (Button, `target` a bool), a combo
    (ComboBox/ComboBoxEx32, `target` an existing item's exact text), or a plain Edit (anything
    else, `target` compared/written as its str() form - covers both free text and a numeric
    spinner's own Edit half). Skips the write entirely when the current value already
    matches, same "don't touch what's already correct" reasoning as every other field-setter
    in this module."""
    ctrl = _find_value_control(content_hwnd, label)
    cls = win32gui.GetClassName(ctrl)
    if cls == "Button":
        if _get_checkbox_checked(ctrl) != bool(target):
            _set_checkbox(content_hwnd, ctrl, bool(target))
    elif cls in ("ComboBox", "ComboBoxEx32"):
        if _get_combo_text(ctrl) != target:
            _set_combo_by_text(content_hwnd, ctrl, str(target))
    else:
        if _get_control_text(ctrl) != str(target):
            _set_edit_text(content_hwnd, ctrl, str(target))


def _set_row_fields(
    content_hwnd: int, label_text: str, targets: tuple[str, ...], *, occurrence: int = 1
) -> None:
    """_set_static_field()'s counterpart for a _find_row_value_controls() row - writes each of
    `targets` into its own positional Edit, skipping any that's already correct. `occurrence`
    is passed straight through - see _find_row_value_controls()'s own docstring."""
    controls = _find_row_value_controls(content_hwnd, label_text, len(targets), occurrence=occurrence)
    for ctrl, target in zip(controls, targets):
        if _get_control_text(ctrl) != target:
            _set_edit_text(content_hwnd, ctrl, target)


# --- Conventional > General Setting > Accessories/Network: GPS/RRS position reporting -------
#
# Explicitly requested, every target value below CONFIRMED LIVE via real screenshots of an
# already-configured PD755 (not derived from any cpgen config concept - fixed, identical for
# every codeplug this module writes, same "no per-codeplug concept, just the one value every
# real GPS/RRS-enabled radio needs" reasoning as DIGITAL_CHANNEL_SLOT_OPERATION etc.). "PC IP"
# and "Control Center IP" are deliberately never written - both rendered visually distinct
# from every real editable field around them in the same screenshots (no digit-group box
# styling), consistent with being read-only/auto-derived display fields, not real settings -
# NOT independently confirmed live one way or the other, since neither could be tested by
# attempting a write without risking a rejected/no-op edit derailing everything after it.
GPS_ACCESSORIES_FIELDS: dict[str, bool | str] = {
    "GPS": True,
    "GPS Data Compression": False,
    "Speed Unit": "Km/h",
    "GPS Update Time [s]": "5",
    "GPS Display Unit": "ddd.mm.ss",
    # GPS Trigger group - explicitly NOT "Button" (the physical GPS-request button), the
    # other four trigger conditions all on.
    "Button": False,
    "Power On": True,
    "Power Off": True,
    "Time": True,
    "Distance": True,
    "Relationship Between Time and Distance": "Time Or Distance",
    "Report Start Time": False,
    "Report Stop Time": False,
    "Report Interval Distance[m]": "100",
}
# Four-part [day]/[hour]/[minute]/[second] row - see _set_row_fields()'s own docstring on why
# this can't be a plain GPS_ACCESSORIES_FIELDS entry (the bracketed sub-labels repeat once per
# row, not unique enough to find directly). "The Longest Report Time" is the same shape but
# deliberately not set at all - explicitly requested: it's greyed out (only editable while
# Report Start/Stop Time is enabled, both explicitly off above) on the operator's own real
# device, so left completely untouched instead - see set_general_accessories_settings().
GPS_REPORT_INTERVAL_TIME = ("0", "0", "5", "0")  # 5 minutes

# Explicitly requested to be the ONLY field this module ever touches on the Network page -
# "In dieser Maske ausschließlich die Control Center ID setzen, alles andere so lassen wie es
# ist": every IP/netmask/subnet/port/identifier/checkbox field on that page is real per-radio
# network configuration (confirmed live: "Radio IP"/"Control Center IP" differ from one real
# device's own screenshot to another), not something this project's own generic GPS/RRS
# automation should ever overwrite. An earlier version of this module also tried to set
# "Radio Control Station IP" and friends as four-part dotted-octet rows the same way
# "Report Interval Time" works on the Accessories page - that failed live ("Nur 0 Wertefelder
# ... gefunden") before ever reaching the real reason it should never have tried in the first
# place.
NETWORK_SETTINGS_FIELDS: dict[str, bool | str] = {
    "Control Center ID": "262999",
}


# --- Conventional > General Setting > Menu: enable every Menu item -------------------------
#
# Explicitly requested: enable every checkbox on this page except "Rent" (e.g. "Rent A
# Channel"). The exact checkbox SET is genuinely device-model-specific (the operator's own
# direct observation, comparing more than one real Hytera model) - there is no fixed per-model
# list to hardcode here, unlike every other page this module automates. Some checkboxes start
# disabled (greyed out) until a PARENT checkbox is checked first.
#
# CONFIRMED LIVE, the hard way: "Menu" is its OWN tree item, a SIBLING of "One Touch Call /
# Menu" (a completely different page - a One-Touch-Call/numeric-keypad speed-dial grid, not a
# checkbox list at all), not a combined page as this module's own first guess assumed. A real
# PD985 run first tried tree path ["Conventional", "General Setting", "One Touch Call / Menu"]
# and failed outright ("No open 'Menu' record editor found") - double-clicking that tree item
# opens the speed-dial grid, whose own tab title is literally "One Touch Call / Menu", not
# "Menu", so no dialog titled "Menu" was ever going to appear from it. Fixed to the real
# sibling tree item text, "Menu", confirmed present (and visually distinct from "One Touch
# Call / Menu") in a real PD985 tree screenshot.
_MENU_CHECKBOX_STYLE_MASK = 0x0F
# BS_CHECKBOX, BS_AUTOCHECKBOX, BS_3STATE, BS_AUTO3STATE - real checkbox styles, excluding
# BS_PUSHBUTTON (0x00) and BS_RADIOBUTTON/BS_AUTORADIOBUTTON (0x04/0x09), so a real push
# button elsewhere on the page (this page might not have one, but others do - see "&Add") is
# never mistaken for a Menu item.
_MENU_CHECKBOX_STYLES = {0x02, 0x03, 0x05, 0x06}
_MENU_EXCLUDE_PATTERN = "rent"
_MENU_MAX_PASSES = 10


def _menu_checkboxes(content_hwnd: int) -> list[int]:
    """Every real checkbox (not push button) directly on `content_hwnd` - Hytera's own "One
    Touch Call/Menu" page lists each menu item as its own standalone checkbox carrying its own
    caption, unlike every other field this module automates (which pairs a separate Static
    label with an adjacent value control - see the module docstring). Filtered by the
    control's own BS_CHECKBOX/BS_AUTOCHECKBOX/BS_3STATE/BS_AUTO3STATE style bits, not class
    "Button" alone (a plain push button is also class "Button")."""
    result = []
    for hwnd in _child_windows(content_hwnd):
        if win32gui.GetClassName(hwnd) != "Button":
            continue
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        if (style & _MENU_CHECKBOX_STYLE_MASK) in _MENU_CHECKBOX_STYLES:
            result.append(hwnd)
    return result


def set_general_menu_settings(main_hwnd: int, model_name: str) -> tuple[int, int]:
    """Enables every checkbox on Conventional > General Setting > Menu EXCEPT any whose own
    caption contains "Rent" (case-insensitive - e.g. "Rent A Channel") - see this section's
    own header comment for why the checkbox set is discovered live (_menu_checkboxes())
    instead of any hardcoded per-model list, and for why the tree path targets the standalone
    "Menu" item rather than the similarly-named sibling "One Touch Call / Menu".

    A checkbox that starts disabled (greyed out, a parent item not checked yet) is skipped
    THIS pass and revisited on the next one - the whole scan-and-check pass repeats up to
    _MENU_MAX_PASSES times, stopping early once a full pass makes no further change, since
    checking a parent can only newly enable children starting the NEXT pass (IsWindowEnabled()
    reflects the state at read time, not predicted future state).

    Returns (checked_count, still_disabled_count) - the second only ever reflects checkboxes
    that stayed disabled through every single pass (parent chains that never got fully
    activated, or "Rent" itself gating something - nothing this function could do anything
    about) - not a failure by itself. A checkbox that IS enabled but still unchecked after the
    last pass raises HyteraAutomationError instead, since that's an actual, actionable
    problem (e.g. a click that silently didn't register)."""
    content_hwnd = _navigate_to_settings_page(
        main_hwnd, model_name, ["Conventional", "General Setting", "Menu"], "Menu"
    )
    checked_count = 0
    for _pass_index in range(_MENU_MAX_PASSES):
        changed = False
        for hwnd in _menu_checkboxes(content_hwnd):
            if not win32gui.IsWindowEnabled(hwnd):
                continue
            caption = win32gui.GetWindowText(hwnd)
            if _MENU_EXCLUDE_PATTERN in caption.casefold():
                continue
            if not _get_checkbox_checked(hwnd):
                _set_checkbox(content_hwnd, hwnd, True)
                checked_count += 1
                changed = True
        if not changed:
            break
    still_disabled = 0
    unexpected: list[str] = []
    for hwnd in _menu_checkboxes(content_hwnd):
        caption = win32gui.GetWindowText(hwnd)
        if _MENU_EXCLUDE_PATTERN in caption.casefold():
            continue
        if not win32gui.IsWindowEnabled(hwnd):
            still_disabled += 1
            continue
        if not _get_checkbox_checked(hwnd):
            unexpected.append(caption)
    if unexpected:
        raise HyteraAutomationError(
            "These menu items stayed disabled despite an attempt to enable them: " + ", ".join(unexpected)
        )
    return checked_count, still_disabled


def set_general_accessories_settings(main_hwnd: int, model_name: str) -> None:
    """Sets Conventional > General Setting > Accessories' own GPS/RRS position-reporting
    fields to GPS_ACCESSORIES_FIELDS/GPS_REPORT_INTERVAL_TIME - see their own module-level
    docstring/comments for where these fixed values come from, and for why "The Longest
    Report Time" is deliberately never touched. Same
    "navigate to a static settings page, read/compare/write each field, don't touch what's
    already correct" shape as set_radio_identity()."""
    content_hwnd = _navigate_to_settings_page(
        main_hwnd, model_name, ["Conventional", "General Setting", "Accessories"], "Accessories"
    )
    for label, target in GPS_ACCESSORIES_FIELDS.items():
        _set_static_field(content_hwnd, label, target)
    _set_row_fields(content_hwnd, "Report Interval Time [day]", GPS_REPORT_INTERVAL_TIME)
    # "The Longest Report Time" is greyed out (only editable while Report Start/Stop Time is
    # enabled, both explicitly off - see GPS_ACCESSORIES_FIELDS) - explicitly left untouched,
    # not just skipped as "not confirmed yet": a disabled row's own real label text couldn't
    # even be confirmed live before this was dropped, so a leftover call here would only ever
    # have raised or, worse, silently done nothing useful.


def set_general_network_settings(main_hwnd: int, model_name: str, control_center_id: int | None = None) -> None:
    """Sets Conventional > General Setting > Network's own "Control Center ID" (see
    NETWORK_SETTINGS_FIELDS' own comment for why that's the ONLY field this touches) - the
    RRS & GPS position-report target ID, plain numeric, not a Contact-linked combo (confirmed
    live: it's a plain Edit, so 262999 does NOT also need to exist as a real Contact).
    `control_center_id`: the codeplug's "APRS-Talkgroups" setting (read_aprs_control_center_id());
    None keeps NETWORK_SETTINGS_FIELDS' 262999."""
    content_hwnd = _navigate_to_settings_page(
        main_hwnd, model_name, ["Conventional", "General Setting", "Network"], "Network"
    )
    fields = dict(NETWORK_SETTINGS_FIELDS)
    if control_center_id is not None:
        fields["Control Center ID"] = str(control_center_id)
    for label, target in fields.items():
        _set_static_field(content_hwnd, label, target)


def read_aprs_control_center_id(codeplug_dir: Path) -> int | None:
    """hytera.APRS_SETTINGS_FILE's ID, or None when the codeplug has no APRS talkgroup
    (file absent) or the file is unreadable."""
    from hytera import APRS_SETTINGS_FILE

    try:
        lines = (codeplug_dir / APRS_SETTINGS_FILE).read_text(encoding="utf-8").split()
        return int(lines[1]) if len(lines) >= 2 and lines[0] == "control_center_id" else None
    except (OSError, ValueError):
        return None


# Digital Channel's own field-label text, verified live against a real open record (see the
# module docstring) - values are the exact Static text _find_value_control() searches for.
DIGITAL_CHANNEL_LABELS = {
    "name": "Channel Alias",
    "color_code": "Color Code",
    "rx_frequency": "Receive Frequency [MHz]",
    "tx_frequency": "Transmit Frequency [MHz]",
    "power_level": "Power Level",
    "rx_only": "Rx Only",
    "rx_group_list": "Rx Group List",
    "tx_contact_name": "Tx Contact Name",
    "roam_list": "Scan List/Roam List",  # confirmed live - see HyteraChannelValues.roam_list
    "auto_start_roam": "Auto Start Roam",  # confirmed live - see HyteraChannelValues.auto_start_roam
    "slot_operation": "Slot Operation",
    "pseudo_trunk_designated_tx": "Pseudo Trunk Designated TX",
    "ip_multi_site_connect": "IP Multi-site Connect",
    "location_info_revert_channel": "Location Info Revert Channel",
    "rrs_revert_channel": "RRS Revert Channel",
}

# Fixed values every digital channel this module generates gets for 2 fields cpgen has no
# per-channel config concept for at all - standard BrandMeister/IPSC2-style multi-site DMR
# repeater-link configuration, explicitly requested rather than left at a freshly-Added
# record's own factory default (confirmed live: a fresh record leaves "Pseudo Trunk Designated
# TX" at "None" - not correct for how this project's own generated channels are meant to
# operate on a real multi-site BrandMeister network. "Slot Operation" already read "Pseudo
# Trunk" on the real, already-configured channel this was checked against, confirming that's
# the right real ComboBox item text either way).
DIGITAL_CHANNEL_SLOT_OPERATION = "Pseudo Trunk"
DIGITAL_CHANNEL_PSEUDO_TRUNK_DESIGNATED_TX = "Slot 2"
# "IP Multi-site Connect" is deliberately NOT a fixed value like the two above - explicitly
# requested: it must track whether this SPECIFIC channel is actually a roaming-zone member
# (see load_channels_from_csv()'s own roam_list_by_channel handling), same as roam_list/
# auto_start_roam. A channel with no roam_list has no real multi-site/roaming need at all;
# forcing it on unconditionally (this constant's own previous value, always True) left a real
# codeplug with IP Multi-site Connect checked on every channel even after every roaming zone
# was removed from the config entirely - explicitly reported as wrong ("im Fall, dass keine
# Roamingzone im cpgen selektiert ist ... IP Multisite connect aus").

# GPS/RRS position-reporting support - explicitly requested, confirmed live via a real
# screenshot of an already-configured Digital Channel record. Every digital channel this
# module generates is a candidate GPS/RRS revert channel (a channel CPS may briefly switch to
# in order to actually transmit a queued location/RRS report) - "Selected" is the only real
# value confirmed against that live record.
DIGITAL_CHANNEL_LOCATION_INFO_REVERT_CHANNEL = "Selected"
DIGITAL_CHANNEL_RRS_REVERT_CHANNEL = "Selected"

# Analog Channel's own field-label text, verified live against a real open record (see
# set_analog_channel_fields()'s own docstring) - "CTCSS" appears TWICE on the real form (once
# under the Rx group, once under Tx), so these two entries are always looked up with an
# explicit min_x/max_x via _find_value_control() rather than by text alone; every other entry
# here is unique on the form and needs no such disambiguation.
ANALOG_CHANNEL_LABELS = {
    "name": "Channel Alias",
    "rx_frequency": "Receive Frequency [MHz]",
    "tx_frequency": "Transmit Frequency [MHz]",
    "power_level": "Power Level",
    "rx_only": "Rx Only",
    "rx_ctcss_type": "Rx CTCSS/CDCSS Type",
    "rx_ctcss_tone": "CTCSS",
    "tx_ctcss_type": "Tx CTCSS/CDCSS Type",
    "tx_ctcss_tone": "CTCSS",
    "scan_list": "Scan List",
}

# The real, confirmed-live X-coordinate split (in this app's own internal coordinate space -
# see the module docstring) between the Rx group's own controls (labels/values starting
# around x=273) and the Tx group's (starting around x=762) on the Analog Channel form - used
# by set_analog_channel_fields() to disambiguate "CTCSS"/"CDCSS", which appear once in each
# group with identical label text.
_ANALOG_RX_MAX_X = 700
_ANALOG_TX_MIN_X = 700


def _channel_category_tree_node(win, model_name: str, category: str, parent: str = "Channel"):
    """`category`'s own tree item ("Digital Channel"/"Analog Channel" under "Channel", or "Rx
    Group List" under "DMR Services" - see the module docstring; `parent` selects which),
    as a pywinauto _treeview_element - shared by every function below that needs to reach it
    (its children, for open_first_channel(), or the node itself, for its right-click context
    menu in add_channel())."""
    tree = win.child_window(class_name="SysTreeView32")
    return tree.get_item([model_name, "Conventional", parent, category])


def channel_names(main_hwnd: int, model_name: str, category: str, parent: str = "Channel") -> list[str]:
    """Every current `category` tree child's own label, in order - read-only (a plain
    TreeItem.text() call per child, no click/selection), used by clear_and_fill_from_csv() to
    know how many existing channels there already are before deciding how many to overwrite/
    add/delete."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    return [child.text() for child in node.children()]


def navigate_to_channel(main_hwnd: int, model_name: str, category: str, index: int, parent: str = "Channel") -> str:
    """Double-clicks `category`'s own `index`-th (0-based) tree child to open its record
    editor - the same real tree-double-click commit mechanism open_first_channel()/
    commit_current_channel() rely on, so this ALSO commits whatever record was open before.
    Returns that channel's own tree label. Raises HyteraAutomationError if `index` is out of
    range.

    Uses `app.window(handle=main_hwnd)` rather than the more common `app.top_window()` -
    confirmed live that this specific call runs often enough right after a ComboBoxEx32
    dropdown interaction elsewhere (_set_comboex_by_text()'s own scroll path, used by digital
    channel service-field correction, right before the next channel's own navigation) that
    top_window()'s own "guess the active window" heuristic can latch onto that dropdown's own
    still-registered-as-recently-active (though already invisible) popup instead of the real
    main window - `main_hwnd` is already known for certain here, so there's no need to guess."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.window(handle=main_hwnd)
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    children = node.children()
    if index >= len(children):
        raise HyteraAutomationError(f"No channel at position {index} (only {len(children)} exist).")
    target = children[index]
    name = target.text()
    target.click_input(double=True)
    return name


def open_first_channel(main_hwnd: int, model_name: str, category: str, parent: str = "Channel") -> str | None:
    """Double-clicks the FIRST channel under "<model_name> > Conventional > <parent> >
    <category>" to open its record editor - returns that channel's own tree label, or None if
    the category has no channels at all yet (nothing to open). Every subsequent
    delete/navigate call in this module operates on whichever record editor is currently
    open, exactly like a human using First/Previous/Next/Last/Delete would."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    children = node.children()
    if not children:
        return None
    first = children[0]
    name = first.text()
    first.click_input(double=True)
    return name


def navigate_to_last_channel(main_hwnd: int, model_name: str, category: str, parent: str = "Channel") -> str | None:
    """Double-clicks `category`'s own LAST tree child - used by delete_last_channels() to
    trim the tail of the list. Returns its own tree label, or None if the category is
    empty."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    children = node.children()
    if not children:
        return None
    last = children[-1]
    name = last.text()
    last.click_input(double=True)
    return name


def delete_last_channels(
    main_hwnd: int, model_name: str, category: str, count: int, parent: str = "Channel"
) -> int:
    """Deletes the LAST `count` channels in `category` (by tree order), working from the end
    backward (deleting a channel never shifts anything before it) - used by
    clear_and_fill_from_csv() to trim the tail of the list after overwriting every channel it
    actually has new data for, rather than clearing everything and rebuilding from scratch
    (see that function's own docstring). Same defensive "stop rather than try to delete the
    very last remaining record" check as clear_all_channels() - callers only ever ask for
    `count` strictly less than the category's own current total, so this should never
    actually trigger here, but stays defensive regardless since Hytera CPS itself refuses
    that specific delete anyway (see clear_all_channels()'s own docstring). Returns how many
    were actually deleted."""
    deleted = 0
    for _ in range(count):
        names = channel_names(main_hwnd, model_name, category, parent)
        if not names:
            return deleted
        _navigate_to_channel_resilient(main_hwnd, model_name, category, len(names) - 1, parent)
        if record_total(main_hwnd, category) <= 1:
            return deleted
        delete_current_channel(main_hwnd, category)
        deleted += 1
        time.sleep(0.2)
    return deleted


def commit_current_channel(main_hwnd: int, model_name: str, category: str, parent: str = "Channel") -> None:
    """Commits whatever `category` record is CURRENTLY open by double-clicking away to the
    category's own first channel - confirmed live, by the operator's own manual testing of
    this app, that a value written into an open record's fields only actually saves once you
    navigate away via a genuine tree double-click (or add_channel()'s own right-click "Add",
    which the operator also confirmed commits the record it's leaving). Nav-bar First/
    Previous/Next/Last clicking does NOT commit an edit this way (confirmed live earlier in
    this module's own development: the tree's own display name stayed at its old placeholder
    value even after clicking through every nav-bar button), and neither does the nav-bar's
    own "Close" button (also confirmed live - it exits the category view entirely instead of
    committing in place).

    Every channel filled by clear_and_fill_from_csv() except the very last one of each
    category already gets committed for free by the NEXT channel's own add_channel() call -
    this is only needed once per category, right after its last one, to commit that final
    record too. A no-op if the category is empty (nothing open, nothing to commit)."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    children = node.children()
    if not children:
        return
    children[0].click_input(double=True)


def _nav_button(main_hwnd: int, index: int, category_title: str | None = None) -> int:
    """The nav bar's own Nth button HWND in left-to-right order - see the module docstring's
    own verified index map: 0=First, 1=Previous, 2=Next, 3=Last, 4=Add ("+"), 5=Delete ("X").

    `category_title` (the currently-open content dialog's own exact title, e.g. "Digital
    Channel"/"Zone"/"Roam List") should be passed whenever the caller knows it - looked up via
    _find_content_dialog() and threaded into _find_nav_bar() to disambiguate the correct nav
    bar from a stale, still-visible sibling left over from a previously-visited category (see
    _find_nav_bar()'s own docstring for the real bug this fixes). None falls back to the old,
    ambiguous "first visible nav bar" behavior."""
    content_hwnd = _find_content_dialog(main_hwnd, category_title, timeout=1.0) if category_title else None
    nav_hwnd = _find_nav_bar(main_hwnd, content_hwnd)
    buttons = sorted(
        (h for h in _child_windows(nav_hwnd) if win32gui.GetClassName(h) == "Button" and win32gui.GetWindowText(h) == ""),
        key=lambda h: _rect(h)[0],
    )
    if index >= len(buttons):
        raise HyteraAutomationError(f"Expected at least {index + 1} unlabeled nav buttons, found {len(buttons)}.")
    return buttons[index]


def _click_nav_button(main_hwnd: int, index: int, category_title: str | None = None) -> None:
    """Clicks the nav bar's own Nth button via a plain BM_CLICK message - confirmed live to
    work reliably where pywinauto's own click_input() on these SAME buttons did NOT: an
    earlier version of this module used click_input() here for the "+" (Add) button, which
    returned without error but silently did nothing (no new record was actually created,
    record count unchanged) - and worse, following that with a WM_SETTEXT wrote a test value
    straight into the still-selected REAL record's own Channel Alias field instead of a new
    one, requiring a live, manual revert. BM_CLICK against the same button HWND, verified
    immediately afterward via record_count_text() (6 -> 7 on Add, 7 -> 6 on Delete), DID work
    for structurally creating/deleting a record - used for Delete/First/Previous/Next/Last
    here. The "+" (Add) button turned out to have a second, separate problem even once
    clicked correctly this way: it never committed a value written into the PREVIOUS record's
    own fields (see add_channel()'s own docstring for the real fix - the tree's own
    right-click "Add", confirmed live by the operator's own manual testing), so add_channel()
    no longer calls this helper at all.

    `category_title` - see _nav_button()'s own docstring; pass it whenever known to avoid a
    stale sibling nav bar's button getting clicked instead of the intended one."""
    win32gui.SendMessage(_nav_button(main_hwnd, index, category_title), BM_CLICK, 0, 0)


def delete_current_channel(main_hwnd: int, category_title: str | None = None) -> None:
    _click_nav_button(main_hwnd, 5, category_title)


def go_to_first_channel(main_hwnd: int, category_title: str | None = None) -> None:
    _click_nav_button(main_hwnd, 0, category_title)


def add_channel(main_hwnd: int, model_name: str, category: str, max_attempts: int = 3, parent: str = "Channel") -> None:
    """Adds a new `category` record via that tree category's own right-click context menu
    ("Add"), NOT the nav-bar's own "+" button this function used before (see BM_CLICK's own
    docstring for why the nav-bar button never worked either). Right-clicks the tree category
    node (real simulated input, same as every other tree interaction in this module - see the
    module docstring on why message-based interaction alone isn't enough for this app), reads
    the resulting native popup context menu via pywinauto's own Menu wrapper
    (top_window().menu() - confirmed live to correctly read a real "#32770"-owned popup, not
    just a menu bar), and clicks whichever item's own text contains "Add" (matches the real,
    confirmed-live "&Add" label regardless of its own mnemonic-ampersand position). Retries up
    to `max_attempts` times if "Add" isn't found in a given attempt's own popup (confirmed
    live: happens occasionally, most likely a timing race between the right-click and the
    popup finishing rendering) - a plain LEFT click on the tree node first dismisses any
    stray/incomplete popup still lingering before retrying, without the raw Escape keypress
    this module's own crash-avoidance notes flag as a plausible crash contributor.

    CRITICAL, CONFIRMED-LIVE FACT clicking "Add" itself does NOT reliably act on: the content
    pane does NOT automatically switch to show the newly created record - reproduced directly
    (3 consecutive add_channel() calls with no set_fields() in between: record_total() went
    19 -> 20 -> 21 -> 22 each time, structurally confirming 3 new records were created, but
    the CURRENTLY OPEN record's own Channel Alias field never changed at all, all 3 times).
    An earlier version of this module assumed Add both committed the previous record AND
    opened the new one - true for the COMMIT half (confirmed separately, live, by the
    operator's own manual testing), but NOT for "opens the new one", at least not reliably
    when something else was already open. Calling set_fields() right after add_channel()
    without accounting for this silently overwrites whatever record WAS already open instead
    of the new blank one, leaving every newly-added record an untouched, empty placeholder
    ("CH A1", "CH A2", ...) - confirmed live exactly this way against a real 19-channel Analog
    Channel sync.

    So after "Add" is clicked, this diffs channel_names() before/after to find the new
    record's own tree position (handles either an append-at-the-end or an insert-at-the-front
    convention, whichever this app actually uses for a given category, without assuming
    either) and explicitly navigate_to_channel()s to it - guaranteeing the new record really
    is the one open by the time this function returns, so a caller's own set_fields() right
    after lands in the right place."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    before_names = [child.text() for child in node.children()]
    last_error = None
    added = False
    for attempt in range(1, max_attempts + 1):
        if attempt > 1:
            node.click_input(button="left")
            time.sleep(0.3)
        node.click_input(button="right")
        time.sleep(0.2)
        popup = app.top_window()
        menu = popup.menu()
        add_item = None
        if menu is not None:
            add_item = next((item for item in menu.items() if "Add" in item.text()), None)
        if add_item is not None:
            add_item.click_input()
            time.sleep(0.3)
            added = True
            break
        last_error = f'Menu item "Add" not found in the context menu of "{category}" (attempt {attempt}/{max_attempts}).'
        time.sleep(0.3)
    if not added:
        raise HyteraAutomationError(last_error)

    after_names = channel_names(main_hwnd, model_name, category, parent)
    if len(after_names) != len(before_names) + 1:
        raise HyteraAutomationError(
            f'"Add" in "{category}" created no new channel (before {len(before_names)}, '
            f"after {len(after_names)})."
        )
    if after_names[1:] == before_names:
        new_index = 0
    elif after_names[:-1] == before_names:
        new_index = len(after_names) - 1
    else:
        new_index = next(
            (i for i in range(len(before_names)) if after_names[i] != before_names[i]),
            len(after_names) - 1,
        )
    # Same silent-double-click-opens-nothing risk as everywhere else in this module - see
    # _navigate_to_channel_resilient()'s own docstring; this function's own contract
    # ("guaranteeing the new record really is the one open") depends on this actually
    # succeeding, not just being attempted once.
    _navigate_to_channel_resilient(main_hwnd, model_name, category, new_index, parent)


def record_count_text(main_hwnd: int, category_title: str | None = None) -> str:
    """The nav bar's own "N of M" Edit control text, e.g. "1 of 6" - used to detect "nothing
    left to delete" (M reaches 0) during clear_all_channels().

    `category_title` - see _nav_button()'s own docstring; pass it whenever known to avoid
    reading a stale sibling nav bar's own count instead of the intended category's."""
    content_hwnd = _find_content_dialog(main_hwnd, category_title, timeout=1.0) if category_title else None
    nav_hwnd = _find_nav_bar(main_hwnd, content_hwnd)
    edits = [h for h in _child_windows(nav_hwnd) if win32gui.GetClassName(h) == "Edit"]
    if not edits:
        raise HyteraAutomationError("Record-count field not found on the nav bar.")
    hwnd = edits[0]
    length = win32gui.SendMessage(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = win32gui.PyMakeBuffer(2 * (length + 1))
    win32gui.SendMessage(hwnd, WM_GETTEXT, length + 1, buf)
    return bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00")


def _parse_record_counter(text: str) -> tuple[int, int]:
    """Keep position and total parsing identical wherever CPS record navigation is checked."""
    try:
        position_text, total_text = text.split(" of ", 1)
        return int(position_text.strip()), int(total_text.strip())
    except (ValueError, IndexError):
        raise HyteraAutomationError(f'Unexpected content in the record counter: {text!r}.') from None


def record_total(main_hwnd: int, category_title: str | None = None) -> int:
    """The "M" in record_count_text()'s own "N of M" - the current category's total record
    count. Raises HyteraAutomationError if that text isn't in the expected shape (should
    never happen against a real, open record editor). `category_title` - see
    record_count_text()'s own docstring."""
    return _parse_record_counter(record_count_text(main_hwnd, category_title))[1]


def clear_all_channels(
    main_hwnd: int, model_name: str, category: str, max_iterations: int = 500, parent: str = "Channel"
) -> int:
    """Repeatedly opens `category`'s own first channel and deletes it until none remain,
    EXCEPT the very last one - confirmed live that Hytera CPS's own Delete button refuses to
    remove a category's last remaining record at all (no error shown, no confirmation dialog
    either - the click simply has no effect, record_count_text() staying exactly what it was
    before). So rather than clicking Delete on it anyway and either looping forever or (as an
    earlier version of this function did) exhausting max_iterations and raising an error,
    this checks record_total() BEFORE each delete and stops as soon as exactly one record is
    left, leaving it in place - see clear_and_fill_from_csv()'s own handling of that leftover
    record (reprogrammed into the first new channel's own values, instead of
    deleted-then-recreated).

    Returns how many were actually deleted (never including that undeletable last one).
    `max_iterations` is a hard safety cap, not a real expected count - guards only against
    record_total()'s own "empty category" detection somehow never triggering, not against the
    now-expected "stopped at 1" case."""
    deleted = 0
    for _ in range(max_iterations):
        name = open_first_channel(main_hwnd, model_name, category, parent)
        if name is None:
            return deleted
        if record_total(main_hwnd, category) <= 1:
            return deleted
        delete_current_channel(main_hwnd, category)
        deleted += 1
        time.sleep(0.2)
    raise HyteraAutomationError(
        f"Deleted {deleted} channels but {max_iterations} iterations still weren't enough - "
        "stopped rather than loop forever; check the CPS window directly."
    )


def set_digital_channel_fields(main_hwnd: int, values: HyteraChannelValues) -> None:
    """Fills the CURRENTLY OPEN digital channel record editor's own fields from `values` - see
    the module docstring's own "Field coverage" note. Call this right after add_channel()
    (which both commits whatever record was open before AND opens the new, blank one's own
    editor), or right after navigating to an existing record to overwrite it. Every field
    setter here (_set_edit_text()/_set_combo_by_text()/_set_checkbox()) sends the underlying
    WM_SETTEXT/CB_SELECTSTRING/BM_SETCHECK PLUS a synthetic "this was really modified"
    notification (EM_SETMODIFY / CBN_SELCHANGE / BN_CLICKED) - see their own docstrings for
    why: confirmed live that the plain message alone changes what's VISIBLE but never actually
    gets committed by this app, even paired with a real commit step (add_channel()'s own
    right-click "Add", or a genuine tree double-click) - this app's own commit-on-navigate
    logic turned out to check each control's own "was this modified" flag first, which only a
    real keystroke (or now, these synthetic notifications) actually sets.

    Immediately checks for (and raises on) Hytera CPS's own "The alias exist!" validation
    error right after writing Channel Alias specifically - confirmed live that two channels
    ending up with the same Channel Alias pops a modal dialog that otherwise silently BLOCKS
    THE WHOLE APP until a human notices and clicks OK, with nothing else in this call chain
    watching for it. Raising immediately here means a caller's own retry loop (see
    clear_and_fill_from_csv()) sees a clean, actionable HyteraAutomationError instead of the
    whole run hanging indefinitely.

    The Channel Alias write itself runs inside _watch_for_alias_error() - see its own docstring
    for why a PLAIN sequential dismiss-after-writing check (which is all this function used to
    do) isn't actually enough: confirmed live that the collision dialog can appear
    SYNCHRONOUSLY, INSIDE the write's own SendMessage() call, before this function's own next
    line of code ever gets a chance to run - a real deadlock a second thread is needed to
    break."""
    content_hwnd = _find_content_dialog(main_hwnd, "Digital Channel")
    labels = DIGITAL_CHANNEL_LABELS

    with _watch_for_alias_error(main_hwnd) as watcher:
        _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["name"]), values.name)
    alias_error = watcher[0] if watcher else _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(
            f"Hytera CPS rejected Channel Alias {values.name!r}: {alias_error}"
        )
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["color_code"]), values.color_code)
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["rx_frequency"]), values.rx_frequency_mhz)
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["tx_frequency"]), values.tx_frequency_mhz)
    _set_combo_by_text(content_hwnd, _find_value_control(content_hwnd, labels["power_level"]), values.power_level)
    _set_checkbox(content_hwnd, _find_value_control(content_hwnd, labels["rx_only"]), values.rx_only)
    if values.rx_group_list is not None:
        _set_combo_by_text(
            content_hwnd, _find_value_control(content_hwnd, labels["rx_group_list"]), values.rx_group_list
        )
    if values.tx_contact_name is not None:
        _set_combo_by_text(
            content_hwnd, _find_value_control(content_hwnd, labels["tx_contact_name"]), values.tx_contact_name
        )
    if values.roam_list is not None:
        # "Auto Start Roam" is greyed out/un-settable until a real Roam List is already chosen
        # (confirmed live) - the combo write above MUST land first, and the checkbox is only
        # ever touched at all when there's a Roam List to enable it for.
        _set_combo_by_text(
            content_hwnd, _find_value_control(content_hwnd, labels["roam_list"]), values.roam_list
        )
        _set_checkbox(
            content_hwnd, _find_value_control(content_hwnd, labels["auto_start_roam"]), values.auto_start_roam
        )
    _set_combo_by_text(
        content_hwnd, _find_value_control(content_hwnd, labels["slot_operation"]), values.slot_operation
    )
    _set_combo_by_text(
        content_hwnd,
        _find_value_control(content_hwnd, labels["pseudo_trunk_designated_tx"]),
        values.pseudo_trunk_designated_tx,
    )
    _set_checkbox(
        content_hwnd, _find_value_control(content_hwnd, labels["ip_multi_site_connect"]), values.ip_multi_site_connect
    )
    _set_combo_by_text(
        content_hwnd,
        _find_value_control(content_hwnd, labels["location_info_revert_channel"]),
        values.location_info_revert_channel,
    )
    _set_combo_by_text(
        content_hwnd, _find_value_control(content_hwnd, labels["rrs_revert_channel"]), values.rrs_revert_channel
    )


def set_analog_channel_fields(main_hwnd: int, values: HyteraAnalogChannelValues) -> None:
    """Fills the CURRENTLY OPEN analog channel record editor's own fields from `values` - the
    Analog Channel counterpart to set_digital_channel_fields(), same write mechanism (see its
    own docstring) and same immediate "The alias exist!" check right after Channel Alias.

    Sets Rx AND Tx CTCSS together from `values.ctcss_tone` (or leaves both "None" if it's
    None) - see HyteraAnalogChannelValues's own docstring for why a single CSV-sourced tone
    value applies to both sides here. Each side's own "Rx/Tx CTCSS/CDCSS Type" combo is set to
    "CTCSS" (or "None") FIRST, before its own tone combo - matching the natural order a human
    operator would use, since the tone combo is a plain sibling field with no confirmed-live
    enable/disable dependency on the Type combo, but setting Type first costs nothing either
    way. The bare "CTCSS" tone label appears TWICE on this form (once per side, identical
    text) - disambiguated via _find_value_control()'s own min_x/max_x, using this module's
    _ANALOG_RX_MAX_X/_ANALOG_TX_MIN_X split (see ANALOG_CHANNEL_LABELS' own docstring).

    `values.scan_list`, when set, is written last into the form's own standalone "Scan List"
    ComboBox via _set_combo_by_text() - see HyteraAnalogChannelValues.scan_list's own
    docstring. No confirmed-live ordering dependency on any other field (unlike Digital's own
    Roam List/IP Multi-site Connect/Auto Start Roam sequencing - see
    correct_digital_channel_service_fields()'s own docstring), so this is simply the last
    write in this function; flag for correction if that assumption turns out wrong."""
    content_hwnd = _find_content_dialog(main_hwnd, "Analog Channel")
    labels = ANALOG_CHANNEL_LABELS

    with _watch_for_alias_error(main_hwnd) as watcher:
        _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["name"]), values.name)
    alias_error = watcher[0] if watcher else _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(
            f"Hytera CPS rejected Channel Alias {values.name!r}: {alias_error}"
        )
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["rx_frequency"]), values.rx_frequency_mhz)
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["tx_frequency"]), values.tx_frequency_mhz)
    _set_combo_by_text(content_hwnd, _find_value_control(content_hwnd, labels["power_level"]), values.power_level)
    _set_checkbox(content_hwnd, _find_value_control(content_hwnd, labels["rx_only"]), values.rx_only)

    rx_type_ctrl = _find_value_control(content_hwnd, labels["rx_ctcss_type"])
    tx_type_ctrl = _find_value_control(content_hwnd, labels["tx_ctcss_type"])
    if values.ctcss_tone is not None:
        _set_combo_by_text(content_hwnd, rx_type_ctrl, "CTCSS")
        _set_combo_by_text(
            content_hwnd,
            _find_value_control(content_hwnd, labels["rx_ctcss_tone"], max_x=_ANALOG_RX_MAX_X),
            values.ctcss_tone,
        )
        _set_combo_by_text(content_hwnd, tx_type_ctrl, "CTCSS")
        _set_combo_by_text(
            content_hwnd,
            _find_value_control(content_hwnd, labels["tx_ctcss_tone"], min_x=_ANALOG_TX_MIN_X),
            values.ctcss_tone,
        )
    else:
        _set_combo_by_text(content_hwnd, rx_type_ctrl, "None")
        _set_combo_by_text(content_hwnd, tx_type_ctrl, "None")

    if values.scan_list is not None:
        _set_combo_by_text(content_hwnd, _find_value_control(content_hwnd, labels["scan_list"]), values.scan_list)


def read_digital_channel_fields(main_hwnd: int) -> HyteraChannelValues:
    """Reads the CURRENTLY OPEN digital channel record's own fields into a HyteraChannelValues
    - the read-side counterpart to set_digital_channel_fields(), used by
    _sync_channel_category() to skip rewriting (and skip the whole verify-and-retry commit
    cycle for) a record that already matches its own sync target - a real, measurable speedup
    once most channels are already correct, the common case for every run after the first.
    rx_group_list/tx_contact_name read back as None when the ComboBox's own current text is
    empty, matching HyteraChannelValues' own "None = unset" convention. tx_contact_name is read
    via _get_combo_text() (CB_GETCURSEL/CB_GETLBTEXT), NOT _get_control_text() - that field's
    own control is a ComboBoxEx32, confirmed live to not reflect its current selection via
    WM_GETTEXT at all (see _set_comboex_by_text()'s own docstring for the matching write-side
    quirk on the same control)."""
    content_hwnd = _find_content_dialog(main_hwnd, "Digital Channel")
    labels = DIGITAL_CHANNEL_LABELS
    rx_group_list = _get_control_text(_find_value_control(content_hwnd, labels["rx_group_list"]))
    tx_contact_name = _get_combo_text(_find_value_control(content_hwnd, labels["tx_contact_name"]))
    # This plain ComboBox has the same read-side behavior now observed live for ComboBoxEx32:
    # WM_GETTEXT returns empty although the UI visibly has the correct selected Roam List.
    # Read the selected item itself, otherwise every successful write is retried and rejected.
    roam_list_text = _get_combo_text(_find_value_control(content_hwnd, labels["roam_list"]))
    roam_list = None if roam_list_text in ("", "None") else roam_list_text
    return HyteraChannelValues(
        name=_get_control_text(_find_value_control(content_hwnd, labels["name"])),
        color_code=_get_combo_or_control_text(_find_value_control(content_hwnd, labels["color_code"])),
        rx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["rx_frequency"])),
        tx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["tx_frequency"])),
        power_level=_get_combo_or_control_text(_find_value_control(content_hwnd, labels["power_level"])),
        rx_only=_get_checkbox_checked(_find_value_control(content_hwnd, labels["rx_only"])),
        rx_group_list=rx_group_list or None,
        tx_contact_name=tx_contact_name or None,
        roam_list=roam_list,
        auto_start_roam=_get_checkbox_checked(_find_value_control(content_hwnd, labels["auto_start_roam"])),
        slot_operation=_get_combo_or_control_text(_find_value_control(content_hwnd, labels["slot_operation"])),
        pseudo_trunk_designated_tx=_get_combo_or_control_text(
            _find_value_control(content_hwnd, labels["pseudo_trunk_designated_tx"])
        ),
        ip_multi_site_connect=_get_checkbox_checked(
            _find_value_control(content_hwnd, labels["ip_multi_site_connect"])
        ),
        # Same colored-circle-icon combo type as Scan List/Roam List above (confirmed live,
        # real screenshot) - read via _get_combo_text() for the same WM_GETTEXT-doesn't-work
        # reason, not _get_combo_or_control_text().
        location_info_revert_channel=_get_combo_text(
            _find_value_control(content_hwnd, labels["location_info_revert_channel"])
        ),
        rrs_revert_channel=_get_combo_text(_find_value_control(content_hwnd, labels["rrs_revert_channel"])),
    )


def digital_channel_matches(current: HyteraChannelValues, target: HyteraChannelValues) -> bool:
    """Whether `current` (read_digital_channel_fields()'s own result) already matches `target`
    closely enough that rewriting it would be a no-op - frequencies compared numerically
    (_frequencies_match(), since this app both reformats a written frequency to 6 decimals on
    display and stores it as a 32-bit float - see that helper's own docstring), everything else
    compared as exact text/bool."""
    return (
        current.name == target.name
        and current.color_code == target.color_code
        and _frequencies_match(current.rx_frequency_mhz, target.rx_frequency_mhz)
        and _frequencies_match(current.tx_frequency_mhz, target.tx_frequency_mhz)
        and current.power_level == target.power_level
        and current.rx_only == target.rx_only
        and current.rx_group_list == target.rx_group_list
        and current.tx_contact_name == target.tx_contact_name
        and current.slot_operation == target.slot_operation
        and current.pseudo_trunk_designated_tx == target.pseudo_trunk_designated_tx
        and current.ip_multi_site_connect == target.ip_multi_site_connect
    )


def read_analog_channel_fields(main_hwnd: int) -> HyteraAnalogChannelValues:
    """Reads the CURRENTLY OPEN analog channel record's own fields into a
    HyteraAnalogChannelValues - the read-side counterpart to set_analog_channel_fields(), same
    "skip an already-correct record" purpose as read_digital_channel_fields(). Reads only the
    Rx-side CTCSS tone (the Tx side is always kept identical by set_analog_channel_fields()
    itself, so reading just one is enough to tell whether a rewrite is needed) - None if the
    Rx CTCSS Type combo currently reads anything other than "CTCSS" (i.e. "None"/CDCSS/CDCSS
    Invert - see ANALOG_CHANNEL_LABELS' own item list), matching
    HyteraAnalogChannelValues.ctcss_tone's own "None = no CTCSS" convention."""
    content_hwnd = _find_content_dialog(main_hwnd, "Analog Channel")
    labels = ANALOG_CHANNEL_LABELS
    rx_ctcss_type = _get_control_text(_find_value_control(content_hwnd, labels["rx_ctcss_type"]))
    ctcss_tone = None
    if rx_ctcss_type == "CTCSS":
        ctcss_tone = _get_control_text(
            _find_value_control(content_hwnd, labels["rx_ctcss_tone"], max_x=_ANALOG_RX_MAX_X)
        )
    # Same colored-circle-icon combo family as Digital's own Scan List/Roam List combo -
    # _get_combo_or_control_text() covers both the "WM_GETTEXT doesn't reflect selection"
    # variant and a plain ComboBox, so this is safe without needing to confirm live which one
    # Analog's own standalone "Scan List" field actually is.
    scan_list_text = _get_combo_or_control_text(_find_value_control(content_hwnd, labels["scan_list"]))
    return HyteraAnalogChannelValues(
        name=_get_control_text(_find_value_control(content_hwnd, labels["name"])),
        rx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["rx_frequency"])),
        tx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["tx_frequency"])),
        power_level=_get_control_text(_find_value_control(content_hwnd, labels["power_level"])),
        ctcss_tone=ctcss_tone,
        rx_only=_get_checkbox_checked(_find_value_control(content_hwnd, labels["rx_only"])),
        scan_list=None if scan_list_text in ("", "None") else scan_list_text,
    )


def analog_channel_matches(current: HyteraAnalogChannelValues, target: HyteraAnalogChannelValues) -> bool:
    """Whether `current` (read_analog_channel_fields()'s own result) already matches `target`
    closely enough that rewriting it would be a no-op - same reasoning as
    digital_channel_matches()."""
    if current.name != target.name or current.power_level != target.power_level or current.rx_only != target.rx_only:
        return False
    if not _frequencies_match(current.rx_frequency_mhz, target.rx_frequency_mhz):
        return False
    if not _frequencies_match(current.tx_frequency_mhz, target.tx_frequency_mhz):
        return False
    if (current.ctcss_tone is None) != (target.ctcss_tone is None):
        return False
    if (
        current.ctcss_tone is not None and target.ctcss_tone is not None
        and not _floats_close(current.ctcss_tone, target.ctcss_tone)
    ):
        return False
    if current.scan_list != target.scan_list:
        return False
    return True


def _parse_channels_csv_rows(
    csv_path: Path, force_rx_only: bool
) -> tuple[list[HyteraChannelValues], list[HyteraAnalogChannelValues]]:
    """Parses one Channels.csv-shaped file (cpsprogrammer.py's CHANNELS_CSV_HEADER schema) into
    (digital, analog) HyteraChannelValues/HyteraAnalogChannelValues - the shared row-reading
    logic behind load_channels_from_csv(), which calls this once for the main Channels.csv
    (`force_rx_only=False`) and once more for the bonus Channels_ListenOnly.csv if present
    (`force_rx_only=True`) - see that function's own docstring for why there are two files at
    all. `force_rx_only` overrides both HyteraChannelValues.rx_only and
    HyteraAnalogChannelValues.rx_only for every row this call reads, rather than being read
    from the row itself - the row's own SOURCE FILE is what conveys listen-only status here
    (see build_channel_rows()'s own `listen_only_only` parameter), not a column value.

    An analog row's own "ctcss" column is "0" (cpsprogrammer.py's own convention for "no
    CTCSS configured" - see build_channel_rows()) or a real tone like "94.8" - mapped to
    HyteraAnalogChannelValues.ctcss_tone as None or that same string respectively, matching
    the CTCSS ComboBox's own real item text exactly (confirmed live: plain "94.8", no unit
    suffix)."""
    contact_aliases = _group_contact_aliases(csv_path.parent)
    digital: list[HyteraChannelValues] = []
    analog: list[HyteraAnalogChannelValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            rx = float(row["qrg"])
            tx = rx + float(row["shift"])
            power_level = "High" if row.get("pwr") == "H" else "Low"
            if row.get("type") == "d":
                # "txcontact2" is "<id>/<name>" (e.g. "8/Regional" - same convention as an
                # RXGroups.csv member, see _split_talkgroup_member()) - the real Tx Contact
                # Name ComboBox must use the canonical imported alias for that numeric ID,
                # including disambiguation when multiple IDs have the same display name.
                raw_tx_contact = row.get("txcontact2") or ""
                tx_contact_name = contact_aliases[_split_talkgroup_member(raw_tx_contact)[0]] if raw_tx_contact else None
                digital.append(
                    HyteraChannelValues(
                        name=decode_channel_text(row["callsign"]),
                        color_code=row.get("cc") or "1",
                        rx_frequency_mhz=f"{rx:.5f}",
                        tx_frequency_mhz=f"{tx:.5f}",
                        power_level=power_level,
                        rx_only=force_rx_only,
                        rx_group_list=row.get("rxgroup2") or None,
                        tx_contact_name=tx_contact_name,
                        roam_list=None,  # filled in by load_channels_from_csv() from RoamList.csv
                        auto_start_roam=False,  # ditto
                        slot_operation=DIGITAL_CHANNEL_SLOT_OPERATION,
                        pseudo_trunk_designated_tx=DIGITAL_CHANNEL_PSEUDO_TRUNK_DESIGNATED_TX,
                        ip_multi_site_connect=False,  # ditto - True only for an actual roam_list member
                        location_info_revert_channel=DIGITAL_CHANNEL_LOCATION_INFO_REVERT_CHANNEL,
                        rrs_revert_channel=DIGITAL_CHANNEL_RRS_REVERT_CHANNEL,
                    )
                )
            elif row.get("type") == "a":
                ctcss_raw = row.get("ctcss") or "0"
                ctcss_frequency = float(ctcss_raw)
                # Older/generated CSVs can put the European tone burst in this column.
                # 1750 Hz is not a continuous squelch tone; never send it to CPS as CTCSS.
                if ctcss_frequency == 1750:
                    warnings.warn(
                        f"{row['callsign']}: a 1750 Hz tone burst is not CTCSS; "
                        "CTCSS stays off. Send the tone burst from the radio when needed.",
                        stacklevel=2,
                    )
                    ctcss_frequency = 0
                ctcss_tone = None if ctcss_frequency <= 0 else f"{ctcss_frequency:.1f}"
                analog.append(
                    HyteraAnalogChannelValues(
                        name=decode_channel_text(row["callsign"]),
                        rx_frequency_mhz=f"{rx:.5f}",
                        tx_frequency_mhz=f"{tx:.5f}",
                        power_level=power_level,
                        ctcss_tone=ctcss_tone,
                        rx_only=force_rx_only,
                    )
                )
    return digital, analog


def load_channels_from_csv(
    codeplug_dir: Path, model_name: str | None = None
) -> tuple[list[HyteraChannelValues], list[HyteraAnalogChannelValues]]:
    """Reads this codeplug's own Channels.csv (cpsprogrammer.py's rendering - Hytera's ONLY
    generated output format, see hytera.py's own module docstring on why this manufacturer has
    no native cpgen-built format of its own), PLUS the bonus Channels_ListenOnly.csv right next
    to it if present, and returns (digital-channel values ready for
    set_digital_channel_fields(), analog-channel values ready for set_analog_channel_fields()) -
    Channels.csv's own rows first, in their own row order, then Channels_ListenOnly.csv's own
    (rx_only=True) rows appended after. Reads the already-generated files rather than
    recomputing from codeplug.channels directly, so this reuses cpsprogrammer.py's own contact/
    rx-group/color-code/name/CTCSS logic verbatim instead of re-deriving it a second time here.

    Channels_ListenOnly.csv exists specifically because cpsprogrammer.py's own main
    Channels.csv EXCLUDES every listen_only channel (SWL/no-DMR-ID/license-free/marine - see
    build_channel_rows()'s own docstring) to stay safe for real CPSProgrammer.exe, which has no
    way to mark a channel receive-only at all. Hytera CPS's own native Import Conventional
    Channel XLS mechanism (see sync_channels_via_import()) DOES have a real "Rx Only" column,
    so this module can safely re-enable these channels through THAT path instead - the bonus
    file is what tells it which channels those are and what their own real frequency/etc. data
    is, since the main Channels.csv never has it at all. Missing entirely (an older codeplug
    generated before this file existed) is treated the same as an empty one - nothing extra to
    add, not an error, unlike a missing main Channels.csv.

    Also resolves each digital channel's own Roam List membership (RoamList.csv -
    _load_roam_list_membership()) and each analog channel's own Scan List membership
    (ScanList.csv - _load_scan_list_membership()) - the clarified end goal being Digital
    Channels get a Roam List, Analog Channels get a Scan List, never the other way around
    (see GeneratedZone.roaming_list_name's own docstring on why the two now render as
    genuinely different names even for the same underlying zone)."""
    csv_path = codeplug_dir / "Channels.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    digital, analog = _parse_channels_csv_rows(csv_path, force_rx_only=False)

    listen_only_csv_path = codeplug_dir / "Channels_ListenOnly.csv"
    if listen_only_csv_path.exists():
        listen_only_digital, listen_only_analog = _parse_channels_csv_rows(listen_only_csv_path, force_rx_only=True)
        digital.extend(listen_only_digital)
        analog.extend(listen_only_analog)

    roam_list_by_channel = _load_roam_list_membership(codeplug_dir, {value.name for value in digital})
    if roam_list_by_channel:
        digital = [
            replace(value, roam_list=roam_list, auto_start_roam=True, ip_multi_site_connect=True)
            if (roam_list := roam_list_by_channel.get(value.name)) is not None
            else value
            for value in digital
        ]
    scan_list_by_channel = _load_scan_list_membership(codeplug_dir, {value.name for value in analog})
    if scan_list_by_channel:
        analog = [
            replace(value, scan_list=scan_list)
            if (scan_list := scan_list_by_channel.get(value.name)) is not None
            else value
            for value in analog
        ]
    if model_name:
        # Apply the model's verified numeric range again at the last possible boundary. This
        # also makes automation safe with an older already-generated directory: one stale or
        # wrongly band-labelled VHF row can otherwise make CPS reject the complete workbook.
        import hytera

        model = hytera.HYTERA_MODELS.get(hytera.resolve_model_name(model_name))
        ranges = model.frequency_ranges_mhz if model is not None else ()
        if ranges:
            def supported(value) -> bool:
                return all(
                    any(low <= float(frequency) <= high for low, high in ranges)
                    for frequency in (value.rx_frequency_mhz, value.tx_frequency_mhz)
                )

            digital = [value for value in digital if supported(value)]
            analog = [value for value in analog if supported(value)]
    return digital, analog


def _load_membership_csv(csv_path: Path, list_column: str, available_channel_names: set[str]) -> dict[str, str]:
    """Maps each channel's own bare Channel Alias to the list name (column `list_column`) it's
    a member of (only ever ONE per channel in practice - a channel realistically belongs to at
    most one roaming-flagged zone, or one selected scan zone), or omits it entirely if it isn't
    in any. A missing `csv_path` (e.g. RoamList.csv for a Hytera codeplug with no roaming-
    flagged zones at all - see cpsprogrammer.build_roam_rows_from_zones()'s own docstring) is
    treated the same as an empty one, not an error - shared by
    _load_roam_list_membership()/_load_scan_list_membership() below.

    The CSV's own member columns hold each channel's on-radio DISPLAY name, not its bare
    Channel Alias (see cpsprogrammer.py's own module docstring) - same "<alias> 2TG<id>"
    convention translated back to a bare alias here as load_zones_from_csv() already does for
    ZoneList.csv, reusing the identical unambiguous-prefix matching."""
    if not csv_path.exists():
        return {}
    membership: dict[str, str] = {}
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter=";"):
            list_name = row.get(list_column, "")
            if not list_name:
                continue
            for key, value in row.items():
                if key == list_column or not value:
                    continue
                if value in available_channel_names:
                    membership[value] = list_name
                    continue
                candidates = [name for name in available_channel_names if value.startswith(name + " ")]
                if len(candidates) == 1:
                    membership[candidates[0]] = list_name
    return membership


def _load_roam_list_membership(codeplug_dir: Path, available_channel_names: set[str]) -> dict[str, str]:
    """Digital channels only - see _load_membership_csv()'s own docstring."""
    return _load_membership_csv(codeplug_dir / "RoamList.csv", "RoamList", available_channel_names)


def _load_scan_list_membership(codeplug_dir: Path, available_channel_names: set[str]) -> dict[str, str]:
    """Analog channels only - the Scan List counterpart to _load_roam_list_membership() (see
    its own docstring) - ScanList.csv is written unconditionally (see
    load_scan_lists_from_csv()'s own docstring), so a missing file here would be a real "not
    generated yet" error rather than "nothing to program"; this is only ever called with
    `codeplug_dir` already confirmed to exist by that same load path, so no separate handling
    is needed here - an empty/header-only file still correctly yields {}."""
    return _load_membership_csv(codeplug_dir / "ScanList.csv", "ScanList", available_channel_names)


def _load_named_channel_list_csv(
    csv_path: Path, list_column: str, available_channel_names: set[str]
) -> list[HyteraZoneValues]:
    """Shared reader for ZoneList.csv/RoamList.csv - both cpsprogrammer.py's own identical
    generic "<ZoneList|RoamList>;Ch1;Ch2;..." shape (see its own module docstring), one row per
    list, `list_column` naming which column holds that row's own list name ("ZoneList" or
    "RoamList" respectively). Drops member references not present in `available_channel_names`
    (matters for a stale pre-fix UHF directory whose CSV still names VHF channels filtered by
    load_channels_from_csv(model_name=...)); a member is CPSProgrammer's own on-radio DISPLAY
    name (the channel alias plus a trailing " 2TG..." receive-group hint - see
    cpsprogrammer.py's own module docstring), translated back to a bare Channel Alias here via
    an unambiguous prefix match, since Hytera's real Zone/Roam editor forms list the bare
    Channel Alias instead. A row left with no surviving member is omitted entirely - CPS
    refuses a useful list with no member and always retains one physical placeholder."""
    entries: list[HyteraZoneValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter=";"):
            name = row.get(list_column, "")
            members = []
            for key, value in row.items():
                if key == list_column or not value:
                    continue
                if value in available_channel_names:
                    members.append(value)
                    continue
                candidates = [name for name in available_channel_names if value.startswith(name + " ")]
                if len(candidates) == 1:
                    members.append(candidates[0])
            if name and members:
                entries.append(HyteraZoneValues(name=name, members=members))
    return entries


def load_zones_from_csv(codeplug_dir: Path, available_channel_names: set[str]) -> list[HyteraZoneValues]:
    """Loads ZoneList.csv via _load_named_channel_list_csv() - always expected to exist (see
    cpsprogrammer.build_files()'s own docstring: ZoneList.csv is written unconditionally,
    unlike RoamList.csv)."""
    csv_path = codeplug_dir / "ZoneList.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    return _load_named_channel_list_csv(csv_path, "ZoneList", available_channel_names)


def load_roam_lists_from_csv(codeplug_dir: Path, available_channel_names: set[str]) -> list[HyteraZoneValues]:
    """Loads RoamList.csv via _load_named_channel_list_csv() - the Roam List counterpart to
    load_zones_from_csv(), same CSV shape and member-name translation
    (cpsprogrammer.build_roam_rows_from_zones() writes it identically to
    cpsprogrammer.build_zone_rows()'s own ZoneList.csv, just filtered to
    zone.roaming_zone-flagged zones). Missing entirely (a codeplug with no roaming-flagged
    zones at all) is treated as "no Roam Lists to program" - unlike ZoneList.csv, RoamList.csv
    is only ever written when the codeplug actually has roaming zones (see
    cpsprogrammer.build_files()'s own docstring), so this is the expected common case, not an
    error."""
    csv_path = codeplug_dir / "RoamList.csv"
    if not csv_path.exists():
        return []
    return _load_named_channel_list_csv(csv_path, "RoamList", available_channel_names)


def load_scan_lists_from_csv(codeplug_dir: Path, available_channel_names: set[str]) -> list[HyteraZoneValues]:
    """Loads ScanList.csv via _load_named_channel_list_csv() - same CSV shape/member-name
    translation as load_zones_from_csv()/load_roam_lists_from_csv()
    (cpsprogrammer.build_scan_rows() writes it via the exact same shared display-name dict as
    ZoneList.csv/RoamList.csv - see cpsprogrammer.py's own module docstring). Unlike
    RoamList.csv, ScanList.csv is written unconditionally (same fixed position as
    ZoneList.csv in cpsprogrammer.build_files()'s own `files` dict, confirmed by reading its
    source - RoamList.csv alone is a separate, conditional assignment), so a missing file
    means this codeplug hasn't been generated yet (same "raise, don't treat as empty" contract
    as load_zones_from_csv()) - an EXISTING file with zero scan lists at all (the codeplug has
    no "scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones" selection - see
    codeplug.Codeplug.generate_zones()'s own docstring) is valid and simply yields no rows."""
    csv_path = codeplug_dir / "ScanList.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    return _load_named_channel_list_csv(csv_path, "ScanList", available_channel_names)


def _zone_tree_node(win, model_name: str):
    return win.child_window(class_name="SysTreeView32").get_item([model_name, "Conventional", "Zone"])


def zone_names(main_hwnd: int, model_name: str) -> list[str]:
    app = Application(backend="win32").connect(handle=main_hwnd)
    node = _zone_tree_node(app.top_window(), model_name)
    return [child.text() for child in node.children()]


def navigate_to_zone(main_hwnd: int, model_name: str, index: int, attempts: int = 15, settle: float = 1.0) -> str:
    """Double-clicks the Zone tree's own child at `index` and waits for its record editor to
    open - retries the WHOLE click-then-verify cycle if a given attempt's double-click landed
    during CPS's own asynchronous post-import tree rebuild and silently opened nothing. Same
    race, same fix as _navigate_to_channel_resilient() already applies for Channel/Contact/Rx
    Group List navigation (see its own docstring) - Zone/Roam List navigation can likewise run
    right after an XLS import (Channel, in Zone's/Roam List Phase 2's own case) whose tree
    rebuild hasn't settled yet, and a real live run hit exactly this as "No open ... record
    editor found" for Roam."""
    last_error: HyteraAutomationError | None = None
    for _attempt in range(1, attempts + 1):
        try:
            app = Application(backend="win32").connect(handle=main_hwnd)
            win = app.top_window()
            win.set_focus()
            children = _zone_tree_node(win, model_name).children()
            if index >= len(children):
                raise HyteraAutomationError(
                    f"No zone at position {index} (only {len(children)} exist)."
                )
            name = children[index].text()
            children[index].click_input(double=True)
            content_hwnd = _find_content_dialog(main_hwnd, "Zone", timeout=0.2)
            _find_nav_bar(main_hwnd, content_hwnd)
            return name
        except HyteraAutomationError as exc:
            last_error = exc
            time.sleep(settle)
    assert last_error is not None
    raise last_error


def _add_zone(main_hwnd: int, model_name: str) -> None:
    """Adds one Zone through the Zone category's real right-click Add command."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _zone_tree_node(win, model_name)
    before = [child.text() for child in node.children()]
    node.click_input(button="right")
    time.sleep(0.25)
    menu = app.top_window().menu()
    item = next((entry for entry in menu.items() if "Add" in entry.text()), None) if menu else None
    if item is None:
        raise HyteraAutomationError('Menu item "Add" not found in the context menu of "Zone".')
    item.click_input()
    time.sleep(0.35)
    after = zone_names(main_hwnd, model_name)
    if len(after) != len(before) + 1:
        raise HyteraAutomationError(f'"Add" in "Zone" created no entry ({len(before)} -> {len(after)}).')
    if after[1:] == before:
        index = 0
    elif after[:-1] == before:
        index = len(after) - 1
    else:
        index = next((i for i, name in enumerate(after) if i >= len(before) or name != before[i]), len(after) - 1)
    navigate_to_zone(main_hwnd, model_name, index)


LVM_GETNEXTITEM = 0x100C  # LVM_FIRST (0x1000) + 12
LVNI_SELECTED = 0x0002


def _selected_listview_name(hwnd: int) -> str | None:
    """Text of the one currently selected row of ListView `hwnd`, or None when nothing is
    selected - LVM_GETNEXTITEM, an index-returning message with no pointer parameter, so it
    works cross-process unmodified, plus _listview_names_resilient() for the text itself.

    The return value is re-read through ctypes.c_int32() for the same reason
    _set_combo_by_text() does: pywin32's own generic SendMessage() wrapper hands back an
    UNSIGNED 32-bit value, so "nothing selected" (-1) arrives as 4294967295 and a plain
    `< 0` test would never fire."""
    index = ctypes.c_int32(win32gui.SendMessage(hwnd, LVM_GETNEXTITEM, -1, LVNI_SELECTED)).value
    if index < 0:
        return None
    names = _listview_names_resilient(hwnd)
    return names[index] if index < len(names) else None


def _zone_listviews(content_hwnd: int) -> tuple[int, int]:
    views = sorted(_find_descendants_by_class(content_hwnd, "SysListView32"), key=lambda hwnd: _rect(hwnd)[0])
    if len(views) != 2:
        raise HyteraAutomationError(f"Expected exactly 2 channel lists in the Zone form, found: {len(views)}.")
    return views[0], views[1]


def set_zone_fields(main_hwnd: int, values: HyteraZoneValues) -> None:
    """Rebuilds the currently open zone through its Alias and Available/Members controls."""
    content = _find_content_dialog(main_hwnd, "Zone")
    alias_ctrl = _find_value_control(content, "Zone Alias")
    # When sync_zones() retains the roster by name, writing that identical name again makes
    # CPS reject the record with "The alias exist!". Only newly-created/renamed records need
    # an Alias write; existing matching records proceed directly to membership reconciliation.
    if _get_control_text(alias_ctrl) != values.name:
        with _watch_for_alias_error(main_hwnd) as alias_errors:
            _set_edit_text(content, alias_ctrl, values.name)
        alias_error = alias_errors[0] if alias_errors else _dismiss_error_dialog_if_any(main_hwnd)
        if alias_error is not None:
            raise HyteraAutomationError(f"Hytera CPS rejected Zone Alias {values.name!r}: {alias_error}")
    available, members = _zone_listviews(content)
    buttons = {
        text: _find_button_by_text(content, text)
        for text in ("&Add >>", "<< &Remove", "&Up", "&Down")
    }
    if any(button is None for button in buttons.values()):
        raise HyteraAutomationError("Add/Remove/Up/Down not all found in the Zone form.")
    app = Application(backend="win32").connect(handle=main_hwnd)

    def names(hwnd: int) -> list[str]:
        # CPS publishes a changed ListView row count before every new row is readable. Zone
        # membership is affected by the same race already observed in Roam List membership.
        return _listview_names_resilient(hwnd)

    def select(hwnd: int, index: int) -> None:
        # LVM_SETITEMSTATE changes the highlight but does not notify this MFC parent; a real
        # row click does, and Add/Remove/Up then act on exactly that selection.
        wrapper = ListViewWrapper(hwnd)
        wrapper.get_item(index).ensure_visible()
        rect = wrapper.get_item_rect(index)
        wrapper.click_input(coords=(rect.left + 10, rect.top + 9))

    target_names = set(values.members)

    def remove_stale(*, keep_one: bool) -> None:
        """Removes every member that isn't in `values.members`. With `keep_one`, stops while
        exactly one member is left - CPS refuses to remove the last member of a Zone, so that
        one is pruned only after the real targets have been added."""
        while True:
            current = names(members)
            stale_index = next(
                (index for index, member in enumerate(current) if member not in target_names), None
            )
            if stale_index is None or (keep_one and len(current) <= 1):
                return
            select(members, stale_index)
            app.window(handle=buttons["<< &Remove"]).click_input()
            time.sleep(0.05)
            action_error = _dismiss_error_dialog_if_any(main_hwnd)
            remove_succeeded, _actual = _wait_for_listview_state(
                members, lambda actual, stale=current[stale_index]: stale not in actual
            )
            if action_error is not None and not (
                remove_succeeded and action_error.strip().casefold() == "the alias exist!"
            ):
                raise HyteraAutomationError(
                    f"Old zone member {current[stale_index]!r} could not be removed: {action_error}"
                )
            if not remove_succeeded:
                raise HyteraAutomationError(
                    f"Old zone member {current[stale_index]!r} could not be removed."
                )

    # Prune BEFORE adding, not after: a zone whose old roster already sits at this model's own
    # per-zone channel limit has no room for a single further Add, and CPS refuses that Add
    # silently - no error dialog, the member just never appears (confirmed live on a 256-member
    # zone, which is exactly max_channels_per_zone). Adding first only ever worked while the
    # old roster happened to be small. One stale member is left in place throughout, because
    # CPS equally refuses to remove the LAST member of a Zone; it's pruned again at the end,
    # once the real targets are in.
    remove_stale(keep_one=True)
    stale_pruned = False
    for member in values.members:
        if member in names(members):
            continue
        members_before = len(names(members))
        add_succeeded = False
        selected_seen: str | None = None
        # Retried as a whole, not just waited on: a single Add attempt was confirmed live to
        # leave the member missing with no CPS error dialog at all, and the click that precedes
        # it is only as good as the row index it was aimed at (see the selection read-back
        # below).
        for _attempt in range(_MAX_COMMIT_ATTEMPTS):
            available_names = names(available)
            if member not in available_names:
                # Available and Members move independently while CPS rebuilds Zone references
                # after Channel import. The channel may have reached Members after the first
                # snapshot and therefore correctly disappeared from Available meanwhile.
                current_members = names(members)
                if member in current_members:
                    add_succeeded = True
                    break
                raise HyteraAutomationError(
                    f"Channel {member!r} is neither in CPS Available nor already in Members; "
                    f"Members={current_members!r}."
                )
            select(available, available_names.index(member))
            # CPS rebuilds the Available list asynchronously, so the row sitting at this index
            # when the snapshot above was taken is not necessarily the row the click just
            # landed on - and Add acts on the real selection, silently adding a DIFFERENT
            # channel while the wanted one never appears. Read the selection back and re-aim
            # rather than pressing Add on an unverified row.
            selected_seen = _selected_listview_name(available)
            if selected_seen != member:
                time.sleep(0.2)
                continue
            app.window(handle=buttons["&Add >>"]).click_input()
            time.sleep(0.05)
            action_error = _dismiss_error_dialog_if_any(main_hwnd)
            add_succeeded, _actual = _wait_for_listview_state(
                members, lambda current, wanted=member: wanted in current
            )
            if action_error is not None and not (
                add_succeeded and action_error.strip().casefold() == "the alias exist!"
            ):
                raise HyteraAutomationError(
                    f"Channel {member!r} could not be added to zone {values.name!r}: {action_error}"
                )
            if add_succeeded:
                break
        if not add_succeeded:
            members_now = len(names(members))
            raise HyteraAutomationError(
                f"Channel {member!r} could not be added to zone {values.name!r} after {_MAX_COMMIT_ATTEMPTS} "
                f"attempts (last selected row: {selected_seen!r}; "
                f"Members {members_before} -> {members_now} entries). If the count stays the same and "
                "CPS shows no error, the zone is at its channel limit - CPS then silently rejects every "
                "further Add (confirmed live on a full 256-channel zone)."
            )
        if not stale_pruned:
            # The zone holds at least two members now, so the single stale one deliberately
            # left in place above can finally go - and it has to go HERE, before the next Add,
            # not at the end: on a zone that was already at the per-zone limit it occupies the
            # very slot the last target member needs.
            remove_stale(keep_one=False)
            stale_pruned = True

    remove_stale(keep_one=False)

    # Add appends. Move every requested member into its exact CSV order using the form's own
    # Up button, so retained default members cannot perturb the order.
    for target_index, member in enumerate(values.members):
        current = names(members)
        current_index = current.index(member)
        while current_index > target_index:
            select(members, current_index)
            app.window(handle=buttons["&Up"]).click_input()
            time.sleep(0.03)
            action_error = _dismiss_error_dialog_if_any(main_hwnd)
            moved, _actual = _wait_for_listview_state(
                members,
                lambda actual, wanted=member, wanted_index=current_index - 1:
                    wanted in actual and actual.index(wanted) == wanted_index,
            )
            if action_error is not None and not (
                moved and action_error.strip().casefold() == "the alias exist!"
            ):
                raise HyteraAutomationError(
                    f"Zone member {member!r} could not be moved up: {action_error}"
                )
            if not moved:
                raise HyteraAutomationError(f"Zone member {member!r} could not be moved up.")
            current_index -= 1
    if names(members) != values.members:
        raise HyteraAutomationError(f"Zone {values.name!r} does not have the expected members after writing.")


def _same_alias_roster(actual: list[str], target: list[str]) -> bool:
    """Tree order is presentation; unique aliases identify CPS list records."""
    return len(actual) == len(target) and len(set(actual)) == len(actual) and set(actual) == set(target)


def sync_zones(main_hwnd: int, model_name: str, values: list[HyteraZoneValues], progress=None) -> tuple[int, int]:
    """Synchronizes zones after their referenced channels already exist.

    If every target Alias already exists exactly once, retain all records regardless of tree
    order and reconcile their members in place. This avoids deleting otherwise-correct zones
    merely because CPS displays them in a different order. A differing Alias roster still
    uses the full replacement path below.
    """
    names = zone_names(main_hwnd, model_name)
    original_count = len(names)
    target_names = [value.name for value in values]
    if _same_alias_roster(names, target_names):
        values_by_name = {value.name: value for value in values}
        for index, name in enumerate(names):
            navigate_to_zone(main_hwnd, model_name, index)
            try:
                set_zone_fields(main_hwnd, values_by_name[name])
            except HyteraAutomationError as exc:
                # In the full post-import run CPS can apply Add successfully but keep the
                # open Members ListView stale beyond the semantic wait. Reopening this same
                # retained record commits/refreshes it; one retry then sees the saved member
                # and performs no duplicate Add. Keep this narrowly scoped to CPS's proven
                # false duplicate-Alias dialog and never retry a different failure blindly.
                if "the alias exist!" not in str(exc).casefold():
                    raise
                navigate_to_zone(main_hwnd, model_name, index)
                set_zone_fields(main_hwnd, values_by_name[name])
            if progress:
                progress(f"Zone {index + 1}/{len(values)} kept, members reconciled: {name}")
        if values:
            navigate_to_zone(main_hwnd, model_name, 0)
        return len(values), 0
    if not names:
        _add_zone(main_hwnd, model_name)
        names = zone_names(main_hwnd, model_name)
    # Unlike Channel/Rx Group List, the Zone editor leaves its nav-bar count Edit blank.
    # The tree children are therefore the authoritative count (confirmed live).
    while len(names) > 1:
        navigate_to_zone(main_hwnd, model_name, len(names) - 1)
        delete_current_channel(main_hwnd, "Zone")
        time.sleep(0.12)
        after = zone_names(main_hwnd, model_name)
        if len(after) != len(names) - 1:
            raise HyteraAutomationError("An old zone could not be deleted.")
        names = after

    if not values:
        return 0, max(0, original_count - len(names))
    navigate_to_zone(main_hwnd, model_name, 0)
    set_zone_fields(main_hwnd, values[0])
    if progress:
        progress(f"Zone 1/{len(values)} programmed: {values[0].name}")
    for index, value in enumerate(values[1:], start=2):
        _add_zone(main_hwnd, model_name)
        set_zone_fields(main_hwnd, value)
        if progress:
            progress(f"Zone {index}/{len(values)} programmed: {value.name}")
    # Opening the first zone commits the final edited record, matching channel/RX-list sync.
    navigate_to_zone(main_hwnd, model_name, 0)
    return len(values), max(0, original_count - 1)


# --- Roam List / Scan List alias automation: identical mechanism to Zone above, different tree
# category --------------------------------------------------------------------------------------
#
# Explicitly requested: "die roamingzonen (im menü unter Roam) wie die normalen zonen
# eintragen" - confirmed live by the project owner that a Roam List is entered through the same
# kind of Alias + Available/Members two-SysListView32 form as a Zone (see set_zone_fields()'s
# own docstring), just under a different tree category. Tree path CONFIRMED LIVE by the project
# owner: "<model> > Conventional > Roam" (a sibling of "Conventional > Zone", not
# "DMR Services", despite Rx Group List/Contact living there instead). The Alias field's own
# real label is "Roam List Alias" (confirmed live via a real screenshot, "ROAM-BT-DL") - NOT
# "Roam Alias", which would have matched this module's own "<tree category name> Alias"
# convention every other category here follows (Zone Alias/Rx Group List Alias/...) but turned
# out wrong for this one.
#
# Scan List Phase 1 (alias-only reconciliation, before Channel import/clicking - see
# sync_scan_list_aliases()'s own docstring) reuses this exact mechanism under its own tree
# category. Tree path CONFIRMED LIVE (via direct win32gui inspection of a real open "Scan
# Simplex" record, after an initial "Scan List" guess by naming analogy with Roam turned out
# wrong and crashed a live run): "Scan" -> content dialog ALSO titled "Scan" (unlike Roam,
# where tree category "Roam" and content dialog "Roam List" differ - Scan behaves like Zone
# instead, tree category and content dialog sharing one name) -> alias field "Scan List
# Alias" (this part's naming-by-analogy guess WAS correct).
# Every alias-only helper below (_list_category_tree_node/_list_category_names/
# _navigate_to_list_record/_add_list_record/_set_list_record_alias/
# _find_list_record_index_by_alias/_list_record_field_aliases[_one]/_reconcile_list_aliases) is
# therefore generic, parametrized by `category`/`content_title`/`alias_label` - per AGENTS.md's
# "never duplicate the same algorithm" rule, rather than a second, independently-drifting copy
# of this same hard-won reliability logic (duplicate-alias collapsing, stale-tree-caption
# workarounds, deferred-validation re-reads, the "CPS always keeps >= 1 record" placeholder-
# rename rule). Every ROAM-specific function below (_roam_tree_node/roam_list_names/
# navigate_to_roam_list/_add_roam_list/_set_roam_list_alias/_find_roam_list_index_by_alias/
# _roam_list_field_aliases[_one]/_reconcile_roam_aliases) is now a thin wrapper passing
# `category="Roam"`, `content_title="Roam List"`, `alias_label="Roam List Alias"` into the
# generic version - same external names/signatures as before this refactor, so every existing
# Roam List Phase 2 call site (sync_roam_lists()/set_roam_list_fields()) keeps working
# unmodified. Phase 2's own membership-reconciliation body (_reconcile_list_membership(), see
# its own docstring) is generalized the exact same way - set_roam_list_fields()/
# set_scan_list_fields() are its own thin, category-specific wrappers.
#
# Every function below is otherwise a direct structural mirror of its Zone counterpart
# (_zone_tree_node/zone_names/navigate_to_zone/_add_zone/_zone_listviews/set_zone_fields/
# sync_zones) - see each one's own docstring for the parts that differ (only the tree category
# name and the Alias field's own label text).


def _list_category_tree_node(win, model_name: str, category: str):
    return win.child_window(class_name="SysTreeView32").get_item([model_name, "Conventional", category])


def _list_category_names(main_hwnd: int, model_name: str, category: str) -> list[str]:
    app = Application(backend="win32").connect(handle=main_hwnd)
    node = _list_category_tree_node(app.window(handle=main_hwnd), model_name, category)
    return [child.text() for child in node.children()]


def _navigate_to_list_record(
    main_hwnd: int, model_name: str, category: str, content_title: str, index: int,
    attempts: int = 15, settle: float = 1.0,
) -> str:
    """Double-clicks `category`'s own tree child at `index` and waits for its record editor to
    open - same resilient retry-the-whole-cycle mechanism as navigate_to_zone() (see its own
    docstring); needed here for the exact same reason - Roam List Phase 2 (sync_roam_lists())
    runs immediately after the Channel XLS import, right in CPS's own asynchronous
    post-import tree-rebuild window.

    A visible content form and navigation bar alone do not prove the double-click selected
    the requested record. CPS can leave the preceding record open after a missed click; the
    alias scan then reads that record twice and reports a false duplicate. Verify the bar's
    current position against the clicked tree index on every attempt. This is shared by all
    Hytera model lines because their CPS record navigation is identical.

    The record editor's own "#32770" content dialog is titled `content_title`, which is NOT
    always the tree category's own name: confirmed live via direct win32gui inspection that
    Roam's own content dialog is titled "Roam List", not "Roam" (a real live run first hit
    "No open 'Roam' record editor found" with the wrong title here, even with the editor
    genuinely open) - but Scan's own content dialog is titled plain "Scan", the SAME as its
    tree category (confirmed live the same way, after an initial "Scan List" guess by analogy
    with Roam turned out wrong and crashed a live run) - it behaves like Zone instead, where
    tree category and content dialog also share one name. Always pass the real, live-confirmed
    title for a given category - never assume the Roam/Scan distinction generalizes further."""
    last_error: HyteraAutomationError | None = None
    for _attempt in range(1, attempts + 1):
        alias_error = _dismiss_error_dialog_if_any(main_hwnd)
        if alias_error is not None:
            raise HyteraAutomationError(f"Hytera CPS rejected the {category} list change: {alias_error}")
        try:
            app = Application(backend="win32").connect(handle=main_hwnd)
            win = app.window(handle=main_hwnd)
            win.set_focus()
            children = _list_category_tree_node(win, model_name, category).children()
            if index >= len(children):
                raise HyteraAutomationError(
                    f"No {category} list at position {index} (only {len(children)} exist)."
                )
            name = children[index].text()
            with _watch_for_alias_error(main_hwnd) as errors:
                children[index].click_input(double=True)
            alias_error = errors[0] if errors else _dismiss_error_dialog_if_any(main_hwnd)
            if alias_error is not None:
                last_error = HyteraAutomationError(
                    f"Hytera CPS rejected the {category} list change: {alias_error}"
                )
                break
            content_hwnd = _find_content_dialog(main_hwnd, content_title, timeout=0.2)
            _find_nav_bar(main_hwnd, content_hwnd)
            position, total = _parse_record_counter(record_count_text(main_hwnd, content_title))
            if position != index + 1 or total != len(children):
                raise HyteraAutomationError(
                    f"{category} list at position {index + 1} was not opened "
                    f"(record counter: {position} of {total}, tree: {len(children)})."
                )
            return name
        except HyteraAutomationError as exc:
            last_error = exc
            time.sleep(settle)
    assert last_error is not None
    raise last_error


def _add_list_record(main_hwnd: int, model_name: str, category: str, content_title: str) -> None:
    """Adds one `category` record through that tree category's own real right-click Add
    command - see this section's own header comment; mirrors _add_zone() exactly."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.window(handle=main_hwnd)
    win.set_focus()
    node = _list_category_tree_node(win, model_name, category)
    before = [child.text() for child in node.children()]
    node.click_input(button="right")
    time.sleep(0.25)
    menu = app.top_window().menu()
    item = next((entry for entry in menu.items() if "Add" in entry.text()), None) if menu else None
    if item is None:
        raise HyteraAutomationError(f'Menu item "Add" not found in the context menu of "{category}".')
    item.click_input()
    time.sleep(0.35)
    after = _list_category_names(main_hwnd, model_name, category)
    if len(after) != len(before) + 1:
        raise HyteraAutomationError(
            f'"Add" in "{category}" created no entry ({len(before)} -> {len(after)}).'
        )
    if after[1:] == before:
        index = 0
    elif after[:-1] == before:
        index = len(after) - 1
    else:
        index = next((i for i, name in enumerate(after) if i >= len(before) or name != before[i]), len(after) - 1)
    _navigate_to_list_record(main_hwnd, model_name, category, content_title, index)


def _roam_tree_node(win, model_name: str):
    return _list_category_tree_node(win, model_name, "Roam")


def roam_list_names(main_hwnd: int, model_name: str) -> list[str]:
    return _list_category_names(main_hwnd, model_name, "Roam")


def navigate_to_roam_list(main_hwnd: int, model_name: str, index: int, attempts: int = 15, settle: float = 1.0) -> str:
    """Roam List's own wrapper around _navigate_to_list_record() - see its own docstring for
    the shared mechanism (identical behavior to before this function was generalized)."""
    return _navigate_to_list_record(main_hwnd, model_name, "Roam", "Roam List", index, attempts, settle)


def _add_roam_list(main_hwnd: int, model_name: str) -> None:
    _add_list_record(main_hwnd, model_name, "Roam", "Roam List")


def _list_record_listviews(content_hwnd: int, content_title: str) -> tuple[int, int]:
    """(available_hwnd, members_hwnd) - sorted left-to-right, same convention as
    _rx_group_listboxes() - shared by Roam List and Scan List's own Phase 2 membership form,
    both confirmed live to carry exactly 2 SysListView32 children in this same Available/
    Members shape (see this section's own header comment)."""
    views = sorted(_find_descendants_by_class(content_hwnd, "SysListView32"), key=lambda hwnd: _rect(hwnd)[0])
    if len(views) != 2:
        raise HyteraAutomationError(f"Expected exactly 2 channel lists in the {content_title} form, found: {len(views)}.")
    return views[0], views[1]


def _set_list_record_alias(main_hwnd: int, content_title: str, alias_label: str, name: str) -> None:
    """Sets ONLY the currently-open `category` record's own `alias_label` field (Roam List's
    own "Roam List Alias", or Scan List's own "Scan List Alias") - the Phase 1 half of
    _reconcile_list_membership() (see sync_roam_list_aliases()'s/sync_scan_list_aliases()'s
    own docstrings for why this programming needs two separate passes), deliberately skipping
    the Available/Members manipulation entirely - that's Phase 2's own job
    (_reconcile_list_membership(), called from set_roam_list_fields()/set_scan_list_fields()).

    The content dialog is titled `content_title` - "Roam List" for Roam, but plain "Scan" for
    Scan (NOT "Scan List") - see _navigate_to_list_record()'s own docstring for both, confirmed
    live via direct win32gui inspection. The "Roam List Alias" label
    itself sits BELOW the Available/Members tables on the real Roam List form (confirmed
    live) - unlike Zone's own "Zone Alias", which sits above them - but this doesn't affect
    _find_value_control()'s own label-to-the-right proximity search, which only cares about the
    label's immediate Y band, not its position relative to the tables."""
    content = _find_content_dialog(main_hwnd, content_title)
    alias_ctrl = _find_value_control(content, alias_label)
    # CPS can validate an unchanged Alias asynchronously and later raise "The alias exist!"
    # while the following Members action is already running (Roam List Phase 2 only). Never
    # generate that duplicate validation event when a later pass reopens the already-correct
    # record by name.
    if _get_control_text(alias_ctrl) == name:
        return
    with _watch_for_alias_error(main_hwnd) as alias_errors:
        _set_edit_text(content, alias_ctrl, name)
    alias_error = alias_errors[0] if alias_errors else _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(f"Hytera CPS rejected {alias_label} {name!r}: {alias_error}")


def _set_roam_list_alias(main_hwnd: int, name: str) -> None:
    _set_list_record_alias(main_hwnd, "Roam List", "Roam List Alias", name)


def _canonical_list_member_name(name: str) -> str | None:
    """Removes CPS-only decorations before membership comparisons - shared by Roam List and
    Scan List's own Phase 2 (see this section's own header comment). The trailing "+" strip
    was confirmed live for Roam List specifically; applying the same rule to Scan List members
    is a safe no-op if that decoration never actually appears there (removesuffix() on a
    string with no such suffix returns it unchanged)."""
    stripped = name.strip()
    if stripped.casefold() == "selected":
        return None
    return stripped.removesuffix("+")


def _list_member_key(name: str) -> str | None:
    canonical = _canonical_list_member_name(name)
    return canonical.casefold() if canonical is not None else None


def _list_members_match(actual: list[str], target: list[str]) -> bool:
    """Uses presence rather than form order because member order has no effect for either
    Roam List or Scan List."""
    return {
        key for name in actual if (key := _list_member_key(name)) is not None
    } == {name.casefold() for name in target}


def _listview_names_resilient(hwnd: int, attempts: int = 30) -> list[str]:
    """Retries while a Zone/Roam List exposes a new row count before its row is readable.

    The large Available list can be rebuilt lazily for several seconds after Channel XLS
    import, including for a retained zone that was fully correct before those Channel records
    were replaced. Thirty short attempts cover that bounded rebuild without hiding a stable
    failure indefinitely.
    """
    last_error: RuntimeError | None = None
    for _attempt in range(attempts):
        wrapper = ListViewWrapper(hwnd)
        try:
            return [wrapper.get_item(index).text() for index in range(wrapper.item_count())]
        except RuntimeError as exc:
            last_error = exc
            time.sleep(0.1)
    raise HyteraAutomationError(f"CPS list view stayed unreadable during the refresh: {last_error}")


def _wait_for_names(
    read: Callable[[], list[str]], predicate: Callable[[list[str]], bool], attempts: int = 30
) -> tuple[bool, list[str]]:
    """Wait for a semantic CPS state without repeating the preceding write/click."""
    latest: list[str] = []
    for _attempt in range(attempts):
        latest = read()
        if predicate(latest):
            return True, latest
        time.sleep(0.1)
    return False, latest


def _wait_for_listview_state(
    hwnd: int, predicate: Callable[[list[str]], bool], attempts: int = 30
) -> tuple[bool, list[str]]:
    return _wait_for_names(lambda: _listview_names_resilient(hwnd), predicate, attempts)


def _reconcile_list_membership(
    main_hwnd: int, category: str, content_title: str, alias_label: str, values: HyteraZoneValues,
) -> None:
    """Reconciles the current `category` record through its Alias and Available/Members
    controls - Phase 2, shared by Roam List and Scan List (see this section's own header
    comment for why this is one generic function instead of two independently-drifting
    copies). Unlike set_zone_fields(), it deliberately leaves retained members in CPS's
    existing order because only presence matters here. See _set_list_record_alias()'s own
    docstring on why the content dialog title isn't always the tree category's own name."""
    _set_list_record_alias(main_hwnd, content_title, alias_label, values.name)
    content = _find_content_dialog(main_hwnd, content_title)
    available, members = _list_record_listviews(content, content_title)
    buttons = {text: _find_button_by_text(content, text) for text in ("&Add >>", "<< &Remove")}
    if any(button is None for button in buttons.values()):
        raise HyteraAutomationError(f"Add/Remove not both found in the {content_title} form.")
    app = Application(backend="win32").connect(handle=main_hwnd)

    def names(hwnd: int) -> list[str]:
        return _listview_names_resilient(hwnd)

    def select(hwnd: int, index: int) -> None:
        wrapper = ListViewWrapper(hwnd)
        wrapper.get_item(index).ensure_visible()
        rect = wrapper.get_item_rect(index)
        wrapper.click_input(coords=(rect.left + 10, rect.top + 9))

    # "Selected" is a CPS-owned sentinel row, not a real channel. The form refuses to remove
    # it, so preserve it wherever CPS placed it and compare only actual channel rows.
    target_keys = {name.casefold() for name in values.members}

    def remove_stale_members(*, keep_one: bool) -> None:
        """Removes every current Member not in `target_keys`. `keep_one=True` stops (leaves
        the rest for later) the moment only one row would remain, rather than ever attempting
        to remove CPS's own last row - see this function's own second call site below for why
        that's still safe overall. `keep_one=False` (the final, post-add pass) removes
        everything stale unconditionally and raises on a genuine failure, same as this
        function's own original single removal pass always did."""
        while any(
            _list_member_key(member) is not None and _list_member_key(member) not in target_keys
            for member in names(members)
        ):
            current = names(members)
            if keep_one and len(current) <= 1:
                return
            stale_index = next(
                index for index, member in enumerate(current)
                if _list_member_key(member) is not None
                and _list_member_key(member) not in target_keys
            )
            select(members, stale_index)
            app.window(handle=buttons["<< &Remove"]).click_input()
            time.sleep(0.05)
            action_error = _dismiss_error_dialog_if_any(main_hwnd)
            removed_key = _list_member_key(current[stale_index])
            remove_succeeded, _actual = _wait_for_listview_state(
                members,
                lambda actual, stale=removed_key:
                    stale not in [_list_member_key(name) for name in actual],
            )
            if action_error is not None and not (
                remove_succeeded and action_error.strip().casefold() == "the alias exist!"
            ):
                raise HyteraAutomationError(
                    f"Old {category} list member {current[stale_index]!r} could not be removed: {action_error}"
                )
            if not remove_succeeded:
                raise HyteraAutomationError(
                    f"Old {category} list member {current[stale_index]!r} could not be removed."
                )

    # A list already at CPS's own real hard member cap, needing BOTH a genuinely new member
    # added AND a stale one removed to reach the new target set, cannot make room by adding
    # first - confirmed live for Roam List: "Kanal ... konnte der Roam-Liste ... nicht
    # hinzugefügt werden" on the LAST of exactly `max_channels_per_roaming_zone` real targets,
    # with the live Members list already holding that many rows before the add was even
    # attempted (a generated RoamList.csv confirmed independently to have no more than that
    # many members - this is a live reconciliation-ordering gap, not a generation bug).
    # Removing stale members FIRST, but stopping (keep_one=True) rather than ever attempting to
    # remove CPS's own last remaining row, frees up room for this pass without reintroducing
    # the exact failure the original "add first" ordering existed to avoid (a fresh/mostly-
    # different list whose current members are ALL stale - removing them all before adding
    # anything would eventually hit "remove the last member" and fail). The unconditional final
    # pass after the add loop (same as this function always had) then cleans up whatever this
    # first pass had to leave behind, which is safe by then since the add loop will have grown
    # the list past one member if there was anything real left to add.
    remove_stale_members(keep_one=True)

    for member in values.members:
        member_key = member.casefold()
        current_members = names(members)
        if member_key in [_list_member_key(name) for name in current_members]:
            continue
        # CPS can still be populating this record's own Available list right after Channel
        # Import/Servicefelder just finished (confirmed live for Roam List: an immediate,
        # single read of Available failed for the very first member of the very first Roam
        # List record) - poll briefly instead of judging a channel missing from a list that
        # hasn't loaded yet.
        _matched, available_names = _wait_for_listview_state(
            available, lambda current: member_key in [_list_member_key(name) for name in current], attempts=100
        )
        available_aliases = [_list_member_key(name) for name in available_names]
        if member_key not in available_aliases:
            # CPS updates these two ListViews independently. Re-read Members once more before
            # rejecting a channel that may already have moved out of Available.
            current_members = names(members)
            if member_key in [_list_member_key(name) for name in current_members]:
                continue
            raise HyteraAutomationError(
                f"Channel {member!r} is neither in CPS Available nor already in Members; "
                f"Members={current_members!r}."
            )
        select(available, available_aliases.index(member_key))
        app.window(handle=buttons["&Add >>"]).click_input()
        time.sleep(0.05)
        action_error = _dismiss_error_dialog_if_any(main_hwnd)
        add_succeeded, _actual = _wait_for_listview_state(
            members,
            lambda current, wanted=member_key:
                wanted in [_list_member_key(name) for name in current],
        )
        if action_error is not None and not (
            add_succeeded and action_error.strip().casefold() == "the alias exist!"
        ):
            raise HyteraAutomationError(
                f"Channel {member!r} could not be added to {category} list {values.name!r}: {action_error}"
            )
        if not add_succeeded:
            raise HyteraAutomationError(
                f"Channel {member!r} could not be added to {category} list {values.name!r}."
            )

    remove_stale_members(keep_one=False)

    actual_members = names(members)
    if not _list_members_match(actual_members, values.members):
        raise HyteraAutomationError(
            f"{category} list {values.name!r} does not have the expected members after writing: "
            f"actual={actual_members!r}, expected={values.members!r}; order and CPS 'Selected' are ignored."
        )


def set_roam_list_fields(main_hwnd: int, values: HyteraZoneValues) -> None:
    """Reconciles the current Roam List through its Alias and Available/Members controls -
    Phase 2, see sync_roam_list_aliases()'s own docstring for Phase 1 (alias only, no
    membership). Thin wrapper over _reconcile_list_membership() - see this section's own
    header comment."""
    _reconcile_list_membership(main_hwnd, "Roam", "Roam List", "Roam List Alias", values)


def set_scan_list_fields(main_hwnd: int, values: HyteraZoneValues) -> None:
    """Reconciles the current Scan List through its Alias and Available/Members controls -
    Scan List's own Phase 2, see sync_scan_lists()'s own docstring. Thin wrapper over
    _reconcile_list_membership() - see this section's own header comment."""
    _reconcile_list_membership(main_hwnd, "Scan", "Scan", "Scan List Alias", values)


def _find_list_record_index_by_alias(
    main_hwnd: int, model_name: str, category: str, content_title: str, alias_label: str, alias: str, count: int,
) -> int | None:
    """Finds `alias`'s real current tree position by opening each record and reading its own
    Alias field - never the tree's own child caption, which can lag a just-committed rename
    by 30s+ (confirmed live for Roam List) while the field itself is already correct. Also
    safe against the tree simply having reordered since a position was last recorded
    (confirmed live for Roam List: this category's own on-screen order isn't guaranteed
    stable across mutations)."""
    for index in range(count):
        if _list_record_field_aliases_one(main_hwnd, model_name, category, content_title, alias_label, index) == alias:
            return index
    return None


def _list_record_field_aliases(
    main_hwnd: int, model_name: str, category: str, content_title: str, alias_label: str, count: int,
) -> list[str]:
    """Every `category` record's TRUE current Alias, read from its own field - never the tree's
    own caption (see _find_list_record_index_by_alias()'s own docstring). Re-running
    reconciliation against an already-partially-fixed device (confirmed live for Roam List: a
    prior aborted run had already renamed a record at the field level, caption still stale)
    needs this from the very first read, not just for later navigation - otherwise a stale
    caption looks like the wanted Alias is still missing, and the old Alias it's still
    misreported under is no longer found anywhere to "reuse", so the reconciliation cannot
    even identify its own already-done work."""
    return [
        _list_record_field_aliases_one(main_hwnd, model_name, category, content_title, alias_label, index)
        for index in range(count)
    ]


def _list_record_field_aliases_one(
    main_hwnd: int, model_name: str, category: str, content_title: str, alias_label: str, index: int,
) -> str:
    _navigate_to_list_record(main_hwnd, model_name, category, content_title, index)
    content = _find_content_dialog(main_hwnd, content_title)
    return _get_control_text(_find_value_control(content, alias_label))


def _find_roam_list_index_by_alias(main_hwnd: int, model_name: str, alias: str, count: int) -> int | None:
    return _find_list_record_index_by_alias(main_hwnd, model_name, "Roam", "Roam List", "Roam List Alias", alias, count)


def _roam_list_field_aliases(main_hwnd: int, model_name: str, count: int) -> list[str]:
    return _list_record_field_aliases(main_hwnd, model_name, "Roam", "Roam List", "Roam List Alias", count)


def _roam_list_field_aliases_one(main_hwnd: int, model_name: str, index: int) -> str:
    return _list_record_field_aliases_one(main_hwnd, model_name, "Roam", "Roam List", "Roam List Alias", index)


# See _reconcile_list_aliases()'s own end-of-function comment: the name the one mandatory
# Roam List placeholder gets renamed to when this codeplug has no roaming zone at all, so it
# never reads as a real, still-active roaming target under some stale old zone name.
ROAM_LIST_EMPTY_PLACEHOLDER_NAME = "KEIN ROAMING"

# Same idea as ROAM_LIST_EMPTY_PLACEHOLDER_NAME above, for Scan List's own mandatory last
# record when this codeplug has no "scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones"
# selection at all (see codeplug.Codeplug.generate_zones()'s own docstring on that opt-in
# mechanism) - see sync_scan_list_aliases()'s own docstring.
SCAN_LIST_EMPTY_PLACEHOLDER_NAME = "KEIN SCAN"


def _reconcile_list_aliases(
    main_hwnd: int, model_name: str, category: str, content_title: str, alias_label: str,
    values: list[HyteraZoneValues], empty_placeholder_name: str,
    progress: Callable[[str], None] | None,
) -> int:
    """Alias-only reconciliation shared by Roam List and Scan List, both its own Phase 1
    (sync_roam_list_aliases()/sync_scan_list_aliases()) and, as the first half of Phase 2
    (sync_roam_lists()/sync_scan_lists()) - see this section's own header comment for why this
    is one generic function instead of two independently-drifting copies."""
    targets = [value.name for value in values]
    if len({name.casefold() for name in targets}) != len(targets):
        raise HyteraAutomationError(
            f"Several {category} lists configured with the same name: {targets!r}; reconciliation aborted."
        )
    names = _list_record_field_aliases(
        main_hwnd, model_name, category, content_title, alias_label,
        len(_list_category_names(main_hwnd, model_name, category)),
    )
    deleted = 0
    # A real device can already carry two records with the exact same alias (confirmed live
    # for Roam List: an existing PD755 UHF codeplug had "$+BAYREUTH MAX" twice, apparently
    # from an older/partial write) - the reconciliation below assumes `name in names`
    # identifies one unique record, so collapse casefold duplicates up front rather than
    # refusing outright; a duplicate among our OWN configured target names above is a real
    # config bug and still fails hard. Deleting one of a duplicate-looking pair can remove
    # BOTH tree rows at once (confirmed live for Roam List: the second row didn't survive
    # either, suggesting CPS's own tree rendered one underlying record twice rather than
    # genuinely holding two) - re-read the actual tree after each delete instead of asserting
    # a predicted roster, and keep going until no casefold duplicate remains.
    while True:
        seen_names: set[str] = set()
        dup_index = None
        for candidate_index, name in enumerate(names):
            key = name.casefold()
            if key in seen_names:
                dup_index = candidate_index
                break
            seen_names.add(key)
        if dup_index is None:
            break
        stale = names[dup_index]
        stale_key = stale.casefold()
        previous_count = sum(1 for name in names if name.casefold() == stale_key)
        _navigate_to_list_record(main_hwnd, model_name, category, content_title, dup_index)
        content = _find_content_dialog(main_hwnd, content_title)
        actual_alias = _get_control_text(_find_value_control(content, alias_label))
        if actual_alias != stale:
            raise HyteraAutomationError(
                f"{category} list {stale!r} not opened (shown: {actual_alias!r}); nothing deleted."
            )
        with _watch_for_alias_error(main_hwnd) as errors:
            delete_current_channel(main_hwnd, content_title)
        if errors:
            raise HyteraAutomationError(f"{category} list {stale!r}: {errors[0]}")
        previous_total = len(names)
        matched, captions = _wait_for_names(
            lambda: _list_category_names(main_hwnd, model_name, category),
            lambda current: len(current) < previous_total,
            attempts=100,
        )
        if not matched:
            raise HyteraAutomationError(
                f"Duplicate {category} list {stale!r} still present after deleting: {captions!r}."
            )
        # Deletion can leave every caption shifted by one record. Captions prove
        # only the structural count change, never which aliases still exist.
        names = _list_record_field_aliases(main_hwnd, model_name, category, content_title, alias_label, len(captions))
        if sum(name.casefold() == stale_key for name in names) >= previous_count:
            raise HyteraAutomationError(f"Duplicate {category} list {stale!r} not reduced after deleting: {names!r}.")
        deleted += 1
        if progress:
            progress(f"Duplicate {category} list removed: {stale}")
    for wanted in targets:
        if wanted in names:
            continue
        # Reuse a stale record before adding anything. This avoids both unnecessary
        # deletions of referenced records and exceeding CPS's list capacity temporarily.
        # Found by field, not by a stored position or the tree's own caption - see
        # _find_list_record_index_by_alias()'s own docstring for why either would be unsafe
        # here (confirmed live for Roam List, both a caption-lag case and a genuine reorder
        # case).
        stale = next((name for name in names if name not in targets), None)
        if stale is not None:
            stale_index = _find_list_record_index_by_alias(
                main_hwnd, model_name, category, content_title, alias_label, stale, len(names)
            )
            if stale_index is None:
                raise HyteraAutomationError(f"{category} list {stale!r} not found; nothing renamed.")
            expected = [wanted if name == stale else name for name in names]
        else:
            _add_list_record(main_hwnd, model_name, category, content_title)
            expected = names + [wanted]
        _set_list_record_alias(main_hwnd, content_title, alias_label, wanted)
        # CPS's own tree caption for the just-renamed record can lag the real, already-
        # committed write far beyond any reasonable wait (confirmed live for Roam List:
        # reopening this exact record's own Alias field showed the new name correctly and
        # reliably right after the write and stayed correct 30s+ later, while the tree
        # caption for that same slot never updated in that window) - verify the field of the
        # still-open record directly instead of trusting the tree text
        # _list_category_names()/_same_alias_roster() would otherwise wait on forever.
        content = _find_content_dialog(main_hwnd, content_title)
        actual_alias = _get_control_text(_find_value_control(content, alias_label))
        if actual_alias != wanted:
            raise HyteraAutomationError(
                f"{alias_label} {wanted!r} not confirmed after writing (shown: {actual_alias!r})."
            )
        # Reading the edited text alone does not prove CPS committed the alias.
        # Reopen records so deferred validation runs before reporting success.
        names = _list_record_field_aliases(main_hwnd, model_name, category, content_title, alias_label, len(expected))
        if not _same_alias_roster(names, expected):
            raise HyteraAutomationError(
                f"{category} lists not confirmed after renaming: actual={names!r}, expected={expected!r}."
            )
        if progress:
            progress(f"{alias_label} abgeglichen: {wanted}")
    while len(names) > max(1, len(targets)):
        # Found by field, not by a stored position or the tree's own caption - same
        # reasoning as the rename loop above (_find_list_record_index_by_alias()'s own
        # docstring): the alias phase can leave a just-renamed record's tree caption stale,
        # and the tree's own order isn't guaranteed stable across mutations either.
        stale = next(name for name in reversed(names) if name not in targets)
        index = _find_list_record_index_by_alias(main_hwnd, model_name, category, content_title, alias_label, stale, len(names))
        if index is None:
            raise HyteraAutomationError(f"{category} list {stale!r} not found; nothing deleted.")
        with _watch_for_alias_error(main_hwnd) as errors:
            delete_current_channel(main_hwnd, content_title)
        if errors:
            raise HyteraAutomationError(f"{category} list {stale!r}: {errors[0]}")
        # A delete is a real structural tree change (unlike a caption update) - confirmed
        # live for Roam List that this reliably shows up as a child-count drop, so wait on the
        # count alone rather than a full alias-set match against captions that can still be
        # stale.
        target_count = len(names) - 1
        matched, current = _wait_for_names(
            lambda: _list_category_names(main_hwnd, model_name, category), lambda current: len(current) == target_count,
            attempts=100,
        )
        if not matched:
            raise HyteraAutomationError(f"{category} list {stale!r} deletion not confirmed: {current!r}.")
        names = _list_record_field_aliases(main_hwnd, model_name, category, content_title, alias_label, len(current))
        if stale in names:
            raise HyteraAutomationError(f"{category} list {stale!r} still in the records after deleting.")
        deleted += 1
        if progress:
            progress(f"Surplus {category} list deleted: {stale}")
    if not targets and names and names[0] != empty_placeholder_name:
        # No target at all this run (`targets` empty) - CPS still won't let the very last
        # record of this category be deleted outright (same "always keep one mandatory
        # placeholder" constraint Contact/Zone/Rx Group List already have), but leaving it
        # under a stale REAL name (e.g. "$+BAYREUTH MAX" after the operator later renamed that
        # zone and removed its own roaming flag - confirmed live for Roam List) reads as
        # genuine, still-active configuration, which it no longer is - explicitly requested for
        # Roam List: "es wird weiterhin eine Roam Liste Bayreuth Max angelegt, dies gar nicht
        # mehr geben sollte." Renamed to this fixed, unmistakably-inert sentinel instead. Only
        # one record can possibly remain here (the loop above already enforced
        # `max(1, len(targets))` == 1), so a plain navigate to index 0 is enough - no alias
        # search needed.
        stale = names[0]
        _navigate_to_list_record(main_hwnd, model_name, category, content_title, 0)
        _set_list_record_alias(main_hwnd, content_title, alias_label, empty_placeholder_name)
        content = _find_content_dialog(main_hwnd, content_title)
        actual_alias = _get_control_text(_find_value_control(content, alias_label))
        if actual_alias != empty_placeholder_name:
            raise HyteraAutomationError(
                f"{alias_label} {empty_placeholder_name!r} not confirmed after "
                f"writing (shown: {actual_alias!r})."
            )
        if progress:
            progress(
                f"No target configured for {category} list - last list renamed: "
                f"{stale} -> {empty_placeholder_name}"
            )
    return deleted


def _reconcile_roam_aliases(
    main_hwnd: int, model_name: str, values: list[HyteraZoneValues],
    progress: Callable[[str], None] | None,
) -> int:
    return _reconcile_list_aliases(
        main_hwnd, model_name, "Roam", "Roam List", "Roam List Alias", values,
        ROAM_LIST_EMPTY_PLACEHOLDER_NAME, progress,
    )


def sync_roam_list_aliases(
    main_hwnd: int, model_name: str, values: list[HyteraZoneValues], progress: Callable[[str], None] | None = None
) -> tuple[int, int]:
    """Phase 1: preserve/reconcile aliases before channel import, independently of tree order."""
    deleted = _reconcile_roam_aliases(main_hwnd, model_name, values, progress)
    return len(values), deleted


def sync_scan_list_aliases(
    main_hwnd: int, model_name: str, values: list[HyteraZoneValues], progress: Callable[[str], None] | None = None
) -> tuple[int, int]:
    """Scan List's own Phase 1 - alias-only reconciliation before Channel import/clicking,
    same mechanism and same reason as Roam List's own sync_roam_list_aliases() (see its own
    docstring and this section's own header comment): CONFIRMED LIVE by the project owner that
    every channel (digital AND analog) always has both Scan List and Roam List selectable in
    CPS, and that picker gets very long - and harder to use reliably from this module's own
    automation - if stale Scan Lists from an old run are still present once Channel
    clicking/import begins. Run directly after sync_roam_list_aliases(), before
    sync_channels_via_import() - see clear_and_fill_from_csv()'s own docstring.

    This function only ever creates/renames/deletes Scan List ALIAS records to match `values`'
    own names, exactly like Roam List Phase 1 does, so the picker stays short and correct
    while Channel clicking/import happens; it never touches membership - see sync_scan_lists()
    for Scan List's own Phase 2 (Available/Members, run after Channel import, same position as
    Roam List's own Phase 2). Neither phase writes a channel's own Scan List combo value or
    the Analog Channel's own separate "Scan List" field - only the Scan List record's own
    membership, same scope Roam List Phase 2 has for Roam List's own record.

    Deletes ANY existing Scan List alias not in `values` - including one this module never
    created, e.g. a manually-built "Scan Bayern"/"Scan Simplex" the operator maintains
    entirely by hand outside cpgen, unlike Roam List where every existing Roam List is assumed
    cpgen-managed. Explicitly requested despite that: "schmeiss die fremden scanlists einfach
    weg" - the operator wants every run to fully replace CPS's own Scan List roster with
    exactly this codeplug's own selection, not preserve anything unrelated. The content dialog
    for a Scan record is titled plain "Scan", NOT "Scan List" - confirmed live via direct
    win32gui inspection (see _navigate_to_list_record()'s own docstring); an initial "Scan
    List" guess by analogy with Roam List crashed a real live run before it ever reached this
    deletion behavior."""
    deleted = _reconcile_list_aliases(
        main_hwnd, model_name, "Scan", "Scan", "Scan List Alias", values,
        SCAN_LIST_EMPTY_PLACEHOLDER_NAME, progress,
    )
    return len(values), deleted


def sync_roam_lists(
    main_hwnd: int, model_name: str, values: list[HyteraZoneValues], progress: Callable[[str], None] | None = None
) -> tuple[int, int]:
    """Phase 2: resolve members by alias after channel import; keep CPS's mandatory last list."""
    deleted = _reconcile_roam_aliases(main_hwnd, model_name, values, progress)
    count = len(roam_list_names(main_hwnd, model_name))
    targets = {value.name: value for value in values}
    for index in range(count):
        navigate_to_roam_list(main_hwnd, model_name, index)
        # The tree's own caption for a record Phase 1 just renamed can still be stale here
        # (confirmed live, 30s+) even though the record's own field is already correct -
        # read the field directly rather than trusting roam_list_names() for identity, same
        # reasoning as _find_roam_list_index_by_alias()'s own docstring above.
        content = _find_content_dialog(main_hwnd, "Roam List")
        name = _get_control_text(_find_value_control(content, "Roam List Alias"))
        # With no targets, clear the one mandatory placeholder's stale members too.
        set_roam_list_fields(main_hwnd, targets[name] if targets else HyteraZoneValues(name=name, members=[]))
        if progress:
            progress(f"Roam list {index + 1}/{count}: members reconciled: {name}")
    if count:
        navigate_to_roam_list(main_hwnd, model_name, 0)
    return len(values), deleted


def sync_scan_lists(
    main_hwnd: int, model_name: str, values: list[HyteraZoneValues], progress: Callable[[str], None] | None = None
) -> tuple[int, int]:
    """Scan List's own Phase 2: resolve members by alias after channel import; keep CPS's
    mandatory last list. Direct structural mirror of sync_roam_lists() - see this section's
    own header comment. Run directly after sync_roam_lists() - see
    clear_and_fill_from_csv()'s own docstring - explicitly requested ("den phase 2 membership
    run auf die scanlist... machs direkt nach dem phase 2 durchgang auf die roam list").

    Deletes any pre-existing Scan List not in `values`, same as sync_scan_list_aliases()'s own
    Phase 1 - see its own docstring on why that's intentional here (unlike Roam List, CPS's
    "Scan" category can hold scan lists this module never created, e.g. manually-built ones
    the operator maintains outside cpgen; explicitly requested to replace all of them anyway:
    "schmeiss die fremden scanlists einfach weg")."""
    deleted = _reconcile_list_aliases(
        main_hwnd, model_name, "Scan", "Scan", "Scan List Alias", values, SCAN_LIST_EMPTY_PLACEHOLDER_NAME, progress
    )
    count = len(_list_category_names(main_hwnd, model_name, "Scan"))
    targets = {value.name: value for value in values}
    for index in range(count):
        _navigate_to_list_record(main_hwnd, model_name, "Scan", "Scan", index)
        # The tree's own caption for a record Phase 1 just renamed can still be stale here
        # (confirmed live for Roam List, 30s+) even though the record's own field is already
        # correct - read the field directly rather than trusting the tree caption for
        # identity, same reasoning as _find_list_record_index_by_alias()'s own docstring.
        content = _find_content_dialog(main_hwnd, "Scan")
        name = _get_control_text(_find_value_control(content, "Scan List Alias"))
        # With no targets, clear the one mandatory placeholder's stale members too.
        set_scan_list_fields(main_hwnd, targets[name] if targets else HyteraZoneValues(name=name, members=[]))
        if progress:
            progress(f"Scan list {index + 1}/{count}: members reconciled: {name}")
    if count:
        _navigate_to_list_record(main_hwnd, model_name, "Scan", "Scan", 0)
    return len(values), deleted


def _listbox_items(hwnd: int) -> list[str]:
    """Every item currently in ListBox `hwnd`, in list order - LB_GETCOUNT/LB_GETTEXTLEN/
    LB_GETTEXT, the same real, message-based pattern _get_control_text() already uses for an
    Edit control's own text. Unlike the Contact grid's own MFCGridCtrl (see add_contact()'s own
    docstring), a ListBox is a genuine Win32 control that happily answers these cross-process -
    confirmed live against the Rx Group List form's own "Available"/"Members" ListBoxes."""
    count = win32gui.SendMessage(hwnd, LB_GETCOUNT, 0, 0)
    items = []
    for index in range(count):
        length = win32gui.SendMessage(hwnd, LB_GETTEXTLEN, index, 0)
        buf = win32gui.PyMakeBuffer(2 * (length + 1))
        win32gui.SendMessage(hwnd, LB_GETTEXT, index, buf)
        items.append(bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00"))
    return items


def _select_listbox_item(content_hwnd: int, listbox_hwnd: int, text: str) -> None:
    """Selects the item matching `text` (exact, case-insensitive - LB_FINDSTRINGEXACT) in
    ListBox `listbox_hwnd`, then fires a synthetic LBN_SELCHANGE notification (WM_COMMAND to
    `content_hwnd`) - same reasoning as _set_combo_by_text()'s own CBN_SELCHANGE: a plain
    selection message changes which item LOOKS selected but doesn't, by itself, tell the parent
    dialog a selection actually changed.

    Uses LB_SETSEL, NOT LB_SETCURSEL - confirmed live (the hard way: LB_SETCURSEL silently
    returned LB_ERR and a subsequent "Add >>" click added whatever item was actually still
    selected from before, e.g. "Bayern"/"Deutschland" instead of the intended "Regional"/
    "Europe") that both the Available and Members ListBoxes on this form carry the
    LBS_EXTENDEDSEL style - LB_SETCURSEL is documented as invalid for a multi-selection-style
    ListBox (LBS_MULTIPLESEL or LBS_EXTENDEDSEL) even though this app only ever visibly uses
    single selection within it; LB_SETSEL is the message that actually works for that style.
    Deselects everything first (LB_SETSEL wParam=FALSE, lParam=-1) so a leftover selection from
    a previous call can never end up ADDITIONALLY selected alongside the new one.

    Raises HyteraAutomationError if `text` isn't currently in the list (e.g. a Rx Group List
    member that isn't a real Contact yet) rather than silently selecting nothing."""
    index = _send_message_text(listbox_hwnd, LB_FINDSTRINGEXACT, -1, text)
    if index == -1:  # LB_ERR
        raise HyteraAutomationError(
            f"{text!r} is not an existing entry in this list - create it as a Contact first "
            "(see sync_contacts_via_import())."
        )
    win32gui.SendMessage(listbox_hwnd, LB_SETSEL, False, -1)
    win32gui.SendMessage(listbox_hwnd, LB_SETSEL, True, index)
    ctrl_id = win32gui.GetDlgCtrlID(listbox_hwnd)
    wparam = (LBN_SELCHANGE << 16) | (ctrl_id & 0xFFFF)
    win32gui.SendMessage(content_hwnd, win32con.WM_COMMAND, wparam, listbox_hwnd)


def _rx_group_listboxes(content_hwnd: int) -> tuple[int, int]:
    """(available_hwnd, members_hwnd) - the Rx Group List form's own two ListBox children, told
    apart by X position (Available sits left, Members sits right - confirmed live: Available at
    x=565, Members at x=870), NOT _find_value_control()'s own label-to-the-right proximity
    search: both ListBoxes sit BELOW their own Static label ("Available"/"Members"), not beside
    it, which that helper doesn't handle."""
    boxes = sorted(
        (h for h in _child_windows(content_hwnd) if win32gui.GetClassName(h) == "ListBox"),
        key=lambda h: _rect(h)[0],
    )
    if len(boxes) != 2:
        raise HyteraAutomationError(f"Expected exactly 2 list boxes in the Rx Group List form, found: {len(boxes)}.")
    return boxes[0], boxes[1]


def set_rx_group_list_fields(main_hwnd: int, values: HyteraRxGroupListValues) -> None:
    """Fills the CURRENTLY OPEN Rx Group List record editor's own Alias and Members - the Rx
    Group List counterpart to set_digital_channel_fields()/set_analog_channel_fields(), same
    "must navigate away to actually commit" caveat (see the module docstring).

    Every name in `values.members` must already exist as a real Contact's own Call Alias EXACTLY
    (case-insensitive match via the Available ListBox's own LB_FINDSTRINGEXACT, see
    _select_listbox_item()) - see HyteraRxGroupListValues' own docstring. Raises
    HyteraAutomationError immediately on the first member that isn't found, rather than silently
    skipping it - a caller's own sync_contacts_via_import() pass is expected to run BEFORE this
    one for exactly this reason (see clear_and_fill_from_csv()'s own call order).

    Rebuilds Members from scratch rather than diffing against whatever's already there:
    repeatedly selects the Members ListBox's own FIRST item and clicks "<< Remove" until it's
    empty (confirmed live: Remove always acts on the currently selected item and the list shifts
    up, so repeating on index 0 drains it completely), then Adds every target member back in
    `values.members`' own order via "Add >>" (confirmed live: appends to the END of Members,
    never re-sorts - the form's own separate "Up"/"Down" buttons exist precisely because Add
    doesn't reorder anything, so simply adding in the desired final order is enough - no
    reordering step needed here at all)."""
    content_hwnd = _find_content_dialog(main_hwnd, "Rx Group List")
    alias_ctrl = _find_value_control(content_hwnd, "Rx Group List Alias")
    _set_edit_text(content_hwnd, alias_ctrl, values.name)
    alias_error = _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(
            f"Hytera CPS rejected Rx Group List Alias {values.name!r}: {alias_error}"
        )

    available_hwnd, members_hwnd = _rx_group_listboxes(content_hwnd)
    add_btn = None
    remove_btn = None
    for hwnd in _child_windows(content_hwnd):
        if win32gui.GetClassName(hwnd) != "Button":
            continue
        text = win32gui.GetWindowText(hwnd)
        if text == "&Add >>":
            add_btn = hwnd
        elif text == "<< &Remove":
            remove_btn = hwnd
    if add_btn is None or remove_btn is None:
        raise HyteraAutomationError('"&Add >>"/"<< &Remove" buttons not found in the Rx Group List form.')

    wanted = {member.casefold() for member in values.members}
    ready, available = _wait_for_names(
        lambda: _listbox_items(available_hwnd) + _listbox_items(members_hwnd),
        lambda names: wanted <= {name.casefold() for name in names},
    )
    if not ready:
        missing = sorted(wanted - {name.casefold() for name in available})
        raise HyteraAutomationError(
            f"Rx Group List {values.name!r}: contacts missing after import: {missing!r}; members unchanged."
        )
    current = _listbox_items(members_hwnd)
    while current:
        win32gui.SendMessage(members_hwnd, LB_SETSEL, False, -1)
        win32gui.SendMessage(members_hwnd, LB_SETSEL, True, 0)
        win32gui.SendMessage(remove_btn, BM_CLICK, 0, 0)
        changed, actual = _wait_for_names(
            lambda: _listbox_items(members_hwnd), lambda names: names == current[1:])
        if not changed:
            raise HyteraAutomationError(f"Rx Group List {values.name!r}: removal not confirmed: {actual!r}.")
        current = actual
    for member in values.members:
        ready, _ = _wait_for_names(
            lambda: _listbox_items(available_hwnd), lambda names: member.casefold() in {n.casefold() for n in names})
        if not ready:
            raise HyteraAutomationError(f"Rx Group List {values.name!r}: Contact {member!r} not available.")
        _select_listbox_item(content_hwnd, available_hwnd, member)
        win32gui.SendMessage(add_btn, BM_CLICK, 0, 0)
        expected = current + [member]
        changed, actual = _wait_for_names(
            lambda: _listbox_items(members_hwnd), lambda names: names == expected)
        if not changed:
            raise HyteraAutomationError(f"Rx Group List {values.name!r}: adding not confirmed: {actual!r}.")
        current = actual


def read_rx_group_list_fields(main_hwnd: int) -> HyteraRxGroupListValues:
    """Reads the CURRENTLY OPEN Rx Group List record's own Alias and Members - the read-side
    counterpart to set_rx_group_list_fields(), used by _sync_channel_category() to skip
    rewriting an already-correct list (same "already correct, skip" optimization as
    read_digital_channel_fields()/read_analog_channel_fields())."""
    content_hwnd = _find_content_dialog(main_hwnd, "Rx Group List")
    alias_ctrl = _find_value_control(content_hwnd, "Rx Group List Alias")
    _, members_hwnd = _rx_group_listboxes(content_hwnd)
    return HyteraRxGroupListValues(name=_get_control_text(alias_ctrl), members=_listbox_items(members_hwnd))


def rx_group_list_matches(current: HyteraRxGroupListValues, target: HyteraRxGroupListValues) -> bool:
    """Whether `current` (read_rx_group_list_fields()'s own result) already matches `target`
    closely enough that rewriting it would be a no-op - name and members compared as exact text,
    members order-sensitive (a Rx Group List's own member ORDER is meaningful to a real operator
    scanning it, unlike an unordered set)."""
    return current.name == target.name and current.members == target.members


def _split_talkgroup_member(member: str) -> tuple[str, str]:
    """Splits one RXGroups.csv member cell ("<id>/<name>", e.g. "8/Regional" - see
    cpsprogrammer.build_rx_group_rows()'s own docstring) into (id, name). Splits on the FIRST
    "/" only, in case a talkgroup's own real name ever legitimately contains one."""
    talkgroup_id, _, name = member.partition("/")
    return talkgroup_id, name


def load_rx_group_lists_from_csv(codeplug_dir: Path) -> list[HyteraRxGroupListValues]:
    """Resolve RX members through the same numeric-ID alias map as contact import.

    A repeated ID is one member, even if CSV rows use different labels. Two IDs
    named Local are distinct contacts and receive distinct, shared aliases.
    """
    contact_aliases = _group_contact_aliases(codeplug_dir)
    csv_path = codeplug_dir / "RXGroups.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    lists: list[HyteraRxGroupListValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            name = row.get("RxGroups", "")
            if not name:
                continue
            members = []
            for key, value in row.items():
                if key == "RxGroups" or not value:
                    continue
                member_id, member_name = _split_talkgroup_member(value)
                if member_name and contact_aliases[member_id] not in members:
                    members.append(contact_aliases[member_id])
            if members:
                lists.append(HyteraRxGroupListValues(name=name, members=members))
    return lists


def load_contacts_from_csv(codeplug_dir: Path) -> list[HyteraContactValues]:
    """Canonical group contacts referenced by RX lists or digital TX channels.

    First-seen labels identify an ID consistently. Duplicate case-insensitive names
    for different IDs receive an ID suffix because CPS looks up contacts by alias.
    """
    csv_path = codeplug_dir / "RXGroups.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    by_id: dict[str, str] = {}
    for path in (csv_path, codeplug_dir / "Channels.csv", codeplug_dir / "Channels_ListenOnly.csv"):
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                values = (value for key, value in row.items() if key != "RxGroups") if path == csv_path else (
                    [row.get("txcontact2", "")] if row.get("type") == "d" else [])
                for value in values:
                    if not value:
                        continue
                    number, name = _split_talkgroup_member(value)
                    if number and name:
                        by_id.setdefault(number, name)
    # CPS selects contacts by alias. Different IDs named "Local" must not share
    # an alias, while one ID mentioned under different names must remain one contact.
    from collections import Counter
    counts = Counter(name.casefold() for name in by_id.values())
    reserved = {name.casefold() for name in by_id.values()}
    contacts = []
    for number, name in by_id.items():
        if counts[name.casefold()] > 1:
            name = f"{name} ({number})"
            while name.casefold() in reserved:
                name += "_"
            reserved.add(name.casefold())
        contacts.append(HyteraContactValues(name=name, call_id=number))
    return contacts


def _default_contact_id_from_channels_csv(codeplug_dir: Path) -> str | None:
    """The one talkgroup ID every digital channel in this codeplug shares as its Tx Contact
    (cpsprogrammer.py's own module docstring: "Only ONE contact per DMR channel exists
    anywhere in cpgen's own channel model" - every "d"-type Channels.csv row's own
    "txcontact2" is the exact same "<id>/<name>" value already, so the first one found
    already identifies it). None if Channels.csv doesn't exist yet or has no digital
    channel at all (e.g. an analog-only codeplug) - callers treat that as "no default
    contact to single out". A business radio channel may bring its own contact
    (codeplug.channel_contact()), so the most frequent one is the default, not the first."""
    csv_path = codeplug_dir / "Channels.csv"
    if not csv_path.exists():
        return None
    counts: dict[str, int] = {}
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter=";"):
            if row.get("type") != "d":
                continue
            raw_tx_contact = row.get("txcontact2") or ""
            if raw_tx_contact:
                talkgroup_id, _ = _split_talkgroup_member(raw_tx_contact)
                if talkgroup_id:
                    counts[talkgroup_id] = counts.get(talkgroup_id, 0) + 1
    return max(counts, key=lambda key: counts[key]) if counts else None


def _group_contact_aliases(codeplug_dir: Path) -> dict[str, str]:
    """One ID-to-alias mapping for contact import, RX members and TX references.

    Truncated the same way build_reconciled_contact_rows() truncates the SAME talkgroup
    aliases for the actual Contact import (see HYTERA_CONTACT_ALIAS_MAX_LENGTH's own
    docstring) - without this, a talkgroup name long enough to need truncation there would
    make THIS function return the untruncated alias instead, which an RX Group List Member/
    TX Contact Name lookup elsewhere would then never find in the real, already-truncated
    roster CPS actually ended up with. Does not also deduplicate against a collision the way
    build_reconciled_contact_rows()'s own used_aliases tracking does - two distinct
    talkgroup IDs sharing the exact same (possibly truncated) name is a narrower, not yet
    confirmed live, edge case left as a known gap rather than threading shared dedup state
    across two independently-called functions under time pressure.

    The codeplug's own single default contact (see _default_contact_id_from_channels_csv())
    gets CONTACT_DEFAULT_PREFIX here too, matching the alias build_reconciled_contact_rows()
    actually assigns it in the real roster - otherwise an RX Group List Member/TX Contact Name
    lookup for that one talkgroup would look for the wrong ("!"-only) alias and never find it."""
    default_contact_id = _default_contact_id_from_channels_csv(codeplug_dir)
    return {
        contact.call_id: _truncate_contact_alias(
            (CONTACT_DEFAULT_PREFIX if contact.call_id == default_contact_id else CONTACT_TG_PREFIX) + contact.name
        )
        for contact in load_contacts_from_csv(codeplug_dir)
    }


# --- Contact grid automation: native Export/Import, not live grid-clicking ----------------
#
# The Contact page's own grid is a custom-drawn MFCGridCtrl with ZERO readable/writable child
# controls (confirmed live, repeatedly - see e.g. _CONTACT_ALIAS_CLICK_DX's own docstring
# below, still used by add_contact() for the one-off/manual-testing path) - there is no
# message-based way to read an arbitrary existing row, which makes any kind of RECONCILE
# (delete stale entries, rename existing ones) fundamentally unsafe to do by live clicking: a
# "delete this specific named row" primitive doesn't exist, and building one would mean either
# fragile screenshot OCR or unreliable position-tracking that silently breaks the moment the
# grid's real content differs even slightly from what the code assumed.
#
# Hytera CPS has its own native Tools > "Export Conventional Contact" / "Import Conventional
# Contact" menu commands instead - confirmed live to solve this completely: Export writes the
# CPS's own full Contact roster (No./Call Alias/Call Type/Call ID, one row per Contact,
# CPS's own real "No." order) to a file that's despite its own ".xls" extension actually a
# real XLSX (a ZIP archive - `PK\x03\x04` magic bytes - confirmed live via zipfile/openpyxl,
# NOT the old binary BIFF format xlrd expects), with one sheet per Contact category ("DMR
# Services_Contact" is the one this module cares about, alongside "XPT Service Contact",
# "HDC1200 Services Contact", etc.). Import reads that exact same file shape back and
# REPLACES the selected category's own Contacts with EXACTLY the file's own content - not a
# merge/add-only operation: confirmed live, three times in a row - (1) an unmodified
# re-export/re-import round trip left the roster byte-for-byte identical, (2) adding one row
# to the file and importing added exactly that one row with nothing else touched, (3) removing
# a row from the file and importing made that Contact disappear from the live grid with
# everything else preserved. This is a genuine full RECONCILE primitive, driven entirely by
# plain Python file edits (openpyxl) - no grid clicking, no OCR, no row-position tracking
# needed at all for the Group Call rebuild this module's own Contact sync policy calls for.
#
# CRITICAL, confirmed-live gotcha: every button in this whole Export/Import dialog flow MUST
# be clicked with REAL simulated input (click_input()/coordinate-based real clicks - see
# _click_dialog_button()), never BM_CLICK/SendMessage. A native Save-As/Open common dialog is
# backed by its own COM machinery; SendMessage-invoking the button that triggers it blocks the
# calling thread synchronously (that's what SendMessage does) while that same thread's message
# queue is what the common dialog's own internal marshalling needs to use to actually open -
# confirmed live: this deadlocks with a real "Ein ausgehender Aufruf kann nicht ausgeführt
# werden, da die Anwendung einen eingabe-synchronisierten Aufruf weiterleitet" dialog (Windows'
# own RPC_E_CANTCALLOUT_ININPUTSYNCCALL, surfaced natively) that then has to be dismissed
# before anything can proceed. Plain checkbox toggles (the category selector) are NOT a
# problem via BM_CLICK - they don't open anything - and BM_CLICK is actually SAFER than a real
# click for those specifically, since it targets a known HWND directly rather than a screen
# coordinate (see _click_dialog_button()'s own docstring on why coordinate-based real clicks
# need an explicit foreground check first).
#
# Setting a channel's own Tx Contact Name in CPS is slow when the Contact list is long,
# because that combo (like the live Contact grid itself) lists Contacts in plain "No."/import
# order, NOT alphabetically - see _set_contact_list_sort()'s own docstring: alphabetical
# sorting is a DEVICE-only runtime flag, CPS's own editor never re-sorts on screen. So on top
# of CONTACT_DEFAULT_PREFIX below (which wins the device's own alphabetical sort), the codeplug's
# one shared default contact (see cpsprogrammer.py's "_default_contact()") is always placed as
# the very FIRST row of the reconciled roster - see build_reconciled_contact_rows() - so it's
# also right at the top, with no scrolling, in every CPS-side Contact list/combo.

# Prepended to every Contact's own Call Alias this module creates/renames, so an operator (or
# the radio's own device-side alphabetical Contact List Sort - see _set_contact_list_sort()'s
# own docstring on why that's a device, not a CPS-editor, behavior) can tell "managed by cpgen"
# entries apart from real, hand-entered or device-auto-generated ones at a glance, and so they
# sort together near the front. Plain ASCII punctuation, both comfortably below 'A' (65) and
# '0' (48) in byte value - a reasonable, standard assumption for how embedded radio firmware
# sorts strings, but NOT independently verified against a real device's own Contacts menu (no
# hardware to check against during development - see the module's own crash-avoidance notes on
# always preferring live verification where possible). CONTACT_TG_PREFIX sorts before
# CONTACT_MANUAL_PREFIX ("!" = 0x21 < "%" = 0x25) - pinned talkgroups first, manually-configured
# individual contacts second, matching the order explicitly requested.
CONTACT_TG_PREFIX = "!"
CONTACT_MANUAL_PREFIX = "%"

# The codeplug's own single shared default/Tx-contact talkgroup (cpsprogrammer.py's
# "_default_contact()" - every DMR channel in a cpgen codeplug shares exactly one Tx Contact,
# see that module's own docstring) gets this prefix instead of the plain CONTACT_TG_PREFIX, so
# it sorts before every OTHER pinned talkgroup under the device's own alphabetical Contact List
# Sort too, not just before CONTACT_MANUAL_PREFIX ("!!" = 0x21,0x21 < "!<anything else>", since
# no real talkgroup name legitimately starts with "!" itself) - explicitly requested so an
# operator can get back to the default contact quickly while operating the radio, on top of
# build_reconciled_contact_rows() also always placing it as the very first row for CPS's own
# unsorted Contact list/Tx Contact Name combo (see this section's own header comment).
CONTACT_DEFAULT_PREFIX = "!!"

# CONFIRMED LIVE (bisected against a real CPS instance, real-world report: bulk Contact
# import failing outright on a 20-character alias with no earlier warning): CPS's own
# "DMR Services Contact" Call Alias field rejects the WHOLE IMPORT - not just that one row -
# the moment any single alias exceeds this length, reporting "Fail to import Contact Data!
# The length of Call Alias in row: N ... is too long!" for the FIRST offending row only
# (any other, later violations in the same file are never even reported - the import stops
# at the first one). Matches HyteraModel.channel_name_max_length (16) exactly - evidently
# the same field-length convention across this hardware's Channel Name and Contact Call
# Alias fields alike, even though nothing before this confirmed that empirically for
# Contact specifically. See build_reconciled_contact_rows()'s own truncation and
# import_contact_list()'s own now-checked "CPS" dialog text for the two-part fix this
# enabled: truncate before ever submitting a too-long alias, AND stop silently treating a
# genuine CPS-side rejection as if it were the success confirmation.
HYTERA_CONTACT_ALIAS_MAX_LENGTH = 16


def _truncate_contact_alias(alias: str) -> str:
    """Truncates `alias` (already including its "!"/"%" prefix) to
    HYTERA_CONTACT_ALIAS_MAX_LENGTH - CPS rejects the entire Contact import outright the
    moment any single alias exceeds this, see that constant's own docstring. A plain
    right-truncation (not word-aware) - the prefix character always survives since it's
    first, and a cut mid-word is a fully acceptable trade for the import actually
    succeeding at all, same "some information loss is fine, an outright rejected import is
    not" reasoning sanitize_channel_name() already accepts for channel names."""
    return alias[:HYTERA_CONTACT_ALIAS_MAX_LENGTH]


def _dedupe_contact_alias(alias: str, used_aliases: set[str]) -> str:
    """Returns `alias` unchanged if `used_aliases` doesn't have it yet (recording it before
    returning); otherwise appends a numeric suffix ("2", "3", ...), shortening the base just
    enough to still fit HYTERA_CONTACT_ALIAS_MAX_LENGTH, until a free one is found.

    CONFIRMED LIVE, real-world report: CPS rejects the ENTIRE Contact import outright the
    moment any two rows share the exact same Call Alias ("The Call Alias in row: N ...
    already exists!") - not just those two rows, same "one bad row poisons the whole
    import" shape HYTERA_CONTACT_ALIAS_MAX_LENGTH's own docstring already describes for a
    too-long alias. This isn't a truncation side effect on its own (though truncating two
    distinct long names down to the same 16 characters can certainly create one) - it's
    already possible with the FULL, untruncated names too: the callsign+first-name alias
    scheme this module builds legitimately collides whenever the same human/callsign is
    registered more than once in radioid.net's own database under different DMR IDs
    (confirmed live: "%dn9tth thomas" needed for THREE distinct Call IDs in one real
    Contacts.csv) - a pre-existing gap this function closes for the first time, previously
    invisible only because CPS's own rejection was itself being silently swallowed (see
    _click_cps_dialog_or_raise())."""
    if alias not in used_aliases:
        used_aliases.add(alias)
        return alias
    suffix_number = 2
    while True:
        suffix = str(suffix_number)
        candidate = alias[: HYTERA_CONTACT_ALIAS_MAX_LENGTH - len(suffix)] + suffix
        if candidate not in used_aliases:
            used_aliases.add(candidate)
            return candidate
        suffix_number += 1

DMR_CONTACT_SHEET_NAME = "DMR Services_Contact"

# Every checkbox the real "Öffnen" (Import) dialog shows under "Select Contact Category to
# Import", confirmed live (all checked by default) - this module only ever wants "DMR Services
# Contact" checked, leaving every other real category (XPT/HDC1200/2-Tone/5-Tone/Phone List)
# completely untouched, both to avoid touching data this module has no model for at all, and
# because a real Contact whose own Call Type doesn't match the imported category gets silently
# dropped from the DMR sheet's own reconciled result otherwise (confirmed live: a leftover
# "XPT Group Call"-typed row present in the exported file disappeared after a DMR-only import,
# even though it was never explicitly removed from the file - the app itself filters by type
# when importing into one specific category).
_CONTACT_IMPORT_CATEGORIES = [
    "DMR Services Contact",
    "XPT Service Contact",
    "HDC1200 Services Contact",
    "2-Tone Services Contact",
    "5-Tone Services Contact List",
    "Phone List",
]


def _attach_foreground(main_hwnd: int) -> tuple[int, int]:
    """Forces `main_hwnd` to become the REAL Win32 foreground window (GetForegroundWindow() ==
    main_hwnd) - needed for any REAL mouse/keyboard input this module ever sends (the Export/
    Import dialog flow above, and add_contact()'s own grid clicking below); every message-based
    interaction elsewhere in this module doesn't care about foreground state at all.

    Confirmed live: a plain SetForegroundWindow() call from this automation's own background
    process fails outright (Windows' own foreground-lock protection - undocumented, but a
    well-known OS restriction; raises pywintypes.error with no message). AttachThreadInput()
    (joining this process' input queue to the target window's owning thread's) plus
    BringWindowToTop() first is the confirmed-live workaround. Even this combination was
    observed to be inconsistent ACROSS separate process invocations (worked once, failed on an
    immediately-following, code-identical run) - the actual SetForegroundWindow() call is
    wrapped in try/except and never raises out of this function, since BringWindowToTop() and
    the AttachThreadInput() state alone were still enough, on their own, for the mouse/keyboard
    steps that follow to reach the right window on every run actually tested live. Callers that
    need to be SURE a click will land correctly (see _click_dialog_button()) must still check
    win32gui.GetForegroundWindow() == main_hwnd themselves right after calling this - it is not
    guaranteed.

    Returns (this_thread_id, target_thread_id) - pass both to _detach_foreground() afterward.
    Callers should do the ENTIRE mouse+keyboard sequence for one interaction inside one attach/
    detach pair, in one process - splitting a click and its follow-up keystrokes across separate
    script invocations was confirmed live to lose this state in between and silently misdeliver
    the input (e.g. a scroll attempt that visibly did nothing)."""
    current_tid = win32api.GetCurrentThreadId()
    target_tid = win32process.GetWindowThreadProcessId(main_hwnd)[0]
    ctypes.windll.user32.AttachThreadInput(current_tid, target_tid, True)
    win32gui.BringWindowToTop(main_hwnd)
    try:
        win32gui.SetForegroundWindow(main_hwnd)
    except Exception:
        pass
    return current_tid, target_tid


def _detach_foreground(current_tid: int, target_tid: int) -> None:
    ctypes.windll.user32.AttachThreadInput(current_tid, target_tid, False)


def _real_click(x: int, y: int, *, double: bool = False) -> None:
    """A genuine, coordinate-based simulated mouse click at real SCREEN coordinates (x, y) -
    win32api.SetCursorPos() + mouse_event(), NOT pywinauto's own click_input(): confirmed live
    that only this exact real-input path reaches the Contact grid's own in-place cell editor
    with genuine CONTROL-LEVEL keyboard focus (a window merely being the real foreground window,
    per _attach_foreground(), was NOT by itself enough; simulated keystrokes sent right after
    only a BM_CLICK-created row, with no real click on the cell itself, landed on the dialog's
    own button MNEMONIC handling instead of the cell). `double`=True fires two down/up pairs in
    quick succession to simulate a real double-click, needed to actually ENTER edit mode - a
    single click only SELECTS the cell, confirmed live (and a SEPARATE, later single click on an
    already-selected cell was confirmed live, against a real pre-existing Contact, to enter
    rename/edit mode from that single click alone - similar to Windows Explorer's slow-double-
    click-to-rename; always double-clicking in one motion, as this function does, avoids that
    hazard entirely)."""
    win32api.SetCursorPos((x, y))
    time.sleep(0.1)
    for _ in range(2 if double else 1):
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.05)


def _find_button_by_text(root_hwnd: int, text: str) -> int | None:
    """Recursive Button search (any depth, via _find_descendants_by_class()) by text, ignoring
    '&' mnemonic-accelerator markers on both sides - needed for the native Export/Import common
    dialogs, whose own controls sit nested deeper than this module's own simpler content dialogs
    (which use _child_windows()'s direct-children-only search).

    CONFIRMED LIVE root cause of a real bug this stripping fixes: the native Save-As dialog's
    own "Speichern" button's REAL GetWindowText() is "&Speichern" (the literal mnemonic
    ampersand Windows' own resource compiler leaves in place) - a caller asking for plain
    "Speichern" always missed it under the old exact-match comparison, silently falling back to
    a hardcoded pixel offset that only happened to be correct for whichever single dialog size
    it was first measured against (confirmed live: wrong by ~30px vertically for the Export
    Conventional Channel flow's own Save-As dialog, landing the fallback click on empty list
    space instead of the button, with no error of any kind - the dialog just stayed open)."""
    wanted = text.replace("&", "")
    for h in _find_descendants_by_class(root_hwnd, "Button"):
        if win32gui.GetWindowText(h).replace("&", "") == wanted:
            return h
    return None


def _click_dialog_button(dialog_hwnd: int, text: str, *, fallback_xy: tuple[int, int] | None = None) -> None:
    """Real-clicks a dialog's own button, found by exact text (_find_button_by_text()) - falls
    back to a fixed (dx, dy) screen-pixel offset from `dialog_hwnd`'s own top-left corner if
    the button can't be found by text at all (confirmed live needed for the native Save-As
    dialog's own "Speichern" button specifically - pywinauto's own title-based child_window()
    lookup failed to find it even though plain win32gui.EnumChildWindows finds every OTHER
    button in the same dialog family without issue, a quirk never fully explained but reliably
    worked around this way).

    Aborts (raises HyteraAutomationError) rather than clicking blind if `dialog_hwnd` isn't
    genuinely the real foreground window right before the click - confirmed live, the hard
    way, that a concurrent human using the real CPS window at the same time can cause a
    coordinate-based click meant for this dialog to land somewhere else entirely (once,
    memorably, the operator's own browser)."""
    btn = _find_button_by_text(dialog_hwnd, text)
    current_tid, target_tid = _attach_foreground(dialog_hwnd)
    try:
        if win32gui.GetForegroundWindow() != dialog_hwnd:
            raise HyteraAutomationError(
                f"Could not secure real foreground focus for button {text!r} - "
                "CPS is probably being operated by a person at the same time. Aborted, "
                "no click sent (see AGENTS.md on concurrent use)."
            )
        if btn is not None:
            rect = win32gui.GetWindowRect(btn)
            click_x, click_y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        elif fallback_xy is not None:
            rect = win32gui.GetWindowRect(dialog_hwnd)
            click_x, click_y = rect[0] + fallback_xy[0], rect[1] + fallback_xy[1]
        else:
            raise HyteraAutomationError(f"Button {text!r} not found in dialog {dialog_hwnd}.")
        _real_click(click_x, click_y, double=False)
    finally:
        _detach_foreground(current_tid, target_tid)


def _wait_for_window(predicate: Callable[[int, str], bool], timeout: float = 20.0) -> int:
    """Polls EnumWindows for the first visible top-level window matching `predicate(hwnd,
    title)` - used throughout the Export/Import flow instead of _find_owned_dialog() since the
    native Save-As/Open common dialogs aren't always found via the GW_OWNER relationship that
    helper relies on. Raises HyteraAutomationError on timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found: list[int] = []

        def _cb(h: int, _: None) -> None:
            if win32gui.IsWindowVisible(h):
                text = win32gui.GetWindowText(h)
                if text and predicate(h, text):
                    found.append(h)

        win32gui.EnumWindows(_cb, None)
        if found:
            return found[0]
        time.sleep(0.2)
    raise HyteraAutomationError("Timed out waiting for an expected dialog window.")


def _dialog_message_text(dialog_hwnd: int) -> str:
    """Concatenates every non-empty Static child's own text in `dialog_hwnd` - the plain-
    text message body of a native message-box-style dialog (e.g. CPS's own "CPS"-titled
    Export/Import confirmation). Same extraction _dismiss_error_dialog_if_any() already
    does for its own unrelated error popups, pulled out here for reuse."""
    message = ""
    for hwnd in _child_windows(dialog_hwnd):
        if win32gui.GetClassName(hwnd) == "Static":
            text = win32gui.GetWindowText(hwnd)
            if text:
                message = text
    return message


def _click_cps_dialog_or_raise(dialog_hwnd: int, operation_label: str) -> str:
    """Clicks OK on a "CPS"-titled Export/Import confirmation dialog and returns its own
    message text - UNLESS that text itself reports failure, in which case this raises
    HyteraAutomationError with CPS's own real message instead of silently treating it as
    success.

    CONFIRMED LIVE, real-world report: CPS reuses this exact same generic "CPS" window
    title for a genuine failure too (e.g. "Fail to import Contact Data! The length of Call
    Alias in row: N ... is too long!", confirmed live when a Contact alias exceeded
    HYTERA_CONTACT_ALIAS_MAX_LENGTH) - every call site here used to just click OK
    unconditionally on ANY window matching this title/class shape, meaning a real CPS-side
    rejection was silently swallowed and treated as a completed operation: the caller moved
    on believing e.g. an Import had succeeded when CPS had actually rejected it outright and
    changed nothing. `sync_contacts_via_import()`'s own post-import verification (re-export
    and compare) is what actually caught this downstream, as a much more confusing
    "N statt M Einträge" mismatch instead of surfacing the real, specific cause immediately
    at the point CPS itself already knew and reported. Detected by a simple case-insensitive
    "fail" substring check - CPS's own confirmed-live success message ("Import successfully,
    please re-check the parameters related with Contact!") never contains it, and every
    failure message observed so far starts with "Fail to ...", a safe, simple, and (should a
    genuinely different, not-yet-seen CPS message ever slip past it) fail-open discriminator
    that costs nothing extra."""
    message = _dialog_message_text(dialog_hwnd)
    _click_dialog_button(dialog_hwnd, "OK")
    if "fail" in message.lower():
        raise HyteraAutomationError(f"{operation_label} rejected by CPS: {message}")
    return message


def export_contact_list(main_hwnd: int, dest_path: Path, timeout: float = 20.0) -> None:
    """Exports the CPS's own full, real Contact roster to `dest_path` via Tools > "Export
    Conventional Contact" - see this section's own header comment for the full picture of why
    this exists and how it was confirmed live. `dest_path` should end in ".xls" (matching what
    CPS itself always writes/expects - see read_contact_roster()'s own docstring on why that
    extension is misleading but must be kept for CPS's own Import dialog to accept the file
    later); any existing file at that exact path is deleted first so CPS's own "already
    exists, replace?" confirmation never has a chance to appear (this function doesn't handle
    that dialog - always give it a fresh, not-already-used path instead).

    Every dialog click here uses real simulated input (_click_dialog_button()) - see this
    section's own header comment on the confirmed-live SendMessage/COM deadlock this avoids."""
    if dest_path.exists():
        dest_path.unlink()
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    menu = win.menu()
    tools = next(i for i in menu.items() if i.text() == "&Tools")
    export_item = next(i for i in tools.sub_menu().items() if i.text() == "Export Conventional Contact")
    export_item.click_input()

    progress_dlg = _wait_for_window(lambda h, t: t == "Export Contact", timeout)
    _click_dialog_button(progress_dlg, "OK")

    save_dlg = _wait_for_window(lambda h, t: t == "Speichern unter", timeout)
    edit_candidates = _find_descendants_by_class(save_dlg, "Edit")
    if not edit_candidates:
        raise HyteraAutomationError("File name field not found in the save dialog.")
    _send_message_text(edit_candidates[0], WM_SETTEXT, 0, str(dest_path))
    # Confirmed live: pywinauto's own title-based lookup fails to find this specific button,
    # even though the button is really there - see _click_dialog_button()'s own docstring.
    # (378, 398) is this dialog's own real, confirmed-live screen-pixel offset for "Speichern".
    _click_dialog_button(save_dlg, "Speichern", fallback_xy=(378, 398))

    success_dlg = _wait_for_window(lambda h, t: t == "CPS", timeout)
    _click_cps_dialog_or_raise(success_dlg, "Contact export")
    if not dest_path.exists():
        raise HyteraAutomationError(
            f"Export reported as finished, but {dest_path} was not found."
        )


def import_contact_list(
    main_hwnd: int, src_path: Path, category: str = "DMR Services Contact", timeout: float = 20.0
) -> None:
    """Imports `src_path` (the exact file shape export_contact_list()/write_contact_roster()
    produce) via Tools > "Import Conventional Contact", scoped to ONLY `category` (default
    "DMR Services Contact" - see _CONTACT_IMPORT_CATEGORIES' own docstring on why every other
    real category is left unchecked). REPLACES that category's own Contacts with exactly the
    file's own content - see this section's own header comment for the confirmed-live evidence
    this is a true reconcile, not a merge.

    Confirmed live: the Contact page's own tab (if it happened to be open) gets closed as a
    side effect of a successful import - the underlying data was just reloaded from disk out
    from under it. A caller that wants to look at the result afterward needs to navigate back
    to it via the tree again, not assume it's still open."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    menu = win.menu()
    tools = next(i for i in menu.items() if i.text() == "&Tools")
    import_item = next(i for i in tools.sub_menu().items() if i.text() == "Import Conventional Contact")
    import_item.click_input()

    open_dlg = _wait_for_window(lambda h, t: t == "Öffnen", timeout)
    edit_candidates = _find_descendants_by_class(open_dlg, "Edit")
    if not edit_candidates:
        raise HyteraAutomationError("File name field not found in the open dialog.")
    _send_message_text(edit_candidates[0], WM_SETTEXT, 0, str(src_path))

    for name in _CONTACT_IMPORT_CATEGORIES:
        btn = _find_button_by_text(open_dlg, name)
        if btn is None:
            raise HyteraAutomationError(f"Category checkbox {name!r} not found in the open dialog.")
        checked = win32gui.SendMessage(btn, BM_GETCHECK, 0, 0) == BST_CHECKED
        if checked != (name == category):
            win32gui.SendMessage(btn, BM_CLICK, 0, 0)  # plain checkbox, no dialog opens - BM_CLICK is safe
            time.sleep(0.05)

    _click_dialog_button(open_dlg, "Import")

    progress_dlg = _wait_for_window(lambda h, t: t == "Import Contact", timeout)
    _click_dialog_button(progress_dlg, "OK")

    success_dlg = _wait_for_window(lambda h, t: t == "CPS", timeout)
    _click_cps_dialog_or_raise(success_dlg, "Contact import")


@dataclass(frozen=True)
class HyteraContactRosterEntry:
    """One row of the CPS's own real Contact roster, as read by read_contact_roster() - "No."
    is the row's own position (matches the live grid's own "No." column when freshly read from
    disk, before this module makes any further live edits within the same run - see
    read_contact_roster()'s own docstring)."""

    no: int
    alias: str
    call_type: str
    call_id: str


def read_contact_roster(xls_path: Path) -> list[HyteraContactRosterEntry]:
    """Reads the "DMR Services_Contact" sheet of an exported Contact roster (export_contact_
    list()) into a list of HyteraContactRosterEntry, in the file's own row order.

    `xls_path` is expected to carry a ".xls" extension (as CPS itself always writes) despite
    actually being a real XLSX file (a ZIP archive, confirmed live via its own `PK\\x03\\x04`
    magic bytes and internal `xl/workbook.xml`/`xl/worksheets/...` structure - NOT the old
    binary BIFF format xlrd expects, confirmed live the hard way: xlrd itself reports "Excel
    xlsx file; not supported" for it). openpyxl refuses to open a file based on its own
    ".xls"-named path regardless of its real content, so this copies it to a same-directory
    ".xlsx"-named temp file first and reads THAT - deleted again before returning."""
    import openpyxl

    xlsx_copy = xls_path.with_suffix(".xlsx")
    shutil.copyfile(xls_path, xlsx_copy)
    try:
        workbook = openpyxl.load_workbook(xlsx_copy, data_only=True)
        sheet = workbook[DMR_CONTACT_SHEET_NAME]
        entries: list[HyteraContactRosterEntry] = []
        for row in range(2, sheet.max_row + 1):
            no, alias, call_type, call_id = (sheet.cell(row=row, column=c).value for c in range(1, 5))
            if no is None:
                continue
            if not isinstance(no, (int, float, str)):
                raise HyteraAutomationError(f"Unexpected value in column \"No.\", row {row}: {no!r}")
            entries.append(
                HyteraContactRosterEntry(no=int(no), alias=str(alias), call_type=str(call_type), call_id=str(call_id))
            )
        return entries
    finally:
        xlsx_copy.unlink(missing_ok=True)


def write_contact_roster(template_xls_path: Path, dest_xls_path: Path, rows: list[HyteraContactRosterEntry]) -> None:
    """Writes `rows` into a fresh copy of `template_xls_path`'s own "DMR Services_Contact"
    sheet (every other sheet - XPT/HDC1200/2-Tone/5-Tone/Phone List/Basic Information - carried
    over completely untouched, since import_contact_list() only ever imports the one category
    this module edits anyway), saved to `dest_xls_path` ready for import_contact_list().
    `template_xls_path` is normally whatever export_contact_list() most recently produced, so
    the workbook's own styling/other sheets match a real CPS export exactly.

    Unlike read_contact_roster(), openpyxl.Workbook.save() doesn't care what extension
    `dest_xls_path` has - only opening/reading is extension-sensitive (see that function's own
    docstring) - so this writes directly to the real ".xls"-named path CPS's own Import dialog
    expects, no rename dance needed on the way out."""
    import openpyxl

    xlsx_copy = template_xls_path.with_suffix(".xlsx")
    shutil.copyfile(template_xls_path, xlsx_copy)
    try:
        workbook = openpyxl.load_workbook(xlsx_copy)
        sheet = workbook[DMR_CONTACT_SHEET_NAME]
        data_row_count = sheet.max_row - 1
        if data_row_count > 0:
            sheet.delete_rows(2, data_row_count)
        for entry in rows:
            r = sheet.max_row + 1
            sheet.cell(row=r, column=1, value=str(entry.no))
            sheet.cell(row=r, column=2, value=entry.alias)
            sheet.cell(row=r, column=3, value=entry.call_type)
            sheet.cell(row=r, column=4, value=entry.call_id)
        workbook.save(dest_xls_path)
    finally:
        xlsx_copy.unlink(missing_ok=True)


def load_manual_contacts_from_csv(codeplug_dir: Path) -> list[HyteraContactValues]:
    """Reads this codeplug's own Contacts.csv (cpsprogrammer.build_contact_rows()'s own
    rendering of codeplug.resolved_contacts - this project's own "contacts:" config entries,
    individual hams pinned as Private Call contacts) - always written even when empty (see that
    function's own docstring), so a missing file means this codeplug genuinely hasn't been
    generated yet, same convention as load_contacts_from_csv()/load_rx_group_lists_from_csv()."""
    csv_path = codeplug_dir / "Contacts.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} not found - this codeplug has not been generated yet.")
    contacts: list[HyteraContactValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            name, dmr_id = row.get("name"), row.get("dmr_id")
            if name and dmr_id:
                contacts.append(HyteraContactValues(name=name, call_id=dmr_id))
    return contacts


def build_reconciled_contact_rows(
    existing: list[HyteraContactRosterEntry],
    talkgroup_contacts: list[HyteraContactValues],
    manual_contacts: list[HyteraContactValues],
    default_contact_id: str | None = None,
) -> list[HyteraContactRosterEntry]:
    """Computes the full, final Contact roster this module wants - see the module's own Contact
    sync policy (explicitly agreed with the operator, not this module's own invention):

    - If `default_contact_id` (see _default_contact_id_from_channels_csv()) matches one of
      `talkgroup_contacts`, that ONE entry always becomes row No. 1, aliased with
      CONTACT_DEFAULT_PREFIX instead of CONTACT_TG_PREFIX - explicitly requested: setting a
      channel's Tx Contact in CPS is slow with a long Contact list because that combo lists
      Contacts in plain import/"No." order, not alphabetically (see this section's own header
      comment), so the codeplug's one shared default contact needs to be first in THAT order,
      on top of also winning the device's own alphabetical sort via its prefix.
    - Every existing "Group Call" row is dropped unconditionally, then EVERY `talkgroup_contacts`
      entry (this codeplug's own pinned talkgroups - see load_contacts_from_csv()) is added back
      fresh as "<CONTACT_TG_PREFIX><name>" - a full rebuild every run, not a diff, since Call ID
      correctness can't be verified against an existing row any other way than replacing it (the
      grid itself can't be read to check - see this section's own header comment) and full
      rebuild is cheap and exact via this file-based path anyway.
    - Every OTHER existing row (Private Call, Alert Call, whatever else) whose own Call ID
      matches one of `manual_contacts` (by exact ID - the one thing this reconcile CAN match
      reliably, since the export gives real Call IDs) has its Alias RENAMED in place to
      "<CONTACT_MANUAL_PREFIX><lowercase callsign>", keeping its own row/Call ID/Call Type
      otherwise untouched - explicitly requested: this is how a manually-configured contact
      that already exists (most commonly because the RADIO ITSELF auto-created it from having
      received a call, or already existed as a real Private Call) gets marked as "ours" without
      losing whatever real Call ID it already has.
    - Any existing row whose Alias already starts with CONTACT_MANUAL_PREFIX but whose Call ID
      is NOT (or no longer) among `manual_contacts` is dropped - a stale marker from an earlier
      run whose own manual-contacts list has since changed.
    - Any `manual_contacts` entry that matched no existing row gets ADDED as a brand new row.
    - Everything else (a real device-auto-generated Private Call, "Region Franken"/Alert Call,
      ...) is kept completely untouched, in its own original relative order.

    Returns the new row list with "No." renumbered sequentially from 1 - CPS's own real "No."
    column has no meaning of its own beyond display order, confirmed live safe to renumber
    freely (an unmodified re-export/re-import round trip already proved numbering survives a
    full rewrite intact)."""
    default_contact = next(
        (contact for contact in talkgroup_contacts if contact.call_id == default_contact_id), None
    )
    manual_by_id = {contact.call_id: contact for contact in manual_contacts}
    matched_manual_ids: set[str] = set()
    kept: list[HyteraContactRosterEntry] = []
    # Accumulates every alias actually assigned below, in order, so a later collision (two
    # manual contacts truncating - or even without truncation, see _dedupe_contact_alias()'s
    # own docstring - to the identical alias) gets a distinguishing numeric suffix instead of
    # silently producing a duplicate CPS would reject the WHOLE import over.
    used_aliases: set[str] = set()

    for entry in existing:
        if entry.call_type == "Group Call":
            continue
        manual_match = manual_by_id.get(entry.call_id)
        if manual_match is not None:
            new_alias = _dedupe_contact_alias(
                _truncate_contact_alias(CONTACT_MANUAL_PREFIX + _transliterate_ascii(manual_match.name).lower()),
                used_aliases,
            )
            kept.append(HyteraContactRosterEntry(entry.no, new_alias, entry.call_type, entry.call_id))
            matched_manual_ids.add(entry.call_id)
        elif entry.alias.startswith(CONTACT_MANUAL_PREFIX):
            continue
        else:
            used_aliases.add(entry.alias)
            kept.append(entry)

    result: list[HyteraContactRosterEntry] = []
    next_no = 0
    if default_contact is not None:
        next_no += 1
        alias = _dedupe_contact_alias(
            _truncate_contact_alias(CONTACT_DEFAULT_PREFIX + default_contact.name), used_aliases
        )
        result.append(HyteraContactRosterEntry(next_no, alias, "Group Call", default_contact.call_id))
    for entry in kept:
        next_no += 1
        result.append(HyteraContactRosterEntry(next_no, entry.alias, entry.call_type, entry.call_id))
    for contact in talkgroup_contacts:
        if contact is default_contact:
            continue
        next_no += 1
        alias = _dedupe_contact_alias(_truncate_contact_alias(CONTACT_TG_PREFIX + contact.name), used_aliases)
        result.append(HyteraContactRosterEntry(next_no, alias, "Group Call", contact.call_id))
    for contact in manual_contacts:
        if contact.call_id in matched_manual_ids:
            continue
        next_no += 1
        alias = _dedupe_contact_alias(
            _truncate_contact_alias(CONTACT_MANUAL_PREFIX + _transliterate_ascii(contact.name).lower()),
            used_aliases,
        )
        result.append(HyteraContactRosterEntry(next_no, alias, "Private Call", contact.call_id))
    return result


def _contact_rosters_match(
    current: list[HyteraContactRosterEntry], target: list[HyteraContactRosterEntry]
) -> bool:
    """Ignores row order for THIS "does anything actually need to change" comparison only -
    build_reconciled_contact_rows() always recomputes "No." deterministically from scratch
    anyway (default contact first, see its own docstring), so a real reorder there still shows
    up as a semantic difference once the mismatched entry's alias itself changes (e.g.
    CONTACT_TG_PREFIX <-> CONTACT_DEFAULT_PREFIX). Device-side display order depends only on
    alias prefixes (see CONTACT_DEFAULT_PREFIX/CONTACT_TG_PREFIX/CONTACT_MANUAL_PREFIX's own
    docstrings); CPS's own unsorted Contact list/Tx Contact Name combo depends only on row/"No."
    order instead (see _set_contact_list_sort()'s own docstring) - this function's own
    order-blindness only concerns whether re-importing is worth doing at all, not either of
    those two real, order-sensitive on-screen behaviors."""
    from collections import Counter

    def semantic_rows(rows: list[HyteraContactRosterEntry]) -> Counter[tuple[str, str, str]]:
        return Counter((row.alias, row.call_type, row.call_id) for row in rows)

    return semantic_rows(current) == semantic_rows(target)


def sync_contacts_via_import(
    main_hwnd: int,
    model_name: str,
    codeplug_dir: Path,
    scratch_dir: Path,
    progress: Callable[[str], None] | None = None,
) -> tuple[int, int, int]:
    """Full Contact reconcile, driven entirely by export_contact_list()/import_contact_list()
    (see this section's own header comment) - the primary, recommended way to sync Contacts,
    replacing the older single-row add_contact()/add_contacts_from_csv() grid-clicking path
    (still present below for one-off/manual use, but no longer used by clear_and_fill_from_csv()
    - see its own docstring on why a full reconcile needed a different mechanism entirely).

    `scratch_dir` needs to be a real, writable directory this process can drop two small,
    self-cleaning temp files into (`cpgen_contact_export.xls`/`cpgen_contact_import.xls`) -
    config_gui.py's own caller passes a per-run temp directory rather than the codeplug's own
    output folder, so a failed/interrupted run never leaves stray files mixed in with real
    generated output.

    Returns (talkgroup_count, manual_added_count, manual_renamed_count) - a caller's own
    progress/summary line; there's no equivalent of the old "skipped_existing"/"failed_names"
    breakdown here, since this whole operation either fully succeeds or raises
    HyteraAutomationError partway through (no partial-per-contact retry logic - the whole
    point of the file-based approach is that a single Import call is atomic from this module's
    own point of view). Still exports and computes the reconciled roster every time (needed
    anyway to know whether anything actually changed), but skips write_contact_roster()/
    import_contact_list() entirely when the reconciled roster is already field-for-field
    identical to what was just exported - explicitly requested: "Prüf auch bei den Contacts,
    ob alles ok ist, bevor du neu importierst." Returns (talkgroup_count, 0, 0) in that case.

    CRITICAL, confirmed-live side effect: every EXISTING Rx Group List's own Members get
    silently emptied by this function, even ones that already correctly referenced a Contact
    whose own visible name never changed. Hytera CPS evidently keeps a Rx Group List's own
    Members as references to a Contact's own internal record, not by name - Import REPLACES
    the whole "DMR Services Contact" category (confirmed live: a fresh Contact record, even
    one that ends up with an unchanged visible name/Call ID, is a structurally NEW record as
    far as CPS's own internal state is concerned), so every existing cross-reference into that
    category from anywhere else breaks the instant this function runs, whether or not that
    particular Contact's own row actually changed. This is exactly why
    clear_and_fill_from_csv() runs Rx Group List sync immediately after Contact sync, every
    single time, unconditionally - never treat a standalone call to this function as "done"
    without also re-running set_rx_group_list_fields() against every real Rx Group List right
    after, or every one of them will end up looking emptied out until that happens."""
    talkgroup_contacts = load_contacts_from_csv(codeplug_dir)
    manual_contacts = load_manual_contacts_from_csv(codeplug_dir)
    default_contact_id = _default_contact_id_from_channels_csv(codeplug_dir)
    if progress:
        progress("Contact: exporting current entries ...")

    export_path = scratch_dir / "cpgen_contact_export.xls"
    import_path = scratch_dir / "cpgen_contact_import.xls"
    try:
        export_contact_list(main_hwnd, export_path)
        existing = read_contact_roster(export_path)
        if progress:
            progress(
                f"Contact: read {len(existing)} existing entries, {len(talkgroup_contacts)} "
                f"talkgroups and {len(manual_contacts)} manual contacts from the codeplug - "
                "computing new entries ..."
            )
        new_rows = build_reconciled_contact_rows(existing, talkgroup_contacts, manual_contacts, default_contact_id)
        if _contact_rosters_match(existing, new_rows):
            # Explicitly requested: "Prüf auch bei den Contacts, ob alles ok ist, bevor du neu
            # importierst." `existing` (read_contact_roster()'s own structured result) and
            # Order and "No." are intentionally ignored because the alias prefixes ("!"/"%")
            # drive the desired CPS/device display sorting. Alias, Call Type, and Call ID
            # (including duplicate counts) still have to match, so identical means there is
            # nothing to add, rename, or drop and
            # write_contact_roster()/import_contact_list() (and the Rx Group List
            # Members wipe import_contact_list() always causes - see this function's own
            # docstring) can be skipped entirely.
            if progress:
                progress("Contact: entries already match the target - skipping import.")
            return len(talkgroup_contacts), 0, 0
        if progress:
            for index in range(max(len(existing), len(new_rows))):
                current = existing[index] if index < len(existing) else None
                target = new_rows[index] if index < len(new_rows) else None
                if current == target:
                    continue
                differing_fields = [
                    field for field in ("no", "alias", "call_type", "call_id")
                    if current is None or target is None or getattr(current, field) != getattr(target, field)
                ]
                progress(
                    f"Contact: comparison differs in row {index + 1} "
                    f"({', '.join(differing_fields)}): current={current!r}, target={target!r}"
                )
        renamed_count = sum(
            1 for row in new_rows if row.alias.startswith(CONTACT_MANUAL_PREFIX)
        ) - sum(1 for c in manual_contacts if c.call_id not in {e.call_id for e in existing})
        write_contact_roster(export_path, import_path, new_rows)
        if progress:
            progress(f"Contact: importing {len(new_rows)} entries ...")
        import_contact_list(main_hwnd, import_path)
        # The import success dialog does not prove that every alias/ID survived.
        # Verify before RX groups can reference an incomplete or rewritten roster.
        export_contact_list(main_hwnd, export_path)
        imported = read_contact_roster(export_path)
        if not _contact_rosters_match(imported, new_rows):
            present = {(row.alias, row.call_type, row.call_id) for row in imported}
            missing = [(row.alias, row.call_id) for row in new_rows
                       if (row.alias, row.call_type, row.call_id) not in present]
            raise HyteraAutomationError(
                f"Contact import not fully confirmed: {len(imported)} instead of {len(new_rows)} entries; "
                f"missing/changed contacts (first 8): {missing[:8]!r}. Rx Group List not started."
            )
        if progress:
            progress("Contact done.")
    finally:
        export_path.unlink(missing_ok=True)
        import_path.unlink(missing_ok=True)

    manual_added = sum(1 for c in manual_contacts if c.call_id not in {e.call_id for e in existing})
    return len(talkgroup_contacts), manual_added, max(renamed_count, 0)


# --- Channel Export/Import: native XLS round-trip, same mechanism as Contact above ------------
#
# Hytera CPS has its own native Tools > "Export Conventional Channel" / "Import Conventional
# Channel" menu commands, confirmed live to exist alongside the Contact pair above (see this
# module's own Tools menu enumeration) - explicitly requested as a replacement for
# _sync_channel_category()'s own live-clicking overwrite loop, whose Channel Alias write could
# collide with an existing channel elsewhere in the tree (most commonly Hytera CPS's own
# unmanaged factory-default "APRS 70CM" record shifting every later position by one) and pop a
# synchronous "The alias exist!" MessageBox INSIDE the blocking SendMessage() call that set the
# field - a genuine deadlock no in-process watcher thread could reliably break (see
# set_digital_channel_fields()'s and set_analog_channel_fields()'s own docstrings for the full
# story). Importing a full replacement file never touches any individual field's own live
# control at all, so this collision can't happen via this path.
#
# CONFIRMED LIVE, via a real export of this operator's own PD755 UHF codeplug: the "Import"
# dialog's own "Erasure" checkbox (checked by default) makes this a TRUE full reconcile of
# whichever "Channel Type" categories are checked. A live run that appeared to retain its
# old 13/18 counts had actually rejected the whole 59/160-row workbook over out-of-range VHF
# frequencies; import_channel_list() now reads that final error instead of calling it success.
#
# CONFIRMED LIVE, via direct openpyxl inspection of a real export: the "Digital Channel" sheet's
# own columns cover only No./Channel Alias/Rx Only/Power Level/Receive+Transmit Frequency/
# Tx Admit/TOT timing/Color Code/Talk Around/RSSI Threshold - NOT Rx Group List, Tx Contact
# Name, Slot Operation, Pseudo Trunk Designated TX, or IP Multi-Site Connect, which stay
# whatever a freshly-imported record's own default is (confirmed: blank/"None"/first item).
# sync_channels_via_import() below returns after the XLS import for exactly this reason - a
# caller still needs a click-based correction pass (set_digital_channel_fields() per position)
# for those specific fields afterward, same mechanism as before, EXCEPT now guaranteed
# collision-free: by the time that pass runs, every channel's own Channel Alias already exactly
# matches `values`' own name in the same tree position (this import was a full, from-scratch
# rebuild in exactly that order), so the correction pass never needs to touch Channel Alias
# again and can never trigger the same dialog. The "Analog Channel" sheet, by contrast, covers
# every single field HyteraAnalogChannelValues has (name, frequencies, power, ctcss_tone via Rx/
# Tx CTCSS Type + tone) - Analog Channel sync needs NO click-based correction pass at all.

_DIGITAL_CHANNEL_SHEET_NAME = "Digital Channel"
_ANALOG_CHANNEL_SHEET_NAME = "Analog Channel"

# The exact, confirmed-live column order of each sheet (see this section's own header comment) -
# written positionally, NOT by header-name dict lookup, because both sheets carry duplicate
# column headers (Analog Channel's own "CTCSS"/"CDCSS" appear twice each, once per Rx/Tx group)
# that a name-keyed dict couldn't tell apart. write_channel_roster() asserts the real template's
# own header matches this exactly, so a future CPS version that changes this shape fails loudly
# instead of silently writing values into the wrong columns.
_DIGITAL_CHANNEL_XLS_HEADER = [
    "No.", "Channel Alias", "Rx Only", "Power Level", "Receive Frequency [MHz]",
    "Transmit Frequency [MHz]", "Tx Admit", "Tx Time-out Time [s]", "TOT Pre-Alert Time [s]",
    "TOT Re-key Time [s]", "TOT Reset Time [s]", "Color Code", "Talk Around", "RSSI Threshold",
]
_ANALOG_CHANNEL_XLS_HEADER = [
    "No.", "Channel Alias", "Rx Only", "Power Level", "Channel Spacing [KHz]",
    "Receive Frequency [MHz]", "Transmit Frequency [MHz]", "Rx CTCSS/CDCSS Type", "CTCSS",
    "CDCSS", "Tx CTCSS/CDCSS Type", "CTCSS", "CDCSS", "Rx Squelch Mode", "Monitor Squelch Mode",
    "Channel Change Squelch Mode", "Carrier Squelch Level", "Tx Admit", "Tx Time-out Time [s]",
    "TOT Pre-Alert Time [s]", "TOT Re-key Time [s]", "TOT Reset Time [s]", "Auto Reset Mode",
    "Auto Reset Time [s]", "Call Answer Time [s]", "Talk Around",
    "CTCSS Tail Revert Option [Radians]", "CTCSS Tail Revert", "RSSI Threshold",
]

# Every checkbox the real "Öffnen" (Import) dialog shows, confirmed live (all checked by
# default, which already matches exactly what this module wants - a full reconcile of both
# categories together): "Channel Type" group ("Digital Channel"/"Analog Channel") plus a single
# "Import Type" checkbox ("Erasure" - see this section's own header comment on its semantics).
_CHANNEL_IMPORT_TYPE_CHECKBOXES = ["Digital Channel", "Analog Channel", "Erasure"]


def _check_channel_import_result(message: str, model_name: str | None = None) -> None:
    """Rejects CPS's final Channel-import error and explains its common band mismatch."""
    if "fail" in message.casefold() or "not valid" in message.casefold():
        detail = ""
        if model_name and "rx, tx frequency" in message.casefold():
            configured_band = "VHF/2 m" if model_name.upper().endswith(" VHF") else "UHF/70 cm"
            other_band = "UHF" if configured_band.startswith("VHF") else "VHF"
            detail = (
                f"\n\nPossible cause: cpgen is set to {model_name} ({configured_band}). "
                f"The codeplug open in Hytera CPS may be for the {other_band} radio variant "
                "instead. CPS then rejects every frequency of the other band with exactly "
                "\"Rx, Tx Frequency ... not valid\". Please make the model/band in cpgen match the "
                "codeplug open in CPS."
            )
        raise HyteraAutomationError(f"Hytera CPS channel import failed: {message}{detail}")


def _format_frequency_cell(value: object) -> str:
    """A "Frequency [MHz]" cell's own openpyxl value, normalized to the same f"{...:.6f}"
    shape _build_..._xls_row() writes - see _read_exported_channel_rows()'s own docstring
    on why. openpyxl types Cell.value as a large union (numbers, strings, formulas,
    datetimes, ...); a frequency column is only ever numeric or numeric-looking text in
    practice, so anything else is a genuinely unexpected file, not a value to guess at."""
    if not isinstance(value, (int, float, str)):
        raise HyteraAutomationError(f"Unexpected value in a frequency column: {value!r}")
    return f"{float(value):.6f}"


def _read_exported_channel_rows(export_path: Path) -> tuple[list[list[str]], list[list[str]]] | None:
    """Reads export_channel_list()'s own just-exported file back into (digital_rows,
    analog_rows) - the same plain positional string-list shape _build_digital_channel_xls_row()/
    _build_analog_channel_xls_row() produce - so sync_channels_via_import() can compare the
    CURRENT live roster against the target roster it's about to write and skip the whole
    write_channel_roster()/import_channel_list() round trip entirely when they already match.
    Explicitly requested: "wenn die liste der kanalnamen schon korrekt ist, dann überspringe den
    import per xls" - extended to every field the XLS import itself actually covers (not just
    Channel Alias), per that same request's own follow-up ("Dabei auch die Felder prüfen, die
    vom XLS-Import gefüllt werden"), so a stale frequency/Color Code/Power Level/etc. can never
    get silently skipped over just because the names still match.

    Returns None if either sheet's own header doesn't match the expected shape (same check
    write_channel_roster() does) - treated as "cannot safely compare", not an error, since a
    mismatched header only matters once something actually tries to WRITE into it, which
    write_channel_roster() already guards with its own clear error; here it just means the
    comparison is skipped and the full write/import proceeds exactly as before.

    Numeric cells (openpyxl gives back int/float for a numeric-looking column, not the exact
    string _build_..._xls_row() writes) are normalized back to that same string shape before
    comparing - every "Frequency [MHz]" column to 6 decimals (matching f"{float(...):.6f}"),
    everything else via plain str(). A normalization mismatch here only ever means an
    unnecessary (but harmless) full reimport still happens - equality is the only condition
    that skips anything, so a false "different" is safe and a false "same" is not possible from
    a formatting quirk alone.

    `export_path` carries a ".xls" extension (as CPS itself always writes) despite actually
    being a real XLSX file - same confirmed-live quirk as read_contact_roster()'s own docstring
    describes. openpyxl refuses to open a file based on its own ".xls"-named path regardless of
    its real content, so this copies it to a same-directory ".xlsx"-named temp file first and
    reads THAT - deleted again before returning, same dance as read_contact_roster()."""
    import openpyxl

    xlsx_copy = export_path.with_suffix(".xlsx")
    shutil.copyfile(export_path, xlsx_copy)
    try:
        workbook = openpyxl.load_workbook(xlsx_copy, data_only=True)
        rows_by_sheet: list[list[list[str]]] = []
        for sheet_name, expected_header in (
            (_DIGITAL_CHANNEL_SHEET_NAME, _DIGITAL_CHANNEL_XLS_HEADER),
            (_ANALOG_CHANNEL_SHEET_NAME, _ANALOG_CHANNEL_XLS_HEADER),
        ):
            sheet = workbook[sheet_name]
            actual_header = [sheet.cell(row=1, column=c).value for c in range(1, len(expected_header) + 1)]
            if actual_header != expected_header:
                return None
            frequency_columns = {i for i, name in enumerate(expected_header) if "Frequency" in name}
            rows: list[list[str]] = []
            for r in range(2, sheet.max_row + 1):
                values = [sheet.cell(row=r, column=c).value for c in range(1, len(expected_header) + 1)]
                if all(value is None for value in values):
                    continue
                rows.append(
                    [
                        _format_frequency_cell(value) if i in frequency_columns else ("" if value is None else str(value))
                        for i, value in enumerate(values)
                    ]
                )
            rows_by_sheet.append(rows)
        return rows_by_sheet[0], rows_by_sheet[1]
    finally:
        xlsx_copy.unlink(missing_ok=True)


def export_channel_list(main_hwnd: int, dest_path: Path, timeout: float = 20.0) -> None:
    """Exports the CPS's own full, real Channel roster (both Digital and Analog) to `dest_path`
    via Tools > "Export Conventional Channel" - same mechanism as export_contact_list(), see
    this section's own header comment. Unlike Contact, the progress dialog CPS shows here is
    titled identically to the menu item itself ("Export Conventional Channel", not a shorter
    "Export Channel") - confirmed live, the one real difference from export_contact_list()'s own
    flow."""
    if dest_path.exists():
        dest_path.unlink()
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    menu = win.menu()
    tools = next(i for i in menu.items() if i.text() == "&Tools")
    export_item = next(i for i in tools.sub_menu().items() if i.text() == "Export Conventional Channel")
    export_item.click_input()

    progress_dlg = _wait_for_window(lambda h, t: t == "Export Conventional Channel", timeout)
    _click_dialog_button(progress_dlg, "OK")

    save_dlg = _wait_for_window(lambda h, t: t == "Speichern unter", timeout)
    edit_candidates = _find_descendants_by_class(save_dlg, "Edit")
    if not edit_candidates:
        raise HyteraAutomationError("File name field not found in the save dialog.")
    _send_message_text(edit_candidates[0], WM_SETTEXT, 0, str(dest_path))
    _click_dialog_button(save_dlg, "Speichern", fallback_xy=(378, 398))

    success_dlg = _wait_for_window(lambda h, t: t == "CPS", timeout)
    _click_cps_dialog_or_raise(success_dlg, "Channel export")
    if not dest_path.exists():
        raise HyteraAutomationError(
            f"Export reported as finished, but {dest_path} was not found."
        )


def import_channel_list(
    main_hwnd: int, src_path: Path, timeout: float = 20.0, model_name: str | None = None
) -> None:
    """Imports `src_path` (the exact file shape export_channel_list()/write_channel_roster()
    produce) via Tools > "Import Conventional Channel", with every checkbox in
    _CHANNEL_IMPORT_TYPE_CHECKBOXES ensured CHECKED - full reconcile ("Erasure") of BOTH
    Digital and Analog Channel together, always (this module has no use case for importing only
    one category). See this section's own header comment for the confirmed-live evidence this
    is a true reconcile, not a merge.

    Confirmed live (by direct analogy with import_contact_list()'s own confirmed side effect):
    a caller that wants to look at the result afterward needs to navigate back to whichever
    channel category tab it wants via the tree again, not assume it's still open."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    menu = win.menu()
    tools = next(i for i in menu.items() if i.text() == "&Tools")
    import_item = next(i for i in tools.sub_menu().items() if i.text() == "Import Conventional Channel")
    import_item.click_input()

    open_dlg = _wait_for_window(lambda h, t: t == "Öffnen", timeout)
    edit_candidates = _find_descendants_by_class(open_dlg, "Edit")
    if not edit_candidates:
        raise HyteraAutomationError("File name field not found in the open dialog.")
    _send_message_text(edit_candidates[0], WM_SETTEXT, 0, str(src_path))

    for name in _CHANNEL_IMPORT_TYPE_CHECKBOXES:
        btn = _find_button_by_text(open_dlg, name)
        if btn is None:
            raise HyteraAutomationError(f"Checkbox {name!r} not found in the open dialog.")
        checked = win32gui.SendMessage(btn, BM_GETCHECK, 0, 0) == BST_CHECKED
        if not checked:
            win32gui.SendMessage(btn, BM_CLICK, 0, 0)  # plain checkbox, no dialog opens - BM_CLICK is safe
            time.sleep(0.05)

    _click_dialog_button(open_dlg, "Import")

    progress_dlg = _wait_for_window(lambda h, t: t == "Import Conventional Channel", timeout)
    _click_dialog_button(progress_dlg, "OK")

    success_dlg = _wait_for_window(lambda h, t: t == "CPS", timeout)
    message = "\n".join(
        win32gui.GetWindowText(hwnd)
        for hwnd in _child_windows(success_dlg)
        if win32gui.GetClassName(hwnd) == "Static" and win32gui.GetWindowText(hwnd)
    )
    _click_dialog_button(success_dlg, "OK")
    _check_channel_import_result(message, model_name)


def write_channel_roster(
    template_xls_path: Path,
    dest_xls_path: Path,
    digital_rows: list[list[str]],
    analog_rows: list[list[str]],
) -> None:
    """Writes `digital_rows`/`analog_rows` (each a list of plain positional value lists matching
    _DIGITAL_CHANNEL_XLS_HEADER/_ANALOG_CHANNEL_XLS_HEADER exactly - see
    _build_digital_channel_xls_row()/_build_analog_channel_xls_row()) into a fresh copy of
    `template_xls_path`'s own two channel sheets, saved to `dest_xls_path` ready for
    import_channel_list(). Same template/no-extension-dance reasoning as write_contact_roster()
    - see its own docstring.

    Raises HyteraAutomationError if the template's own header row doesn't match what this
    module expects, rather than silently writing values into the wrong columns - see this
    section's own header comment on why the header is checked positionally."""
    import openpyxl

    xlsx_copy = template_xls_path.with_suffix(".xlsx")
    shutil.copyfile(template_xls_path, xlsx_copy)
    try:
        workbook = openpyxl.load_workbook(xlsx_copy)
        for sheet_name, expected_header, rows in (
            (_DIGITAL_CHANNEL_SHEET_NAME, _DIGITAL_CHANNEL_XLS_HEADER, digital_rows),
            (_ANALOG_CHANNEL_SHEET_NAME, _ANALOG_CHANNEL_XLS_HEADER, analog_rows),
        ):
            sheet = workbook[sheet_name]
            actual_header = [sheet.cell(row=1, column=c).value for c in range(1, len(expected_header) + 1)]
            if actual_header != expected_header:
                raise HyteraAutomationError(
                    f"{sheet_name!r} sheet has an unexpected column layout - expected "
                    f"{expected_header!r}, found {actual_header!r}. Did the CPS version change?"
                )
            data_row_count = sheet.max_row - 1
            if data_row_count > 0:
                sheet.delete_rows(2, data_row_count)
            for row_values in rows:
                r = sheet.max_row + 1
                for c, value in enumerate(row_values, start=1):
                    header = expected_header[c - 1]
                    if "Frequency [MHz]" in header:
                        # PD755 CPS validates Rx/Tx frequency cells by XLSX cell type, not
                        # merely by their displayed text. A numeric-looking string such as
                        # "438.500000" is rejected as "Rx, Tx Frequency ... not valid" in
                        # both sheets. Keep the six-decimal display but store a real number.
                        cell = sheet.cell(row=r, column=c, value=float(value))
                        cell.number_format = "0.000000"
                        continue
                    # Decoded radio aliases can start with '='. XLSX has a native
                    # text type, so no CSV protection prefix belongs in this cell.
                    cell = sheet.cell(row=r, column=c, value=value)
                    cell.data_type = "s"
        workbook.save(dest_xls_path)
    finally:
        xlsx_copy.unlink(missing_ok=True)


def _build_digital_channel_xls_row(no: int, values: HyteraChannelValues) -> list[str]:
    """One Digital Channel sheet row, in _DIGITAL_CHANNEL_XLS_HEADER's own column order. Every
    field this sheet doesn't cover (see this section's own header comment) is filled with the
    exact same constant every freshly-added real channel on this device already defaults to
    (confirmed live via direct export inspection: identical across every existing channel row
    regardless of its own Channel Alias/frequency/Color Code) - not a behavior change from the
    old click-based add_channel() path, just made explicit here instead of left implicit."""
    return [
        str(no),
        values.name,
        "Enable" if values.rx_only else "Disable",
        values.power_level,
        f"{float(values.rx_frequency_mhz):.6f}",
        f"{float(values.tx_frequency_mhz):.6f}",
        "Always Allow",
        "60",
        "0",
        "0",
        "0",
        values.color_code,
        "Disable",
        "-113",
    ]


def _build_analog_channel_xls_row(no: int, values: HyteraAnalogChannelValues) -> list[str]:
    """One Analog Channel sheet row, in _ANALOG_CHANNEL_XLS_HEADER's own column order - unlike
    Digital, every HyteraAnalogChannelValues field is covered by this sheet, so nothing is left
    to a later click-based correction pass. `values.ctcss_tone` (or its absence) drives BOTH the
    Rx and Tx CTCSS/CDCSS Type AND tone columns identically - same "one CSV-sourced tone applies
    to both sides" reasoning as set_analog_channel_fields()'s own docstring. CDCSS always gets a
    harmless filler value ("023", confirmed live present even on real "Type: None" rows) since
    this module never configures CDCSS and the Type column is what actually governs whether it's
    used at all. Every other field is the same confirmed-live constant default as
    _build_digital_channel_xls_row()'s own reasoning."""
    ctcss_type = "CTCSS" if values.ctcss_tone is not None else "None"
    ctcss_value = values.ctcss_tone if values.ctcss_tone is not None else "67.0"
    return [
        str(no),
        values.name,
        "Enable" if values.rx_only else "Disable",
        values.power_level,
        "12.5",
        f"{float(values.rx_frequency_mhz):.6f}",
        f"{float(values.tx_frequency_mhz):.6f}",
        ctcss_type,
        ctcss_value,
        "023",
        ctcss_type,
        ctcss_value,
        "023",
        "Carrier",
        "CTCSS/CDCSS",
        "Monitor Squelch Mode",
        "Normal",
        "Always Allow",
        "60",
        "0",
        "0",
        "0",
        "Carrier Override",
        "10",
        "10",
        "Disable",
        "180",
        "Enable",
        "-124",
    ]


def sync_channels_via_import(
    main_hwnd: int,
    model_name: str,
    codeplug_dir: Path,
    scratch_dir: Path,
    progress: Callable[[str], None] | None = None,
) -> tuple[int, int]:
    """Full Digital+Analog Channel reconcile via native Export/Import Conventional Channel - see
    this section's own header comment for the full picture, including exactly which
    HyteraChannelValues fields this does NOT cover (a caller must still run a click-based
    correction pass for those - see clear_and_fill_from_csv()).

    Still exports first (needed as write_channel_roster()'s own template regardless), but then
    compares that export against the target roster via _read_exported_channel_rows() - if every
    field the XLS format itself covers (Channel Alias, Rx Only, Power Level, both frequencies,
    Color Code, and for Analog also CTCSS/CDCSS) already matches, skips write_channel_roster()/
    import_channel_list() entirely and returns immediately. Explicitly requested: "wenn die
    liste der kanalnamen schon korrekt ist, dann überspringe den import per xls."

    `scratch_dir` needs to be a real, writable directory this process can drop two small,
    self-cleaning temp files into (`cpgen_channel_export.xls`/`cpgen_channel_import.xls`) - same
    convention as sync_contacts_via_import().

    Re-exports and re-compares against the target once more after import_channel_list() returns
    - explicitly added after a real live run silently ended up missing one specific Analog
    Channel (a Zone sync step further downstream then failed with a channel "neither in
    Available nor already in Members", the row genuinely never having been created) even though
    CPS's own "CPS" success dialog never mentioned "fail"/"not valid" - _check_channel_import_result()
    only catches a wording it already knows, same class of gap the module's own "Erasure" header
    comment documents (a whole-workbook rejection once slipped through the exact same way, fixed
    there by reading the final dialog text - this fixes the narrower case where CPS accepts the
    import but still doesn't end up creating every row). Trusting the dialog text alone is not
    enough; only a fresh export can confirm the real device-side result matches what was
    requested, catching a silent partial failure immediately as a clear Channel-Import error
    instead of a confusing one several steps later in Zone sync.

    Returns (digital_count, analog_count) written - this whole operation either fully succeeds
    or raises HyteraAutomationError partway through, same all-or-nothing semantics as
    sync_contacts_via_import()."""
    digital_values, analog_values = load_channels_from_csv(codeplug_dir, model_name)
    if progress:
        progress("Channel: exporting current entries (as a format template only) ...")

    export_path = scratch_dir / "cpgen_channel_export.xls"
    import_path = scratch_dir / "cpgen_channel_import.xls"
    try:
        export_channel_list(main_hwnd, export_path, timeout=_CHANNEL_IMPORT_TIMEOUT)
        digital_rows = [_build_digital_channel_xls_row(i, v) for i, v in enumerate(digital_values, start=1)]
        analog_rows = [_build_analog_channel_xls_row(i, v) for i, v in enumerate(analog_values, start=1)]
        current_rows = _read_exported_channel_rows(export_path)
        if current_rows == (digital_rows, analog_rows):
            if progress:
                progress("Channel: entries already match the target - skipping XLS import.")
            return len(digital_values), len(analog_values)
        write_channel_roster(export_path, import_path, digital_rows, analog_rows)
        if progress:
            progress(
                f"Channel: importing {len(digital_rows)} digital and {len(analog_rows)} analog "
                "channels (full replacement) ..."
            )
        import_channel_list(
            main_hwnd, import_path, timeout=_CHANNEL_IMPORT_TIMEOUT, model_name=model_name
        )
        if progress:
            progress("Channel: XLS import done - verifying result ...")
        export_channel_list(main_hwnd, export_path, timeout=_CHANNEL_IMPORT_TIMEOUT)
        final_rows = _read_exported_channel_rows(export_path)
        if final_rows is not None and final_rows != (digital_rows, analog_rows):
            final_digital, final_analog = final_rows
            missing_digital = [row[1] for row in digital_rows if row not in final_digital]
            missing_analog = [row[1] for row in analog_rows if row not in final_analog]
            detail = []
            if missing_digital:
                detail.append(f"{len(missing_digital)} digital channels missing/different: {', '.join(missing_digital[:10])}")
            if missing_analog:
                detail.append(f"{len(missing_analog)} analog channels missing/different: {', '.join(missing_analog[:10])}")
            if not detail:
                detail.append("Order or another XLS field differs, without any single alias missing.")
            raise HyteraAutomationError(
                "Hytera CPS reported the channel import as successful, but the actual entries "
                "then differ from the target (CPS probably dropped some rows silently): "
                + "; ".join(detail)
            )
        if progress:
            progress("Channel: XLS import verified.")
    finally:
        export_path.unlink(missing_ok=True)
        import_path.unlink(missing_ok=True)
    return len(digital_values), len(analog_values)


def _xls_channel_fields_match(current: HyteraChannelValues, target: HyteraChannelValues) -> bool:
    """Whether the non-Rx-Only fields needed to trust the channel position already match between
    a live-read record and its target - used by correct_digital_channel_service_fields() as a
    safety-net check on fields it never writes itself (see that function's own docstring on why
    Channel Alias/frequency/etc. are deliberately never touched there). Frequencies compare as
    floats with a small tolerance rather than exact strings, since the live ComboBox/Edit text
    Hytera CPS itself renders back isn't guaranteed to use the exact same decimal formatting
    _parse_channels_csv_rows() wrote it with in the first place."""
    return (
        current.name == target.name
        and current.color_code == target.color_code
        and abs(float(current.rx_frequency_mhz) - float(target.rx_frequency_mhz)) < 1e-5
        and abs(float(current.tx_frequency_mhz) - float(target.tx_frequency_mhz)) < 1e-5
        and current.power_level == target.power_level
    )


def _xls_channel_field_differences(
    current: HyteraChannelValues, target: HyteraChannelValues
) -> list[str]:
    """Makes a positional XLS safety failure actionable instead of naming four possibilities."""
    differences: list[str] = []
    for field, label in (("name", "Channel Alias"), ("color_code", "Color Code"), ("power_level", "Power Level")):
        current_value = getattr(current, field)
        target_value = getattr(target, field)
        if current_value != target_value:
            differences.append(f"{label}: actual={current_value!r}, expected={target_value!r}")
    for field, label in (("rx_frequency_mhz", "Receive Frequency"), ("tx_frequency_mhz", "Transmit Frequency")):
        current_value = getattr(current, field)
        target_value = getattr(target, field)
        try:
            matches = abs(float(current_value) - float(target_value)) < 1e-5
        except (TypeError, ValueError):
            matches = False
        if not matches:
            differences.append(f"{label}: actual={current_value!r}, expected={target_value!r}")
    return differences


def _digital_service_field_differences(
    current: HyteraChannelValues, target: HyteraChannelValues
) -> list[str]:
    """Keeps retry failures diagnosable instead of collapsing eight comparisons into one."""
    differences: list[str] = []
    for field in (
        "rx_only",
        "rx_group_list",
        "tx_contact_name",
        "roam_list",
        "auto_start_roam",
        "slot_operation",
        "pseudo_trunk_designated_tx",
        "ip_multi_site_connect",
        "location_info_revert_channel",
        "rrs_revert_channel",
    ):
        current_value = getattr(current, field)
        target_value = getattr(target, field)
        if current_value != target_value:
            differences.append(f"{DIGITAL_CHANNEL_LABELS[field]}: actual={current_value!r}, expected={target_value!r}")
    return differences


def correct_digital_channel_service_fields(
    main_hwnd: int,
    model_line: str,
    values: list[HyteraChannelValues],
    progress: Callable[[str], None] | None = None,
) -> tuple[int, list[str]]:
    """Sets five safely repairable XLS fields (Rx Only, Color Code, frequencies, Power) plus
    the 9 Digital Channel fields the XLS format doesn't cover - rx_group_list, tx_contact_name,
    roam_list, auto_start_roam, slot_operation, pseudo_trunk_designated_tx,
    ip_multi_site_connect, location_info_revert_channel, rrs_revert_channel - assuming that
    call already ran first and
    rebuilt every position in `values`' own order with a matching Channel Alias (see its own
    docstring). `values` and the
    live tree MUST already be the same length/order for this to make sense - this never adds,
    deletes, or renames anything, only writes into whichever record is already open at each
    position.

    Deliberately does NOT call set_digital_channel_fields() (which also rewrites Channel Alias
    every time, wrapped in the _watch_for_alias_error() machinery this whole two-phase approach
    exists to avoid needing at all) - never writes Channel Alias, so it is never touched again
    after the XLS import and the "The alias exist!" SendMessage deadlock
    this module fought all session literally cannot happen here.

    Same skip-if-already-correct and verify-after-navigate-away/retry-up-to-_MAX_COMMIT_ATTEMPTS
    mechanics as _sync_channel_category()'s own overwrite loop (see its docstring on why a
    single write isn't always trusted to have committed), just without that loop's own
    alias-collision recovery branch, which has nothing to do here since Channel Alias is never
    part of what gets written.

    Two further, explicitly requested refinements over a plain "rewrite all fields every
    time a channel isn't already fully correct" pass: (1) each retry attempt only writes the
    SPECIFIC fields still wrong against the latest known state (starting from the initial read,
    then each attempt's own post-navigate recheck) - "Beim manuellen durchklicken nur das
    klicken, was falsch ist" - rather than reissuing all 9 combo/checkbox writes whenever even
    one of them differs; (2) Channel Alias remains the positional safety check and a mismatch
    still requires the XLS import, because renaming live can collide with another Alias and
    deadlock CPS. With the Alias confirmed, Color Code, both frequencies, and Power are safe to
    repair individually through their controls, avoiding a full re-import. Rx Only is also
    verified/repaired here because every Digital record is already visited for service fields;
    Analog remains XLS-only to avoid a pass whose sole purpose would be that checkbox.

    Returns (corrected_count, failed_names)."""
    if not values:
        return 0, []
    labels = DIGITAL_CHANNEL_LABELS
    corrected = 0
    failed: list[str] = []
    # Same "right after an Import returns" navigation risk as _sync_channel_category()'s own
    # first call - see _navigate_to_channel_resilient()'s own docstring.
    _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", 0)
    time.sleep(0.3)
    for index, target in enumerate(values):
        next_index = index + 1 if index + 1 < len(values) else 0
        current = read_digital_channel_fields(main_hwnd)
        if current.name != target.name:
            failed.append(target.name)
            if progress:
                progress(
                    f"Digital Channel {index + 1}/{len(values)} Services: FAILED - "
                    f"Channel Alias: actual={current.name!r}, expected={target.name!r}; "
                    f"run the channel import again: {target.name}"
                )
            _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", next_index)
            time.sleep(0.2)
            continue
        already_ok = (
            _xls_channel_fields_match(current, target)
            and current.rx_only == target.rx_only
            and current.rx_group_list == target.rx_group_list
            and current.tx_contact_name == target.tx_contact_name
            and current.roam_list == target.roam_list
            and current.auto_start_roam == target.auto_start_roam
            and current.slot_operation == target.slot_operation
            and current.pseudo_trunk_designated_tx == target.pseudo_trunk_designated_tx
            and current.ip_multi_site_connect == target.ip_multi_site_connect
            and current.location_info_revert_channel == target.location_info_revert_channel
            and current.rrs_revert_channel == target.rrs_revert_channel
        )
        if already_ok:
            corrected += 1
            if progress:
                progress(f"Digital Channel {index + 1}/{len(values)} Services already correct: {target.name}")
            _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", next_index)
            time.sleep(0.2)
            continue

        committed_ok = False
        write_error: HyteraAutomationError | None = None
        known = current
        for attempt in range(1, _MAX_COMMIT_ATTEMPTS + 1):
            write_error = None
            try:
                content_hwnd = _find_content_dialog(main_hwnd, "Digital Channel")
                if known.rx_only != target.rx_only:
                    _set_checkbox(
                        content_hwnd, _find_value_control(content_hwnd, labels["rx_only"]), target.rx_only
                    )
                if known.color_code != target.color_code:
                    _set_combo_by_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["color_code"]), target.color_code
                    )
                if not _frequencies_match(known.rx_frequency_mhz, target.rx_frequency_mhz):
                    _set_edit_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["rx_frequency"]), target.rx_frequency_mhz
                    )
                if not _frequencies_match(known.tx_frequency_mhz, target.tx_frequency_mhz):
                    _set_edit_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["tx_frequency"]), target.tx_frequency_mhz
                    )
                if known.power_level != target.power_level:
                    _set_combo_by_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["power_level"]), target.power_level
                    )
                if target.rx_group_list is not None and known.rx_group_list != target.rx_group_list:
                    _set_combo_by_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["rx_group_list"]), target.rx_group_list
                    )
                if target.tx_contact_name is not None and known.tx_contact_name != target.tx_contact_name:
                    _set_combo_by_text(
                        content_hwnd,
                        _find_value_control(content_hwnd, labels["tx_contact_name"]),
                        target.tx_contact_name,
                    )
                if known.ip_multi_site_connect != target.ip_multi_site_connect:
                    _set_checkbox(
                        content_hwnd,
                        _find_value_control(content_hwnd, labels["ip_multi_site_connect"]),
                        target.ip_multi_site_connect,
                    )
                if known.roam_list != target.roam_list or known.auto_start_roam != target.auto_start_roam:
                    # Enabling writes the real list before Auto Start Roam because the checkbox
                    # is disabled while the combo is None. Clearing must use the reverse order
                    # for exactly the same reason. Treat both fields as one state transition.
                    #
                    # IP Multi-site Connect must already be set BEFORE this - confirmed live
                    # (the user found this directly in CPS): the Roam List combo's own item
                    # list only ever contains "None" while IP Multi-site Connect is unchecked,
                    # and only shows the real configured roam lists once it's checked. Setting
                    # Roam List first (the original order) always failed to find any real
                    # target list as a result. Location Info Revert Channel/RRS Revert Channel
                    # are deliberately written AFTER this whole block, not interleaved between
                    # IP Multi-site Connect and Roam List - this exact three-field sequence was
                    # already fragile enough to need its own live debugging once; nothing
                    # unrelated gets inserted into the middle of it again.
                    if target.roam_list is None:
                        # Auto Start Roam becomes disabled as soon as the combo is set to None,
                        # so clear the checkbox first while the old real list is still selected.
                        if known.auto_start_roam:
                            _set_checkbox(
                                content_hwnd,
                                _find_value_control(content_hwnd, labels["auto_start_roam"]),
                                False,
                            )
                        if known.roam_list is not None:
                            _set_combo_by_text(
                                content_hwnd, _find_value_control(content_hwnd, labels["roam_list"]), "None"
                            )
                    else:
                        _set_combo_by_text(
                            content_hwnd, _find_value_control(content_hwnd, labels["roam_list"]), target.roam_list
                        )
                        _set_checkbox(
                            content_hwnd,
                            _find_value_control(content_hwnd, labels["auto_start_roam"]),
                            target.auto_start_roam,
                        )
                if known.location_info_revert_channel != target.location_info_revert_channel:
                    _set_combo_by_text(
                        content_hwnd,
                        _find_value_control(content_hwnd, labels["location_info_revert_channel"]),
                        target.location_info_revert_channel,
                    )
                if known.rrs_revert_channel != target.rrs_revert_channel:
                    _set_combo_by_text(
                        content_hwnd,
                        _find_value_control(content_hwnd, labels["rrs_revert_channel"]),
                        target.rrs_revert_channel,
                    )
                if known.slot_operation != target.slot_operation:
                    _set_combo_by_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["slot_operation"]), target.slot_operation
                    )
                if known.pseudo_trunk_designated_tx != target.pseudo_trunk_designated_tx:
                    _set_combo_by_text(
                        content_hwnd,
                        _find_value_control(content_hwnd, labels["pseudo_trunk_designated_tx"]),
                        target.pseudo_trunk_designated_tx,
                    )
            except HyteraAutomationError as exc:
                write_error = exc
            time.sleep(0.3)
            _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", next_index)
            time.sleep(0.2)
            _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", index)
            time.sleep(0.2)
            recheck = read_digital_channel_fields(main_hwnd)
            known = recheck
            committed_ok = write_error is None and (
                _xls_channel_fields_match(recheck, target)
                and recheck.rx_only == target.rx_only
                and recheck.rx_group_list == target.rx_group_list
                and recheck.tx_contact_name == target.tx_contact_name
                and recheck.roam_list == target.roam_list
                and recheck.auto_start_roam == target.auto_start_roam
                and recheck.slot_operation == target.slot_operation
                and recheck.pseudo_trunk_designated_tx == target.pseudo_trunk_designated_tx
                and recheck.ip_multi_site_connect == target.ip_multi_site_connect
                and recheck.location_info_revert_channel == target.location_info_revert_channel
                and recheck.rrs_revert_channel == target.rrs_revert_channel
            )
            if committed_ok or attempt == _MAX_COMMIT_ATTEMPTS:
                break
        if committed_ok:
            corrected += 1
        else:
            failed.append(target.name)
        if progress:
            if committed_ok:
                status = ""
            elif write_error is not None:
                status = f" - FAILED: {write_error}"
            else:
                differences = (
                    _xls_channel_field_differences(known, target)
                    + _digital_service_field_differences(known, target)
                )
                detail = "; ".join(differences) if differences else "re-reading showed no field difference"
                status = f" - FAILED after several attempts ({detail})"
            progress(f"Digital Channel {index + 1}/{len(values)} Services set: {target.name}{status}")
        _navigate_to_channel_resilient(main_hwnd, model_line, "Digital Channel", next_index)
        time.sleep(0.2)
    return corrected, failed


def correct_analog_channel_service_fields(
    main_hwnd: int,
    model_line: str,
    values: list[HyteraAnalogChannelValues],
    progress: Callable[[str], None] | None = None,
) -> tuple[int, list[str]]:
    """Sets the one Analog Channel field the XLS import doesn't cover - Scan List (see
    HyteraAnalogChannelValues.scan_list's own docstring, and the "Digitale Kanäle ... die Roam
    List und Analoge Kanäle die Scan List" goal it serves) - assuming
    sync_channels_via_import() already ran first and rebuilt every position in `values`' own
    order with a matching Channel Alias. A direct, much narrower structural mirror of
    correct_digital_channel_service_fields() - see its own docstring for the shared "skip an
    already-correct record"/verify-after-navigate-away/retry-up-to-_MAX_COMMIT_ATTEMPTS
    mechanics and why Channel Alias itself is never rewritten here; only ONE field here
    instead of nine, since frequencies/Power/Rx Only are already covered by the XLS import for
    Analog and Analog never had any other click-only field before this. No confirmed-live
    ordering dependency on any other field the way Digital's own Roam List/IP Multi-site
    Connect/Auto Start Roam sequencing needs - see set_analog_channel_fields()'s own docstring.

    Also re-verifies/repairs rx_frequency_mhz/tx_frequency_mhz here - unlike Digital, Analog's
    frequencies are normally only ever set once, by the XLS import (see this function's own
    module-docstring reference), with no post-import re-check; this is the one place every
    Analog record is already visited afterwards, so it doubles as that missing safety net (the
    same "verify a written frequency actually committed" request Digital's own
    correct_digital_channel_service_fields() already satisfies). Because of this, a record is
    no longer skipped purely for having `target.scan_list is None` - its frequencies still need
    checking even when there's no Scan List to set.

    Returns (corrected_count, failed_names)."""
    if not values:
        return 0, []
    labels = ANALOG_CHANNEL_LABELS
    corrected = 0
    failed: list[str] = []
    _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", 0)
    time.sleep(0.3)
    for index, target in enumerate(values):
        next_index = index + 1 if index + 1 < len(values) else 0
        current = read_analog_channel_fields(main_hwnd)
        if current.name != target.name:
            failed.append(target.name)
            if progress:
                progress(
                    f"Analog Channel {index + 1}/{len(values)} Services: FAILED - "
                    f"Channel Alias: actual={current.name!r}, expected={target.name!r}; "
                    f"run the channel import again: {target.name}"
                )
            _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", next_index)
            time.sleep(0.2)
            continue
        scan_list_ok = target.scan_list is None or current.scan_list == target.scan_list
        frequencies_ok = (
            _frequencies_match(current.rx_frequency_mhz, target.rx_frequency_mhz)
            and _frequencies_match(current.tx_frequency_mhz, target.tx_frequency_mhz)
        )
        if scan_list_ok and frequencies_ok:
            corrected += 1
            if progress:
                progress(f"Analog Channel {index + 1}/{len(values)} Services already correct: {target.name}")
            _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", next_index)
            time.sleep(0.2)
            continue

        committed_ok = False
        write_error: HyteraAutomationError | None = None
        known = current
        for attempt in range(1, _MAX_COMMIT_ATTEMPTS + 1):
            write_error = None
            try:
                content_hwnd = _find_content_dialog(main_hwnd, "Analog Channel")
                if target.scan_list is not None and known.scan_list != target.scan_list:
                    _set_combo_by_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["scan_list"]), target.scan_list
                    )
                if not _frequencies_match(known.rx_frequency_mhz, target.rx_frequency_mhz):
                    _set_edit_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["rx_frequency"]), target.rx_frequency_mhz
                    )
                if not _frequencies_match(known.tx_frequency_mhz, target.tx_frequency_mhz):
                    _set_edit_text(
                        content_hwnd, _find_value_control(content_hwnd, labels["tx_frequency"]), target.tx_frequency_mhz
                    )
            except HyteraAutomationError as exc:
                write_error = exc
            time.sleep(0.3)
            _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", next_index)
            time.sleep(0.2)
            _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", index)
            time.sleep(0.2)
            recheck = read_analog_channel_fields(main_hwnd)
            known = recheck
            committed_ok = write_error is None and (
                (target.scan_list is None or recheck.scan_list == target.scan_list)
                and _frequencies_match(recheck.rx_frequency_mhz, target.rx_frequency_mhz)
                and _frequencies_match(recheck.tx_frequency_mhz, target.tx_frequency_mhz)
            )
            if committed_ok or attempt == _MAX_COMMIT_ATTEMPTS:
                break
        if committed_ok:
            corrected += 1
        else:
            failed.append(target.name)
        if progress:
            if committed_ok:
                status = ""
            elif write_error is not None:
                status = f" - FAILED: {write_error}"
            else:
                status = (
                    f" - FAILED after several attempts "
                    f"(Scan List actual={known.scan_list!r}, expected={target.scan_list!r}; "
                    f"RX actual={known.rx_frequency_mhz!r}, expected={target.rx_frequency_mhz!r}; "
                    f"TX actual={known.tx_frequency_mhz!r}, expected={target.tx_frequency_mhz!r})"
                )
            progress(f"Analog Channel {index + 1}/{len(values)} Services set: {target.name}{status}")
        _navigate_to_channel_resilient(main_hwnd, model_line, "Analog Channel", next_index)
        time.sleep(0.2)
    return corrected, failed


# --- Single-Contact grid automation (manual/one-off use only - see sync_contacts_via_import())
#
# Everything below this point drives the Contact grid directly via real coordinate-based mouse/
# keyboard input, the ORIGINAL mechanism this module used before export_contact_list()/
# import_contact_list() above were discovered - kept for one-off manual fixes (e.g. adding a
# single Contact by hand from a script) where spinning up a whole export/edit/import round
# trip would be overkill, but no longer used by clear_and_fill_from_csv()'s own Contact sync.

_UMLAUT_TRANSLITERATION = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
)


def _transliterate_ascii(text: str) -> str:
    """Best-effort plain-ASCII rendering of `text` - German umlauts spelled out (ä->ae, ö->oe,
    ü->ue, ß->ss), anything else non-ASCII dropped outright. Originally added for the Contact
    grid's own real-keystroke text entry (add_contact(), below) - explicitly requested after a
    real Ctrl+A there was confirmed live to trigger the app's own global "Save As" menu
    accelerator instead of landing in a field (see _set_edit_text()'s own docstring for the
    same lesson learned on a different form). Still used by build_reconciled_contact_rows()
    above for the SAME reason even though that path no longer sends any real keystrokes at
    all - an Excel cell value could still, in principle, contain something CPS's own Import
    parser mishandles if it's not plain ASCII, and there's no reason to find out the hard way
    twice."""
    return text.translate(_UMLAUT_TRANSLITERATION).encode("ascii", errors="ignore").decode("ascii")


_SEND_KEYS_SPECIAL = set("+^%~(){}")


def _send_literal_text(text: str) -> None:
    """send_keys() a plain literal string, escaping every character pywinauto's own key-sequence
    syntax treats specially (+^%~(){}) - contact names are short, plain words in practice, but
    escaping unconditionally costs nothing and avoids either a send_keys() syntax error or,
    worse, an accidental modifier-key combination reaching the app (exactly the kind of surprise
    this module avoids everywhere else - see _transliterate_ascii()'s own docstring).

    `with_spaces=True` - confirmed live this was needed: pywinauto's own send_keys() silently
    DROPS a literal space character by default (treats it as an argument separator, not a key
    to actually press), which without this turned "DMR+ Reflector" into "DMR+Reflector" the
    first time this function was exercised against a real Contact."""
    escaped = "".join(f"{{{ch}}}" if ch in _SEND_KEYS_SPECIAL else ch for ch in text)
    if escaped:
        send_keys(escaped, pause=0.02, with_spaces=True)


# Real SCREEN-PIXEL offsets from the main window's own top-left corner (win32gui.GetWindowRect
# (main_hwnd)[:2]) - confirmed live, repeatedly, against a real 1622x1021 (on a 1920x1200
# screen) main window at (182, 182). Unlike every other form in this module (whose own internal
# coordinate space is NOT real screen pixels - see the module docstring), the Contact page's own
# GetWindowRect() DOES correspond to genuine screen pixels, confirmed by comparing it against
# GetSystemMetrics()'s own real screen size. These WILL need recalibrating if the main window is
# ever resized/moved to a different geometry than the one this module was developed against -
# there is no known robust, resolution-independent way to find a specific grid CELL's own screen
# position without them, since the grid has zero child windows to query directly.
_CONTACT_ALIAS_CLICK_DX = 460
_CONTACT_CALL_ID_CLICK_DX = 685
_CONTACT_LAST_VISIBLE_ROW_DY = 588
_CONTACT_SCROLLBAR_DOWN_ARROW_DX = 796
_CONTACT_SCROLLBAR_DOWN_ARROW_DY = 596
# Comfortably more clicks than any realistic Contact list could need to reach its own true end
# from anywhere above it - clicking a scrollbar's down-arrow past the real bottom is a harmless
# no-op (confirmed live), so an overshoot here costs nothing.
_CONTACT_SCROLL_TO_BOTTOM_CLICKS = 100


def _find_contact_controls(content_hwnd: int) -> tuple[int, int, int]:
    """(grid_hwnd, add_button_hwnd, sort_checkbox_hwnd) on the Contact page's own content
    dialog. The Add button is matched by EXACT text "&Add" - a second, unrelated button
    labelled "Add >>" also lives on this same content dialog (belongs to a separate "Favorite
    Contact List" sub-section further down the same page, its own dual-listbox pair, nothing to
    do with the main Contact grid at all) and would silently be clicked instead by any looser
    substring match (confirmed live - harmless when it happened, since nothing was selected in
    that OTHER section's own Available list at the time, but not something to rely on). The
    sort checkbox is found via _find_value_control() using its own Static label "Contact List
    Sort" - the checkbox itself reports its own GetWindowText() as the literal placeholder
    "Check1", not anything referencing sorting."""
    grid_hwnd = None
    add_btn = None
    for hwnd in _child_windows(content_hwnd):
        cls = win32gui.GetClassName(hwnd)
        if cls == "MFCGridCtrl":
            grid_hwnd = hwnd
        elif cls == "Button" and win32gui.GetWindowText(hwnd) == "&Add":
            add_btn = hwnd
    if grid_hwnd is None:
        raise HyteraAutomationError("Contact grid (MFCGridCtrl) not found.")
    if add_btn is None:
        raise HyteraAutomationError('"&Add" button not found in the Contact grid.')
    sort_checkbox = _find_value_control(content_hwnd, "Contact List Sort")
    return grid_hwnd, add_btn, sort_checkbox


def _set_contact_list_sort(checkbox_hwnd: int, sorted_: bool) -> None:
    """Sets the Contact page's own "Contact List Sort" checkbox via a plain BM_CLICK (only
    toggles if it isn't already in the requested state). CONFIRMED LIVE this does NOT cause any
    live re-sorting of the CPS editor's own grid display at all (adding a Contact while this was
    checked still just appended at the true end, exactly like with it unchecked) - it's a
    DEVICE-side runtime flag only (per the operator's own live confirmation: "im Gerät sind die
    Kontakte sortiert, kann sein, dass sie das im CPS nicht sind"), read by the radio itself when
    displaying its own Contacts menu, not something this module needs to fight for correct
    on-screen ordering here. Still set to checked at the end of a sync run regardless (see
    sync_contacts_via_import()'s own docstring) since that's the actual desired on-device
    behavior."""
    current = win32gui.SendMessage(checkbox_hwnd, BM_GETCHECK, 0, 0) == BST_CHECKED
    if current != sorted_:
        win32gui.SendMessage(checkbox_hwnd, BM_CLICK, 0, 0)
        time.sleep(0.2)


def add_contact(main_hwnd: int, values: HyteraContactValues) -> None:
    """Adds ONE new Group Call Contact row to the CURRENTLY OPEN Contact grid page via real
    coordinate-based mouse/keyboard input - see this subsection's own header comment: kept for
    one-off/manual use only, NOT used by sync_contacts_via_import() above, which reconciles the
    whole roster via Export/Import instead. The full, hard-won sequence - every step fixes one
    specific, confirmed-live failure mode:

    1. REQUIRES the Contact page's own "Contact List Sort" checkbox to already be OFF (caller's
       job): with sort on, a newly Added row can land ANYWHERE in the grid's own alphabetical
       order instead of predictably at the end (this DOES still apply here even though
       _set_contact_list_sort()'s own docstring notes sort has no LIVE re-sort effect - the
       distinction is that a FRESH row's own initial position still depends on it), and this
       function has no way to find a cell it can't first locate on screen. With sort off, a
       fresh row always lands at the true end of the list (insertion order), which combined
       with step 2 always lands it in the exact same bottom-of-viewport screen position.
    2. Clicks the grid's own "&Add" button (BM_CLICK - a real Win32 Button, unlike the grid
       itself, so this part IS plain SendMessage) - confirmed live to append a new row with
       sensible defaults (Call Alias "Call N", Call Type "Group Call" - already exactly what
       every contact this module creates needs, so it's never touched - Call ID "N").
    3. Scrolls the grid to its own true bottom by clicking its own custom-drawn scrollbar's
       down-arrow _CONTACT_SCROLL_TO_BOTTOM_CLICKS times. Confirmed live that this is the ONLY
       thing that actually scrolls this grid's own row viewport: real mouse-wheel input scrolls
       the OUTER PAGE instead (this Contact page has a second, unrelated "Favorite Contact List"
       section further down the very same scrollable page - a wheel event over the grid was
       confirmed live to scroll past the grid entirely and reveal that other section instead),
       and neither Page Down nor repeated Down-arrow keypresses moved the grid's own
       selection/view at all once tried live, even with genuine cell-level keyboard focus
       already established.
    4. _attach_foreground()s the main window, then _real_click()s the Call Alias cell TWICE in
       one motion (double=True) at its own now-known, fixed bottom-of-viewport screen position.
    5. `{HOME}` then `{SHIFT+END}` (send_keys) to select the cell's own existing default text -
       explicitly NOT Ctrl+A: confirmed live, more than once, that a real Ctrl+A here escapes
       the cell and reaches the app's own global menu accelerator table instead, triggering an
       unexpected "Save As" dialog.
    6. Types `values.name`, transliterated to plain ASCII, then `{ENTER}` to commit; repeats
       steps 4-6 for the Call ID cell (`_CONTACT_CALL_ID_CLICK_DX`), typing `values.call_id`.
    7. Checks for (and raises on) a resulting "Call ID exists!"/similar CPS validation dialog
       after each field - confirmed live, the hard way (back when this was still the ONLY
       Contact-writing mechanism this module had, before sync_contacts_via_import() replaced it
       for bulk/reconcile use), that a Call ID collision left a half-written row behind when
       this check didn't exist yet."""
    main_rect = win32gui.GetWindowRect(main_hwnd)
    alias_x = main_rect[0] + _CONTACT_ALIAS_CLICK_DX
    call_id_x = main_rect[0] + _CONTACT_CALL_ID_CLICK_DX
    row_y = main_rect[1] + _CONTACT_LAST_VISIBLE_ROW_DY
    scroll_x = main_rect[0] + _CONTACT_SCROLLBAR_DOWN_ARROW_DX
    scroll_y = main_rect[1] + _CONTACT_SCROLLBAR_DOWN_ARROW_DY

    content_hwnd = _find_content_dialog(main_hwnd, "Contact")
    _, add_btn, _sort_checkbox = _find_contact_controls(content_hwnd)
    win32gui.SendMessage(add_btn, BM_CLICK, 0, 0)
    time.sleep(0.3)

    current_tid, target_tid = _attach_foreground(main_hwnd)
    try:
        win32api.SetCursorPos((scroll_x, scroll_y))
        time.sleep(0.1)
        for _ in range(_CONTACT_SCROLL_TO_BOTTOM_CLICKS):
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(0.01)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            time.sleep(0.01)
        time.sleep(0.3)

        _real_click(alias_x, row_y, double=True)
        time.sleep(0.2)
        send_keys("{HOME}+{END}", pause=0.02)
        _send_literal_text(_transliterate_ascii(values.name))
        send_keys("{ENTER}", pause=0.02)
        time.sleep(0.2)
        alias_error = _dismiss_error_dialog_if_any(main_hwnd)
        if alias_error is not None:
            raise HyteraAutomationError(
                f"Hytera CPS rejected Call Alias {values.name!r}: {alias_error}"
            )

        _real_click(call_id_x, row_y, double=True)
        time.sleep(0.2)
        send_keys("{HOME}+{END}", pause=0.02)
        _send_literal_text(values.call_id)
        send_keys("{ENTER}", pause=0.02)
        time.sleep(0.2)
        id_error = _dismiss_error_dialog_if_any(main_hwnd)
        if id_error is not None:
            raise HyteraAutomationError(
                f"Hytera CPS rejected Call ID {values.call_id!r} for {values.name!r}: "
                f"{id_error} - the newly added grid entry probably still has "
                "a wrong/empty Call ID and should be checked/deleted manually."
            )
    finally:
        _detach_foreground(current_tid, target_tid)



def hytera_model_line(model_name: str) -> str:
    """The tree's own root label (e.g. "PD755") from a resolved HyteraModel.name (e.g.
    "PD755 UHF"/"PD755 VHF") - the real CPS groups both band variants of one product line
    under a single tree root using just the line name, never the VHF/UHF suffix cpgen's own
    model catalogue adds to tell the two apart (see hytera.py's HYTERA_MODELS) - confirmed
    live against a real PD755 UHF unit, whose own tree root read plain "PD755"."""
    return model_name.split(" ")[0]


def _sync_channel_category(
    main_hwnd: int,
    model_line: str,
    category: str,
    values: list,
    set_fields: Callable[[int, Any], None],
    read_fields: Callable[[int], Any],
    matches: Callable[[Any, Any], bool],
    progress: Callable[[str], None] | None,
    parent: str = "Channel",
) -> tuple[int, int, int, int, int, list[str]]:
    """Shared sync engine behind clear_and_fill_from_csv(), run once for "Digital Channel" and
    once for "Analog Channel" - both categories share the exact same tree/nav-bar mechanics
    (see the module docstring), only their own field-setting function and value type differ,
    which is why this takes `set_fields` (set_digital_channel_fields() or
    set_analog_channel_fields()) as a parameter instead of being duplicated per category.
    `values` items only need a `.name` attribute in common (both HyteraChannelValues and
    HyteraAnalogChannelValues have one).

    Rather than deleting everything and rebuilding from scratch, OVERWRITES as many of
    `category`'s own EXISTING channels as possible with `values` first (navigate_to_channel()
    + `set_fields()` per position, in tree order) - explicitly requested, to minimize
    delete/add churn against a device that refuses to delete its own last remaining record
    anyway (see clear_all_channels()'s own docstring). Only once every existing channel that
    CAN be overwritten has been:
    - if there are still loaded channels left over (more loaded than existing), the rest are
      ADDED fresh (add_channel());
    - if there are existing channels left over instead (more existing than loaded), the excess
      is DELETED from the end of the list (delete_last_channels()) - always leaving at least
      one behind if `values` is empty (clear_all_channels() is called directly in that case,
      since there's nothing to overwrite).

    Confirmed live (twice, across two separate full Digital Channel runs): a plain
    single-attempt navigate -> set fields -> navigate-away-to-commit sequence silently fails
    to commit roughly 1 in 4 records, with NO error of any kind - the tree simply keeps
    showing that position's OLD name. So every overwrite is immediately VERIFIED (navigating
    to the next position both commits it AND lets channel_names() read this position's own
    now-final name straight back) and RETRIED in place, same position, up to
    _MAX_COMMIT_ATTEMPTS times before being given up on and reported as a real failure -
    never silently claimed as done when it wasn't.

    Before writing anything, each position's own CURRENT fields are read (`read_fields()` -
    read_digital_channel_fields()/read_analog_channel_fields()) and compared against its own
    sync target (`matches()` - digital_channel_matches()/analog_channel_matches()); an
    already-correct record is left untouched entirely (no write, no verify-retry cycle at
    all) - explicitly requested as a performance optimization, since re-running a sync that's
    already mostly correct (the common case after the first successful run) was spending most
    of its own time rewriting records that didn't actually need it.

    Returns (overwrite_count, overwrite_success_count, added, deleted, failed_names) for the
    caller to fold into its own combined summary message."""
    if not values:
        deleted = clear_all_channels(main_hwnd, model_line, category, parent=parent)
        return 0, 0, 0, 0, deleted, []

    existing_names = channel_names(main_hwnd, model_line, category, parent)

    # Proactively remove any existing channel with NO counterpart anywhere in `values` (by
    # name) BEFORE any overwriting/renaming starts, rather than reacting to the collision it
    # would otherwise cause. CONFIRMED LIVE root cause of every Analog Channel collision seen
    # this session: Hytera CPS always keeps a factory-default "APRS 70CM" channel this project
    # then never generated (it does since DECISIONS #601, as a listening channel), sitting at
    # position 0 with no counterpart in `values` at all - which shifts every later position's
    # own name comparison off by one (existing[i+1] == values[i] for every i in the real
    # data), so the overwrite loop below tries to rename position 0 to values[0].name, which
    # already exists one position later, triggering a real "The alias exist!" MessageBox.
    # CONFIRMED LIVE, separately: that dialog is shown SYNCHRONOUSLY by Hytera CPS's own
    # EM_SETMODIFY handler, INSIDE the blocking SendMessage() call that sets the name field -
    # the calling thread is then stuck inside that call with no way to run its own dismiss
    # logic (a background-thread watcher polling _dismiss_error_dialog_if_any() concurrently
    # was tried and confirmed NOT to work: the dialog's own hwnd never changed even after 8+
    # seconds of polling, disproving the assumption that pywin32's SendMessage reliably
    # releases the GIL here). Deleting a channel, unlike renaming one, never triggers this
    # validation dialog at all, so removing true orphans upfront sidesteps the whole deadlock
    # entirely instead of trying to survive it - and as a side effect, re-aligns every
    # subsequent position for free (no index shift left to compensate for once the one
    # unmanaged extra record is gone).
    target_names = {value.name for value in values}
    orphan_indices = [i for i, name in enumerate(existing_names) if name not in target_names]
    # `existing_names` is already the authoritative tree snapshot here. Do not call
    # record_total(): immediately after a native import no record editor is open yet, so
    # there is deliberately no navigation bar from which record_total() could read a count.
    if orphan_indices and len(existing_names) > len(orphan_indices):
        if progress:
            progress(
                f"{category}: removing {len(orphan_indices)} existing entry/entries without "
                f"a counterpart in the new entries ..."
            )
        for orphan_index in reversed(orphan_indices):
            _navigate_to_channel_resilient(main_hwnd, model_line, category, orphan_index, parent)
            time.sleep(0.2)
            delete_current_channel(main_hwnd, category)
            time.sleep(0.3)
        existing_names = channel_names(main_hwnd, model_line, category, parent)

    overwrite_count = min(len(existing_names), len(values))
    if progress:
        progress(
            f"{category}: loaded {len(values)} entries, found {len(existing_names)} existing - "
            f"overwriting {overwrite_count} of them ..."
        )

    failed_names: list[str] = []
    overwrite_success_count = 0
    unchanged_count = 0
    if overwrite_count > 0:
        _navigate_to_channel_resilient(main_hwnd, model_line, category, 0, parent)
        time.sleep(0.3)
    for index in range(overwrite_count):
        target = values[index]
        next_index = index + 1 if index + 1 < overwrite_count else 0

        current = read_fields(main_hwnd)
        if matches(current, target):
            unchanged_count += 1
            overwrite_success_count += 1
            if progress:
                progress(f"{category} {index + 1}/{len(values)} already correct, skipped: {target.name}")
            _navigate_to_channel_resilient(main_hwnd, model_line, category, next_index, parent)
            time.sleep(0.2)
            continue

        committed_ok = False
        set_error: HyteraAutomationError | None = None
        for attempt in range(1, _MAX_COMMIT_ATTEMPTS + 1):
            set_error = None
            try:
                set_fields(main_hwnd, target)
            except HyteraAutomationError as exc:
                # CONFIRMED LIVE: an uncaught exception here (e.g. a real "The alias exist!"
                # collision - see set_digital_channel_fields()'s own docstring) used to abort
                # this WHOLE category's sync outright, taking down every position after it too
                # (and, upstream, the whole clear_and_fill_from_csv() run) over ONE bad channel.
                set_error = exc
                # CONFIRMED LIVE, explicitly requested: the actual root cause behind almost
                # every one of these collisions is a pure position-vs-name misalignment, not a
                # genuine duplicate - e.g. Hytera CPS always keeps a factory-default "APRS
                # 70CM" Analog Channel this project then never generated (it does since
                # DECISIONS #601), sitting at position 0 with no
                # counterpart in `values` at all, which throws every later position's own
                # name comparison off by one. `target.name` almost always already exists
                # verbatim somewhere LATER in the existing list (not yet reached/renamed by
                # this same loop) - so rather than just retrying the identical write and
                # colliding again, find and DELETE that specific still-existing channel first:
                # frees the name for the retry below, and shrinks the category by one, which
                # the tail add-missing logic further down (re-reading the real, current count
                # fresh, not the stale count from before this loop started) already compensates
                # for by adding a fresh replacement at the end if the category ends up short.
                if attempt < _MAX_COMMIT_ATTEMPTS:
                    names_now_for_delete = channel_names(main_hwnd, model_line, category, parent)
                    try:
                        blocker_index = names_now_for_delete.index(target.name)
                    except ValueError:
                        blocker_index = -1
                    if blocker_index > index:
                        _navigate_to_channel_resilient(main_hwnd, model_line, category, blocker_index, parent)
                        time.sleep(0.2)
                        delete_current_channel(main_hwnd, category)
                        time.sleep(0.3)
            time.sleep(0.3)
            _navigate_to_channel_resilient(main_hwnd, model_line, category, next_index, parent)
            time.sleep(0.2)
            names_now = channel_names(main_hwnd, model_line, category, parent)
            committed_ok = set_error is None and index < len(names_now) and names_now[index] == target.name
            if committed_ok or attempt == _MAX_COMMIT_ATTEMPTS:
                break
            _navigate_to_channel_resilient(main_hwnd, model_line, category, index, parent)
            time.sleep(0.2)
        if committed_ok:
            overwrite_success_count += 1
        else:
            failed_names.append(target.name)
        if progress:
            if committed_ok:
                status = ""
            elif set_error is not None:
                status = f" - FAILED: {set_error}"
            else:
                status = " - FAILED after several attempts"
            progress(f"{category} {index + 1}/{len(values)} overwritten: {target.name}{status}")

    # Re-read the real, CURRENT count rather than trusting the `existing_names` snapshot from
    # before the overwrite loop started - the collision-recovery step above can have deleted a
    # blocking channel mid-loop (see its own comment), leaving the category with fewer real
    # entries than that stale count would suggest; using the stale count here would under-count
    # how many still need to be added back at the tail.
    existing_names = channel_names(main_hwnd, model_line, category, parent)
    added = 0
    deleted = 0
    if len(values) > len(existing_names):
        for offset, target in enumerate(values[len(existing_names) :]):
            add_channel(main_hwnd, model_line, category, parent=parent)
            time.sleep(0.3)
            try:
                set_fields(main_hwnd, target)
            except HyteraAutomationError as exc:
                # Same reasoning as the overwrite loop above - one bad new channel (e.g. a real
                # alias/combo-value collision) must not abort every channel still queued after
                # it. The blank, freshly-Added record is left in place either way (never
                # deleted automatically - a human should look at exactly what CPS itself
                # rejected and why).
                failed_names.append(target.name)
                if progress:
                    progress(
                        f"{category} {len(existing_names) + offset + 1}/{len(values)} FAILED "
                        f"while creating: {target.name} ({exc})"
                    )
                continue
            time.sleep(0.3)
            added += 1
            if progress:
                progress(f"{category} {len(existing_names) + offset + 1}/{len(values)} created: {target.name}")
    elif len(existing_names) > len(values):
        to_delete = len(existing_names) - len(values)
        if progress:
            progress(f"{category}: deleting {to_delete} surplus old entries at the end of the list ...")
        deleted = delete_last_channels(main_hwnd, model_line, category, to_delete, parent)

    # The very last record touched (whichever it was - the last overwritten one, the last
    # newly added one, or unaffected if channels were only deleted) has no later
    # navigate_to_channel()/add_channel() call of its own to commit it - see
    # commit_current_channel()'s own docstring.
    commit_current_channel(main_hwnd, model_line, category, parent)

    # Order-independent final safety net covering the ADDED channels too (not individually
    # verified/retried above - new records insert at the front of the tree rather than being
    # appended, see add_channel()'s own docstring, so a per-position check the way the
    # overwrite loop above does wouldn't mean anything there): every name actually loaded from
    # Channels.csv should exist SOMEWHERE in the tree by now, regardless of position.
    final_names = set(channel_names(main_hwnd, model_line, category, parent))
    missing_names = [v.name for v in values if v.name not in final_names and v.name not in failed_names]
    failed_names.extend(missing_names)

    return overwrite_count, overwrite_success_count, unchanged_count, added, deleted, failed_names


def _format_sync_summary(category: str, result: tuple[int, int, int, int, int, list[str]]) -> str:
    overwrite_count, overwrite_success_count, unchanged_count, added, deleted, failed_names = result
    parts = [f"{overwrite_success_count} of {overwrite_count} existing channels overwritten"]
    if unchanged_count:
        parts.append(f"{unchanged_count} of them already correct (skipped)")
    if added:
        parts.append(f"{added} new channels created")
    if deleted:
        parts.append(f"{deleted} surplus old channels deleted")
    summary = f"{category}: " + ", ".join(parts) + "."
    if failed_names:
        summary += (
            f" WARNING: {len(failed_names)} channels could not be written reliably and "
            f"should be checked manually: {', '.join(failed_names)}."
        )
    return summary


def clear_and_fill_from_csv(
    main_hwnd: int,
    model_name: str,
    codeplug_dir: Path,
    radio_id: str,
    radio_alias: str,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Full sync run against the CPS window at `main_hwnd`: loads
    load_channels_from_csv(codeplug_dir), then fully replaces "Digital Channel" and "Analog
    Channel" together via sync_channels_via_import() (native Export/Import Conventional
    Channel XLS round-trip - see its own docstring), followed by
    correct_digital_channel_service_fields() for the handful of Digital Channel fields that
    XLS format doesn't cover. Rx Group List still uses the older _sync_channel_category() live-
    clicking overwrite loop (see its own docstring) - only Digital/Analog Channel had the
    Channel-Alias-collision deadlock this XLS approach was built to route around.

    `model_name` is a resolved HyteraModel.name (e.g. "PD755 UHF") - see hytera_model_line()
    for why only its line part is actually used for tree navigation. `progress`, if given, is
    called with a short German status string after each major step - config_gui.py's own
    Actions tab uses this to show live progress instead of a frozen button for the whole run.
    Returns a short combined summary string; raises HyteraAutomationError on anything that
    stops the run early - the caller is expected to show that directly to the operator rather
    than retry blindly (see the module docstring's own crash-avoidance notes on why this
    project treats this application as fragile).

    Enables every "Menu" item (except "Rent" - see set_general_menu_settings())
    and sets GPS/RRS position reporting (Accessories/Network - see set_general_accessories_settings()/
    set_general_network_settings()) FIRST, before every other edit - explicitly requested, no
    technical ordering dependency forces this, it's purely the operator's own priority. Then
    writes Radio ID/Radio Alias, then runs Contact, Rx Group List, Digital/Analog Channel import, Digital Channel
    and Analog Channel service-field correction, Roam List membership, Scan List membership, and finally Zone, in
    that fixed order - deliberately NOT the order those categories appear in the tree: a
    Digital Channel's own "Rx Group List"/"Tx Contact Name"/"Scan List/Roam List" fields
    (set_digital_channel_fields()) and an Analog Channel's own "Scan List" field
    (set_analog_channel_fields()) are ComboBoxes that only accept a value that's ALREADY a
    real, existing item (_set_combo_by_text()'s own "needs to already exist" check) - Contact,
    Rx Group List, Roam List, and now Scan List have to exist first for those references to
    resolve at all, and Rx Group List's own members likewise need their Contacts to already
    exist (see set_rx_group_list_fields()'s own docstring).

    Roam List programming is split into TWO passes around the Channel import, not one -
    explicitly requested after a real live run hit a genuine mutual dependency: "in Roam kann
    man Kanäle erst hinzufügen, wenn sie angelegt sind, in Channels kann man die Roaming-List
    erst eintragen, wenn sie existiert." Phase 1 (sync_roam_list_aliases()) runs right after
    load_channels_from_csv() but BEFORE the Channel import, creating every target Roam List's
    own Alias with no membership yet (channels don't exist yet at this point). Phase 2
    (sync_roam_lists()) runs after correct_digital_channel_service_fields(), rebuilding real
    membership only after channels exist and their roaming/IP-multisite settings are verified.
    The channel's "Scan List/Roam List" combo can resolve because Phase 1 already created each
    real Roam List Alias before the import.

    Scan List's own Phase 1 (sync_scan_list_aliases()) runs directly after Roam List's own
    Phase 1, also before the Channel import - explicitly requested, confirmed live by the
    project owner: every channel (digital AND analog) always has both Scan List and Roam List
    selectable in CPS, and that picker gets long - and less reliable for this module's own
    click-by-text automation - if stale Scan Lists from an earlier run are still present once
    Channel clicking/import begins. Scan List's own Phase 2 (sync_scan_lists()) runs directly
    after Roam List's own Phase 2, same "channels must exist first" reasoning and same
    Available/Members mechanism (confirmed live: the "Scan" record editor has the exact same
    2-SysListView32 Available/Members + Add/Remove shape as "Roam List"). Neither phase writes
    a channel's own Scan List combo value or the Analog Channel's own separate "Scan List"
    field - only the Scan List record's own membership, same scope Roam List Phase 2 has for
    Roam List's own record; whether a channel also needs its own Scan List reference to
    actually scan on the real device hasn't been confirmed live.

    Zone deliberately comes after Roam List/the Digital Channel service-field correction pass
    because every Zone member is likewise a reference to an already-existing Channel Alias, and
    nothing else downstream depends on Zone existing first.

    Rx Group List sync is SKIPPED ENTIRELY (existing Rx Group Lists left completely untouched)
    if RXGroups.csv has no members at all (e.g. no pinned talkgroups configured for this
    codeplug) - deliberately more conservative than _sync_channel_category()'s own normal
    "empty values -> clear_all_channels() down to 1" behavior for Digital/Analog Channel: that
    behavior is fine for a channel category (which realistically is never actually empty), but
    would otherwise WIPE every one of the operator's own real Rx Group Lists (e.g. "Franken")
    down to a single leftover the moment a codeplug simply has no pinned talkgroups - a much
    bigger, easier-to-trigger blast radius than this project's own "position-based overwrite"
    decision for a NON-empty target list was ever meant to cover."""
    line = hytera_model_line(model_name)

    # Explicitly requested to run before every other edit in this whole function: Menu first,
    # then GPS/RRS (Accessories+Network) - neither depends on anything CSV-derived (Contact/
    # Channel/Zone/...), so there's no ordering dependency forcing this position technically,
    # only the operator's own explicit priority.
    menu_checked, menu_still_disabled = set_general_menu_settings(main_hwnd, line)
    menu_summary = f"Menu: {menu_checked} items enabled, {menu_still_disabled} still locked."
    if progress:
        progress(f"Menu done - {menu_summary}")

    set_general_accessories_settings(main_hwnd, line)
    set_general_network_settings(main_hwnd, line, read_aprs_control_center_id(codeplug_dir))
    if progress:
        progress("GPS/RRS (Accessories/Network) done.")

    set_radio_identity(main_hwnd, line, radio_id, radio_alias)
    identity_summary = f"Radio: ID {radio_id}, Alias {radio_alias}."
    if progress:
        progress(f"Radio ID and Radio Alias set: {radio_id} / {radio_alias}")

    # A plain manually-cleaned mkdtemp(), not tempfile.TemporaryDirectory()'s own context
    # manager - confirmed live that CPS itself briefly still holds its own file handle open on
    # the just-imported file for a moment after "Import successfully" already returned control
    # to this process, which made TemporaryDirectory's own strict __exit__ cleanup raise a real
    # PermissionError ("wird von einem anderen Prozess verwendet"). ignore_errors=True here
    # instead - a leftover temp dir under the OS's own temp folder is harmless clutter, not
    # worth failing an otherwise-successful sync run over.
    scratch = tempfile.mkdtemp(prefix="cpgen_hytera_contact_")
    try:
        talkgroup_count, manual_added, manual_renamed = sync_contacts_via_import(
            main_hwnd, model_name, codeplug_dir, Path(scratch), progress
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    contact_summary = (
        f"Contact: {talkgroup_count} talkgroups rebuilt, {manual_added} manual contacts "
        f"created, {manual_renamed} renamed."
    )
    if progress:
        progress("Contact done - starting Rx Group List ...")

    rx_group_values = load_rx_group_lists_from_csv(codeplug_dir)
    if rx_group_values:
        rx_group_result = _sync_channel_category(
            main_hwnd, line, "Rx Group List", rx_group_values,
            set_rx_group_list_fields, read_rx_group_list_fields, rx_group_list_matches, progress,
            parent="DMR Services",
        )
        if rx_group_result[-1]:
            raise HyteraAutomationError(
                "Rx Group Lists incomplete; channel import aborted: " + ", ".join(rx_group_result[-1]))
    else:
        rx_group_result = (0, 0, 0, 0, 0, [])
        if progress:
            progress("Rx Group List: no talkgroups loaded from RXGroups.csv - existing lists left unchanged.")
    if progress:
        progress("Rx Group List done - starting Digital Channel ...")

    digital_values, analog_values = load_channels_from_csv(codeplug_dir, model_name)
    available_channel_names = {value.name for value in digital_values} | {value.name for value in analog_values}
    # Hytera Roam Lists accept Digital Channels only. Resolving against the digital roster
    # discards analog/FM members from older or malformed RoamList.csv files.
    roam_values = load_roam_lists_from_csv(codeplug_dir, {value.name for value in digital_values})
    if progress:
        progress(
            f"Loaded {len(digital_values)} digital and {len(analog_values)} analog channels from "
            "Channels.csv - starting Roam List phase 1 (aliases only) ..."
        )
    # Roam List Phase 1: create/rename every target Roam List's own Alias BEFORE the Channel
    # import - see sync_roam_list_aliases()'s own docstring for why Roam List programming needs
    # two separate passes (a real live run hit the mutual Alias-before-Channel-fields /
    # Members-need-existing-Channels dependency between this and Phase 2 below).
    _, roam_alias_deleted = sync_roam_list_aliases(main_hwnd, line, roam_values, progress)
    if progress:
        progress("Roam List phase 1 done - starting Scan List phase 1 (aliases only) ...")
    # Scan List Phase 1: same reasoning as Roam List Phase 1 just above, run directly after it
    # and still before the Channel import/clicking - see sync_scan_list_aliases()'s own
    # docstring and this function's own docstring for why (keeps the Scan List/Roam List
    # picker short and correct during Channel clicking). Phase 2 (membership) runs later,
    # directly after Roam List's own Phase 2 - see sync_scan_lists()'s own docstring.
    scan_values = load_scan_lists_from_csv(codeplug_dir, available_channel_names)
    _, scan_alias_deleted = sync_scan_list_aliases(main_hwnd, line, scan_values, progress)
    if progress:
        progress("Scan List phase 1 done - starting channel import ...")
    # Digital/Analog Channel sync via the native Export/Import Conventional Channel XLS
    # round-trip (sync_channels_via_import()) instead of _sync_channel_category()'s own
    # live-clicking overwrite loop - see sync_channels_via_import()'s own docstring for why:
    # CONFIRMED LIVE, the position-based click-overwrite loop's Channel Alias write could
    # collide with Hytera CPS's own unmanaged factory-default "APRS 70CM" record, popping a
    # synchronous "The alias exist!" MessageBox INSIDE the blocking SendMessage() call that set
    # the field - a genuine deadlock (see set_digital_channel_fields()'s own docstring). The XLS
    # import is a full reconcile that never touches a live field control at all, so this can't
    # happen; the only cost is that its own file format doesn't cover Digital Channel's own Rx
    # Group List/Tx Contact Name/Slot Operation/Pseudo Trunk Designated TX/IP Multi-site
    # Connect, so correct_digital_channel_service_fields() below still has to set those 5
    # fields per position afterward - safely, since it never writes Channel Alias itself.
    channel_scratch = tempfile.mkdtemp(prefix="cpgen_hytera_channel_")
    try:
        digital_count, analog_count = sync_channels_via_import(
            main_hwnd, model_name, codeplug_dir, Path(channel_scratch), progress
        )
    finally:
        shutil.rmtree(channel_scratch, ignore_errors=True)

    if progress:
        progress("Channel import done - setting Digital Channel service fields (Rx Group List, Roam List, IP Multi-site Connect, ...) ...")
    digital_corrected, digital_failed = correct_digital_channel_service_fields(
        main_hwnd, line, digital_values, progress
    )
    # Analog Channel's own Scan List field, same "combo only needs its own Alias to already
    # exist" reasoning as Digital's Roam List combo just above - Scan List Phase 1 already
    # created every real Scan List Alias before the Channel import, so this can run right
    # alongside the digital pass, before Scan List Phase 2 (membership) below. Explicitly
    # requested end goal: "Digitale Kanäle im Kanaleditor die Roam List und Analoge Kanäle die
    # Scan List [bekommen]" - see correct_analog_channel_service_fields()'s own docstring.
    if progress:
        progress("Digital Channel service fields done - setting Analog Channel service field (Scan List) ...")
    analog_corrected, analog_failed = correct_analog_channel_service_fields(
        main_hwnd, line, analog_values, progress
    )
    # Fill membership only after every channel's Roam List, Auto Start Roam, and IP Multi-site
    # Connect fields have been clicked and verified. Phase 1 already made aliases selectable.
    if progress:
        progress("Channel service fields done - starting Roam List phase 2 (members) ...")
    roam_written, roam_deleted = sync_roam_lists(main_hwnd, line, roam_values, progress)
    roam_summary = f"Roam List: {roam_written} roam lists programmed, {roam_alias_deleted + roam_deleted} old ones deleted."
    # Scan List Phase 2 runs directly after Roam List's own Phase 2 - explicitly requested
    # ("machs direkt nach dem phase 2 durchgang auf die roam list") - see sync_scan_lists()'s
    # own docstring.
    if progress:
        progress("Roam List phase 2 done - starting Scan List phase 2 (members) ...")
    scan_written, scan_member_deleted = sync_scan_lists(main_hwnd, line, scan_values, progress)
    scan_summary = f"Scan List: {scan_written} scan lists programmed, {scan_alias_deleted + scan_member_deleted} old ones deleted."
    channel_summary = (
        f"Channel: {digital_count} digital and {analog_count} analog channels replaced via XLS "
        f"import, {digital_corrected} of {len(digital_values)} digital channels given "
        "service fields (Rx Group List/Tx Contact Name/Roam List/Slot Operation/...), "
        f"{analog_corrected} of {len(analog_values)} analog channels given a Scan List."
    )
    if digital_failed:
        channel_summary += (
            f" WARNING: {len(digital_failed)} digital channels could not get their service fields "
            f"set reliably and should be checked manually: {', '.join(digital_failed)}."
        )
    if analog_failed:
        channel_summary += (
            f" WARNING: {len(analog_failed)} analog channels could not get their Scan List set "
            f"reliably and should be checked manually: {', '.join(analog_failed)}."
        )
    zone_values = load_zones_from_csv(codeplug_dir, available_channel_names)
    if progress:
        progress(f"Channel done - programming {len(zone_values)} zones ...")
    zones_written, zones_deleted = sync_zones(main_hwnd, line, zone_values, progress)
    zone_summary = f"Zone: {zones_written} zones programmed, {zones_deleted} old zones deleted."
    return (
        menu_summary
        + " " + identity_summary
        + " " + contact_summary
        + " " + _format_sync_summary("Rx Group List", rx_group_result)
        + " " + roam_summary
        + " " + scan_summary
        + " " + channel_summary
        + " " + zone_summary
    )
