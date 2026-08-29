"""Drives Hytera's real desktop "Customer Programming Software" (CPS.exe) via Win32 GUI
automation - syncs its Digital Channel AND Analog Channel screens to an already-generated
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
PLUS 3 fixed-for-every-channel fields with no per-channel cpgen concept at all (Slot
Operation/Pseudo Trunk Designated TX/IP Multi-site Connect - see
DIGITAL_CHANNEL_SLOT_OPERATION's own module-level docstring for why those specifically are
worth setting anyway: standard BrandMeister/IPSC2-style multi-site DMR repeater-link
configuration, confirmed live to NOT already be a freshly-Added record's own factory default).
Digital Channel: Channel Alias, Color Code, Receive/Transmit Frequency, Power Level, Rx Only,
Rx Group List, Tx Contact Name, Slot Operation, Pseudo Trunk Designated TX, IP Multi-site
Connect. Analog Channel: Channel Alias, Receive/Transmit Frequency, Power Level, Rx+Tx CTCSS
Type/Tone (see HyteraAnalogChannelValues' own docstring on why a single CSV-sourced tone
applies to both). Every other field visible on either real form (Digital: Scan List/Roam List,
VOX, Option Board, Emergency System, Phone System, Tx Admit, Tx Time-out Time, encryption,
Mix Receive's own analog-style squelch sub-fields, ...; Analog: CDCSS, Signaling Type, Scan
List, Squelch modes, Auto Reset, encryption, ...) is deliberately left untouched at whatever
default a freshly-Added record gets - cpgen has no config concept mapping to any of them,
matching this project's own established convention elsewhere (see e.g. hytera.py's own module
docstring on cpsprogrammer.py leaving fields it has no data for at the manufacturer default).

Digital Channel's own record-editor form is a TALL, SCROLLABLE page (confirmed live - "Channel
Alias"/"Color Code" sit far above the visible viewport once scrolled down to, e.g., the "Mix
Receive" section's own CTCSS sub-fields) - this does NOT affect _find_value_control() at all:
every control's own GetWindowRect() stays fixed in this app's own internal coordinate space
regardless of current scroll position (unlike the Contact grid's own real screen-pixel
coordinates - see that section's own header comment), so a field can be found and written
whether or not it's currently scrolled into view.
"""

from __future__ import annotations

import csv
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import ctypes

import win32api
import win32con
import win32gui
import win32process
from pywinauto import Application
from pywinauto.keyboard import send_keys

WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
CB_SELECTSTRING = 0x014D
CB_GETCOUNT = 0x0146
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
    # Fixed for every digital channel this module generates - see DIGITAL_CHANNEL_SLOT_OPERATION
    # et al.'s own module-level docstring for why. Real ComboBox item text, confirmed live:
    # slot_operation is one of "Slot 1"/"Slot 2"/"Pseudo Trunk";
    # pseudo_trunk_designated_tx is one of "None"/"Slot 1"/"Slot 2".
    slot_operation: str
    pseudo_trunk_designated_tx: str
    ip_multi_site_connect: bool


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


@dataclass(frozen=True)
class HyteraRxGroupListValues:
    """One "Rx Group List" record's own Alias and ordered Members - see
    set_rx_group_list_fields()'s own docstring for the exact member-name matching convention
    this requires (each entry must already exist, verbatim, as a real Contact - see
    load_contacts_from_csv()/set_contact_fields())."""

    name: str
    members: list[str]  # exact "Available" listbox item text, in the desired final order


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
        return find_main_window(timeout=2.0)
    except HyteraAutomationError:
        pass
    if not CPS_LAUNCH_PATH.exists():
        raise HyteraAutomationError(
            f"Hytera CPS läuft nicht und die Verknüpfung wurde auch nicht gefunden unter "
            f"{CPS_LAUNCH_PATH} - bitte manuell starten."
        )
    if progress:
        progress(f"Hytera CPS läuft nicht - starte {CPS_LAUNCH_PATH.name} ...")
    os.startfile(str(CPS_LAUNCH_PATH))  # noqa: S606 - Windows-only, a .lnk needs shell resolution
    hwnd = find_main_window(timeout=launch_timeout)
    if progress:
        progress("Hytera CPS gestartet.")
    return hwnd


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
        raise HyteraAutomationError("Navigationsbaum (SysTreeView32) nicht gefunden.")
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


def _click_dialog_button(dialog_hwnd: int, button_text: str) -> None:
    for hwnd in _child_windows(dialog_hwnd):
        if win32gui.GetClassName(hwnd) == "Button" and win32gui.GetWindowText(hwnd) == button_text:
            win32gui.SendMessage(hwnd, BM_CLICK, 0, 0)
            return
    raise HyteraAutomationError(f'Knopf "{button_text}" im Dialog nicht gefunden.')


def _dismiss_error_dialog_if_any(main_hwnd: int) -> str | None:
    """Checks for (and safely dismisses, via OK) an unexpected error dialog owned by
    main_hwnd - e.g. Hytera CPS's own "The alias exist!" validation popup, confirmed live to
    appear when a Channel Alias write would collide with another channel that already has the
    exact same name, and to BLOCK THE WHOLE APP until dismissed: nothing else in this module
    was checking for it, so it silently hung the automation until the operator noticed and
    clicked OK by hand (confirmed live, twice). Returns the dialog's own message text if one
    was found and dismissed, else None. A no-op, single EnumWindows pass in the near-certain
    case that no such dialog is open - cheap enough to call after every Channel Alias write
    without meaningfully slowing a normal run down."""
    dialog = _find_owned_dialog(main_hwnd)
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
        win32gui.SendMessage(ok_button, BM_CLICK, 0, 0)
    return message or "Unbekannter Fehlerdialog"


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
        raise HyteraAutomationError("Read-Knopf in der Werkzeugleiste nicht gefunden.")
    if progress:
        progress("Lese Codeplug vom Funkgerät ...")
    toolbar.press_button(read_index)

    deadline = time.monotonic() + 10.0
    port_dialog = None
    while port_dialog is None and time.monotonic() < deadline:
        port_dialog = _find_owned_dialog(main_hwnd)
        if port_dialog is None:
            time.sleep(0.2)
    if port_dialog is None:
        raise HyteraAutomationError('Dialog "Communication Port" wurde nicht gefunden.')
    _click_dialog_button(port_dialog, "OK")

    deadline = time.monotonic() + timeout
    read_dialog = None
    while read_dialog is None and time.monotonic() < deadline:
        read_dialog = _find_owned_dialog(main_hwnd, exclude=port_dialog)
        if read_dialog is None:
            time.sleep(0.2)
    if read_dialog is None:
        raise HyteraAutomationError('Lese-Fortschrittsdialog ("Read") wurde nicht gefunden.')

    while time.monotonic() < deadline:
        ok_hwnd = None
        for hwnd in _child_windows(read_dialog):
            if win32gui.GetClassName(hwnd) == "Button" and win32gui.GetWindowText(hwnd) == "OK":
                ok_hwnd = hwnd
                break
        if ok_hwnd is not None and win32gui.IsWindowEnabled(ok_hwnd):
            win32gui.SendMessage(ok_hwnd, BM_CLICK, 0, 0)
            if progress:
                progress("Lesen vom Funkgerät abgeschlossen.")
            return
        time.sleep(0.3)
    raise HyteraAutomationError("Lesen vom Funkgerät hat das Zeitlimit überschritten.")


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


