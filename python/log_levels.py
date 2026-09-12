"""Process-wide log-level classification (DEBUG/INFO/WARNING/ERROR), shared by every module
that prints generation progress (cpgen.py, radiohorizon_zones.py, ...) or raises a
warnings.warn() (codeplug.py, repeaters.py, anytone.py, opengd77.py, config_gui.py). A leaf
module with no internal imports of its own, so every one of them can import it without risking
a circular import back to cpgen.py, which itself imports most of them.

Configurable via config.CpgenConfig.log_level / the "Allgemein" tab's own Log-Level combo
(Expert-Modus only - see config_gui.GeneralTab) - defaults to "INFO", same as an old saved
config from before this field existed, or a plain CLI run with no explicit override. Explicitly
requested: "logmeldungen klar klassifizieren nach debug info warning error und im expert mode
im allgemein-tab den loglevel einstellbar machen" - replaces the earlier plain boolean
"Ausführliches Generierungsprotokoll"/verbose_generation_log toggle (DEBUG is that same
verbosity, now one tier among four instead of a single on/off switch).
"""

from __future__ import annotations

import sys
import warnings

LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]
_RANK = {name: rank for rank, name in enumerate(LOG_LEVELS)}
DEFAULT_LOG_LEVEL = "INFO"

_active_level = DEFAULT_LOG_LEVEL


def set_log_level(level_name: str | None) -> None:
    """Sets the process-wide minimum level log()/warnings.warn() output is actually shown
    at. An unknown or missing name (an old saved config from before this field existed, or a
    typo) falls back to DEFAULT_LOG_LEVEL rather than raising - this is read on every
    generation run, never something a bad value should abort."""
    global _active_level
    _active_level = level_name if level_name in _RANK else DEFAULT_LOG_LEVEL


def get_log_level() -> str:
    return _active_level


def enabled(level: str) -> bool:
    """Whether a message at `level` would actually be shown at the currently configured
    minimum - lets a caller skip building an expensive message string entirely (not just
    printing it) when it wouldn't be shown anyway."""
    return _RANK.get(level, _RANK[DEFAULT_LOG_LEVEL]) >= _RANK[_active_level]


def log(message: str, level: str = "INFO") -> None:
    """Prints `message` prefixed with its own level (e.g. "[DEBUG] ..."), if `level` meets
    the currently configured minimum (set_log_level()) - DEBUG/INFO to stdout, WARNING/ERROR
    to stderr, same split cpgen.py's own existing print(..., file=sys.stderr) calls already
    used for anything warning-or-worse. This project's warnings.warn() calls are the other
    half of this same classification, always WARNING - see _level_filtered_showwarning()
    below, installed once at import time so every existing warnings.warn() call site
    project-wide is covered without having to touch each one individually."""
    if not enabled(level):
        return
    stream = sys.stderr if level in ("WARNING", "ERROR") else sys.stdout
    print(f"[{level}] {message}", file=stream)


# --- warnings.warn() integration -------------------------------------------------------
# Every warnings.warn() call in this project is, by definition, a WARNING-level message -
# rather than touching each of the 30+ existing call sites individually, both of Python's own
# warning hooks are overridden once here (a process-wide setting, not per-module - this file
# is imported early by both cpgen.py's CLI path and config_gui.py's own GUI workers, via
# codeplug.py's own early `import log_levels`).

_original_showwarning = warnings.showwarning


def _level_filtered_showwarning(message, category, filename, lineno, file=None, line=None) -> None:
    """Replaces warnings.showwarning() globally - suppresses a warning entirely once the
    configured minimum level is above WARNING (i.e. "ERROR" only), otherwise defers to the
    normal formatting/output (_format_warning_without_source_line below)."""
    if not enabled("WARNING"):
        return
    _original_showwarning(message, category, filename, lineno, file, line)


warnings.showwarning = _level_filtered_showwarning


def _format_warning_without_source_line(message, category, filename, lineno, line=None) -> str:
    """Replaces warnings.formatwarning() globally - the default formatter also echoes the
    literal Python source line that called warnings.warn() (e.g. "  warnings.warn(...)") on
    its own second line, which is never useful to an end user reading a generation log and
    was confirmed live to just add noise. Every warning this project emits is a plain,
    self-contained message - dropping the source-line echo loses nothing. Prefixed with
    "[WARNING]", same classification scheme as log() above, so a warning reads consistently
    with every other classified message in the same log."""
    return f"[WARNING] {filename}:{lineno}: {category.__name__}: {message}\n"


warnings.formatwarning = _format_warning_without_source_line
