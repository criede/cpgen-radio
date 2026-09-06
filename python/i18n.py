"""Minimal DE/EN localization for config_gui.py.

Explicitly requested: "bau eine generische lokalisierung für sämtliche texte in der UI.
Generiere eine deutsche und einen englische lokalisierung. bau ein language menüpunkg in
tools, mit dem man zwischen den unterstützten sprachen und einer autoauswahl der Sprache des
Betriebssystems auswählen kann. Neue regel: UI-Texte immer in allen sprachen erzeugen."

Deliberately a plain, source-text-keyed catalog - not Qt's own .ts/.qm Linguist toolchain.
German is the ORIGINAL language every UI string in this project is already written in;
tr(text) looks `text` up in an English catalog when English is active, and returns it
unchanged otherwise (German active, or no translation exists yet for this exact string).
This keeps every translation a plain, greppable, git-diffable Python dict entry with no
extra build step, compiler, or binary artifact - at the cost of an orphaned catalog entry
whenever the German source text itself changes. Accepted: the new project-wide rule this
same request establishes ("UI-Texte immer in allen sprachen erzeugen") means any change to
an existing tr()-wrapped string, or any brand-new one, updates _CATALOG_EN in the SAME
change, so an orphaned entry should stay rare - and is harmless either way (an orphan is
just dead weight in the dict; a not-yet-added translation just isn't translated yet).

Full-file migration is deliberately incremental (see DECISIONS.md's own entry on this) -
most of config_gui.py's several thousand hardcoded German strings are not wrapped in tr()
yet. This module only provides the mechanism (catalog lookup, language switching,
persistence) plus a first migrated slice (the menu bar and GeneralTab) proving it works
end-to-end; the rest of the file is migrated incrementally in later, separate changes.

Switching language here does NOT retroactively retranslate already-built widgets (most of
the UI isn't behind tr() yet, so there is no general retranslate-the-whole-tree mechanism
to hook into) - the "Sprache" menu (MainWindow._build_menu()) tells the user a restart is
needed after changing it, rather than promising a live update this module can't deliver yet.
"""

from __future__ import annotations

import locale as _locale
from pathlib import Path
from typing import Any

import yaml

from config import USER_SETTINGS_PATH

SUPPORTED_LANGUAGES = ("system", "de", "en")

_preference = "system"
_active = "de"


def _detect_system_language() -> str:
    """Best-effort OS UI language, collapsed to "de" or "en". Anything not clearly German
    falls back to "en"; a genuinely undetectable locale (no locale info available at all,
    an unusual environment) falls back to "de" instead - this app's own original, always-
    available default, under which every not-yet-migrated string already looks correct."""
    code: str | None = None
    try:
        code = _locale.getlocale()[0]
    except ValueError:
        code = None
    if not code:
        try:
            code = _locale.getdefaultlocale()[0]  # noqa: deprecated in 3.13, still the most portable fallback
        except (ValueError, TypeError):
            code = None
    if not code:
        return "de"
    return "de" if code.lower().startswith("de") else "en"


def _load_settings_yaml() -> dict[str, Any]:
    """Reads USER_SETTINGS_PATH (cpgen-settings.yaml - the same general, not-tied-to-any-
    open-config-file store config_gui.py's own "recent_files" already uses) directly, not
    via config_gui.load_yaml() - i18n.py must never import FROM config_gui.py (the reverse
    is the whole point of this module), same layering rule this project already applies
    everywhere else (e.g. cpgen.py can import a plain codeplug.py helper but never
    config_gui.py itself)."""
    path = Path(USER_SETTINGS_PATH)
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_language_preference(preference: str) -> None:
    """Read-modify-write merge onto USER_SETTINGS_PATH, same pattern config_gui.py's own
    _add_recent_file() already uses - never overwrites "recent_files" or any other
    already-saved key just to persist this one."""
    path = Path(USER_SETTINGS_PATH)
    data = _load_settings_yaml()
    data["language"] = preference
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)