def _find_nav_bar(main_hwnd: int) -> int:
    """The OTHER "#32770" descendant (empty title, visible) holding Close/Print/Help/record-
    index/First/Previous/Next/Last/Add/Delete - identified by NOT having the content dialog's
    own title. Searched at any depth, same as _find_content_dialog()."""
    candidates = [
        hwnd
        for hwnd in _find_descendants_by_class(main_hwnd, "#32770")
        if win32gui.GetWindowText(hwnd) == "" and win32gui.IsWindowVisible(hwnd)
    ]
    if not candidates:
        raise HyteraAutomationError("Record navigation bar not found - is a channel editor open?")
    return candidates[0]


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
    this way."""
    children = _child_windows(content_hwnd)
    label_hwnd = None
    for hwnd in children:
        if win32gui.GetClassName(hwnd) != "Static" or win32gui.GetWindowText(hwnd) != label_text:
            continue
        label_x = _rect(hwnd)[0]
        if min_x is not None and label_x < min_x:
            continue
        if max_x is not None and label_x > max_x:
            continue
        label_hwnd = hwnd
        break
    if label_hwnd is None:
        raise HyteraAutomationError(f"Field label {label_text!r} not found on the current form.")

    lx1, ly1, lx2, ly2 = _rect(label_hwnd)
    label_mid_y = (ly1 + ly2) / 2

    best_hwnd = None
    best_dx = None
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
    if best_hwnd is None:
        raise HyteraAutomationError(f"No value control found to the right of field {label_text!r}.")
    return best_hwnd


EM_SETMODIFY = 0x00B8
EM_GETMODIFY = 0x00B8  # same value as EM_SETMODIFY - direction is which param is read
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
    win32gui.SendMessage(control_hwnd, WM_SETTEXT, 0, value)
    win32gui.SendMessage(control_hwnd, EM_SETMODIFY, 1, 0)


def _set_combo_by_text(content_hwnd: int, control_hwnd: int, value: str) -> None:
    """Selects `value` in a ComboBox by exact (case-insensitive) text match (CB_SELECTSTRING),
    focuses it (_focus_control()), and sends a synthetic CBN_SELCHANGE notification (WM_COMMAND
    to `content_hwnd`, the standard way a ComboBox's own parent dialog finds out its selection
    changed) - the ComboBox equivalent of _set_edit_text()'s own EM_SETMODIFY: CB_SELECTSTRING
    alone changes which item LOOKS selected but doesn't, by itself, notify the parent the way a
    real click/keystroke-driven selection would. Raises HyteraAutomationError if `value` isn't
    one of the combo's own existing items (e.g. a Rx Group List/Contact name that hasn't been
    created in this codeplug yet) rather than silently leaving the field at whatever it was."""
    result = win32gui.SendMessage(control_hwnd, CB_SELECTSTRING, -1, value)
    if result == -1:  # CB_ERR
        raise HyteraAutomationError(
            f"{value!r} isn't one of this ComboBox's own existing items - it needs to already "
            "exist in the CPS (e.g. under DMR Services > Rx Group List, or DMR Services > "
            "Contact) before a channel can reference it."
        )
    _focus_control(content_hwnd, control_hwnd)
    ctrl_id = win32gui.GetDlgCtrlID(control_hwnd)
    wparam = (CBN_SELCHANGE << 16) | (ctrl_id & 0xFFFF)
    win32gui.SendMessage(content_hwnd, win32con.WM_COMMAND, wparam, control_hwnd)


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
    "slot_operation": "Slot Operation",
    "pseudo_trunk_designated_tx": "Pseudo Trunk Designated TX",
    "ip_multi_site_connect": "IP Multi-site Connect",
}

# Fixed values every digital channel this module generates gets for 3 fields cpgen has no
# per-channel config concept for at all - standard BrandMeister/IPSC2-style multi-site DMR
# repeater-link configuration, explicitly requested rather than left at a freshly-Added
# record's own factory default (confirmed live: a fresh record leaves "Pseudo Trunk Designated
# TX" at "None" and "IP Multi-site Connect" unchecked - neither correct for how this project's
# own generated channels are meant to operate on a real multi-site BrandMeister network. "Slot
# Operation" already read "Pseudo Trunk" on the real, already-configured channel this was
# checked against, confirming that's the right real ComboBox item text either way).
DIGITAL_CHANNEL_SLOT_OPERATION = "Pseudo Trunk"
DIGITAL_CHANNEL_PSEUDO_TRUNK_DESIGNATED_TX = "Slot 2"
DIGITAL_CHANNEL_IP_MULTI_SITE_CONNECT = True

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
    "rx_ctcss_type": "Rx CTCSS/CDCSS Type",
    "rx_ctcss_tone": "CTCSS",
    "tx_ctcss_type": "Tx CTCSS/CDCSS Type",
    "tx_ctcss_tone": "CTCSS",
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
    range."""
    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    node = _channel_category_tree_node(win, model_name, category, parent)
    children = node.children()
    if index >= len(children):
        raise HyteraAutomationError(f"Kein Kanal an Position {index} vorhanden (nur {len(children)} vorhanden).")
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
        name = navigate_to_last_channel(main_hwnd, model_name, category, parent)
        if name is None:
            return deleted
        if record_total(main_hwnd) <= 1:
            return deleted
        delete_current_channel(main_hwnd)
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


def _nav_button(main_hwnd: int, index: int) -> int:
    """The nav bar's own Nth button HWND in left-to-right order - see the module docstring's
    own verified index map: 0=First, 1=Previous, 2=Next, 3=Last, 4=Add ("+"), 5=Delete ("X")."""
    nav_hwnd = _find_nav_bar(main_hwnd)
    buttons = sorted(
        (h for h in _child_windows(nav_hwnd) if win32gui.GetClassName(h) == "Button" and win32gui.GetWindowText(h) == ""),
        key=lambda h: _rect(h)[0],
    )
    if index >= len(buttons):
        raise HyteraAutomationError(f"Expected at least {index + 1} unlabeled nav buttons, found {len(buttons)}.")
    return buttons[index]


def _click_nav_button(main_hwnd: int, index: int) -> None:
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
    no longer calls this helper at all."""
    win32gui.SendMessage(_nav_button(main_hwnd, index), BM_CLICK, 0, 0)


def delete_current_channel(main_hwnd: int) -> None:
    _click_nav_button(main_hwnd, 5)


def go_to_first_channel(main_hwnd: int) -> None:
    _click_nav_button(main_hwnd, 0)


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
        last_error = f'Menüpunkt "Add" im Kontextmenü von "{category}" nicht gefunden (Versuch {attempt}/{max_attempts}).'
        time.sleep(0.3)
    if not added:
        raise HyteraAutomationError(last_error)

    after_names = channel_names(main_hwnd, model_name, category, parent)
    if len(after_names) != len(before_names) + 1:
        raise HyteraAutomationError(
            f'"Add" in "{category}" hat keinen neuen Kanal angelegt (vorher {len(before_names)}, '
            f"nachher {len(after_names)})."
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
    navigate_to_channel(main_hwnd, model_name, category, new_index, parent)


def record_count_text(main_hwnd: int) -> str:
    """The nav bar's own "N of M" Edit control text, e.g. "1 of 6" - used to detect "nothing
    left to delete" (M reaches 0) during clear_all_channels()."""
    nav_hwnd = _find_nav_bar(main_hwnd)
    edits = [h for h in _child_windows(nav_hwnd) if win32gui.GetClassName(h) == "Edit"]
    if not edits:
        raise HyteraAutomationError("Record-count field not found on the nav bar.")
    hwnd = edits[0]
    length = win32gui.SendMessage(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = win32gui.PyMakeBuffer(2 * (length + 1))
    win32gui.SendMessage(hwnd, WM_GETTEXT, length + 1, buf)
    return bytes(buf).decode("utf-16-le", errors="ignore").rstrip("\x00")


def record_total(main_hwnd: int) -> int:
    """The "M" in record_count_text()'s own "N of M" - the current category's total record
    count. Raises HyteraAutomationError if that text isn't in the expected shape (should
    never happen against a real, open record editor)."""
    text = record_count_text(main_hwnd)
    try:
        return int(text.rsplit(" of ", 1)[-1].strip())
    except (ValueError, IndexError):
        raise HyteraAutomationError(f'Unerwarteter Inhalt im Datensatzzähler: {text!r}.') from None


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
        if record_total(main_hwnd) <= 1:
            return deleted
        delete_current_channel(main_hwnd)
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
    whole run hanging indefinitely."""
    content_hwnd = _find_content_dialog(main_hwnd, "Digital Channel")
    labels = DIGITAL_CHANNEL_LABELS

    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["name"]), values.name)
    alias_error = _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(
            f"Hytera CPS hat den Channel Alias {values.name!r} abgelehnt: {alias_error}"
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
    _ANALOG_RX_MAX_X/_ANALOG_TX_MIN_X split (see ANALOG_CHANNEL_LABELS' own docstring)."""
    content_hwnd = _find_content_dialog(main_hwnd, "Analog Channel")
    labels = ANALOG_CHANNEL_LABELS

    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["name"]), values.name)
    alias_error = _dismiss_error_dialog_if_any(main_hwnd)
    if alias_error is not None:
        raise HyteraAutomationError(
            f"Hytera CPS hat den Channel Alias {values.name!r} abgelehnt: {alias_error}"
        )
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["rx_frequency"]), values.rx_frequency_mhz)
    _set_edit_text(content_hwnd, _find_value_control(content_hwnd, labels["tx_frequency"]), values.tx_frequency_mhz)
    _set_combo_by_text(content_hwnd, _find_value_control(content_hwnd, labels["power_level"]), values.power_level)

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


def read_digital_channel_fields(main_hwnd: int) -> HyteraChannelValues:
    """Reads the CURRENTLY OPEN digital channel record's own fields into a HyteraChannelValues
    - the read-side counterpart to set_digital_channel_fields(), used by
    _sync_channel_category() to skip rewriting (and skip the whole verify-and-retry commit
    cycle for) a record that already matches its own sync target - a real, measurable speedup
    once most channels are already correct, the common case for every run after the first.
    rx_group_list/tx_contact_name read back as None when the ComboBox's own current text is
    empty, matching HyteraChannelValues' own "None = unset" convention."""
    content_hwnd = _find_content_dialog(main_hwnd, "Digital Channel")
    labels = DIGITAL_CHANNEL_LABELS
    rx_group_list = _get_control_text(_find_value_control(content_hwnd, labels["rx_group_list"]))
    tx_contact_name = _get_control_text(_find_value_control(content_hwnd, labels["tx_contact_name"]))
    return HyteraChannelValues(
        name=_get_control_text(_find_value_control(content_hwnd, labels["name"])),
        color_code=_get_control_text(_find_value_control(content_hwnd, labels["color_code"])),
        rx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["rx_frequency"])),
        tx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["tx_frequency"])),
        power_level=_get_control_text(_find_value_control(content_hwnd, labels["power_level"])),
        rx_only=_get_checkbox_checked(_find_value_control(content_hwnd, labels["rx_only"])),
        rx_group_list=rx_group_list or None,
        tx_contact_name=tx_contact_name or None,
        slot_operation=_get_control_text(_find_value_control(content_hwnd, labels["slot_operation"])),
        pseudo_trunk_designated_tx=_get_control_text(
            _find_value_control(content_hwnd, labels["pseudo_trunk_designated_tx"])
        ),
        ip_multi_site_connect=_get_checkbox_checked(
            _find_value_control(content_hwnd, labels["ip_multi_site_connect"])
        ),
    )