def _activate(preference: str) -> None:
    global _active
    _active = _detect_system_language() if preference == "system" else preference


def load_language_preference() -> None:
    """Reads the saved language preference (default "system") and resolves/activates it -
    call once, at startup (MainWindow.main()), before any widget that might call tr() is
    constructed."""
    global _preference
    preference = str(_load_settings_yaml().get("language", "system"))
    _preference = preference if preference in SUPPORTED_LANGUAGES else "system"
    _activate(_preference)


def set_language_preference(preference: str) -> None:
    """Sets AND PERSISTS the language preference ("system"/"de"/"en") - called by the
    "Sprache" menu (see this module's own docstring on why this doesn't retranslate
    already-built widgets)."""
    global _preference
    if preference not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language preference: {preference!r}")
    _preference = preference
    _save_language_preference(preference)
    _activate(preference)


def current_preference() -> str:
    """The SAVED preference ("system"/"de"/"en") - what the "Sprache" menu shows as checked."""
    return _preference


def current_language() -> str:
    """The RESOLVED, currently-active language ("de" or "en") - what tr() actually uses."""
    return _active


def tr(text: str) -> str:
    """Translates `text` (a German source string, exactly as written elsewhere in this
    project) if the active language is English and a translation is known; returns `text`
    unchanged otherwise - active language is German, or no translation exists yet for this
    exact string (always falls back to the original German rather than raising or showing
    nothing, so a not-yet-migrated string is simply not translated instead of breaking)."""
    if _active == "en":
        return _CATALOG_EN.get(text, text)
    return text


# English catalog, keyed by the exact German source string it replaces - grouped by the UI
# area each entry belongs to (a comment header per area), extended incrementally as more of
# config_gui.py is migrated (see this module's own docstring).
_CATALOG_EN: dict[str, str] = {
    # --- Menu bar (MainWindow._build_menu()) ---
    "&Datei": "&File",
    "&Neue Konfiguration…": "&New Configuration…",
    "&Konfiguration neu einlesen": "&Reload Configuration",
    "&Andere Datei öffnen…": "&Open Other File…",
    "Zuletzt geöffnet": "Recent Files",
    "&Speichern": "&Save",
    "Speichern &unter…": "Save &As…",
    "&Beenden": "&Quit",
    "&Tools": "&Tools",
    "▶ &Codeplugs generieren": "▶ &Generate Codeplugs",
    "📄 Codeplugs anzeigen": "📄 View Codeplugs",
    "📂 Codeplug-Ordner öffnen": "📂 Open Codeplug Folder",
    "🗺️ Alle Geo-Zonen (global) auf Karte anzeigen": "🗺️ Show All Geo-Zones (Global) on Map",
    "📡 Radiohorizont berechnen": "📡 Calculate Radio Horizon",
    "🗄️ Cache-Management": "🗄️ Cache Management",
    "Sprache": "Language",
    "Systemsprache": "System Language",
    "Deutsch": "German",
    "English": "English",
    "Die Sprachänderung wird erst nach einem Neustart von cpgen wirksam.":
        "The language change will only take effect after restarting cpgen.",
    "&Über": "&About",
    "ℹ️ Über cpgen Radio": "ℹ️ About cpgen Radio",
    "Datenquellen": "Data Sources",

    # --- General tab (GeneralTab) ---
    "Rufzeichen (für API-Zugriffe):": "Callsign (for API access):",
    "Codeplug-Ausgabeverzeichnis:": "Codeplug Output Directory:",
    "Cache-Verzeichnis:": "Cache Directory:",
    "Max. Cache-Alter:": "Max. Cache Age:",
    "HTTP-Timeout:": "HTTP Timeout:",
    "User-Agent-Override (optional, für alle Quellen):": "User-Agent Override (optional, for all sources):",
    "App-Token (optional):": "App Token (optional):",
    "API-Token (optional):": "API Token (optional):",
    "API-Key (optional):": "API Key (optional):",
    "Token anfordern": "Request Token",
    "🗑 Löschen": "🗑 Delete",
}