def digital_channel_matches(current: HyteraChannelValues, target: HyteraChannelValues) -> bool:
    """Whether `current` (read_digital_channel_fields()'s own result) already matches `target`
    closely enough that rewriting it would be a no-op - frequencies compared numerically
    (_floats_close(), since this app always reformats a written frequency to 6 decimals on
    display - see that helper's own docstring), everything else compared as exact text/bool."""
    return (
        current.name == target.name
        and current.color_code == target.color_code
        and _floats_close(current.rx_frequency_mhz, target.rx_frequency_mhz)
        and _floats_close(current.tx_frequency_mhz, target.tx_frequency_mhz)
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
    return HyteraAnalogChannelValues(
        name=_get_control_text(_find_value_control(content_hwnd, labels["name"])),
        rx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["rx_frequency"])),
        tx_frequency_mhz=_get_control_text(_find_value_control(content_hwnd, labels["tx_frequency"])),
        power_level=_get_control_text(_find_value_control(content_hwnd, labels["power_level"])),
        ctcss_tone=ctcss_tone,
    )


def analog_channel_matches(current: HyteraAnalogChannelValues, target: HyteraAnalogChannelValues) -> bool:
    """Whether `current` (read_analog_channel_fields()'s own result) already matches `target`
    closely enough that rewriting it would be a no-op - same reasoning as
    digital_channel_matches()."""
    if current.name != target.name or current.power_level != target.power_level:
        return False
    if not _floats_close(current.rx_frequency_mhz, target.rx_frequency_mhz):
        return False
    if not _floats_close(current.tx_frequency_mhz, target.tx_frequency_mhz):
        return False
    if (current.ctcss_tone is None) != (target.ctcss_tone is None):
        return False
    if current.ctcss_tone is not None and not _floats_close(current.ctcss_tone, target.ctcss_tone):
        return False
    return True


def load_channels_from_csv(codeplug_dir: Path) -> tuple[list[HyteraChannelValues], list[HyteraAnalogChannelValues]]:
    """Reads this codeplug's own Channels.csv (cpsprogrammer.py's rendering - Hytera's ONLY
    generated output format, see hytera.py's own module docstring on why this manufacturer has
    no native cpgen-built format of its own) and returns (digital-channel values ready for
    set_digital_channel_fields(), analog-channel values ready for set_analog_channel_fields()),
    each in the CSV's own row order. Reads the already-generated file rather than recomputing
    from codeplug.channels directly, so this reuses cpsprogrammer.py's own contact/rx-group/
    color-code/name/CTCSS logic verbatim instead of re-deriving it a second time here.

    cpsprogrammer.py's own build_channel_rows() already excludes every listen_only channel
    from Channels.csv entirely (not merely left transmit-configured - see its own docstring),
    so every row this function sees is real, on-the-air channel data; HyteraChannelValues.rx_only
    is always False here for that same reason - there is nothing to signal listen-only for.

    An analog row's own "ctcss" column is "0" (cpsprogrammer.py's own convention for "no
    CTCSS configured" - see build_channel_rows()) or a real tone like "94.8" - mapped to
    HyteraAnalogChannelValues.ctcss_tone as None or that same string respectively, matching
    the CTCSS ComboBox's own real item text exactly (confirmed live: plain "94.8", no unit
    suffix)."""
    csv_path = codeplug_dir / "Channels.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} nicht gefunden - dieses Codeplug wurde noch nicht generiert.")
    digital: list[HyteraChannelValues] = []
    analog: list[HyteraAnalogChannelValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            rx = float(row["qrg"])
            tx = rx + float(row["shift"])
            power_level = "High" if row.get("pwr") == "H" else "Low"
            if row.get("type") == "d":
                digital.append(
                    HyteraChannelValues(
                        name=row["callsign"],
                        color_code=row.get("cc") or "1",
                        rx_frequency_mhz=f"{rx:.5f}",
                        tx_frequency_mhz=f"{tx:.5f}",
                        power_level=power_level,
                        rx_only=False,
                        rx_group_list=row.get("rxgroup2") or None,
                        tx_contact_name=row.get("txcontact2") or None,
                        slot_operation=DIGITAL_CHANNEL_SLOT_OPERATION,
                        pseudo_trunk_designated_tx=DIGITAL_CHANNEL_PSEUDO_TRUNK_DESIGNATED_TX,
                        ip_multi_site_connect=DIGITAL_CHANNEL_IP_MULTI_SITE_CONNECT,
                    )
                )
            elif row.get("type") == "a":
                ctcss_raw = row.get("ctcss") or "0"
                ctcss_tone = None if float(ctcss_raw) <= 0 else f"{float(ctcss_raw):.1f}"
                analog.append(
                    HyteraAnalogChannelValues(
                        name=row["callsign"],
                        rx_frequency_mhz=f"{rx:.5f}",
                        tx_frequency_mhz=f"{tx:.5f}",
                        power_level=power_level,
                        ctcss_tone=ctcss_tone,
                    )
                )
    return digital, analog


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
    index = win32gui.SendMessage(listbox_hwnd, LB_FINDSTRINGEXACT, -1, text)
    if index == -1:  # LB_ERR
        raise HyteraAutomationError(
            f"{text!r} ist kein vorhandener Eintrag in dieser Liste - erst als Contact anlegen "
            "(siehe add_contact()/add_contacts_from_csv())."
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
        raise HyteraAutomationError(f"Erwarte genau 2 ListBoxen im Rx Group List Formular, gefunden: {len(boxes)}.")
    return boxes[0], boxes[1]


def set_rx_group_list_fields(main_hwnd: int, values: HyteraRxGroupListValues) -> None:
    """Fills the CURRENTLY OPEN Rx Group List record editor's own Alias and Members - the Rx
    Group List counterpart to set_digital_channel_fields()/set_analog_channel_fields(), same
    "must navigate away to actually commit" caveat (see the module docstring).

    Every name in `values.members` must already exist as a real Contact's own Call Alias EXACTLY
    (case-insensitive match via the Available ListBox's own LB_FINDSTRINGEXACT, see
    _select_listbox_item()) - see HyteraRxGroupListValues' own docstring. Raises
    HyteraAutomationError immediately on the first member that isn't found, rather than silently
    skipping it - a caller's own add_contacts_from_csv() pass is expected to run BEFORE this one
    for exactly this reason (see clear_and_fill_from_csv()'s own call order).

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
            f"Hytera CPS hat den Rx Group List Alias {values.name!r} abgelehnt: {alias_error}"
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
        raise HyteraAutomationError('"&Add >>"/"<< &Remove"-Knöpfe im Rx Group List Formular nicht gefunden.')

    while win32gui.SendMessage(members_hwnd, LB_GETCOUNT, 0, 0) > 0:
        win32gui.SendMessage(members_hwnd, LB_SETSEL, False, -1)
        win32gui.SendMessage(members_hwnd, LB_SETSEL, True, 0)
        win32gui.SendMessage(remove_btn, BM_CLICK, 0, 0)
        time.sleep(0.05)

    for member in values.members:
        _select_listbox_item(content_hwnd, available_hwnd, member)
        win32gui.SendMessage(add_btn, BM_CLICK, 0, 0)
        time.sleep(0.05)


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
    """Reads this codeplug's own RXGroups.csv (cpsprogrammer.build_rx_group_rows()'s own
    rendering, always written even when empty - see that function's own docstring) and returns
    one HyteraRxGroupListValues per row that actually has members, in the file's own row order
    (matches codeplug.build_receive_group_lists()'s own fixed priority order - Regional, DMR+,
    Pinned, Pinned TS2, manual).

    CRITICAL naming-format translation this function exists to do: RXGroups.csv's own members
    are "<id>/<name>" strings (e.g. "8/Regional" - cpsprogrammer's own generic convention,
    shared with AnyTone/OpenGD77's own receive-group-list CSVs), but the real Hytera CPS's own
    Contact list uses BARE names only (confirmed live: a real "Franken" Rx Group List's own
    Available/Members ListBoxes show "Regional", never "8/Regional") - every member here is the
    bare name half only (_split_talkgroup_member()), matching what set_rx_group_list_fields()
    actually needs to find in the Available ListBox, and what load_contacts_from_csv() builds as
    each Contact's own Call Alias."""
    csv_path = codeplug_dir / "RXGroups.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} nicht gefunden - dieses Codeplug wurde noch nicht generiert.")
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
                _, member_name = _split_talkgroup_member(value)
                if member_name:
                    members.append(member_name)
            if members:
                lists.append(HyteraRxGroupListValues(name=name, members=members))
    return lists


def load_contacts_from_csv(codeplug_dir: Path) -> list[HyteraContactValues]:
    """Every real DMR talkgroup referenced by ANY of load_rx_group_lists_from_csv()'s own lists,
    deduplicated by ID and turned into a HyteraContactValues ready for add_contact() - exactly
    the set of Contacts a Rx Group List sync actually needs to already exist (see
    set_rx_group_list_fields()'s own docstring: every member must already be a real Contact), no
    more and no less. Order is first-seen across the RXGroups.csv rows (stable, not re-sorted) -
    irrelevant in practice since add_contacts_from_csv() only ever APPENDS (see its own
    docstring on why this list is treated as add-only)."""
    csv_path = codeplug_dir / "RXGroups.csv"
    if not csv_path.exists():
        raise HyteraAutomationError(f"{csv_path} nicht gefunden - dieses Codeplug wurde noch nicht generiert.")
    seen_ids: set[str] = set()
    contacts: list[HyteraContactValues] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            for key, value in row.items():
                if key == "RxGroups" or not value:
                    continue
                talkgroup_id, name = _split_talkgroup_member(value)
                if not talkgroup_id or not name or talkgroup_id in seen_ids:
                    continue
                seen_ids.add(talkgroup_id)
                contacts.append(HyteraContactValues(name=name, call_id=talkgroup_id))
    return contacts


# --- Contact grid (MFCGridCtrl) automation -----------------------------------------------
#
# Everything below this point exists only to support ONE narrow exception to this module's
# own "plain SendMessage only" rule (see the module docstring's "LIVE-TESTED WRITE PATH"
# note): the Contact page's own grid is an MFCGridCtrl, confirmed live to have ZERO child
# windows even while a cell is visibly in edit mode - it draws its own in-place cell editor
# entirely itself, so there is no real Edit control child to WM_SETTEXT the way every other
# field in this module targets, and no way to read a cell's own text back either. The only
# confirmed-live-working path is genuine, coordinate-based mouse/keyboard input - see
# add_contact()'s own docstring for the full, hard-won sequence.

_UMLAUT_TRANSLITERATION = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
)


def _transliterate_ascii(text: str) -> str:
    """Best-effort plain-ASCII rendering of `text` - German umlauts spelled out (ä->ae, ö->oe,
    ü->ue, ß->ss), anything else non-ASCII dropped outright. Used only for the Contact grid's
    own real-keystroke text entry (add_contact()) - explicitly requested after a real Ctrl+A
    (part of this module's own earlier, since-removed attempt at simulated keystrokes - see
    _set_edit_text()'s own docstring) was confirmed live to trigger the app's own global "Save
    As" menu accelerator instead of landing in a field; a non-ASCII character reaching
    send_keys() risked a similarly unpredictable misinterpretation, so every real keystroke this
    module ever injects is kept to plain ASCII."""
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


def _attach_foreground(main_hwnd: int) -> tuple[int, int]:
    """Forces `main_hwnd` to become the REAL Win32 foreground window (GetForegroundWindow() ==
    main_hwnd) - needed ONLY for the Contact grid's own real mouse/keyboard input; every other
    interaction in this module is plain SendMessage, which doesn't care about foreground state
    at all.

    Confirmed live: a plain SetForegroundWindow() call from this automation's own background
    process fails outright (Windows' own foreground-lock protection - undocumented, but a
    well-known OS restriction; raises pywintypes.error with no message). AttachThreadInput()
    (joining this process' input queue to the target window's owning thread's) plus
    BringWindowToTop() first is the confirmed-live workaround. Even this combination was
    observed to be inconsistent ACROSS separate process invocations (worked once, failed on an
    immediately-following, code-identical run) - the actual SetForegroundWindow() call is
    wrapped in try/except and never raises out of this function, since BringWindowToTop() and
    the AttachThreadInput() state alone were still enough, on their own, for the mouse/keyboard
    steps that follow to reach the right window on every run actually tested live.

    Returns (this_thread_id, target_thread_id) - pass both to _detach_foreground() afterward.
    Callers should do the ENTIRE mouse+keyboard sequence for one grid interaction inside one
    attach/detach pair, in one process - splitting a click and its follow-up keystrokes across
    separate script invocations was confirmed live to lose this state in between and silently
    misdeliver the input (e.g. a scroll attempt that visibly did nothing)."""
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
    with genuine CONTROL-LEVEL keyboard focus (see add_contact()'s own docstring - the window
    merely being the real foreground window, per _attach_foreground(), was NOT by itself
    enough; simulated keystrokes sent right after only a BM_CLICK-created row, with no real
    click on the cell itself, landed on the dialog's own button MNEMONIC handling instead of the
    cell). `double`=True fires two down/up pairs in quick succession to simulate a real
    double-click, needed to actually ENTER edit mode - a single click only SELECTS the cell,
    confirmed live (and a SEPARATE, later single click on an already-selected cell was confirmed
    live, against a real pre-existing Contact, to enter rename/edit mode from that single click
    alone - similar to Windows Explorer's slow-double-click-to-rename; always double-clicking in
    one motion, as this function does, avoids that hazard entirely)."""
    win32api.SetCursorPos((x, y))
    time.sleep(0.1)
    for _ in range(2 if double else 1):
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.05)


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
        raise HyteraAutomationError("Contact-Grid (MFCGridCtrl) nicht gefunden.")
    if add_btn is None:
        raise HyteraAutomationError('"&Add"-Knopf im Contact-Grid nicht gefunden.')
    sort_checkbox = _find_value_control(content_hwnd, "Contact List Sort")
    return grid_hwnd, add_btn, sort_checkbox


def _set_contact_list_sort(checkbox_hwnd: int, sorted_: bool) -> None:
    """Sets the Contact page's own "Contact List Sort" checkbox via a plain BM_CLICK (only
    toggles if it isn't already in the requested state) - add_contact() needs this OFF while
    adding rows (see its own docstring on why), and add_contacts_from_csv() restores whatever
    the checkbox's own state was before it started, since this is a real, visible display
    preference the operator set for themselves and this module has no business changing
    permanently."""
    current = win32gui.SendMessage(checkbox_hwnd, BM_GETCHECK, 0, 0) == BST_CHECKED
    if current != sorted_:
        win32gui.SendMessage(checkbox_hwnd, BM_CLICK, 0, 0)
        time.sleep(0.2)


def add_contact(main_hwnd: int, values: HyteraContactValues) -> None:
    """Adds ONE new Group Call Contact row to the CURRENTLY OPEN Contact grid page. See this
    section's own header comment for why the Contact grid needs an entirely different mechanism
    from every other field in this module. The full, hard-won sequence - every step fixes one
    specific, confirmed-live failure mode:

    1. REQUIRES the Contact page's own "Contact List Sort" checkbox to already be OFF (caller's
       job - see add_contacts_from_csv()): with sort on, a newly Added row can land ANYWHERE in
       the grid's own alphabetical order instead of predictably at the end, and this function
       has no way to find a cell it can't first locate on screen. With sort off, a fresh row
       always lands at the true end of the list (insertion order), which combined with step 2
       always lands it in the exact same bottom-of-viewport screen position.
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
       unexpected "Save As" dialog (safely cancelled every time this happened, but exactly the
       kind of surprise this module's own crash-avoidance philosophy exists to prevent).
    6. Types `values.name`, transliterated to plain ASCII (_transliterate_ascii()/
       _send_literal_text()) - explicitly requested: a non-ASCII or send_keys-special character
       reaching send_keys() here was judged too risky to try given how easily plain Ctrl+A
       already misfired.
    7. `{ENTER}` to commit the Alias cell.
    8. Repeats steps 4-7 for the Call ID cell (`_CONTACT_CALL_ID_CLICK_DX`), typing
       `values.call_id` (already plain ASCII digits).

    Confirmed live (twice) that a cell edited this way survives navigating away and back to the
    Contact page - the grid can't be read back to verify that programmatically (see this
    section's own header comment), so that was checked by hand, once, before this function
    existed in its current form."""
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

        _real_click(call_id_x, row_y, double=True)
        time.sleep(0.2)
        send_keys("{HOME}+{END}", pause=0.02)
        _send_literal_text(values.call_id)
        send_keys("{ENTER}", pause=0.02)
        time.sleep(0.2)
    finally:
        _detach_foreground(current_tid, target_tid)


def existing_contact_names(main_hwnd: int, model_line: str) -> set[str]:
    """Every Group Call Contact's own Call Alias currently in the CPS, WITHOUT reading the
    Contact grid directly (impossible - see this section's own header comment). Reuses the Rx
    Group List form's own Available/Members ListBoxes instead - a genuine ListBox answers
    LB_GETCOUNT/LB_GETTEXT/LB_GETTEXTLEN correctly, cross-process, unlike the grid.

    CONFIRMED LIVE, the hard way (an earlier version of this function read Available alone and
    came back with only 13 names, silently missing "Regional" - a real, pre-existing Contact
    that just happened to already be a MEMBER of the one Rx Group List opened to check):
    Available does NOT list every Contact - it lists every Contact NOT ALREADY A MEMBER of
    whichever Rx Group List record happens to be open (that's its whole purpose - picking
    Contacts to ADD to THIS list). The true, complete roster for one list is
    Available UNION Members - which one list doesn't matter, every Rx Group List's own
    Available+Members together reflect the exact same, single, real Contact roster.

    Also confirmed live: both ListBoxes only ever contain Group Call contacts, never Private
    Call/Alert Call ones (14 items total against a real device with 67 Contacts, only 14 of
    them Group Calls) - DMR Rx Group Lists can only ever reference Group Calls, so this is
    exactly the right, and only relevant, scope for add_contacts_from_csv()'s own "does a
    matching Group Call Contact already exist" check anyway.

    Opens (and leaves open) the FIRST existing Rx Group List record purely to read this pair of
    ListBoxes. Raises HyteraAutomationError if there isn't at least one Rx Group List record to
    open yet (a real, if unlikely, limitation - every device this module has ever been tested
    against already had several)."""
    name = open_first_channel(main_hwnd, model_line, "Rx Group List", parent="DMR Services")
    if name is None:
        raise HyteraAutomationError(
            "Kein Rx Group List Eintrag vorhanden, um die bestehenden Contacts auszulesen - es "
            "muss mindestens einer existieren (siehe existing_contact_names())."
        )
    content_hwnd = _find_content_dialog(main_hwnd, "Rx Group List")
    available_hwnd, members_hwnd = _rx_group_listboxes(content_hwnd)
    return set(_listbox_items(available_hwnd)) | set(_listbox_items(members_hwnd))


def add_contacts_from_csv(
    main_hwnd: int, model_name: str, codeplug_dir: Path, progress: Callable[[str], None] | None = None
) -> tuple[int, int, list[str]]:
    """Adds every Contact load_contacts_from_csv() says a Rx Group List sync will need, that
    doesn't already exist. Deliberately ADD-ONLY - never renames, retypes, or deletes an
    existing Contact, however it got there (hand-entered by the operator, or a previous run of
    this very function): the real device this module was developed against already had 67 real,
    hand-curated Contacts on it, several of which already happened to match a pinned talkgroup's
    own name+ID exactly (e.g. "Regional"/8, "Europe"/92) - this function only ever fills in
    whatever's genuinely missing, matching this module's own general philosophy of never
    touching what a human already set up correctly.

    Matches by NAME ONLY (existing_contact_names()), not by Call ID - a real, if narrow, gap: an
    existing Contact with the same name but a DIFFERENT Call ID would be silently treated as
    "already correct" and left alone, since actually reading an existing row's own Call ID back
    would mean reading the Contact grid directly, which isn't possible (see this section's own
    header comment). Judged an acceptable trade-off given how this module's own philosophy
    already leans toward never overwriting existing Contact data anyway.

    Toggles the Contact page's own "Contact List Sort" checkbox OFF once for the whole batch
    (add_contact() needs this - see its own docstring) and restores it to whatever it was
    before, once, at the end - not per-contact, since that's a real, visible operator preference
    this module has no business leaving changed any longer than it has to. Returns
    (added_count, skipped_existing_count, failed_names)."""
    line = hytera_model_line(model_name)
    contacts = load_contacts_from_csv(codeplug_dir)
    if not contacts:
        return 0, 0, []

    existing = existing_contact_names(main_hwnd, line)
    to_add = [c for c in contacts if c.name not in existing]
    if progress:
        progress(
            f"Contact: {len(contacts)} für Rx Group Lists benötigt, {len(existing)} bereits "
            f"vorhanden - lege {len(to_add)} neue an ..."
        )
    if not to_add:
        return 0, len(contacts), []

    app = Application(backend="win32").connect(handle=main_hwnd)
    win = app.top_window()
    win.set_focus()
    tree = win.child_window(class_name="SysTreeView32")
    contact_node = tree.get_item([line, "Conventional", "DMR Services", "Contact"])
    contact_node.click_input(double=True)
    time.sleep(0.5)

    content_hwnd = _find_content_dialog(main_hwnd, "Contact")
    _, _, sort_checkbox = _find_contact_controls(content_hwnd)
    was_sorted = win32gui.SendMessage(sort_checkbox, BM_GETCHECK, 0, 0) == BST_CHECKED
    _set_contact_list_sort(sort_checkbox, sorted_=False)

    failed_names: list[str] = []
    added = 0
    try:
        for index, contact in enumerate(to_add, start=1):
            try:
                add_contact(main_hwnd, contact)
                added += 1
            except HyteraAutomationError as exc:
                failed_names.append(contact.name)
                if progress:
                    progress(f"Contact {index}/{len(to_add)} FEHLGESCHLAGEN: {contact.name} ({exc})")
                continue
            if progress:
                progress(f"Contact {index}/{len(to_add)} angelegt: {contact.name} ({contact.call_id})")
    finally:
        _set_contact_list_sort(sort_checkbox, sorted_=was_sorted)

    return added, len(contacts) - len(to_add), failed_names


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
    overwrite_count = min(len(existing_names), len(values))
    if progress:
        progress(
            f"{category}: {len(values)} Einträge geladen, {len(existing_names)} bestehende gefunden - "
            f"überschreibe {overwrite_count} davon ..."
        )

    failed_names: list[str] = []
    overwrite_success_count = 0
    unchanged_count = 0
    if overwrite_count > 0:
        navigate_to_channel(main_hwnd, model_line, category, 0, parent)
        time.sleep(0.3)
    for index in range(overwrite_count):
        target = values[index]
        next_index = index + 1 if index + 1 < overwrite_count else 0

        current = read_fields(main_hwnd)
        if matches(current, target):
            unchanged_count += 1
            overwrite_success_count += 1
            if progress:
                progress(f"{category} {index + 1}/{len(values)} bereits korrekt, übersprungen: {target.name}")
            navigate_to_channel(main_hwnd, model_line, category, next_index, parent)
            time.sleep(0.2)
            continue

        committed_ok = False
        for attempt in range(1, _MAX_COMMIT_ATTEMPTS + 1):
            set_fields(main_hwnd, target)
            time.sleep(0.3)
            navigate_to_channel(main_hwnd, model_line, category, next_index, parent)
            time.sleep(0.2)
            names_now = channel_names(main_hwnd, model_line, category, parent)
            committed_ok = index < len(names_now) and names_now[index] == target.name
            if committed_ok or attempt == _MAX_COMMIT_ATTEMPTS:
                break
            navigate_to_channel(main_hwnd, model_line, category, index, parent)
            time.sleep(0.2)
        if committed_ok:
            overwrite_success_count += 1
        else:
            failed_names.append(target.name)
        if progress:
            status = "" if committed_ok else " - FEHLGESCHLAGEN nach mehreren Versuchen"
            progress(f"{category} {index + 1}/{len(values)} überschrieben: {target.name}{status}")

    added = 0
    deleted = 0
    if len(values) > len(existing_names):
        for offset, target in enumerate(values[len(existing_names) :]):
            add_channel(main_hwnd, model_line, category, parent=parent)
            time.sleep(0.3)
            set_fields(main_hwnd, target)
            time.sleep(0.3)
            added += 1
            if progress:
                progress(f"{category} {len(existing_names) + offset + 1}/{len(values)} neu angelegt: {target.name}")
    elif len(existing_names) > len(values):
        to_delete = len(existing_names) - len(values)
        if progress:
            progress(f"{category}: Lösche {to_delete} überzählige alte Einträge am Ende der Liste ...")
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
    parts = [f"{overwrite_success_count} von {overwrite_count} bestehenden Kanälen überschrieben"]
    if unchanged_count:
        parts.append(f"{unchanged_count} davon bereits korrekt (übersprungen)")
    if added:
        parts.append(f"{added} neue Kanäle angelegt")
    if deleted:
        parts.append(f"{deleted} überzählige alte Kanäle gelöscht")
    summary = f"{category}: " + ", ".join(parts) + "."
    if failed_names:
        summary += (
            f" ACHTUNG: {len(failed_names)} Kanäle konnten nicht sicher geschrieben werden und "
            f"sollten manuell geprüft werden: {', '.join(failed_names)}."
        )
    return summary


def clear_and_fill_from_csv(
    main_hwnd: int,
    model_name: str,
    codeplug_dir: Path,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Full sync run against the CPS window at `main_hwnd`: loads
    load_channels_from_csv(codeplug_dir), then syncs "Digital Channel" and "Analog Channel"
    each in turn via _sync_channel_category() - see that function's own docstring for the
    overwrite-first/add-extra/delete-extra strategy and its verify-and-retry commit logic,
    shared identically between both categories.

    `model_name` is a resolved HyteraModel.name (e.g. "PD755 UHF") - see hytera_model_line()
    for why only its line part is actually used for tree navigation. `progress`, if given, is
    called with a short German status string after each major step - config_gui.py's own
    Actions tab uses this to show live progress instead of a frozen button for the whole run.
    Returns a short combined summary string; raises HyteraAutomationError on anything that
    stops the run early - the caller is expected to show that directly to the operator rather
    than retry blindly (see the module docstring's own crash-avoidance notes on why this
    project treats this application as fragile).

    Runs Contact, then Rx Group List, THEN Digital Channel, THEN Analog Channel, in that fixed
    order - deliberately NOT the order those categories appear in the tree: a Digital Channel's
    own "Rx Group List"/"Tx Contact Name" fields (set_digital_channel_fields()) are ComboBoxes
    that only accept a value that's ALREADY a real, existing item (_set_combo_by_text()'s own
    "needs to already exist" check) - Contact and Rx Group List have to exist first for those
    references to resolve at all, and Rx Group List's own members likewise need their Contacts
    to already exist (see set_rx_group_list_fields()'s own docstring).

    Scan List sync (not implemented yet - see TODO.md) belongs between Digital Channel and
    Analog Channel in this same sequence, per an explicit, already-agreed ordering decision:
    Contact, Rx Group List, Digital Channel, Scan List, Analog Channel - the exact mechanism
    isn't decided yet, but whatever it ends up being should be spliced in at that point, not
    appended at the end.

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

    contact_added, contact_skipped, contact_failed = add_contacts_from_csv(
        main_hwnd, model_name, codeplug_dir, progress
    )
    contact_summary = f"Contact: {contact_added} neu angelegt, {contact_skipped} bereits vorhanden."
    if contact_failed:
        contact_summary += (
            f" ACHTUNG: {len(contact_failed)} Contacts konnten nicht angelegt werden und sollten "
            f"manuell geprüft werden: {', '.join(contact_failed)}."
        )
    if progress:
        progress("Contact fertig - starte Rx Group List ...")

    rx_group_values = load_rx_group_lists_from_csv(codeplug_dir)
    if rx_group_values:
        rx_group_result = _sync_channel_category(
            main_hwnd, line, "Rx Group List", rx_group_values,
            set_rx_group_list_fields, read_rx_group_list_fields, rx_group_list_matches, progress,
            parent="DMR Services",
        )
    else:
        rx_group_result = (0, 0, 0, 0, 0, [])
        if progress:
            progress("Rx Group List: keine Talkgroups aus RXGroups.csv geladen - bestehende Listen unverändert gelassen.")
    if progress:
        progress("Rx Group List fertig - starte Digital Channel ...")

    digital_values, analog_values = load_channels_from_csv(codeplug_dir)
    if progress:
        progress(
            f"{len(digital_values)} digitale und {len(analog_values)} analoge Kanäle aus "
            "Channels.csv geladen - starte Digital Channel ..."
        )
    digital_result = _sync_channel_category(
        main_hwnd, line, "Digital Channel", digital_values,
        set_digital_channel_fields, read_digital_channel_fields, digital_channel_matches, progress,
    )
    if progress:
        progress("Digital Channel fertig - starte Analog Channel ...")
    analog_result = _sync_channel_category(
        main_hwnd, line, "Analog Channel", analog_values,
        set_analog_channel_fields, read_analog_channel_fields, analog_channel_matches, progress,
    )
    return (
        contact_summary
        + " " + _format_sync_summary("Rx Group List", rx_group_result)
        + " " + _format_sync_summary("Digital", digital_result)
        + " " + _format_sync_summary("Analog", analog_result)
    )
