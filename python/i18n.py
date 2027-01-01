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
started with a first slice (the menu bar and GeneralTab) proving the mechanism works
end-to-end, then grown, change by change, to cover most of config_gui.py's own dialogs
(Zones, Geo-/Hotspot-/Roaming-/DOK-Distrikt zones, Manual Channels, Radio Horizon, shared
editor widgets, ...) plus codeplug_pdf.py's own generated document - not the whole file at
once, so a genuinely untouched corner can still have a bare hardcoded string. A coverage
gap is easy to re-check mechanically: parse every `tr("...")` call with a literal string
argument (`ast.walk()`, matching `ast.Call` nodes whose `func` is the name `tr`) and diff
its exact text against `_CATALOG_EN`'s own keys - every miss is either a genuine
not-yet-translated string or, harmlessly, one that happens to read identically in both
languages (e.g. a bare "Zone").

Switching language here does NOT retroactively retranslate already-built widgets (most of
the UI isn't behind tr() yet, so there is no general retranslate-the-whole-tree mechanism
to hook into) - the "Sprache" menu (MainWindow._build_menu()) tells the user a restart is
needed after changing it, rather than promising a live update this module can't deliver yet.
"""

from __future__ import annotations

import datetime
import locale as _locale
from pathlib import Path
from collections.abc import Callable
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
    available default, under which every not-yet-migrated string already looks correct.

    Qt's list of OS UI languages comes first: Python's getlocale() is the formatting locale,
    not the display language, and on Windows can read "German_Germany" (no "de" prefix)."""
    code: str | None = None
    try:
        from PySide6.QtCore import QLocale

        languages = QLocale.system().uiLanguages()
        code = languages[0] if languages else None
    except ImportError:
        code = None
    if not code:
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
    code = code.lower()
    return "de" if code.startswith("de") or code.startswith("german") else "en"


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
            data = yaml.load(handle, Loader=yaml.CSafeLoader if hasattr(yaml, "CSafeLoader") else yaml.SafeLoader)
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


def date_text(value: datetime.date) -> str:
    """A date, or a time as local time to the minute, in the active language's usual form.
    A datetime without a time zone counts as local."""
    form = "%d.%m.%Y" if _active == "de" else "%Y-%m-%d"
    if isinstance(value, datetime.datetime):
        return value.astimezone().strftime(form + " %H:%M")
    return value.strftime(form)


def tr(text: str) -> str:
    """Translates `text` (a German source string, exactly as written elsewhere in this
    project) if the active language is English and a translation is known; returns `text`
    unchanged otherwise - active language is German, or no translation exists yet for this
    exact string (always falls back to the original German rather than raising or showing
    nothing, so a not-yet-migrated string is simply not translated instead of breaking)."""
    if _active == "en":
        return _CATALOG_EN.get(text, text)
    return text


# One-letter compass directions (north, east, south, west) per language, for generated
# zone names (codeplug._split_distrikt_geographically()). English is the fallback.
_COMPASS_LETTERS = {"en": ("N", "E", "S", "W"), "de": ("N", "O", "S", "W")}


def compass_letters() -> dict[str, str]:
    """{"N", "E", "S", "W"} -> the letter in the active language. Owner: in the program's
    language at generation time, English where a language's letters are ambiguous (two
    directions sharing a letter)."""
    letters = _COMPASS_LETTERS.get(_active, _COMPASS_LETTERS["en"])
    if len(set(letters)) < len(letters):
        letters = _COMPASS_LETTERS["en"]
    return dict(zip(_COMPASS_LETTERS["en"], letters))


def english(text: str) -> str:
    """`text` in English regardless of the GUI language - for text sent to someone else,
    e.g. a correction mail to a source abroad (source_corrections.py)."""
    return _CATALOG_EN.get(text, text)


def country(name: str) -> str:
    """Display name of the country whose data key is `name` (the English name the config,
    caches and repeater sources use) in the GUI language. Not a catalog entry: the key is
    English, the catalog's keys are German (see country_names.py)."""
    if _active == "de":
        import country_names

        return country_names.GERMAN.get(name, name)
    return name


def country_key(text: str) -> str:
    """Data key for a country name the user typed or picked: a German display name becomes
    its English key; anything else (already a key, an ISO code, a ham prefix) is kept."""
    import country_names

    return country_names.KEY_FOR_GERMAN.get(text.strip().casefold(), text.strip())


def message(template: str, **params: Any) -> dict[str, Any]:
    """A text built from data (frequencies, callsigns, source names) that is stored before
    it is shown - in a cache, or sent later in another language. Keeps the German
    `template` (the catalog key) and its `params` instead of a finished string, so render()
    can produce it in whichever language the reader needs. A param may itself be a
    message() (a translatable word such as a status) or a list of them."""
    return {"t": template, "p": params}


def country_message(name: str) -> dict[str, Any]:
    """A message() param for a country data key: render() writes it in the reader's language
    (German name for German, the English key for English), like country() in the GUI."""
    return {"c": name}


def _render_country(name: str, translate: Callable[[str], str]) -> str:
    if translate is english or (translate is tr and _active != "de"):
        return name
    import country_names

    return country_names.GERMAN.get(name, name)


def render(value: Any, translate: Callable[[str], str] | None = None, separator: str = ", ") -> str:
    """Finished text of a message() (or a plain string, kept as it is; a list is rendered
    item by item and joined with `separator` - " " for a list of whole sentences).
    `translate` defaults to tr() (the GUI language); english() or str (German) give a fixed
    language, e.g. for a mail to a source or the English generation log."""
    if translate is None:
        translate = tr
    if isinstance(value, list):
        return separator.join(render(item, translate) for item in value)
    if not isinstance(value, dict):
        return str(value)
    if "c" in value:
        return _render_country(str(value["c"]), translate)
    params = {key: render(item, translate) if isinstance(item, (dict, list)) else item
              for key, item in (value.get("p") or {}).items()}
    template = translate(str(value.get("t", "")))
    return template.format(**params) if params else template


# English catalog, keyed by the exact German source string it replaces - grouped by the UI
# area each entry belongs to (a comment header per area), extended incrementally as more of
# config_gui.py is migrated (see this module's own docstring).
_CATALOG_EN: dict[str, str] = {
    "ausgeschaltet": "disabled",
    "bereit": "ready",
    "läuft": "running",
    "pausiert": "paused",
    "fertig": "finished",
    "Fehler": "Error",
    "Zonen": "Zones",
    "Zone": "Zone",
    "Codeplugs": "Codeplugs",
    "Hintergrund: {unit} %v/%m (%p%)": "Background: {unit} %v/%m (%p%)",
    "Hintergrund: {state}": "Background: {state}",
    "Radiohorizont-Hintergrundberechnung: {state}":
        "Radio Horizon background calculation: {state}",
    "⏸ Pause": "⏸ Pause",
    "▶ Start": "▶ Start",
    "Hintergrundberechnung pausieren": "Pause background calculation",
    "Hintergrundberechnung starten": "Start background calculation",
    "Hintergrund-Log": "Background log",
    "📋 Log": "📋 Log",
    "Hintergrund-Log anzeigen": "Show background log",
    "📋 Log anzeigen": "📋 Show log",
    "▶ Start / Fortsetzen": "▶ Start / Resume",
    "Pausieren ist unproblematisch: Fehlende Radiohorizont-Daten werden beim Erzeugen "
    "eines Codeplugs live berechnet. Ohne abgeschlossene Vorberechnung kann die Erzeugung "
    "dadurch länger dauern.":
        "Pausing is safe: missing Radio Horizon data is calculated live when a codeplug is "
        "generated. Without completed precomputation, generation may therefore take longer.",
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
    "▶ &Alle Codeplugs generieren": "▶ &Generate All Codeplugs",
    "▶ Alle Codeplugs generieren": "▶ Generate All Codeplugs",
    "▶ Codeplug generieren": "▶ Generate Codeplug",
    "Prüfen": "Check",
    "Nur diese Datenquelle live prüfen.": "Check only this data source live.",
    "{count} Relais nicht in der mitgelieferten DOK-Liste, werden selbst gerechnet: {missing} nur in nicht enthaltenen Datenquellen ({sources}), {other} mit anderem Rufzeichen/Band oder neu.":
        "{count} repeaters not in the shipped DOK list, computed here: {missing} only in sources it does not contain ({sources}), {other} under another callsign/band or new.",
    "⏱️ Hier dauert das Berechnen länger - {codeplug}:":
        "⏱️ Calculating takes longer here - {codeplug}:",
    "Geo-Zone „{zone}“: cpgen muss erst ausrechnen, welche Relais in diesem Gebiet erreichbar sind. Das kann beim ersten Mal lange dauern, danach ist das Ergebnis gespeichert. Schneller geht es mit einer Zone für einen Ortsverband (DOK) und seine Nachbarn, Tab „DOK-Zonen (Voronoi)“: Dafür bringt cpgen meist schon fertige Ergebnisse mit.":
        "Geo-zone \"{zone}\": cpgen first has to work out which repeaters can be reached in this area. This can take a long time the first time; after that the result is saved. Faster: a zone for a local club (DOK) and its neighbours, tab \"DOK zones (Voronoi)\" - cpgen usually comes with finished results for it.",
    "Geo-Zone „{zone}“ (Deutschland und Ausland): cpgen muss erst ausrechnen, welche Relais in diesem Gebiet erreichbar sind. Das kann beim ersten Mal lange dauern, danach ist das Ergebnis gespeichert. Schneller geht es so: für den deutschen Teil eine Zone für einen Ortsverband (DOK) und seine Nachbarn nehmen, für das Ausland eine kleinere Geo-Zone.":
        "Geo-zone \"{zone}\" (Germany and abroad): cpgen first has to work out which repeaters can be reached in this area. This can take a long time the first time; after that the result is saved. Faster: for the German part use a zone for a local club (DOK) and its neighbours, for the part abroad a smaller geo-zone.",
    "Geo-Zone „{zone}“ (Ausland): cpgen muss erst ausrechnen, welche Relais in diesem Gebiet erreichbar sind. Das kann beim ersten Mal lange dauern, danach ist das Ergebnis gespeichert. Schneller geht es mit einer kleineren Zone oder ohne Funkabdeckung für diese Zone.":
        "Geo-zone \"{zone}\" (abroad): cpgen first has to work out which repeaters can be reached in this area. This can take a long time the first time; after that the result is saved. Faster: a smaller zone, or no radio coverage for this zone.",
    "Beides gilt für alle DOK- und Distrikt-Zonen. Viele Zonen bedeuten viele Abfragen: Die erste dauert dann lange, danach holt sie der Hintergrund.":
        "Both apply to all DOK and Distrikt zones. Many zones mean many queries: the first run then takes long, later ones are fetched in the background.",
    "⏳ Holt noch Daten - cpgen bitte offen lassen": "⏳ Still fetching data - please keep cpgen open",
    "cpgen holt Relaislisten, Talkgroups und Kontakte für den nächsten Bau. Schließen schadet nicht: Was schon da ist, bleibt gespeichert, der Rest kommt beim nächsten Start.":
        "cpgen is fetching repeater lists, talkgroups and contacts for the next build. Closing does no harm: what is already here stays saved, the rest follows at the next start.",
    "⏳ Erzeugt noch Codeplugs - cpgen bitte offen lassen": "⏳ Still generating codeplugs - please keep cpgen open",
    "Alle Daten sind geholt, cpgen erzeugt jetzt die Codeplugs. Schließen bricht den laufenden ab; er wird beim nächsten Start neu erzeugt.":
        "All data has been fetched, cpgen is now generating the codeplugs. Closing stops the current one; it is generated again at the next start.",
    "⚠️ Daten unvollständig - cpgen kann geschlossen werden": "⚠️ Data incomplete - cpgen can be closed",
    "BrandMeister oder radioid.net hat nicht (genug) geantwortet, oder ein Codeplug ließ sich nicht vorbereiten. cpgen versucht es beim nächsten Start wieder; Einzelheiten stehen im Hintergrund-Log.":
        "BrandMeister or radioid.net did not answer (enough), or a codeplug could not be prepared. cpgen tries again at the next start; details are in the background log.",
    "✅ Daten geholt - cpgen kann geschlossen werden": "✅ Data fetched - cpgen can be closed",
    "Relaislisten, Talkgroups und Kontakte sind auf dem Stand von heute. Läuft die Funkreichweiten-Berechnung noch, geht sie beim nächsten Start an derselben Stelle weiter.":
        "Repeater lists, talkgroups and contacts are up to date as of today. If the radio coverage computation is still running, it goes on from the same point at the next start.",
    "⏳ cpgen beendet sich, sobald der Hintergrund fertig ist": "⏳ cpgen quits as soon as the background is done",
    "Fenster wieder öffnen bricht das automatische Beenden ab.": "Opening the window again cancels the automatic quit.",
    "Automatisches Beenden abgebrochen.": "Automatic quit cancelled.",
    "Hintergrund ist noch nicht fertig": "The background is not done yet",
    "cpgen holt noch Daten oder erzeugt noch Codeplugs für den nächsten Start.\n\nSoll cpgen das im minimierten Fenster fertig machen und sich dann selbst beenden?":
        "cpgen is still fetching data or generating codeplugs for the next start.\n\nShould cpgen finish that in a minimized window and then quit by itself?",
    "Beim sofortigen Beenden geht nichts verloren: Fertiges bleibt gespeichert, der Rest folgt beim nächsten Start. „Alle DOKs vorberechnen“ wartet in jedem Fall bis dahin.":
        "Quitting now loses nothing: what is done stays saved, the rest follows at the next start. \"Precompute all DOKs\" waits until then in any case.",
    "Minimiert fertig machen": "Finish minimized",
    "Sofort beenden": "Quit now",
    "Keine Codeplugs vorhanden": "No codeplugs",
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
    "&Hilfe": "&Help",
    "📘 Schnellstart": "📘 Quick Start",
    "📖 Handbuch (README)": "📖 Manual (README)",
    "🔧 Funktionen im Detail (FEATURES, englisch)": "🔧 Features in Detail (FEATURES)",
    "ℹ️ Über cpgen Radio": "ℹ️ About cpgen Radio",
    "Datenquellen": "Data Sources",
    "Daten bereitgestellt von {url}": "Data courtesy of {url}",
    # --- Source corrections: owner details, per-codeplug conflicts ---
    "Quellenkonflikte der Kanäle dieses Codeplugs": "Source conflicts of this codeplug's channels",
    # --- Zone content (ZoneContentEditor, _ZONE_CONTENT_LABELS) ---
    "Relais + Anruf/OV in einer Zone": "Repeaters + calls/OV in one zone",
    "Relais und Anruf/OV getrennt (2 Zonen)": "Repeaters and calls/OV separate (2 zones)",
    "Nur Relais": "Repeaters only",
    "Nur Anruf/OV": "Calls/OV only",
    "Standard ({label})": "Default ({label})",
    "Standard (Gerät: {label})": "Default (device: {label})",
    # --- About menu: update check (GitHubUpdateWorker / MainWindow._update_menu_action) ---
    "🔄 Auf Updates prüfen": "🔄 Check for Updates",
    "GitHub wird nicht erreicht: {error}": "GitHub could not be reached: {error}",
    "GitHub-Antwort unerwartet: {error}": "Unexpected GitHub response: {error}",
    "Aktuelle Version": "Current version",
    "Neueste Version": "Latest version",
    "cpgen Radio ist auf dem neuesten Stand (Version {version}).":
        "cpgen Radio is up to date (version {version}).",
    "Neue Version von cpgen Radio verfügbar: {version} (installiert: {current}).":
        "New cpgen Radio version available: {version} (installed: {current}).",
    "Neue cpgen Radio-Version {version} verfügbar (installiert: {current}).":
        "New cpgen Radio version {version} available (installed: {current}).",
    "Neue Version von cpgen Radio verfügbar: {version} (installiert: {current}). "
    "Die Update-Downloads stehen im GitHub-Release bereit.":
        "New cpgen Radio version available: {version} (installed: {current}). "
        "Update downloads are available in the GitHub release.",
    "Release-Notizen": "Release notes",
    "GitHub-Release öffnen": "Open GitHub Release",
    "Release-Notizen im Browser öffnen": "Open the release notes in the browser",
    "Downloads": "Downloads",
    "Download starten": "Start download",
    "Download läuft …": "Downloading …",
    "Neue Version verfügbar": "New version available",
    "Schließen": "Close",
    "Datei läuft gerade - bitte vorher beenden, dann Update installieren.":
        "The file is currently in use - please quit first, then install the update.",
    "Installieren & Starten": "Install & start",
    "Download gestartet: {path}": "Download started: {path}",
    "Download fehlgeschlagen: {error}": "Download failed: {error}",
    "Download fehlgeschlagen: {error}\n\nManueller Download: "
    "https://github.com/criede/cpgen-radio/releases":
        "Download failed: {error}\n\nManual download: "
        "https://github.com/criede/cpgen-radio/releases",
    "Download abgeschlossen: {path}": "Download finished: {path}",
    "Download abgebrochen: {path}": "Download cancelled: {path}",
    "Beim Beenden die Installationsdatei starten?":
        "Start the installer file when quitting?",
    "Installationsdatei: {path}": "Installer file: {path}",
    "Beim Beenden {name} starten": "Start {name} when quitting",
    "Neu installieren & starten": "Reinstall & start",
    "Ordner öffnen": "Open folder",
    "Pfad kopieren": "Copy path",
    "Pfad kopiert: {path}": "Path copied: {path}",
    "Diese Meldung beim Start nicht mehr anzeigen":
        "Don't show this message again at startup",
    "Beim Start nicht auf Updates prüfen": "Don't check for updates at startup",
    # --- Per-codeplug "include global zones" picker (ZonesEditor / _IncludedGlobalZonesEditor) ---
    # "DOKs"/"Distrikte" stay untranslated like every other DARC-specific term in this catalog.
    "DOKs": "DOKs",
    "Distrikte": "Distrikte",
    "Globale Zonen zusätzlich übernehmen": "Also take over global zones",
    "Nur wirksam, wenn dieses Codeplug seine eigene Zonen-Einstellung hat (oben \"Eigene "
    "Zonen-Einstellung\" aktiv). Wählt hier einzelne globale Zonen aus, die zusätzlich zu den "
    "lokalen Zonen in dieses Codeplug übernommen werden - ohne die gesamte globale "
    "Zonen-Einstellung zu vererben. Die übernommenen Zonen gelten innerhalb dieses Codeplugs "
    "genau wie lokal konfigurierte Zonen (gleiche Einstellungen, z. B. Roaming-/Scanlist-"
    "Auswahl, Aktiv/Deaktiviert, Funkhorizont). Nur Zonen, die global tatsächlich "
    "existieren, werden übernommen.":
        "Only effective when this codeplug has its own zone setting (\"Own zone "
        "setting\" above is active). Pick individual global zones here to take over into "
        "this codeplug in addition to the local zones - without inheriting the whole "
        "global zone setting. The taken-over zones behave inside this codeplug exactly "
        "like locally configured zones (same settings, e.g. roaming/scan-list selection, "
        "enabled/disabled, radio horizon). Only zones that actually exist globally are "
        "taken over.",
    "(keine globalen Geo-Zonen konfiguriert)": "(no global geo-zones configured)",
    "(keine globalen DOKs konfiguriert)": "(no global DOKs configured)",
    "(keine globalen Distrikte konfiguriert)": "(no global districts configured)",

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
    "Relaisdaten: {sources}": "Repeater data: {sources}",
    "⚠ Mit RepeaterBook-Token: Codeplugs mit RepeaterBook-Daten sind nur zur persönlichen Nutzung bestimmt und dürfen nicht weitergegeben werden. cpgen behält RepeaterBook-Daten höchstens einen Monat und schickt sie in keiner Korrekturmail mit.": "⚠ With a RepeaterBook token: codeplugs with RepeaterBook data are for personal use only and must not be passed on. cpgen keeps RepeaterBook data for one month at most and never sends it in a correction mail.",
    "🗑 Löschen": "🗑 Delete",

    # --- Zones (ZonesEditor) ---
    "Für Geo-Zonen anwenden": "Apply to geo-zones",
    "Aus: Geo-Zonen erhalten keine per Funkhorizont ermittelten externen Relais "
    "außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten.":
        "Off: geo-zones receive no radio-horizon-derived external repeaters outside "
        "their own boundary - regardless of the thresholds below.",
    "Für DOK-Zonen anwenden": "Apply to DOK zones",
    "Aus: Ortsverband-Zonen erhalten keine per Funkhorizont ermittelten externen "
    "Relais außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten.":
        "Off: Ortsverband zones receive no radio-horizon-derived external repeaters "
        "outside their own boundary - regardless of the thresholds below.",
    "Für Distrikt-Zonen anwenden": "Apply to Distrikt zones",
    "Aus: Distrikt-Zonen erhalten keine per Funkhorizont ermittelten externen "
    "Relais außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten.":
        "Off: Distrikt zones receive no radio-horizon-derived external repeaters "
        "outside their own boundary - regardless of the thresholds below.",
    "Mindestqualität, die ein externes Relais im Up- und Downlink erreichen muss.\n\n"
    "Ein Relais gilt als erreichbar, sobald mindestens eine H3-Zelle der Zone diese "
    "Qualität in beiden Richtungen erreicht - es gibt keine Mindestfläche mehr. "
    "Geprüft werden die Zellen der Zone, die nächstgelegene zuerst.":
        "Minimum quality an external repeater must reach on both uplink and downlink.\n\n"
        "A repeater counts as reachable the moment at least one H3 cell of the zone "
        "reaches this quality in both directions - there is no minimum area anymore. "
        "The zone's cells are checked nearest first.",
    "Funkabdeckung außerhalb der Zonengrenzen": "Radio coverage outside zone boundaries",
    "Mindestqualität Up-/Downlink:": "Minimum quality up-/downlink:",
    "Alphabetische Länder-/Präfix-Zonen generieren": "Generate alphabetical country/prefix zones",
    "Aus: die automatischen Länder-/Rufzeichenpräfix-Zonen (\"#\"-Zonen) werden "
    "nicht erzeugt - nur die anderen Zonen (Geo-Zonen, Hotspot-Zonen, lizenzfreie "
    "Zonen, ...) bleiben bestehen. Ein Relais, das dabei in keiner anderen Zone "
    "landet, wird dann gar nicht erst als Kanal erzeugt - kein verschwendeter "
    "Kanalspeicher für nirgends sichtbare Kanäle.":
        "Off: the automatic country/callsign-prefix zones (\"#\" zones) are not "
        "generated - only the other zones (geo-zones, hotspot zones, license-free "
        "zones, ...) remain. A repeater that then lands in no other zone is not "
        "generated as a channel at all - no wasted channel memory for channels "
        "visible nowhere.",
    "Länderzonen auf Kanäle beschränken, die auch in einer anderen Zone sind":
        "Restrict country zones to channels also in another zone",
    "Nur wählbar, wenn alphabetische Länder-/Präfix-Zonen oben aktiviert sind. Ein "
    "Relais landet dann nur noch in seiner Länderzone, wenn es zusätzlich auch in "
    "einer anderen Zone liegt (in der Praxis: einer Geo-Zone - Hotspot-/lizenzfreie/"
    "OV-/CALL-APRS-Kanäle sind ohnehin nie Teil von Länderzonen). Ein dadurch "
    "ausgeschlossenes Relais, das auch sonst in keiner Zone landet, wird gar nicht "
    "erst als Kanal erzeugt - kein verschwendeter Kanalspeicher für nirgends "
    "sichtbare Kanäle.":
        "Only selectable when alphabetical country/prefix zones above are enabled. "
        "A repeater then only lands in its country zone if it's also in another zone "
        "(in practice: a geo-zone - hotspot/license-free/OV/CALL-APRS channels are "
        "never part of country zones anyway). A repeater excluded this way that also "
        "lands in no other zone is not generated as a channel at all - no wasted "
        "channel memory for channels visible nowhere.",
    "Zone für alle manuellen Kanäle generieren": "Generate a zone for all manual channels",
    "Sammelt alle Kanäle aus \"Manuelle Kanäle\" in einer eigenen Zone, statt sie "
    "nur in ihrer normalen Länder-/Präfix-Zone erscheinen zu lassen. Nur wählbar, "
    "wenn es (global bzw. für dieses Codeplug) tatsächlich manuelle Kanäle gibt.":
        "Collects every channel from \"Manual Channels\" into its own zone, instead "
        "of only appearing in its normal country/prefix zone. Only selectable when "
        "there actually are manual channels (globally or for this codeplug).",
    "Marine (VHF) Zone generieren": "Generate Marine (VHF) zone",
    "Scanlist Marine (VHF)": "Scan list Marine (VHF)",
    "Nur wählbar, wenn die Marine-Zone oben aktiviert ist. Erzeugt eine eigene "
    "ScanList.CSV-Scanliste mit den Marine-Kanälen.":
        "Only selectable when the Marine zone above is enabled. Generates its own "
        "ScanList.CSV scan list with the Marine channels.",
    "Nur wählbar, wenn die PMR446-Zone aktiviert ist. Erzeugt eine eigene "
    "ScanList.CSV-Scanliste mit den PMR446-Kanälen.":
        "Only selectable when the PMR446 zone is enabled. Generates its own "
        "ScanList.CSV scan list with the PMR446 channels.",
    "Freenet": "Freenet",
    "Nur wählbar, wenn die Freenet-Zone aktiviert ist. Erzeugt eine eigene "
    "ScanList.CSV-Scanliste mit den Freenet-Kanälen.":
        "Only selectable when the Freenet zone is enabled. Generates its own "
        "ScanList.CSV scan list with the Freenet channels.",
    "Nur wählbar, wenn die LPD433-Zone aktiviert ist. Erzeugt eine eigene "
    "ScanList.CSV-Scanliste mit den LPD433-Kanälen.":
        "Only selectable when the LPD433 zone is enabled. Generates its own "
        "ScanList.CSV scan list with the LPD433 channels.",
    "Fasst die mindestens zwei ausgewählten Einzel-Scanlisten für PMR446, Freenet "
    "und/oder LPD433 zusätzlich in einer ScanList.CSV-Scanliste zusammen. Der Name "
    "der Liste wird aus den Namen der ausgewählten Zonen gebildet. Marine (VHF) ist "
    "nie enthalten, da es - anders als PMR446/Freenet/LPD433 - in den meisten "
    "Ländern nicht wirklich lizenzfrei ist.":
        "Additionally combines the at least two selected individual scan lists for "
        "PMR446, Freenet and/or LPD433 into one ScanList.CSV scan list. The list's "
        "name is built from the names of the selected zones. Marine (VHF) is never "
        "included, since - unlike PMR446/Freenet/LPD433 - it isn't really "
        "license-free in most countries.",
    "Scanlist PMR446 ({count})": "Scan list PMR446 ({count})",
    "Scanlist Freenet ({count})": "Scan list Freenet ({count})",
    "Scanlist LPD433 ({count})": "Scan list LPD433 ({count})",
    "Scanlisten zusammenfassen ({count})": "Combine scan lists ({count})",
    "⚠ {model}: {count} Kanäle in der zusammengefassten Scanliste, maximal {limit}.":
        "⚠ {model}: {count} channels in the combined scan list, maximum {limit}.",
    "Jede Ortsverband- und Distrikt-Zone basiert auf einer echten Voronoi-Zerlegung "
    "(Relais gehören zum geographisch nächsten OV bzw. Distrikt, ohne Entfernungs-"
    "grenze) - unabhängig von der Auswahl hier, die nur entscheidet, ob für diesen "
    "OV/Distrikt tatsächlich eine eigene Zone erzeugt wird. Eine OV-Frequenz "
    "(aus DARC-DOK.yaml, falls vorhanden) landet automatisch in der Zone ihres "
    "eigenen OVs bzw. Distrikts, sofern diese ausgewählt ist - sonst nur, wenn sie "
    "zusätzlich in einer Geo-Zone liegt.":
        "Every Ortsverband and Distrikt zone is based on a real Voronoi decomposition "
        "(repeaters belong to the geographically nearest OV or Distrikt, with no "
        "distance limit) - independent of the selection here, which only decides "
        "whether an actual zone is generated for that OV/Distrikt. An OV round-table "
        "frequency (from DARC-DOK.yaml, if present) automatically lands in its own "
        "OV's or Distrikt's zone whenever that one is selected - otherwise only if "
        "it's also in a geo-zone.",
    "Länder (Positivliste - nur diese werden überhaupt berücksichtigt; darf nicht leer sein, "
    "mindestens ein Land muss aktiv sein)":
        "Countries (allowlist - only these are considered at all; must not be empty, "
        "at least one country must be active)",
    "Filter - nur Relais einschließen, die hierauf passen (leer = alle) - gilt "
    "pauschal für ALLE gebildeten Zonen (alphabetische Länder-/Präfix-Zonen UND Geo-Zonen)":
        "Filter - only include repeaters matching this (empty = all) - applies "
        "uniformly to ALL generated zones (alphabetical country/prefix zones AND geo-zones)",
    "Wirkt VOR jeder Zonenbildung, direkt auf den Relais-Pool: ein Relais, das hier "
    "nicht durchkommt, taucht in keiner Zone auf - weder in einer alphabetischen "
    "Länder-/Präfix-Zone noch in einer Geo-Zone. Für einen zusätzlichen Filter nur "
    "innerhalb einer einzelnen Geo-Zone (kann diesen globalen Filter weiter "
    "einschränken, aber nie aufweiten) siehe deren eigenes Filter-Feld.":
        "Applies BEFORE any zone formation, directly to the repeater pool: a "
        "repeater that doesn't pass this appears in no zone at all - neither an "
        "alphabetical country/prefix zone nor a geo-zone. For an additional filter "
        "within just one single geo-zone (can further restrict this global filter, "
        "but never widen it) see that zone's own filter field.",
    "Bänder:": "Bands:",
    "Modi:": "Modes:",
    "Netzwerke:": "Networks:",
    "Aufteilung der Zonen": "Zone splitting",
    "Zonen zusätzlich aufteilen nach:": "Additionally split zones by:",
    "Max. Kanäle je Zone:": "Max. channels per zone:",
    "Min. Kanäle, ab denen aufgeteilt wird:": "Min. channels before splitting:",
    "OpenGD77 scannt immer zonenweise (keine scanlisten notwendig)":
        "OpenGD77 always scans zone-by-zone (no scan lists needed)",
    "Marine (VHF) (Listen-Only)": "Marine (VHF) (listen-only)",
    "Lizenzfreie Zonen (Listen-only)": "License-free zones (listen-only)",
    "Zonen erzeugen": "Generate zones",
    "Scanlists erzeugen": "Generate scan lists",
    "DOK-Zonen (Voronoi)": "DOK zones (Voronoi)",
    "Geo-Zonen": "Geo-zones",
    "Hotspot-Zonen": "Hotspot zones",
    "DMR- und GPS-Roamingzonen": "DMR and GPS roaming zones",

    # --- Hotspot zones (HotspotZoneDialog / HotspotZonesEditor) ---
    "Hotspot-Zone": "Hotspot zone",
    "Rufzeichen": "Callsign",
    "Name:": "Name:",
    "Rufzeichen (jeweils aktuelle BrandMeister-Hotspots):": "Callsigns (each a current BrandMeister hotspot):",
    "Fehlt": "Missing",
    "Bitte Name und mindestens ein Rufzeichen angeben.": "Please provide a name and at least one callsign.",
    "Name": "Name",
    "+ Neue Hotspot-Zone": "+ New Hotspot Zone",
    "Bearbeiten": "Edit",
    "Entfernen": "Remove",
    "Ohne Eintrag: automatisch eine \"My Hotspots\"-Zone für das jeweilige Codeplug-Rufzeichen.":
        "Without an entry: automatically a \"My Hotspots\" zone for that codeplug's own callsign.",

    # --- Geo-zones (GeoZoneDialog / GeoZonesEditor / GeoZonesMapWindow) ---
    "Geo-Zone": "Geo-zone",
    "Aktiv (wird generiert)": "Active (is generated)",
    "Bei Deaktivierung wird diese Zone bei der Generierung übersprungen, ohne ihre "
    "Konfiguration hier zu löschen.":
        "When disabled, this zone is skipped during generation without deleting its "
        "configuration here.",
    'Ort ("Stadt, Land") oder "lat, lon"': 'Place ("city, country") or "lat, lon"',
    "Statische und kürzlich aktive TGs der BrandMeister-Relais anpinnen":
        "Pin static and recently active TGs of the BrandMeister repeaters",
    "Liest live von BrandMeister die statisch geschalteten Talkgroups jedes "
    "BrandMeister-Relais dieser Zone aus und ergänzt alle DestinationIDs, die dort "
    "innerhalb der letzten 90 Tage in der verfügbaren Last-Heard-Historie aktiv "
    "waren. Alle werden zusätzlich in DMRTalkGroups.CSV angepinnt.":
        "Reads, live from BrandMeister, the statically switched talkgroups of every "
        "BrandMeister repeater in this zone and adds every destination ID active "
        "there within the last 90 days of the available Last Heard history. All of "
        "them are also pinned in DMRTalkGroups.CSV.",
    "Kontakte aus den letzten 90 Tagen der Relais und ihrer statischen TGs sammeln":
        "Collect contacts from the last 90 days of the repeaters and their static TGs",
    "Lädt je BrandMeister-Relais und je dort statisch geschalteter Talkgroup die "
    "letzten 200 verfügbaren Durchgänge. Nur bei radioid.net bekannte Nutzer "
    "werden als 'RUFZEICHEN Vorname' in den Codeplug aufgenommen.":
        "Loads the last 200 available transmissions per BrandMeister repeater and "
        "per statically switched talkgroup there. Only users known to radioid.net "
        "are added to the codeplug as 'CALLSIGN First name'.",
    "Kanäle nach Abstand zu diesem Punkt sortieren": "Sort channels by distance to this point",
    "Ordnet die Kanäle dieser Zone nach Entfernung zu ihrem (einzigen) Punkt, "
    "nächstgelegenes zuerst, statt nach Rufzeichen/Modus/Netzwerk - nur verfügbar, "
    "solange die Zone genau einen Punkt hat.":
        "Orders this zone's channels by distance to its (single) point, nearest "
        "first, instead of by callsign/mode/network - only available while the zone "
        "has exactly one point.",
    "Bei Routen zuerst nach Ländern aufteilen": "For routes, split by country first",
    "Teilt diese Route zuerst nach Ländern auf, bevor - falls ein Land-Anteil "
    "immer noch zu groß ist - weiter zerlegt wird (statt wie sonst erst nach "
    "Größe zu splitten und danach nach Land). Nur bei Modus \"waypoints\". "
    "Die abschließende Ländertrennung aller Geo-Zonen wird dadurch nicht ein- "
    "oder ausgeschaltet.":
        "Splits this route by country first, before further subdividing - if a "
        "country's own share is still too large - instead of splitting by size "
        "first and by country afterward as usual. Only for \"waypoints\" mode. "
        "This does not enable or disable the final country split of all geo-zones.",
    "Grau, weil diese Option nur die Reihenfolge bei Wegpunkt-Routen steuert. "
    "Auch eine area-Zone wird am Ende automatisch in je eine Geräte-Zone pro "
    "Land getrennt, sobald ihre Relais aus mehreren Ländern stammen.":
        "Disabled because this option only controls ordering for waypoint routes. "
        "An area zone is still automatically separated into one device zone per "
        "country when its repeaters come from several countries.",
    "Geo-Zonen mit Relais aus mehreren Ländern werden immer abschließend pro "
    "Land getrennt. Diese Option verschiebt diese Trennung bei Routen vor den "
    "Größen-Split.":
        "Geo-zones containing repeaters from several countries are always finally "
        "separated by country. For routes, this option moves that split before the "
        "capacity split.",
    "Zusätzlicher Filter nur für diese Zone (leer = keine weitere Einschränkung)":
        "Additional filter for this zone only (empty = no further restriction)",
    "Schränkt zusätzlich zum globalen/Codeplug-Filter ein, welche Relais in dieser "
    "einen Geo-Zone landen - kann ihn weiter einschränken, aber nie aufweiten: ein "
    "Relais, das der globale Filter schon ausschließt, bleibt auch hier ausgeschlossen.":
        "Further restricts, on top of the global/codeplug filter, which repeaters "
        "land in this one geo-zone - can narrow it further, but never widen it: a "
        "repeater the global filter already excludes stays excluded here too.",
    "Modus:": "Mode:",
    "Radius:": "Radius:",
    "Punkte (Reihenfolge zählt bei \"waypoints\"):": "Points (order matters for \"waypoints\"):",
    "🔄 Karte aktualisieren": "🔄 Refresh map",
    "Die Karte aktualisiert sich bei Punkte-/Modus-/Radius-Änderungen bereits von "
    "selbst - dieser Knopf lädt sie nur zur Sicherheit erneut.":
        "The map already refreshes itself on point/mode/radius changes - this "
        "button just reloads it again for safety.",
    "🛰️ Relais laden und anzeigen": "🛰️ Load and show repeaters",
    "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
    "einige Sekunden dauern) und zeigt die, die innerhalb dieser Zone liegen, "
    "mit Kanalnamen an.":
        "Loads all repeaters of the configured countries live (can take a few "
        "seconds depending on cache) and shows those within this zone, with channel names.",
    "Relais anzeigen": "Show repeaters",
    "Blendet bereits geladene Relais auf der Karte aus/ein, ohne sie erneut zu laden.":
        "Shows/hides already-loaded repeaters on the map, without reloading them.",
    "Kanalnamen anzeigen": "Show channel names",
    "Blendet nur die Kanalnamen-Beschriftung der Relais-Punkte aus/ein - die "
    "Punkte selbst bleiben sichtbar, praktisch bei sehr vielen Relais.":
        "Shows/hides only the channel-name label of the repeater points - the "
        "points themselves stay visible, useful with very many repeaters.",
    "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
    "nicht installiert.":
        "Map preview unavailable - PySide6-Addons (QtWebEngineWidgets) is not installed.",
    "Keine Länder": "No countries",
    "Für die Relais-Suche werden Länder benötigt - bitte zuerst in der "
    "Länder-Positivliste mindestens ein Land aktivieren.":
        "Countries are needed for the repeater search - please first activate at "
        "least one country in the countries allowlist.",
    "Lade Relais…": "Loading repeaters…",
    "🛰️ Relais laden und anzeigen ({count} gefunden)": "🛰️ Load and show repeaters ({count} found)",
    "Fehler beim Laden der Relais": "Error loading repeaters",
    "Bitte einen Namen angeben.": "Please provide a name.",
    "Bitte mindestens einen Punkt angeben.": "Please provide at least one point.",
    "Aktiv": "Active",
    "Modus": "Mode",
    "Radius (km)": "Radius (km)",
    "Punkte": "Points",
    "Kanäle": "Channels",
    "Warnung": "Warning",
    "+ Neue Zone": "+ New Zone",
    "⧉ Duplizieren": "⧉ Duplicate",
    "Legt eine Kopie der ausgewählten Geo-Zone mit allen ihren Einstellungen an "
    "(neuer, eindeutiger Name) - praktisch als Ausgangspunkt für eine ähnliche Zone.":
        "Creates a copy of the selected geo-zone with all its settings (a new, "
        "unique name) - a handy starting point for a similar zone.",
    "🛰️ Kanäle berechnen": "🛰️ Calculate Channels",
    "Lädt live alle Relais der konfigurierten Länder und berechnet für jede "
    "Zone eine geräteunabhängige Kanalzahl sowie, ob sie damit schon für "
    "einzelne Anytone-/OpenGD77-Gerätetypen zu groß ist (\"Warnung\"-Spalte).":
        "Loads all repeaters of the configured countries live and calculates a "
        "device-independent channel count for every zone, plus whether it's "
        "already too large for individual AnyTone/OpenGD77 device models (the "
        "\"Warning\" column).",
    "🗺️ In separatem Fenster öffnen": "🗺️ Open in separate window",
    "Öffnet alle Geo-Zonen dieses Blocks in einem eigenen, größeren Fenster - dort "
    "auch mit Kartenanbieter-Auswahl und optional live geladenen Relais.":
        "Opens every geo-zone of this block in its own, larger window - there also "
        "with tile-provider choice and optionally live-loaded repeaters.",
    "Ja": "Yes",
    "Nein": "No",
    "Berechne…": "Calculating…",
    "Fehler bei der Kanal-Berechnung": "Error calculating channels",
    "Geo-Zonen - Kartenübersicht": "Geo-zones - map overview",
    "🔄 Zonen + Karte aktualisieren": "🔄 Refresh zones + map",
    "Liest die Geo-Zonen-Liste erneut ein (z.B. nach dem Bearbeiten einer Zone) und zeichnet die Karte neu.":
        "Re-reads the geo-zones list (e.g. after editing a zone) and redraws the map.",
    "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
    "einige Sekunden dauern) und zeigt die, die innerhalb irgendeiner der "
    "Zonen liegen, mit Kanalnamen an.":
        "Loads all repeaters of the configured countries live (can take a few "
        "seconds depending on cache) and shows those within any of the zones, with channel names.",

    # --- DOK/Distrikt zones (DokMapPickerDialog / DistriktMapPickerDialog / DokZonesEditor) ---
    "Normal": "Normal",
    "DMR- + GPS-Roaming": "DMR + GPS roaming",
    "Klick auf eine Zelle wählt das zugehörige DOK aus oder ab. Rechtsklick auf eine ausgewählte Zelle schaltet DMR-/GPS-Roaming um.":
        "Click a cell to select or deselect its DOK. Right-click a selected cell to toggle DMR-/GPS-roaming.",
    "Klick auf ein Gebiet wählt das zugehörige Distrikt aus oder ab. Rechtsklick auf ein ausgewähltes Gebiet schaltet DMR-/GPS-Roaming um.":
        "Click an area to select or deselect its Distrikt. Right-click a selected area to toggle DMR-/GPS-roaming.",
    "Erst per Klick als Zone auswählen, bevor DMR-/GPS-Roaming aktivierbar ist.":
        "First select it as a zone by clicking, before DMR-/GPS-roaming can be enabled.",
    "DOK-Auswahl auf der Karte": "DOK selection on the map",
    "Kartenauswahl nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
    "nicht installiert.":
        "Map selection unavailable - PySide6-Addons (QtWebEngineWidgets) is not installed.",
    "Distrikt-Auswahl auf der Karte": "Distrikt selection on the map",
    "Keine DARC-DOK.yaml gefunden - DOK-/Distrikt-Zonen können nicht ausgewählt werden.":
        "No DARC-DOK.yaml found - DOK/Distrikt zones cannot be selected.",
    "Alle Distrikte an": "All Distrikte on",
    "Alle Distrikte aus": "All Distrikte off",
    "Alle DOKs aus": "All DOKs off",
    "Kein \"an\"-Knopf dazu: alle DOKs aller Distrikte gleichzeitig anzuschalten "
    "würde immer zu viele Zonen (alle 982 Ortsverbände) erzeugen.":
        "No \"on\" button for this: turning on all DOKs of all Distrikte at once "
        "would always generate too many zones (all 982 Ortsverbände).",
    "🗺️ Einzelne DOKs auf der Karte auswählen": "🗺️ Select individual DOKs on the map",
    "Zeigt jedes bekannte OV als eigene, anklickbare Voronoi-Zelle - Klick wählt "
    "genau dieses DOK einzeln aus oder ab (dieselbe additive Auswahl wie die "
    "Einzel-Checkboxen oben, nicht die Distrikt-Zone selbst).":
        "Shows every known OV as its own clickable Voronoi cell - clicking selects "
        "or deselects exactly that DOK individually (the same additive selection "
        "as the individual checkboxes above, not the Distrikt zone itself).",
    "🗺️ Distrikte auf der Karte auswählen": "🗺️ Select Distrikte on the map",
    "Zeigt jedes Distrikt als sein eigenes, anklickbares Gebiet (Vereinigung seiner "
    "OV-Zellen, dieselbe Form wie seine echte Zone) - Klick schaltet dessen \"Zone "
    "erzeugen\" an oder aus.":
        "Shows every Distrikt as its own clickable area (the union of its OV "
        "cells, the same shape as its real zone) - clicking toggles its own "
        "\"Generate zone\" on or off.",
    "Distrikt": "Distrikt",
    "Zone erzeugen": "Generate zone",
    "Einzelne DOKs": "Individual DOKs",
    "DOKs an": "DOKs on",
    "DOKs aus": "DOKs off",
    "Wählt alle einzelnen DOKs von {distrikt} aus - die Distrikt-Zone selbst "
    "und andere Distrikte bleiben unverändert.":
        "Selects every individual DOK of {distrikt} - the Distrikt zone itself "
        "and other Distrikte stay unchanged.",
    "Schaltet alle einzeln ausgewählten DOKs von {distrikt} aus - die "
    "Distrikt-Zone selbst und andere Distrikte bleiben unverändert.":
        "Deselects every individually selected DOK of {distrikt} - the Distrikt "
        "zone itself and other Distrikte stay unchanged.",

    # --- Roaming zones (RoamingZonesEditor) ---
    "Alle aktivieren": "Enable all",
    "Alle deaktivieren": "Disable all",
    "Geo-Zonen: DMR-Roamingzone aktivieren": "Geo-zones: enable DMR roaming zone",
    "Geo-Zonen: GPS-Roamingzone aktivieren": "Geo-zones: enable GPS roaming zone",
    "DOK-Zonen: DMR-Roamingzone aktivieren": "DOK zones: enable DMR roaming zone",
    "DOK-Zonen: GPS-Roamingzone aktivieren": "DOK zones: enable GPS roaming zone",
    "Distrikt-Zonen: DMR-Roamingzone aktivieren": "Distrikt zones: enable DMR roaming zone",
    "Distrikt-Zonen: GPS-Roamingzone aktivieren": "Distrikt zones: enable GPS roaming zone",
    "Lade BrandMeister-Cluster ...": "Loading BrandMeister clusters ...",
    "↻ Neu laden": "↻ Reload",
    "Lädt die Cluster-Liste erneut live von BrandMeister (umgeht den lokalen Cache).":
        "Reloads the cluster list live from BrandMeister (bypasses the local cache).",
    "BrandMeister-Cluster nach Land (DMR-Roaming - Katalog, Zuordnung zu konkreten "
    "Relais folgt als separater Schritt)":
        "BrandMeister clusters by country (DMR roaming - catalog only, mapping to "
        "actual repeaters follows as a separate step)",
    "{count} von max. {max} Roamingzonen ausgewählt": "{count} of max. {max} roaming zones selected",
    "max. {max} Relais je Roamingzone": "max. {max} repeaters per roaming zone",
    "max. {max} Roamingkanäle insgesamt (nach Dedup)": "max. {max} roaming channels total (after dedup)",
    "DMR-Roamingzonen ({model}): ": "DMR roaming zones ({model}): ",
    "GPS-Roamingzonen ({model}): {count} von max. {max} ausgewählt.":
        "GPS roaming zones ({model}): {count} of max. {max} selected.",
    "Lade BrandMeister-Cluster erneut (live) ...": "Reloading BrandMeister clusters (live) ...",
    "{count} BrandMeister-Cluster geladen.": "{count} BrandMeister clusters loaded.",
    "(unbekannt)": "(unknown)",
    "BrandMeister-Cluster konnten nicht geladen werden: {message}":
        "BrandMeister clusters could not be loaded: {message}",

    # --- Shared foundational widgets (StringListEditor / MultiColumnStringListEditor /
    # OptionalInt / KeyValueEditor / AprsTalkgroupsEditor / ContactsEditor / TalkgroupsEditor) ---
    "Wert": "Value",
    "+ Hinzufügen": "+ Add",
    "Hinzufügen": "Add",
    "Band": "Band",
    "Netzwerk": "Network",
    "Land": "Country",
    "gesetzt": "set",
    "Aus (kein APRS)": "Off (no APRS)",
    "Talkgroup-ID": "Talkgroup ID",
    "Keine Auswahl verfügbar": "No selection available",
    "Keine (weiteren) {key_label} verfügbar - die tatsächlichen Kanäle "
    "wurden gerade automatisch berechnet, aber keiner passt (z.B. weil noch "
    "keine Länder konfiguriert sind, oder schon jedes gefundene Rufzeichen "
    "hier eingetragen ist).":
        "No (further) {key_label} available - the actual channels were just "
        "computed live, but none match (e.g. because no countries are configured "
        "yet, or every found callsign is already entered here).",
    "Talkgroup je Netzwerk - der Standard, den jedes Relais dieses Netzwerks für "
    "sein digitales APRS verwendet. Nur DMR-Netzwerke (z.B. BrandMeister, DMR+) "
    "stehen zur Auswahl - FM-Netze wie EchoLink/AllStar/IRLP kennen kein "
    "digitales APRS. Gesetzt: Kanäle dieses Netzwerks senden APRS digital über "
    "die angegebene Talkgroup-ID. Nicht gesetzt: alle Kanäle dieses Netzwerks "
    "bekommen stattdessen analoges APRS (2m, 144.800 MHz).":
        "Talkgroup per network - the default every repeater of this network uses "
        "for its digital APRS. Only DMR networks (e.g. BrandMeister, DMR+) are "
        "selectable - FM networks like EchoLink/AllStar/IRLP have no digital APRS. "
        "Set: channels of this network send APRS digitally via the given "
        "talkgroup ID. Not set: all channels of this network get analog APRS "
        "instead (2m, 144.800 MHz).",
    "Talkgroup je Relais - überschreibt die Netzwerk-Einstellung, wenn genau "
    "dieses Relais als APRS-Kanal für sein Netzwerk verwendet wird. Auswahl nur "
    "aus den tatsächlich generierten Kanälen (werden beim Hinzufügen bei Bedarf "
    "automatisch berechnet - kann je nach Cache einen Moment dauern), keine "
    "Freitexteingabe. \"{none_value}\" deaktiviert digitales APRS für dieses "
    "Relais, auch wenn das Netzwerk selbst eine Talkgroup konfiguriert hat.":
        "Talkgroup per repeater - overrides the network setting when exactly this "
        "repeater is used as the APRS channel for its network. Selection only "
        "from the actually generated channels (computed automatically on demand "
        "when adding - can take a moment depending on cache), no free-text entry. "
        "\"{none_value}\" disables digital APRS for this repeater, even if the "
        "network itself has a talkgroup configured.",
    "Talkgroup je Netzwerk": "Talkgroup per network",
    "Talkgroup je Relais": "Talkgroup per repeater",
    "Rufzeichen / DMR-ID": "Callsign / DMR ID",
    "Name (nur bei DMR-ID nötig)": "Name (only needed for DMR ID)",
    "Rufzeichen: DMR-ID wird beim Erzeugen live bei radioid.net nachgeschlagen.\n"
    "DMR-ID: fester Eintrag ohne Nachschlagen, z.B. für ein Reflektor-Modul.":
        "Callsign: DMR ID is looked up live at radioid.net when generating.\n"
        "DMR ID: fixed entry without lookup, e.g. for a reflector module.",
    "Typ": "Type",
    "DMR-ID": "DMR ID",
    "Gepinnte Talkgroups (\"Brandmeister Pinned\") als Receive Group List/"
    "TG List auf jedem digitalen Kanal setzen":
        "Set pinned talkgroups (\"Brandmeister Pinned\") as Receive Group "
        "List/TG List on every digital channel",
    "Aus: jeder digitale Kanal empfängt nur seinen eigenen Kontakt (kein \"Receive "
    "Group List\"/\"TG List\"-Feld gesetzt) - der Normalfall in einem von Hand "
    "gebauten Codeplug. An (Standard): jeder Kanal empfängt zusätzlich alle "
    "angepinnten Talkgroups, unabhängig vom Zeitschlitz.":
        "Off: every digital channel only receives its own contact (no \"Receive "
        "Group List\"/\"TG List\" field set) - the normal case in a hand-built "
        "codeplug. On (default): every channel additionally receives every pinned "
        "talkgroup, regardless of timeslot.",
    "Name (optional, überschreibt BrandMeister)": "Name (optional, overrides BrandMeister)",

    # --- Manual channels (ManualChannelDialog / ManualChannelsEditor) ---
    "Manueller Kanal": "Manual Channel",
    "z.B. DB0XX oder DB0XX-S": "e.g. DB0XX or DB0XX-S",
    "Simplex (TX = RX)": "Simplex (TX = RX)",
    "(keine)": "(none)",
    "optional, Hz, z.B. 88.5 - leer = kein CTCSS": "optional, Hz, e.g. 88.5 - empty = no CTCSS",
    "12,5 kHz (Standard)": "12.5 kHz (default)",
    "25 kHz": "25 kHz",
    "optional": "optional",
    "optional, z.B. 49.9500": "optional, e.g. 49.9500",
    "optional, z.B. 11.5750": "optional, e.g. 11.5750",
    "Rufzeichen/Kurzbezeichnung:": "Callsign/short name:",
    "Land:": "Country:",
    "RX-Frequenz (Radio empfängt):": "RX frequency (radio receives):",
    "TX-Frequenz (Radio sendet):": "TX frequency (radio transmits):",
    "Netzwerk:": "Network:",
    "Bandbreite (nur FM):": "Bandwidth (FM only):",
    "Farbcode (nur DMR):": "Color code (DMR only):",
    "CTCSS Uplink (nur FM):": "CTCSS uplink (FM only):",
    "CTCSS Downlink (nur FM):": "CTCSS downlink (FM only):",
    "Ort:": "City:",
    "Bundesland/Kanton:": "State/canton:",
    "Breitengrad:": "Latitude:",
    "Längengrad:": "Longitude:",
    "Notizen:": "Notes:",
    "Bitte ein Rufzeichen angeben.": "Please provide a callsign.",
    "Bitte ein Land angeben.": "Please provide a country.",
    "CTCSS Uplink": "CTCSS Uplink",
    "CTCSS Downlink": "CTCSS Downlink",
    "Breitengrad": "Latitude",
    "Längengrad": "Longitude",
    "Ungültiger Wert": "Invalid value",
    "{label}: {text!r} ist keine Zahl.": "{label}: {text!r} is not a number.",
    "RX (MHz)": "RX (MHz)",
    "TX (MHz)": "TX (MHz)",
    "+ Neuer Kanal": "+ New Channel",
    "Kanäle ohne Eintrag bei BrandMeister/repeaterbook.com/repeatermap.de (privates "
    "Relais, Vereins-Simplexfrequenz, noch nicht gelistetes neues Relais, ...) - "
    "werden der globalen Kanalliste jedes Codeplugs hinzugefügt, wie ein live "
    "gefundenes Relais.":
        "Channels with no entry at BrandMeister/repeaterbook.com/repeatermap.de "
        "(a private repeater, a club's own simplex frequency, a new repeater not "
        "yet listed, ...) - added to every codeplug's global channel list, just "
        "like a live-found repeater.",

    # --- Device defaults / Talkgroups tabs (DeviceDefaultsTab / TalkgroupsTab) ---
    "Optional Settings mit importieren": "Import Optional Settings",
    "Warnung: ": "Warning: ",
    "Generisch (gemeinsame Standardwerte, herstellerübergreifend)":
        "Generic (shared defaults, manufacturer-independent)",
    "Radiohorizont – Funkgerät": "Radio Horizon – Radio",
    "leer = Hersteller-Default (z.B. AnyTones XLX/7)": "empty = manufacturer default (e.g. AnyTone's XLX/7)",
    "Angepinnte Talkgroups (an den Anfang jeder DMRTalkGroups.CSV). Zusätzlich immer "
    "angepinnt: 8 (Regional) und 9 (Local), sowie - wenn in einer Geo-Zone \"TGs aus "
    "den BrandMeister-Repeatern in der Zone auslesen und als angepinnte TGs "
    "hinzufügen\" gesetzt ist - deren BrandMeister-Relais eigene, live ausgelesene "
    "statische Talkgroups. Der Rest von BrandMeisters globaler Talkgroup-Liste folgt "
    "weiter unten in der Liste:":
        "Pinned talkgroups (at the start of every DMRTalkGroups.CSV). Also always "
        "pinned: 8 (Regional) and 9 (Local), plus - when a geo-zone has \"read TGs "
        "from the zone's BrandMeister repeaters and add as pinned TGs\" set - those "
        "BrandMeister repeaters' own, live-read static talkgroups. The rest of "
        "BrandMeister's global talkgroup list follows further down the list:",
    "Default-Talkgroup (ID oder Name) für jeden digitalen Kanal:":
        "Default talkgroup (ID or name) for every digital channel:",

    # --- OverridableSection / GenericSettingsEditor ---
    "📋 Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)":
        "📋 Copy global settings into this codeplug (overwrites settings already in the codeplug)",
    "Ersetzt die lokalen Einstellungen dieser Sektion durch die aktuellen "
    "globalen Einstellungen (fragt vorher nach).":
        "Replaces this section's local settings with the current global settings "
        "(asks for confirmation first).",
    "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)":
        "Copy global settings into this codeplug (overwrites settings already in the codeplug)",
    "Die lokalen Einstellungen dieser Sektion werden durch die aktuellen globalen "
    "Einstellungen ersetzt. Fortfahren?":
        "This section's local settings will be replaced by the current global settings. Continue?",
    "Kopieren": "Copy",
    "Abbrechen": "Cancel",
    "WIDE1-1WIDE2-1: zweistufiges Digipeating vom lokalen zum regionalen Digipeater.\n"
    "WIDE1-1: nutzt nur den lokalen Fill-In-Digipeater.\n"
    "WIDE2-1: nutzt direkt den regionalen Digipeater, überspringt den lokalen.":
        "WIDE1-1WIDE2-1: two-stage digipeating from the local to the regional digipeater.\n"
        "WIDE1-1: uses only the local fill-in digipeater.\n"
        "WIDE2-1: uses the regional digipeater directly, skipping the local one.",
    "APRS-Digipeater-Pfad:": "APRS digipeater path:",
    "APRS-Kommentar:": "APRS comment:",

    # --- Codeplug channels map (CodeplugChannelsMapPanel / _ErrorLogDialog) ---
    "Roaming-Zone": "Roaming Zone",
    "DOK": "DOK",
    "Codeplug": "Codeplug",
    "Alle": "All",
    "Berechnet live, welche Kanäle mit den aktuellen Filtern (Länder/Bänder/Modi/"
    "Netzwerke, Geräte-Kapazitätsgrenzen, wirksame Geo-Zonen) tatsächlich generiert "
    "würden - danach über die Auswahl rechts daneben anzeigbar.":
        "Calculates live which channels would actually be generated with the "
        "current filters (countries/bands/modes/networks, device capacity limits, "
        "effective geo-zones) - then viewable via the selection right next to it.",
    "Kanäle anzeigen:": "Show channels:",
    "Mehrfachauswahl. \"Geo-Zone\": Kanäle, deren Relais in einer ausgewählten "
    "Geo-Zone landen. \"Roaming-Zone\"/\"DOK\" (nur verfügbar, wenn diese Karte "
    "mindestens eine solche Zone zeigt): dasselbe für eine ausgewählte Roaming-Zone "
    "bzw. die Voronoi-Zone eines Ortsverbands. \"Länder\": die Kanäle der alphabetischen "
    "Zonen eines ausgewählten Landes. \"Codeplug\": jeder generierte Kanal, "
    "auch weit außerhalb jeder Zone (z.B. andere Länder). \"Alle\": zusätzlich jedes "
    "gefundene Relais, das NICHT im Codeplug gelandet ist (falscher Modus/Band/"
    "Netzwerk, oder wegen Geräte-Kapazität verworfen), als graue Punkte zur "
    "Orientierung. Nichts ausgewählt: nur die Zonen-Umrisse, keine Kanäle. "
    "Verändert nur die Anzeige, kein erneutes Berechnen nötig.":
        "Multi-select. \"Geo-Zone\": channels whose repeater lands in a selected "
        "geo-zone. \"Roaming Zone\"/\"DOK\" (only available when this map shows at "
        "least one such zone): the same for a selected roaming zone or an "
        "Ortsverband's Voronoi zone. \"Countries\": the channels of a selected country's "
        "alphabetical zones. \"Codeplug\": every generated channel, even "
        "far outside any zone (e.g. other countries). \"All\": additionally every "
        "found repeater that did NOT end up in the codeplug (wrong mode/band/"
        "network, or dropped due to device capacity), as gray dots for "
        "orientation. Nothing selected: only the zone outlines, no channels. "
        "Only changes the display, no recalculation needed.",
    "Kanalnamen anzeigen:": "Show channel names:",
    "Mehrfachauswahl, unabhängig von \"Kanäle anzeigen\" links daneben - z.B. um bei "
    "\"Alle\" angezeigten Kanälen nur die in Geo-Zonen auch zu beschriften. Graue "
    "(nicht-Codeplug-)Relais werden nie beschriftet, unabhängig von dieser Auswahl.":
        "Multi-select, independent of \"Show channels\" next to it - e.g. to only "
        "label the ones in geo-zones among channels shown via \"All\". Gray "
        "(non-codeplug) repeaters are never labeled, regardless of this selection.",
    "Öffnet dieselbe Karte größer in einem eigenen Fenster - unabhängig davon, "
    "ob eine eigene Zonen-Überschreibung für dieses Codeplug aktiv ist.":
        "Opens the same map larger in its own window - independent of whether "
        "this codeplug has its own zones override active.",
    "Alle an": "All On",
    "Alle aus": "All Off",
    "Kanäle können nicht berechnet werden": "Channels cannot be calculated",
    "Kanäle berechnen - {label}": "Calculate Channels - {label}",
    "Fertig": "Done",
    "🛰️ Kanäle berechnen ({count} gefunden)": "🛰️ Calculate Channels ({count} found)",
    "GEO-Zonen": "GEO Zones",
    "Roaming-Zonen": "Roaming Zones",
    "GPS-Roaming-Zonen": "GPS Roaming Zones",
    "DOK-Zonen": "DOK Zones",
    "Distrikt-Zonen": "Distrikt Zones",
    "an": "on",
    "aus": "off",
    "Codeplug-Kanäle - Kartenübersicht": "Codeplug Channels - Map Overview",

    # --- CodeplugViewerDialog / GenerationDialog ---
    "Codeplug: {name}": "Codeplug: {name}",
    "Codeplug-Ansicht": "Codeplug View",
    "Nicht verfügbar": "Not available",
    "Automatisches Öffnen wird nur unter Windows unterstützt. Codeplug-Ordner: {target}":
        "Automatic opening is only supported on Windows. Codeplug folder: {target}",
    "Ordner öffnen fehlgeschlagen": "Failed to open folder",
    "Codeplug {only!r} wird erzeugt…": "Generating codeplug {only!r}…",
    "Codeplugs werden erzeugt…": "Generating codeplugs…",
    "\n--- Fertig (Exit-Code {exit_code}) ---\n": "\n--- Done (exit code {exit_code}) ---\n",
    "\n--- Abgebrochen ---\n": "\n--- Cancelled ---\n",

    # --- Duration/ETA/cache-status formatting (_format_duration/_format_eta/_format_cache_status) ---
    "{count} Tag": "{count} day",
    "{count} Tage": "{count} days",
    "{count} Stunde": "{count} hour",
    "{count} Stunden": "{count} hours",
    "{count} Minute": "{count} minute",
    "{count} Minuten": "{count} minutes",
    "{count} Sekunde": "{count} second",
    "{count} Sekunden": "{count} seconds",
    "kein Cache": "no cache",
    "abgelaufen (vor {duration})": "expired ({duration} ago)",
    "noch {duration} gültig": "valid for {duration} more",

    # --- Cache management (CacheManagerDialog) ---
    "Cache-Management": "Cache Management",
    "\"Invalidieren\" löscht nur die Cache-Datei(en) - die jeweilige Quelle wird "
    "erst bei der nächsten tatsächlichen Nutzung (Codeplug generieren, \"Kanäle "
    "berechnen\", Kanäle-Quellenvergleich, ...) neu abgerufen. \"Aktualisieren\" "
    "ruft die Daten sofort live neu ab. Der Rate-Limit-Schutz von RepeaterBook "
    "bleibt in beiden Fällen unberührt. Mehrfachauswahl in den Länderlisten über "
    "Strg/Umschalt-Klick. Schriftschnitt in den Länderlisten: <b>fett</b> = wird "
    "aktuell in \"Zonen (global)\" oder einem Codeplug verwendet, <i>kursiv</i> = "
    "hat einen Cache, wird aber aktuell nirgends verwendet, normal = weder "
    "verwendet noch gecacht. repeatermap.de hat keine Länderliste (nur die eine "
    "gemeinsame Datei) und wird deshalb immer fett angezeigt.":
        "\"Invalidate\" only deletes the cache file(s) - that source is re-fetched "
        "only the next time it's actually used (generating a codeplug, "
        "\"Calculate Channels\", channel source comparison, ...). \"Refresh\" "
        "fetches the data live right now. RepeaterBook's rate-limit protection "
        "stays unaffected either way. Multi-select in the country lists via "
        "Ctrl/Shift-click. Font style in the country lists: <b>bold</b> = "
        "currently used in \"Zones (global)\" or a codeplug, <i>italic</i> = has "
        "a cache but is currently used nowhere, normal = neither used nor "
        "cached. repeatermap.de has no country list (just the one shared file) "
        "and is therefore always shown bold.",
    "Invalidieren (Auswahl)": "Invalidate (selection)",
    "Aktualisieren (Auswahl)": "Refresh (selection)",
    "Alle invalidieren": "Invalidate all",
    "Invalidieren": "Invalidate",
    "Alle aktualisieren": "Refresh all",
    "Aktualisieren": "Refresh",
    "Copernicus DEM (Höhendaten)": "Copernicus DEM (elevation data)",
    "Radiohorizont": "Radio Horizon",
    "Dämpfungswerte invalidieren": "Invalidate path-loss values",
    "Zugehörigkeiten invalidieren": "Invalidate memberships",
    "BrandMeister Last Heard (Tagesläufe)": "BrandMeister Last Heard (daily runs)",
    "Pro Tag und Abfrage wird ein Snapshot 90 Tage aufbewahrt. Die Codeplug-"
    "Erstellung verwendet die Vereinigungsmenge aller Snapshots. Wird der heutige "
    "Lauf gelöscht, ist bei der nächsten Erstellung eine neue Live-Abfrage möglich.":
        "One snapshot per day and query is kept for 90 days. Codeplug generation "
        "uses the union of all snapshots. Deleting today's run allows a new live "
        "query on the next generation.",
    "Ausgewählten Tag löschen": "Delete selected day",
    "Ausgewähltes Relais löschen": "Delete selected repeater",
    "Alle Last-Heard-Läufe löschen": "Delete all Last Heard runs",
    "Gelöscht": "Deleted",
    "{count} Last-Heard-Snapshot-Datei(en) gelöscht.": "{count} Last Heard snapshot file(s) deleted.",
    "Keine Auswahl": "No selection",
    "Es ist kein gecachter Tag zum Löschen vorhanden.": "There is no cached day to delete.",
    "Es ist kein gecachtes Relais zum Löschen vorhanden.": "There is no cached repeater to delete.",
    "Invalidiert": "Invalidated",
    "{count} Cache-Datei(en) gelöscht.": "{count} cache file(s) deleted.",
    "{count} Dämpfungs-Cache-Datei(en) gelöscht.": "{count} path-loss cache file(s) deleted.",
    "{count} Zugehörigkeits-Cache-Datei(en) gelöscht.": "{count} membership cache file(s) deleted.",
    "repeatermap.de: {status}": "repeatermap.de: {status}",
    "{count} Kachel(n) gecacht ({size:.1f} MB)": "{count} tile(s) cached ({size:.1f} MB)",
    ", {count} bekanntermaßen ohne Daten": ", {count} known to have no data",
    "Dämpfungswerte: {path_count} Datei(en), {path_mb:.1f} MB; Zugehörigkeiten: "
    "{membership_count} Datei(en), {membership_mb:.1f} MB":
        "Path-loss values: {path_count} file(s), {path_mb:.1f} MB; Memberships: "
        "{membership_count} file(s), {membership_mb:.1f} MB",
    "Bitte zuerst mindestens ein Land in der Liste auswählen.": "Please first select at least one country in the list.",
    "Invalidieren nicht möglich": "Cannot invalidate",
    "Nicht in der Konfiguration verwendet": "Not used in the configuration",
    "Folgende(s) Land/Länder wird/werden aktuell in keiner Zonen-/"
    "Codeplug-Konfiguration referenziert: {countries}.\n\n"
    "Trotzdem aktualisieren?":
        "The following countries are not referenced by any zones/codeplug "
        "configuration right now: {countries}.\n\nRefresh anyway?",
    "Cache-Management - aktualisiere…": "Cache Management - refreshing…",
    "Aktualisiert": "Refreshed",
    "Aktualisiert: {countries}": "Refreshed: {countries}",
    "Nichts zu aktualisieren.": "Nothing to refresh.",
    "Fehler beim Aktualisieren": "Error refreshing",

    # --- Channel comparison (ChannelComparisonTab) ---
    "Konflikte kritisch": "Critical conflicts",
    "Konflikte mittel": "Medium conflicts",
    "Konflikte harmlos": "Harmless conflicts",
    "Alle Konflikte": "All conflicts",
    "Alle Kanäle": "All channels",
    "RX-Frequenz": "RX frequency",
    "TX-Frequenz": "TX frequency",
    "RX/TX vertauscht": "RX/TX swapped",
    "Color Code": "Color Code",
    "Sonstige": "Other",
    "Kritisch": "Critical",
    "Mittel": "Medium",
    "Harmlos": "Harmless",
    "Kein Konflikt": "No conflict",
    "Quellen:": "Sources:",
    "Konflikttyp:": "Conflict type:",
    "Noch nicht berechnet.": "Not yet calculated.",
    "Anzeige:": "View:",
    "Schweregrad": "Severity",
    "Quellen": "Sources",
    "Details": "Details",
    "Warnungen": "Warnings",
    "Vergleicht dieselben Länder über alle aktivierten Datenquellen "
    "hinweg, ohne sie zu einem einzigen Kanal zusammenzuführen wie "
    "es die eigentliche Codeplug-Generierung tut - Widersprüche zwischen den "
    "Quellen bleiben so sichtbar. \"Kritisch\" (rot) = unterschiedliche RX-Frequenz, "
    "TX-Frequenz oder Farbcode zwischen den Quellen - würde den Kanal auf die "
    "falsche Frequenz bzw. den falschen Farbcode legen. \"Mittel\" (orange) = "
    "RX/TX sind zwischen Quellen vertauscht, aber eine Mehrheit bestimmt die Richtung. "
    "\"Harmlos\" (gelb) = z.B. nur die Rufzeichen-Schreibweise oder der Ortsname "
    "weicht ab. \"Warnungen\" sind kein Konflikt (z.B. dieselbe Quelle listet dasselbe "
    "Rufzeichen nochmal bei einer anderen Frequenz - vermutlich ein eigenständiger "
    "weiterer Kanal). Manuelle Kanäle sind hier nicht enthalten - es gibt nichts, "
    "womit sie im Widerspruch stehen könnten. Verglichen werden die Länder aus "
    "\"Zonen (global)\" und den Codeplugs - fehlt oder ist der Cache für eines davon "
    "veraltet, wird er dabei automatisch aktualisiert. Über \"🗄️ Cache-Management\" "
    "lässt sich der Cache auch unabhängig davon verwalten. Das Ergebnis wird pro "
    "Land dauerhaft zwischengespeichert - beim Betreten dieses Reiters oder "
    "Schließen des Cache-Management-Fensters wird nur für Länder neu gerechnet, "
    "deren Quelldaten sich seitdem tatsächlich geändert haben; alles andere "
    "erscheint sofort aus dem Zwischenspeicher. Läuft eine Neuberechnung, geschieht "
    "das im Hintergrund - andere Reiter bleiben währenddessen normal nutzbar, mit "
    "einer laufend aktualisierten Fortschritts- und Restzeitschätzung oben.":
        "Compares the same countries across all enabled data sources "
        "without merging them into a single channel the way "
        "actual codeplug generation does - disagreements between sources stay "
        "visible this way. \"Critical\" (red) = differing RX frequency, TX "
        "frequency or color code between sources - would put the channel on the "
        "wrong frequency or color code. \"Medium\" (orange) = RX/TX are swapped "
        "between sources, but a majority decides the direction. \"Harmless\" "
        "(yellow) = e.g. only the callsign spelling or place name differs. "
        "\"Warnings\" are not a conflict (e.g. the same source lists the same "
        "callsign again on a different frequency - probably a genuinely separate "
        "channel). Manual channels are not included here - there is nothing they "
        "could conflict with. The countries from \"Zones (global)\" and the "
        "codeplugs are compared - if the cache for one of them is missing or "
        "stale, it's automatically refreshed. \"🗄️ Cache Management\" can also "
        "manage the cache independently of this. The result is persisted per "
        "country - entering this tab or closing the Cache Management window only "
        "recomputes countries whose source data has actually changed since; "
        "everything else appears immediately from the cache. If a recalculation "
        "is running, it happens in the background - other tabs stay normally "
        "usable meanwhile, with a continuously updated progress/remaining-time "
        "estimate above.",
    "Prüfe {count} Land/Länder…": "Checking {count} countries…",
    "Aktualisiere {done} von {total} Ländern… (noch ca. {eta})": "Refreshing {done} of {total} countries… (about {eta} left)",
    "Aktualisiere {done} von {total} Ländern…": "Refreshing {done} of {total} countries…",
    "Fehler bei der Berechnung.": "Error during calculation.",
    "Fehler beim Kanalvergleich": "Error comparing channels",
    "{label} ({count} von {total} · {pct_total:.1f}% aller Kanäle · "
    "{pct_conflicts:.1f}% aller Konflikte)":
        "{label} ({count} of {total} · {pct_total:.1f}% of all channels · "
        "{pct_conflicts:.1f}% of all conflicts)",
    "{label} ({count} von {total} · {pct_total:.1f}% aller Kanäle)":
        "{label} ({count} of {total} · {pct_total:.1f}% of all channels)",
    "{label} (0 von 0)": "{label} (0 of 0)",
    "Log anzeigen": "Show log",
    " – nur globale Zonen, hier nicht änderbar": " – global zones only, not editable here",
    "<b>Dieser Codeplug hat keine eigenen Zonen.</b> Alle Zonen unten sind globale Zonen aus „Globale Zonen zusätzlich übernehmen“.": "<b>This codeplug has no zones of its own.</b> All zones below are global zones from „Globale Zonen zusätzlich übernehmen“.",
    "<i>Kursive</i> Einträge sind globale Zonen aus „Globale Zonen zusätzlich übernehmen“, die übrigen die eigenen Zonen dieses Codeplugs.": "<i>Italic</i> entries are global zones from „Globale Zonen zusätzlich übernehmen“, the others this codeplug's own zones.",
    "DMR- und GPS-Roaming globaler Zonen wird im Tab „Zonen (global)“ eingestellt und hier nur angezeigt. Die Scanlist lässt sich hier pro Codeplug wählen.": "DMR and GPS roaming of global zones is set in the „Zonen (global)“ tab and only shown here. The scan list can be chosen here per codeplug.",
    "{count} Kanalnamen ausgeblendet (kein Platz) - Maus über einen Punkt fahren oder hineinzoomen": "{count} channel names hidden (no room) - hover over a point or zoom in",
    "Von global übernommen - Einstellung im Tab „Zonen (global)“.": "Taken over from global - set in the \"Zonen (global)\" tab.",
    "Einstellungen kopieren": "Copy settings",
    "Einstellungen kopieren nach…": "Copy settings to…",
    "Überschreiben": "Overwrite",
    'Einstellungen von "{source}" in andere Codeplugs kopieren. Die gewählten Bereiche werden dort ersetzt, die anderen bleiben unverändert.\n\nImmer erhalten bleiben Rufzeichen, Geräte-ID, Hersteller, Modell, DMR-ID und APRS-SSID/-Symbol der Ziele.':
        'Copy settings of "{source}" to other codeplugs. The selected sections are replaced there, the others stay unchanged.\n\nThe callsign, device ID, manufacturer, model, DMR ID and APRS SSID/symbol of the targets are always kept.',
    "Kopieren nach": "Copy to",
    "Bereiche": "Sections",
    "eigene Einstellungen": "own settings",
    "global - das Ziel übernimmt dann auch die globalen": "global - the target then uses the global ones too",
    "Auf der Karte zeigen": "Show on the map",
    "🛰️ Kanäle berechnen ({count} gespeichert)": "🛰️ Calculate channels ({count} saved)",
    "🛰️ Kanäle berechnen ({count}, Stand {day})": "🛰️ Calculate channels ({count}, as of {day})",
    "Ergebnis einer früheren Berechnung. Der Hintergrund erneuert es mit den heutigen Relaisdaten; ein Klick berechnet es sofort.":
        "Result of an earlier calculation. The background renews it with today's repeater data; a click calculates it now.",
    "Kanäle werden berechnet …": "Calculating channels …",
    "Zone {done} von {total}": "zone {done} of {total}",
    "gleich fertig": "almost done",
    "läuft seit {time}": "running for {time}",
    "⚠️ Die Konfiguration wurde geändert. Die Karte zeigt noch das Ergebnis davor.":
        "⚠️ The configuration was changed. The map still shows the result from before.",
    "Neu berechnen": "Recalculate",
    "Hintergrund: berechne Kanäle von {name} …": "Background: calculating channels of {name} …",
    "Ergebnis der letzten Berechnung mit derselben Konfiguration und denselben Quelldaten - neu berechnen ist nur nach einer Änderung nötig.": "Result of the last calculation with the same configuration and the same source data - recalculating is only needed after a change.",
    "Haken an/aus blendet die Zone und ihre Kanäle auf der Karte ein oder aus.": "The checkbox shows or hides the zone and its channels on the map.",
    "Zonen im Codeplug → Tabelle": "Codeplug zones → table",
    "Klick auf eine Zone zeigt ihre Kanäle in der Tabelle rechts neben der Karte.": "Click a zone to show its channels in the table right of the map.",
    "⏱️ Was geht schnell, was dauert?": "⏱️ What is fast, what takes time?",
    "Was schnell geht, was gerechnet werden muss": "What is fast, what needs computing",
    "Länder": "Countries",
    "Klicken zeigt die Kanäle aller alphabetischen Zonen dieses Landes in der Tabelle rechts.": "Click to show the channels of all alphabetical zones of this country in the table on the right.",
    "Klicken zeigt die Kanäle dieser Zone in der Tabelle rechts.": "Click to show this zone's channels in the table on the right.",
    "Erreichbarkeit von {count} Relais aus der mitgelieferten DOK-Liste (Stand {date}).": "Reachability of {count} repeaters from the shipped DOK list (as of {date}).",
    "Position": "Position",
    "Zone links unter „Zonen im Codeplug → Tabelle“ wählen, um ihre Kanäle zu sehen.": "Pick a zone under \"Codeplug zones → table\" on the left to see its channels.",
    "Zone {name}: {count} Kanäle": "Zone {name}: {count} channels",
    "Frequenz RX / TX": "Frequency RX / TX",
    "Kanäle können nicht berechnet werden: {error}": "Channels cannot be calculated: {error}",
    "⇧ Nach global verschieben": "⇧ Move to global",
    "Verschiebt die ausgewählten Geo-Zonen nach \"Zonen (global)\" und übernimmt sie für diesen Codeplug von dort (\"Globale Zonen zusätzlich übernehmen\").": "Moves the selected geo-zones to \"Zones (global)\" and includes them in this codeplug from there (\"Additionally include global zones\").",
    "Geo-Zonen nach global verschieben": "Move geo-zones to global",
    "Nach \"Zonen (global)\" verschieben:\n\n  {names}": "Move to \"Zones (global)\":\n\n  {names}",
    "Global gibt es schon eine andere Zone gleichen Namens - sie wird überschrieben:\n  {names}": "A different global zone with the same name exists - it will be overwritten:\n  {names}",
    "Diese Codeplugs nutzen die globalen Zonen und bekommen die Zone(n) ebenfalls:\n  {names}": "These codeplugs use the global zones and get the zone(s) too:\n  {names}",
    "n. v.": "n/a",
    "Diese Quelle liefert dieses Feld nicht an cpgen (nicht in ihrer Schnittstelle/Liste, auch wenn ihre Webseite es zeigt).": "This source does not deliver this field to cpgen (not in its API/list, even if its website shows it).",
    "Bei dieser Quelle für dieses Relais nicht angegeben.": "Not stated by this source for this repeater.",
    "\u201e–\u201c = fehlt in der Quelle, \u201en. v.\u201c = liefert die Quelle nicht.": "\u201c–\u201d = missing in the source, \u201cn/a\u201d = the source does not deliver it.",
    "[leer - 1750 Hz als Tonruf angeben]": "[empty - list 1750 Hz as tone burst]",
    "1750 Hz (Tonruf)": "1750 Hz (tone burst)",
    "Nur Sysop:\nEchoLink-Einstellungen": "Sysop only:\nEchoLink settings",
    "Nur Sysop:\nGateway-Konfiguration": "Sysop only:\ngateway config",
    "Nur durch den Relaisbetreiber korrigierbar, in den EchoLink-Einstellungen des Relais (Frequenz, Ton, Standort) - bitte den Sysop ansprechen.": "Only the repeater operator can correct this, in the repeater's EchoLink settings (frequency, tone, location) - please contact the sysop.",
    "[bitte prüfen]": "[please check]",
    "Gelistet in:": "Listed in:",
    "Fehlerquelle:": "Error source:",
    "Nur Kanäle, die mindestens eine angehakte Quelle listet.": "Only channels listed by at least one checked source.",
    "Nur Kanäle mit einem Konflikt, den eine angehakte Quelle verursacht (ihr Eintrag weicht vom Ergebnis ab oder fehlt).": "Only channels with a conflict caused by a checked source (its entry differs from the result or is missing).",
    "Weltweite DMR-Relaisliste von radioid.net (Farbcode, Talkgroups).": "Worldwide DMR repeater list from radioid.net (color code, talkgroups).",
    "DMR-Relais am BrandMeister-Netz mit Frequenz, Farbcode und Standort aus dem laufenden Relais; nur in den letzten 30 Tagen gesehene.": "DMR repeaters on the BrandMeister network with frequency, color code and position from the running repeater; only those seen in the last 30 days.",
    "So von der Quelle gelistet; cpgen korrigiert es beim Einlesen auf {value}.": "As listed by the source; cpgen corrects it to {value} on import.",
    "Mit dem gelisteten Offset liegt die Eingabe bei {tx} MHz, außerhalb des Amateurfunkbands; mit umgekehrtem Offset liegen beide Frequenzen im Band.": "With the listed offset the input is {tx} MHz, outside the amateur band; with the offset reversed both frequencies are inside the band.",
    "Klicken: Eintrag bei der Quelle öffnen": "Click: open the entry at the source",
    "Nicht Teil der Datei: Datenquellen des Kanals (von cpgen ergänzt)": "Not part of the file: the channel's data sources (added by cpgen)",
    'Das Relais arbeitet in FM und DMR; FM ist dort nur mit CTCSS-Subton sinnvoll.': 'The repeater works in FM and DMR; FM only makes sense there with a CTCSS subtone.',
    'CTCSS-Subton {tone} Hz gemeldet von {sources}.': 'CTCSS subtone {tone} Hz listed by {sources}.',
    '[CTCSS-Subton bitte ergänzen]': '[please add the CTCSS subtone]',
    '{mode} gemeldet von {sources}.': 'Listed as {mode} by {sources}.',
    'Keine Sorge: cpgen hat diese Widersprüche zwischen den Quellen beim Erzeugen bereits aufgelöst (Mehrheit bzw. verlässlichste Quelle) und tut damit sehr wahrscheinlich das Richtige. Bitte hilf trotzdem, die Konflikte in den einzelnen Quelldatenbanken zu beheben: auf einen Konflikt klicken, dann "Daten korrigieren" bei der Quelle mit dem falschen Eintrag.': 'Don\'t worry: cpgen already resolved these disagreements between the sources when generating (majority or most reliable source) and very likely does the right thing. Please still help fix the conflicts in the individual source databases: click a conflict, then "Correct data" at the source with the wrong entry.',
    'Eigene Angaben für Update-Mails': 'Own details for update mails',
    'Für die Meldung an den Datenbankbetreiber fehlen eigene Angaben. Sie werden im Tab "Allgemein" hinterlegt (mit der Konfiguration speichern) und künftig für alle Meldungen verwendet.': 'Your own details are missing for the report to the database operator. They are stored in the "Allgemein" tab (save them with the configuration) and used for all future reports.',
    'Eigenes Rufzeichen:': 'Own callsign:',
    'Eigener Name:': 'Own name:',
    'Eigene E-Mail-Adresse:': 'Own email address:',
    'z.B. name@example.org': 'e.g. name@example.org',
    'Eigene Angaben, unabhängig von den Codeplugs. Für Update-Mails an Datenbankbetreiber: werden in die vorformulierten Korrektur-Mails und Webseiten-Kommentare ("Daten korrigieren" im Quellenvergleich) eingesetzt. Name und E-Mail gehen an keine API.': 'Your own details, independent of the codeplugs. For update mails to database operators: inserted into the prepared correction mails and website comments ("Correct data" in the source comparison). Name and email are sent to no API.',
    'Eigenes Rufzeichen (API-Zugriffe, Update-Mails):': 'Own callsign (API access, update mails):',
    'Eigener Name (Update-Mails):': 'Own name (update mails):',
    'Eigene E-Mail-Adresse (Update-Mails):': 'Own email address (update mails):',
    '[Name]': '[Name]',
    '[Rufzeichen]': '[Callsign]',
    'Gemeldet von:': 'Reported by:',
    'Die Webseite der Quelle ist im Browser geöffnet. Dort diese Felder ändern. Der Text unten liegt schon in der Zwischenablage: ins Kommentar- oder Hinweisfeld einfügen (Strg+V) und die eckigen Klammern ergänzen.': "The source's website is open in the browser. Change these fields there. The text below is already on the clipboard: paste it into the comment or notes field (Ctrl+V) and fill in the square brackets.",
    'HearHam-Kommentar zum Eintrag (Anmeldung nötig): Text aus der Zwischenablage einfügen.': 'HearHam comment on the entry (login required): paste the text from the clipboard.',
    'Von der Datenfusion übernommen - Mehrheitsentscheid bzw. verlässlichste Quelle; muss nicht korrekt sein, auch die Mehrheit kann irren.': 'Taken over by the data fusion - majority vote or most reliable source; not necessarily correct, the majority can be wrong too.',
    'Blau': 'Blue',
    '= von der Datenfusion übernommen (Mehrheitsentscheid - muss nicht korrekt sein, auch die Mehrheit kann irren). Abweichungen mit Konflikt in dessen Farbe, ohne Konflikt ohne Farbe.': '= taken over by the data fusion (majority vote - not necessarily correct, the majority can be wrong too). Deviations with a conflict in its color, without a conflict no color.',
    'Beim Abgleich mehrerer Relaislisten mit cpgen ist mir eine Abweichung in deinem Eintrag aufgefallen. Verglichen wurden die Einträge aus diesen Quellen: {sources}.': 'While cross-checking several repeater lists with cpgen I noticed a discrepancy in your entry. The entries of these sources were compared: {sources}.',
    'Dein Eintrag: {entry}': 'Your entry: {entry}',
    'Links zu den Quellen:': 'Links to the sources:',
    'Aufgrund der Nutzungsbedingungen von RepeaterBook dürfen keine RepeaterBook-Daten in dieser Mail stehen; der Eintrag dort ist nur verlinkt.': "Under RepeaterBook's terms of use, no RepeaterBook data may appear in this mail; its entry is only linked.",
    'Vermutlich korrekte Daten:': 'Presumably correct data:',
    '- {field}: bei dir {listed}, vermutlich richtig {correct}': '- {field}: listed as {listed}, presumably correct {correct}',
    '(keine Angabe)': '(not given)',
    'Grund: {reason}': 'Reason: {reason}',
    '{source}: Standort {lat}, {lon} liegt {km} km außerhalb von {country} - vermutlich falsche Koordinaten.':
        '{source}: location {lat}, {lon} lies {km} km outside {country} - probably wrong coordinates.',
    'Falsch ist: [bitte ergänzen - welches Feld, und was ist richtig]': 'What is wrong: [please fill in - which field, and what is correct]',
    'cpgen hat dazu gemeldet:': 'cpgen reported:',
    'Die Hinweise von cpgen waren nur der Anlass, nachzusehen - ein Nachweis sind sie nicht. Selbst geprüft habe ich es so: [bitte ergänzen - z. B. eigene Verbindung über das Relais, Auskunft des Sysops, Webseite des Relaisbetreibers]':
        "cpgen's notes were only the reason to look - they are no proof. I checked it myself by: [please fill in - e.g. own contact via the repeater, information from the sysop, the repeater operator's website]",
    'Korrektur Relaisliste: {entry}': 'Repeater list correction: {entry}',
    'Hallo,': 'Hello,',
    'Vielen Dank und 73': 'Many thanks and 73',
    "beim Abgleich mehrerer Relaislisten mit cpgen habe ich mir das Relais {callsign} ({country}) angesehen. Die Quellen geben dazu Folgendes an:": "while comparing several repeater lists with cpgen I looked at the repeater {callsign} ({country}). The sources list the following for it:",
    "Ergebnis: {value}": "Result: {value}",
    "nicht geliefert von: {sources}": "not delivered by: {sources}",
    "\"Ergebnis\" ist das, was cpgen daraus macht (Mehrheit bzw. verlässlichste Quelle) - das muss nicht stimmen, auch die Mehrheit kann irren.": "\"Result\" is what cpgen makes of it (majority or most reliable source) - it need not be right, the majority can be wrong too.",
    "Einträge und Korrekturwege der Quellen:": "The sources' entries and correction routes:",
    "Korrektur per Mail an {address}": "correction by mail to {address}",
    "Korrektur: {url}": "correction: {url}",
    "Falls etwas davon nicht stimmt: bitte die Einträge über die Links oben korrigieren - oder mir die richtigen Daten schicken, dann korrigiere ich sie selbst.": "If any of this is wrong: please correct the entries via the links above - or send me the correct data and I will correct them myself.",
    "Relaisdaten {callsign}: Abgleich der Quellen": "Repeater data {callsign}: comparison of the sources",
    "Report per E-Mail": "Report by e-mail",
    "Eintrag": "Entry",
    "Keine Prüfsumme im Release für {name} - der Download wird nicht verwendet.": "No checksum in the release for {name} - the download is not used.",
    "Prüfsumme stimmt nicht für {name} - der Download wurde verworfen.": "Checksum mismatch for {name} - the download was discarded.",
    "Der Fehler kann auch bei RepeaterBook liegen - bitte prüfe den Eintrag dort auch.": "The error may also be at RepeaterBook - please check the entry there as well.",
    "Englisch": "English",
    "Öffnet einen Mail-Entwurf ohne Empfänger mit dem ganzen Report (alle Quellen, Konflikte, Korrekturlinks) - z. B. an den Relaisbetreiber, mit der Bitte um Korrektur oder um die richtigen Daten. RepeaterBook-Werte stehen nicht drin (Nutzungsbedingungen), nur der Link. Für eine HTML-Mail mit Tabelle und klickbaren Links liegt sie zusätzlich in der Zwischenablage: im Entwurf alles markieren und einfügen (Strg+A, Strg+V).": "Opens a mail draft without a recipient containing the whole report (all sources, conflicts, correction links) - e.g. to the repeater's operator, asking for a correction or for the correct data. RepeaterBook values are not included (terms of use), only the link. For an HTML mail with a table and clickable links it is also on the clipboard: select everything in the draft and paste (Ctrl+A, Ctrl+V).",
    '[Name, Rufzeichen]': '[Name, callsign]',
    'Gemeldet von {sources} ({count} von {total} Quellen mit Angabe zu diesem Feld).': 'Listed by {sources} ({count} of {total} sources giving this field).',
    '{sources} gilt für dieses Feld als verlässlichere Quelle.': '{sources} is the more reliable source for this field.',
    'Keine Quelle nennt die Eingabe; sie folgt eindeutig aus der Relaisablage des Bandplans.': "No source gives the input; it follows unambiguously from the band plan's repeater shift.",
    'Entspricht der Standard-Relaisablage des Bandplans ({shift} MHz).': "Matches the band plan's standard repeater shift ({shift} MHz).",
    'Von {sources} kürzlich online gesehen.': 'Seen online recently by {sources}.',
    'Ausfüllhilfe - {source}': 'Fill-in help - {source}',
    'Die Webseite der Quelle ist im Browser geöffnet. Dort diese Felder ändern; den Text unten in das Kommentar- oder Hinweisfeld kopieren und die eckigen Klammern ergänzen.': "The source's website is open in the browser. Change these fields there; copy the text below into the comment or notes field and fill in the square brackets.",
    'Feld im Formular': 'Form field',
    'Steht bei der Quelle': 'Listed at the source',
    'Eintragen': 'Enter',
    'Begründung': 'Reason',
    'Keine Abweichung zum Ergebnis gefunden - bitte im Kommentar beschreiben, was falsch ist.': 'No difference from the result found - please describe in the comment what is wrong.',
    'Text für das Kommentarfeld:': 'Text for the comment field:',
    'Text kopieren': 'Copy text',
    'RepeaterBook "Report Update": braucht ein kostenloses Konto, ein Admin prüft die Änderung.': 'RepeaterBook "Report Update": needs a free account, an admin reviews the change.',
    'repeatermap.de: beim passenden Eintrag "Korrigieren" wählen; nur zu ändernde Felder ausfüllen.': 'repeatermap.de: choose "Korrigieren" at the matching entry; fill in only the fields to change.',
    'Bemerkungen (kein eigenes Feld)': 'Bemerkungen (no field of its own)',
    'Daten korrigieren': 'Correct data',
    'Korrektur': 'Correction',
    'Kein Korrekturweg bekannt.': 'No correction route known.',
    'Öffnet einen Mail-Entwurf.': 'Opens an email draft.',
    'Öffnet einen Mail-Entwurf (englisch).': 'Opens an email draft (in English).',
    'BrandMeister-Geräteseite. Ändern kann nur der Sysop (SelfCare-Dashboard bzw. Konfiguration des Relais).': "BrandMeister device page. Only the sysop can change it (SelfCare dashboard or the repeater's configuration).",
    'radioid.net: Fehler über die Support-Seite melden. Selbst ändern kann nur der Inhaber der Relais-ID nach dem Anmelden (Menü Repeaters). Normalerweise prüft radioid.net die Lizenzurkunde des Relais - Fehler in den Frequenzen sind dort daher unwahrscheinlich.': "radioid.net: report errors on the support page. Only the owner of the repeater ID can change it themselves after logging in (Repeaters menu). radioid.net normally checks the repeater's licence document, so wrong frequencies there are unlikely.",
    'RepeaterBook-Eintrag; "Report Update" braucht ein kostenloses Konto, ein Admin prüft die Änderung.': 'RepeaterBook entry; "Report Update" needs a free account, an admin reviews the change.',
    'RepeaterBook-Kontaktformular.': 'RepeaterBook contact form.',
    'repeatermap.de-Formular "Änderung oder Ergänzung melden"; dort das Rufzeichen eingeben.': 'repeatermap.de form "Änderung oder Ergänzung melden"; enter the callsign there.',
    "Nur durch den Relaisbetreiber korrigierbar, in den FM-Funknetz-Einstellungen des Relais (Frequenz, Ton, Standort) - bitte den Sysop ansprechen.": "Only the repeater operator can correct this, in the repeater's FM-Funknetz settings (frequency, tone, location) - please contact the sysop.",
    "Nur Sysop:\nFM-Funknetz-Einstellungen": "Sysop only:\nFM-Funknetz settings",
    'SRAL-Stationsseite; Korrekturen an die dort genannten Sysops, sonst an automatic@sral.fi.': 'SRAL station page; corrections to the sysops named there, otherwise to automatic@sral.fi.',
    'ukrepeater.net-Eintrag; dort den zuständigen ETCC-Agent anschreiben oder "Report STATUS Change".': 'ukrepeater.net entry; contact the responsible ETCC agent there or use "Report STATUS Change".',
    'przemienniki.net-Korrekturformular.': 'przemienniki.net correction form.',
    'przemienniki.net-Eintrag (deutsche Seite); dort "Korrektur melden".': 'przemienniki.net entry (German page); use "Korrektur melden" there.',
    'przemienniki.net-Eintrag (englische Seite); dort "Report correction".': 'przemienniki.net entry (English page); use "Report correction" there.',
    'HearHam-Eintrag; Korrekturen als Kommentar (Anmeldung nötig).': 'HearHam entry; corrections as a comment (login required).',
    'ircDDB übernimmt die Daten aus der Gateway-Konfiguration des Sysops; eine Korrekturstelle gibt es nicht - bitte den Sysop ansprechen.': "ircDDB takes the data from the sysop's gateway configuration; there is no correction contact - please contact the sysop.",
    "DMR nur laut {dmr}; BrandMeister sieht das Relais auf dieser Frequenz nicht, {fm} sehen es online mit FM - als FM-Kanal übernommen, DMR weggelassen.": "DMR only per {dmr}; BrandMeister does not see the repeater on this frequency, {fm} see it online with FM - taken as an FM channel, DMR left out.",
    "Kartentyp:": "Map type:",
    "Straßenkarte (OpenStreetMap)": "Street map (OpenStreetMap)",
    "Topographisch (OpenTopoMap)": "Topographic (OpenTopoMap)",
    "Hell und schlicht (CARTO Positron)": "Light and plain (CARTO Positron)",
    "Satellit (Esri)": "Satellite (Esri)",
    "Gilt für alle Karten in cpgen und im PDF des Codeplugs. OpenStreetMap selbst bietet nur die Straßenkarte; topographisch, hell und Satellit kommen von OpenTopoMap, CARTO und Esri.": "Applies to every map in cpgen and to the codeplug's PDF. OpenStreetMap itself offers only the street map; topographic, light and satellite come from OpenTopoMap, CARTO and Esri.",
    "Keine Quelle kennt dieses Relais.": "No source knows this repeater.",
    "Konflikt in den Quellen:": "Conflict in the sources:",
    "ohne Farbe = kein Konflikt": "no color = no conflict",
    "Konflikt in den Quellen: {severity} - Klick zeigt die Quellen und den Konflikt.": "Conflict in the sources: {severity} - click shows the sources and the conflict.",
    "(geraten)": "(guessed)",
    "(Quelle: {value})": "(source: {value})",
    "(geraten, {source} ohne Eingabe)": "(guessed, {source} has no input)",
    'Frequenz (RX / TX)': 'Frequency (RX / TX)',
    'Beispiele:\n438.45 - RX oder TX 438.45 MHz kommt vor\n438.* - eine Frequenz im 438-MHz-Bereich\n145.6* / 145.0* - RX 145.6xxx und TX 145.0xxx\n* / 430.85* - TX 430.85 MHz': 'Examples:\n438.45 - RX or TX 438.45 MHz occurs\n438.* - a frequency in the 438 MHz range\n145.6* / 145.0* - RX 145.6xxx and TX 145.0xxx\n* / 430.85* - TX 430.85 MHz',
    'Beispiele:\nDMR - DMR ist dabei\nFM - FM ist dabei (trifft auch C4FM)\nC4FM* - beginnt mit C4FM\nF? - nur FM, sonst nichts\nDMR, F? - genau DMR und FM\n*D-Star* - D-Star ist dabei': 'Examples:\nDMR - DMR is included\nFM - FM is included (also matches C4FM)\nC4FM* - starts with C4FM\nF? - only FM, nothing else\nDMR, F? - exactly DMR and FM\n*D-Star* - D-Star is included',
    'Beispiele:\nauch bei - dieselbe Quelle listet das Rufzeichen noch auf anderer Frequenz\nrepeaterbook* - Warnung beginnt mit repeaterbook\n*439.* - eine 439-MHz-Frequenz kommt vor': 'Examples:\nauch bei - the same source also lists the callsign on another frequency\nrepeaterbook* - warning starts with repeaterbook\n*439.* - a 439 MHz frequency occurs',
    'Beispiele:\nDB0 - jedes Rufzeichen, das DB0 enthält\nDB0* - beginnt mit DB0\n*-2 - endet auf -2\nD?0A* - D, ein beliebiges Zeichen, 0A, dann beliebig': 'Examples:\nDB0 - any callsign containing DB0\nDB0* - starts with DB0\n*-2 - ends with -2\nD?0A* - D, any one character, 0A, then anything',
    'Beispiele:\nGerm - Germany\nAus* - beginnt mit Aus (Austria, Australia)\n*land - endet auf land (Poland, Switzerland, ...)': 'Examples:\nGerm - Germany\nAus* - starts with Aus (Austria, Australia)\n*land - ends with land (Poland, Switzerland, ...)',
    'Beispiele:\nHearHam - von HearHam gelistet\nHearHa? - nur HearHam allein (mit Platzhalter zählt die ganze Zelle)\n*RepeaterBook* - RepeaterBook ist unter den Quellen\nradioid*, repeatermap.de - genau radioid und repeatermap.de': 'Examples:\nHearHam - listed by HearHam\nHearHa? - HearHam alone (with a wildcard the whole cell counts)\n*RepeaterBook* - RepeaterBook is among the sources\nradioid*, repeatermap.de - exactly radioid and repeatermap.de',
    'Beispiele:\nFarbcode - Farbcode-Konflikte\nCTCSS - Ton-Konflikte\n*keine Mehrheit* - nur Konflikte ohne Mehrheit\nErfurt - Ortsname kommt vor\n*438.45* - Frequenz 438.45 kommt vor': 'Examples:\nFarbcode - color code conflicts\nCTCSS - tone conflicts\n*keine Mehrheit* - only conflicts without a majority\nErfurt - place name occurs\n*438.45* - frequency 438.45 occurs',
    'Ohne * oder ? genügt ein Teiltext (Groß-/Kleinschreibung egal). Mit Platzhaltern muss das Muster den ganzen Zelltext treffen: * = beliebig viele Zeichen, ? = genau ein Zeichen.': 'Without * or ? any part of the text matches (case-insensitive). With wildcards the pattern must match the whole cell: * = any number of characters, ? = exactly one character.',
    'Suchen…': 'Search…',
    'Ohne * oder ? genügt ein Teiltext (Groß-/Kleinschreibung egal). Mit Platzhaltern muss das Muster den ganzen Zelltext treffen: * = beliebig viele Zeichen, ? = genau ein Zeichen, z.B. DB0* oder *Erfurt*.': 'Without * or ? any part of the text matches (case-insensitive). With wildcards the pattern must match the whole cell: * = any number of characters, ? = exactly one character, e.g. DB0* or *Erfurt*.',
    'Weltweite DMR-Relaisliste von radioid.net, ergänzt um BrandMeister-Daten (Farbcode, Talkgroups, Online-Status).': 'Worldwide DMR repeater list from radioid.net, enriched with BrandMeister data (color code, talkgroups, online state).',
    'Große weltweite Relaisdatenbank (FM, DMR, D-Star, C4FM u.a.), Schwerpunkt Nordamerika; braucht ein App-Token.': 'Large worldwide repeater database (FM, DMR, D-Star, C4FM and more), focus on North America; needs an app token.',
    'Relaiskarte für Deutschland und Nachbarländer mit FM- und Digitalrelais; Token nur auf Anfrage.': 'Repeater map for Germany and neighbouring countries with FM and digital repeaters; token on request only.',
    'Offizielle Relaisliste des österreichischen Amateurfunkverbands (CC BY 4.0), für Relais in Österreich maßgeblich.': 'Official repeater list of the Austrian amateur radio association (CC BY 4.0), authoritative for Austria.',
    'Offizielle Relaisliste des Schweizer Amateurfunkverbands, für Relais in der Schweiz maßgeblich.': 'Official repeater list of the Swiss amateur radio association, authoritative for Switzerland.',
    'DARC-Relaisliste (DL3EL) über die DF6AX-Karte: FM-Relais in Deutschland mit Eingabefrequenz und CTCSS.': 'DARC repeater list (DL3EL) via the DF6AX map: FM repeaters in Germany with input frequency and CTCSS.',
    'Netzinformationen der DF6AX-Karte (BrandMeister, DMR+, FM-Funknetz); ergänzt nur bestehende Kanäle.': 'Network information from the DF6AX map (BrandMeister, DMR+, FM-Funknetz); only enriches existing channels.',
    'EchoLink-Knotenliste: ergänzt Netz, Online-Status und CTCSS-Ton bestehender Kanäle, erzeugt selbst keine.': 'EchoLink node list: adds network, online state and CTCSS tone to existing channels, creates none itself.',
    'FM-Funknetz-Dashboard: ergänzt Netz, Online-Status und CTCSS-Ton bestehender Kanäle, erzeugt selbst keine.': 'FM-Funknetz dashboard: adds network, online state and CTCSS tone to existing channels, creates none itself.',
    'Offizielle Relaisliste des finnischen Amateurfunkverbands SRAL; nur nichtkommerzielle Nutzung.': 'Official repeater list of the Finnish amateur radio association SRAL; non-commercial use only.',
    'Liste der lizenzierten Relais in Großbritannien (ETCC/RSGB).': 'List of licensed repeaters in the United Kingdom (ETCC/RSGB).',
    'Relaisliste für Polen und Nachbarländer, teils Kopien anderer Landeslisten.': 'Repeater list for Poland and neighbouring countries, partly copies of other national lists.',
    'Weltweite, offene Relaisliste von HearHam; nach den anderen Quellen gewertet.': 'Open worldwide repeater list from HearHam; ranked after the other sources.',
    'D-Star-Relais des ircDDB-Netzes weltweit (status.ircddb.net); kurz zuvor gehörter Verkehr zählt als online.': 'D-Star repeaters of the ircDDB network worldwide (status.ircddb.net); traffic heard shortly before counts as online.',
    'Weltweite Relaisdatenbank Open Repeater; braucht einen kostenlosen API-Key (30 Abfragen pro Tag).': 'Worldwide repeater database Open Repeater; needs a free API key (30 requests per day).',
    'API-Key': 'API key',
    'Beschreibung': 'Description',
    'Klicken öffnet die Webseite': 'Click to open website',
    'Quelle verwenden': 'Use this source',
    'nicht nötig': 'not needed',
    'Abgeschaltete Quellen werden weder für Codeplugs noch für den Quellenvergleich abgerufen. Quellen, die einen API-Key brauchen, werden ohne Key übersprungen. Ein neuer Key gilt erst nach dem Speichern der Konfiguration.': 'Disabled sources are fetched neither for codeplugs nor for the source comparison. Sources that need an API key are skipped without one. A new key takes effect only after saving the configuration.',
    "Kanal - alle Quellen": "Channel - all sources",
    "Kanal {callsign} - alle Quellen": "Channel {callsign} - all sources",
    "Konflikte und Warnungen:": "Conflicts and warnings:",
    'Wird ein Kanal in der Kanalliste (die Spalte "Ergebnis" zeigt ihn).': 'Becomes a channel in the channel list (shown in the "Ergebnis" column).',
    "Kein Kanal: die Quellen melden ihn mehrheitlich als QRT oder geplant.": "No channel: most sources report it as QRT or planned.",
    "Kein Kanal: nur Quellen kennen ihn, die bestehende Kanäle nur ergänzen.": "No channel: only sources that merely enrich existing channels know it.",
    "Ergebnis noch unbekannt - der Vergleich läuft noch.": "Result not known yet - the comparison is still running.",
    "Danach entscheiden noch die Codeplug-Einstellungen (Bänder, Modi, Netze, Zonen) und das Funkgerät, ob er im Codeplug landet.": "The codeplug settings (bands, modes, networks, zones) and the radio then still decide whether it ends up in the codeplug.",
    "Ergebnis": "Result",
    "RX MHz (Ausgabe)": "RX MHz (output)",
    "TX MHz (Eingabe)": "TX MHz (input)",
    "Modi": "Modes",
    "Netze": "Networks",
    "Farbcode": "Color code",
    "Online": "Online",
    "Koordinaten": "Coordinates",
    "Keine Konflikte.": "No conflicts.",
    "Verwaiste Codeplug-Ordner gefunden": "Orphaned codeplug folders found",
    "Diese bereits erzeugten Codeplug-Ordner gehören zu keinem Codeplug mehr in der "
    "aktuellen Konfiguration:\n\n{listing}\n\nLöschen?":
        "These already-generated codeplug folders no longer belong to any "
        "codeplug in the current configuration:\n\n{listing}\n\nDelete?",
    "Behalten": "Keep",
    "Löschen": "Delete",
    "Löschen fehlgeschlagen": "Delete failed",

    # --- Hytera CPS automation (HyteraActionsWidget) ---
    "Diese Aktion greift auf ein PARALLEL LAUFENDES Hytera CPS-Fenster zu (wird "
    "gestartet, falls es noch nicht läuft) und gleicht dort „Contact“, „Rx Group "
    "List“, „Digital Channel“, „Analog Channel“ und „Zone“ jeweils mit den hier generierten "
    "Daten ab: Contact wird komplett neu aufgebaut über CPS' eigenen Export/Import "
    "(alle Talkgroup-Kontakte mit „!“-Präfix, manuell konfigurierte Kontakte mit "
    "„%“-Präfix und kleingeschriebenem Rufzeichen - echte, vom Gerät selbst angelegte "
    "Kontakte bleiben unangetastet), bei den anderen drei werden bestehende Einträge "
    "zuerst überschrieben, überzählige am Ende gelöscht, fehlende neu angelegt - per "
    "simulierten Maus-/Tastatureingaben, wie eine Bedienperson. Vorher im CPS sichern/"
    "exportieren, falls der dortige Stand noch gebraucht wird. Wurde CPS gerade erst "
    "gestartet, muss darin zuerst ein Codeplug geöffnet oder vom Funkgerät gelesen "
    "werden, bevor diese Aktion erneut gestartet wird. Die gesamte Automatisierung "
    "einschließlich Zonen wurde ausführlich live gegen eine echte CPS-Instanz getestet. Bei Unsicherheit "
    "zuerst mit einem unwichtigen Test-Codeplug prüfen.":
        "This action accesses a PARALLEL RUNNING Hytera CPS window (started if not "
        "already running) and reconciles „Contact“, „Rx Group List“, "
        "„Digital Channel“, „Analog Channel“ and „Zone“ there "
        "with the data generated here: Contact is completely rebuilt via CPS's own "
        "Export/Import (all talkgroup contacts with a „!“ prefix, manually "
        "configured contacts with a „%“ prefix and lowercase callsign - real "
        "contacts created by the device itself stay untouched); for the other three, "
        "existing entries are overwritten first, extras deleted at the end, missing "
        "ones added - via simulated mouse/keyboard input, like an operator. Save/"
        "export in CPS first if its current state is still needed. If CPS was just "
        "started, a codeplug must first be opened in it or read from the radio "
        "before starting this action again. The entire automation, including "
        "zones, was extensively tested live against a real CPS instance. When in "
        "doubt, test with an unimportant test codeplug first.",
    "📥 Dateien in Hytera CPS importieren": "📥 Import Files into Hytera CPS",
    "Noch nicht ausgeführt. Hytera CPS muss bereits geöffnet und der passende "
    "Codeplug geladen sein.":
        "Not yet run. Hytera CPS must already be open with the matching codeplug loaded.",
    "Dies löscht ALLE bestehenden Kanäle im geöffneten Hytera CPS-Fenster (Digital "
    "Channel) unwiderruflich und legt danach die hier generierten neu an. Ist das "
    "geöffnete CPS-Fenster bereit (richtiges Gerät, keine ungesicherten wichtigen "
    "Änderungen)?":
        "This irrevocably deletes ALL existing channels in the open Hytera CPS "
        "window (Digital Channel) and then creates the ones generated here. Is the "
        "open CPS window ready (correct device, no unsaved important changes)?",
    "Läuft …": "Running …",
    "Kein Codeplug im CPS geladen": "No codeplug loaded in CPS",
    "Im geöffneten Hytera CPS-Fenster ist noch kein Codeplug geladen.\n\n"
    "1. Automatisch vom angeschlossenen Funkgerät lesen, oder\n"
    "2. Die Datei manuell im CPS-Fenster öffnen (z. B. „Open“) und danach unten "
    "bestätigen.":
        "No codeplug is loaded yet in the open Hytera CPS window.\n\n"
        "1. Read automatically from the connected radio, or\n"
        "2. Open the file manually in the CPS window (e.g. „Open“) and "
        "confirm below afterwards.",
    "1: Automatisch vom Funkgerät lesen": "1: Read automatically from radio",
    "2: Manuell geöffnet – weiter": "2: Manually opened – continue",
    "Fertig: {summary}": "Done: {summary}",
    "Fehler: {message}": "Error: {message}",
    "Fehler bei Hytera CPS-Automatisierung": "Error during Hytera CPS automation",

    # --- Codeplug viewer widget (CodeplugViewerWidget / _CHANNEL_TABLE_COLUMNS) ---
    "Karte": "Map",
    "Vorschau-Karte": "Preview map",
    "Geschätzter Standort": "Estimated location",
    "Log": "Log",
    "Listen-only": "Listen-only",
    "25kHz (wide_band)": "25kHz (wide_band)",
    "Modi (Relais)": "Modes (repeater)",
    "Netzwerke (Relais)": "Networks (repeater)",
    "Ort": "City",
    "Bundesland/Region": "State/region",
    "Locator": "Locator",
    "CTCSS TX": "CTCSS TX",
    "CTCSS RX": "CTCSS RX",
    "Hotspot": "Hotspot",
    "Notizen": "Notes",

    # --- Radio Horizon station/device/repeater settings (RadioStationSettingsWidget /
    # RadioHorizonDeviceSettingsEditor / RadioHorizonRepeaterSettingsEditor) ---
    "Sender + Kabel + Antenne": "Transmitter + cable + antenna",
    "Leistungsangabe:": "Power specification:",
    "Leistung:": "Power:",
    "Kabelverlust:": "Cable loss:",
    "Antennengewinn:": "Antenna gain:",
    "Abgeleitete Leistung:": "Derived power:",
    "Empfängerempfindlichkeit:": "Receiver sensitivity:",
    "Funkgerät": "Radio",
    "Hand 5 W / 0 dB / 40 cm": "Handheld 5 W / 0 dB / 40 cm",
    "Auto 20 W / 3 m RG58 / 1 m": "Mobile 20 W / 3 m RG58 / 1 m",
    "Fest 50 W / 10 m Low Loss / 6 dBi": "Fixed 50 W / 10 m Low Loss / 6 dBi",
    "Antennenhöhe über Grund:": "Antenna height above ground:",
    "Handfunkgerät": "Handheld radio",
    "Autofunkgerät": "Mobile radio",
    "Balkon": "Balcony",
    "Dach": "Roof",
    "Mast": "Mast",
    "Relais": "Repeater",
    "Worker:": "Workers:",
    "Codeplugs: %v/%m": "Codeplugs: %v/%m",
    "Status: {state}": "Status: {state}",
    "Anzahl paralleler Worker der Hintergrundberechnung (1 bis Anzahl logischer Kerne inkl. Hyperthreading; Standard: die Hälfte).": "Number of parallel background workers (1 to the number of logical cores incl. hyper-threading; default: half).",
    "Kandidatenplanung invalidieren": "Invalidate candidate planning",
    "{count} Kandidatenplanungs-Cache-Datei(en) gelöscht.": "{count} candidate planning cache file(s) deleted.",
    "Dämpfungswerte: {path_count} Datei(en), {path_mb:.1f} MB; Zugehörigkeiten: {membership_count} Datei(en), {membership_mb:.1f} MB; Kandidatenplanung: {plans_count} Datei(en), {plans_mb:.1f} MB": "Attenuation values: {path_count} file(s), {path_mb:.1f} MB; memberships: {membership_count} file(s), {membership_mb:.1f} MB; candidate planning: {plans_count} file(s), {plans_mb:.1f} MB",
    "<b>Wozu?</b> Für jede Zone (Geo-, DOK-, Distrikt-Zonen) wird berechnet, welche Relais außerhalb der Zone per Funkabdeckung erreichbar sind. Das ist die aufwendigste Rechnung in cpgen. Im Hintergrund wird sie für alle Codeplugs der geladenen Konfiguration vorab erledigt und zwischengespeichert - die Codeplug-Erzeugung, die Vorschau-Karten und die PDF-Dokumentation finden ihre Ergebnisse dann fertig im Cache, statt sie erst zu berechnen.<br><b>Wenn ausgeschaltet:</b> Nichts geht verloren und nichts wird falsch. Fehlende Ergebnisse werden beim Erzeugen eines Codeplugs oder Öffnen einer Karte live berechnet; das dauert dann beim ersten Mal entsprechend länger (bei großen Zonen Minuten). Bereits berechnete Ergebnisse bleiben erhalten. Die Berechnung startet nach dem Laden oder Speichern der Konfiguration neu.<br><b>Systemlast:</b> Rechenlast (bis zu so viele Prozessorkerne wie eingestellte Worker, mit niedriger Priorität; Vordergrundarbeit hat Vorrang), etwas Arbeitsspeicher, Schreibzugriffe auf das Cache-Verzeichnis und - beim ersten Mal - Netzwerkverkehr für Geländedaten (Copernicus DEM) sowie Relaisdaten.<br><b>Beeinflussen:</b> Weniger Worker (Feld oben; Standard: die Hälfte der logischen Kerne), vorübergehend pausieren (Pause-Knopf in der Werkzeugleiste) oder ganz abschalten. Der Fortschritt steht als Balken in der Werkzeugleiste, Details im Cache-Management.": "<b>Why?</b> For every zone (geo, DOK, district zones) cpgen works out which repeaters outside the zone are reachable by radio coverage - the most expensive calculation in cpgen. In the background this is done ahead of time for all codeplugs of the loaded configuration and cached, so codeplug generation, the preview maps and the PDF documentation find finished results instead of computing them first.<br><b>If switched off:</b> nothing is lost or wrong. Missing results are computed live when a codeplug is generated or a map is opened, which takes correspondingly longer the first time (minutes for large zones). Results already computed are kept. Calculation restarts after the configuration is loaded or saved.<br><b>System load:</b> CPU load (up to as many cores as the configured workers, at low priority; foreground work takes precedence), some memory, writes to the cache directory and - the first time - network traffic for terrain data (Copernicus DEM) and repeater data.<br><b>Adjusting:</b> fewer workers (field above; default: half of the logical cores), pause temporarily (Pause button in the toolbar) or switch it off completely. Progress is shown as a bar in the toolbar, details in Cache-Management.",
    "Gesamt-Systemlast (CPU): {load:.0f} %": "Total system load (CPU): {load:.0f} %",
    "Gesamt-Systemlast (CPU): …": "Total system load (CPU): …",
    "Gesamt-Systemlast (CPU)": "Total system load (CPU)",
    "Hintergrund ruht": "Background idle",
    "Hintergrund aus": "Background off",
    "Die Hintergrundberechnung ist ausgeschaltet. Fehlende Radiohorizont-Ergebnisse werden erst beim Erzeugen eines Codeplugs oder Öffnen einer Karte berechnet. Mit „Start“ oder der Checkbox „Hintergrundberechnung aktiv“ wieder einschalten.": "Background calculation is switched off. Missing Radio Horizon results are only computed when a codeplug is generated or a map is opened. Switch it back on with “Start” or the “Background calculation active” checkbox.",
    "Abdeckung fertig – Last Heard / RadioID …": "Coverage done – Last Heard / RadioID …",
    "Grau: Die Hintergrundberechnung ist pausiert. Der Balken zeigt den bisherigen Stand; mit „Start“ geht es weiter.": "Gray: the background calculation is paused. The bar shows progress so far; “Start” resumes it.",
    "Rot: Die Hintergrundberechnung wurde wegen eines Fehlers angehalten. Nach Behebung der Ursache mit „Start“ neu planen.": "Red: the background calculation was stopped by an error. After fixing the cause, re-plan with “Start”.",
    "⬇ Zum Ende springen": "⬇ Jump to end",
    "Das Log ist nach oben gescrollt und bleibt stehen. Neue Zeilen erscheinen unten. Springt ans Ende und folgt neuen Zeilen wieder automatisch (geschieht auch, wenn Sie selbst bis ganz nach unten scrollen).": "The log is scrolled up and stays where it is; new lines appear below. Jumps to the end and follows new lines again (this also happens when you scroll all the way down yourself).",
    "Hintergrund wartet": "Background waiting",
    "wartet auf Vordergrundarbeit": "waiting for foreground work",
    "Vordergrundarbeit (Codeplug-Erzeugung, Kartenberechnung, Radiohorizont-Werkzeug) läuft: Die Hintergrundberechnung ist so lange komplett angehalten, damit die Vordergrundarbeit den ganzen Rechner bekommt. Sie startet danach von selbst wieder.": "Foreground work (codeplug generation, map calculation, Radio Horizon tool) is running: the background calculation is completely stopped meanwhile so the foreground work gets the whole machine. It restarts by itself afterwards.",
    "Codeplug-Tabs werden vorbereitet: %v/%m": "Preparing codeplug tabs: %v/%m",
    "Die noch nicht angezeigten Codeplug-Tabs werden im Hintergrund vorbereitet, damit das Umschalten später sofort geht. Die Oberfläche reagiert dabei kurz verzögert.": "The codeplug tabs not shown yet are prepared in the background so switching later is instant. The interface responds with a short delay meanwhile.",
    "Codeplugs werden vorbereitet": "Preparing codeplugs",
    "Codeplug-Tabs werden vorbereitet …": "Preparing codeplug tabs …",
    "Danach lässt sich zwischen den Codeplugs ohne Wartezeit umschalten.": "Afterwards you can switch between codeplugs without waiting.",
    "Alle aufklappen": "Expand all",
    "Alle zuklappen": "Collapse all",
    "Scanliste": "Scan list",
    "DMR-Roaming + Scanliste": "DMR roaming + scan list",
    "GPS-Roaming + Scanliste": "GPS roaming + scan list",
    "DMR- + GPS-Roaming + Scanliste": "DMR + GPS roaming + scan list",
    "Erst per Klick als Zone auswählen, bevor DMR-/GPS-Roaming und Scanliste aktivierbar sind.": "First select it as a zone by clicking before DMR/GPS roaming and scan list can be enabled.",
    "Klick auf eine Zelle wählt das zugehörige DOK aus oder ab. Rechtsklick auf eine ausgewählte Zelle schaltet DMR-/GPS-Roaming und Scanliste um.": "Click a cell to select or deselect its DOK. Right-click a selected cell to toggle DMR/GPS roaming and scan list.",
    "Mehrere DOKs teilen sich dieses Gebiet:": "Several DOKs share this area:",
    "Gebiete der Ortsverbände werden berechnet …": "Computing the Ortsverband areas …",
    "Wozu?": "Why?",
    "Es gibt {count} weitere(s) Relais mit dem Rufzeichen {callsign} (andere Frequenz oder anderer Standort):": "There are {count} more repeater(s) with the callsign {callsign} (other frequency or other site):",
    "Details: {channel}": "Details: {channel}",
    "Öffnet die Detailseite dieses Relais in diesem Fenster.": "Opens this repeater's detail page in this window.",
    "Fieldday, Notfunkübung, Blackout oder ein echter Notfall: Haben alle Funkamateure Ihres Clubs diese Zone im Codeplug, können alle sofort über die programmierten Kanäle miteinander funken - niemand muss erst eine Frequenz suchen.": "Field day, emergency-communication exercise, blackout or a real emergency: when every radio amateur of your club has this zone in the codeplug, everybody can talk on the programmed channels at once - nobody has to look up a frequency first.",
    "Klick auf ein Gebiet wählt das zugehörige Distrikt aus oder ab. Rechtsklick auf ein ausgewähltes Gebiet schaltet DMR-/GPS-Roaming und Scanliste um.": "Click an area to select or deselect its district. Right-click a selected area to toggle DMR/GPS roaming and scan list.",
    "alle an": "all on",
    "alle aus": "all off",
    "Wird von diesem Gerät nicht unterstützt.": "Not supported by this device.",
    "DMR-Roamingzonen": "DMR roaming zones",
    "GPS-Roamingzonen": "GPS roaming zones",
    "{count} ausgewählt": "{count} selected",
    "{count} von max. {max}": "{count} of max. {max}",
    "Scanlisten ({model}): ": "Scan lists ({model}): ",
    "GPS-Roamingzonen ({model}): ": "GPS roaming zones ({model}): ",
    "{count} von max. {max} ausgewählt": "{count} of max. {max} selected",
    "Zonen-Einstellung": "Zone settings",
    "Inhalt": "Contents",
    "Einträge sind anklickbar": "Entries are clickable",
    "Aktuelle Berechnung": "Current calculation",
    "<b>Was das bewirkt:</b> Eine Zone enthält zunächst nur Relais innerhalb ihrer Grenze. Mit dieser Funktion kommen zusätzlich Relais von außerhalb hinzu, die von der Zone aus trotzdem gut erreichbar sind.<br><b>Wie gerechnet wird:</b> Die Zone wird in ein Raster aus H3-Sechsecken zerlegt. Für jedes Sechseck wird der Funkweg zum Relais aus Geländedaten (Copernicus-DEM) berechnet: Freiraumdämpfung, Erdkrümmung (4/3-Erdradius), Fresnel-Zone und Beugung an Bergkämmen (ITU-R P.526, Deygout) - getrennt für beide Richtungen (Uplink zum Relais, Downlink zum Funkgerät). Aus der Reserve über der Empfängerempfindlichkeit ergibt sich eine Qualität (20 dB Reserve = 100 %, 10 dB = 50 %).<br><b>Wie entschieden wird:</b> Ein Relais gilt als erreichbar, wenn mindestens ein Sechseck der Zone in beiden Richtungen die Mindestqualität erreicht. Zuerst werden große Sechsecke geprüft; reicht keines, werden deren kleinere Teilzellen einzeln nachgeprüft. Erreichbare Relais werden der Zone hinzugefügt. Die Kästchen bestimmen, für welche Zonenart das gilt.<br>Das Ergebnis ist eine Schätzung: Gebäude, Bewuchs, Wetter und Überreichweiten sind nicht berücksichtigt.": "<b>What this does:</b> A zone initially contains only repeaters inside its border. This feature additionally adds repeaters from outside that can still be reached well from the zone.<br><b>How it is calculated:</b> The zone is divided into a grid of H3 hexagons. For each hexagon the radio path to the repeater is calculated from terrain data (Copernicus DEM): free-space loss, earth curvature (4/3 earth radius), Fresnel zone and diffraction over ridges (ITU-R P.526, Deygout) - separately for both directions (uplink to the repeater, downlink to the radio). The margin above the receiver sensitivity gives a quality (20 dB margin = 100 %, 10 dB = 50 %).<br><b>How it is decided:</b> A repeater counts as reachable if at least one hexagon of the zone reaches the minimum quality in both directions. Large hexagons are checked first; if none is enough, their smaller sub-cells are checked one by one. Reachable repeaters are added to the zone. The check boxes select which kinds of zones this applies to.<br>The result is an estimate: buildings, vegetation, weather and ducting are not taken into account.",
    "Zurücksetzen auf Relais 15W ERP": "Reset to repeater 15W ERP",

    # --- Radio Horizon terrain profile chart (TerrainProfileWidget / _radiohorizon_map_html) ---
    "<b>FM-Skala (Linkreserve → Qualität):</b> ≤ 0 dB = 0 % keine Verbindung · "
    "&gt;0–&lt;5 dB = 1–24 % sehr unsicher/kaum verständlich · "
    "5–&lt;10 dB = 25–49 % schwach/stark verrauscht · "
    "10–&lt;15 dB = 50–74 % brauchbar/deutliches Rauschen · "
    "15–&lt;20 dB = 75–99 % gut/wenig Rauschen · "
    "≥ 20 dB = 100 % modelliert rauschfrei (5 Prozentpunkte je dB)<br>"
    "<b>Digitaler Grenzwert (DMR/C4FM/D-Star):</b> unter der jeweils konfigurierten "
    "Empfängerempfindlichkeit nicht nutzbar; hier Funkgerät {radio} und "
    "Relais {repeater}. Direkt am Grenzwert können Fading und Störungen "
    "trotz rechnerisch ausreichendem Pegel zu Aussetzern führen.":
        "<b>FM scale (link margin → quality):</b> ≤ 0 dB = 0 % no connection · "
        "&gt;0–&lt;5 dB = 1–24 % very unreliable/barely intelligible · "
        "5–&lt;10 dB = 25–49 % weak/heavily noisy · "
        "10–&lt;15 dB = 50–74 % usable/noticeable noise · "
        "15–&lt;20 dB = 75–99 % good/little noise · "
        "≥ 20 dB = 100 % modeled noise-free (5 percentage points per dB)<br>"
        "<b>Digital threshold (DMR/C4FM/D-Star):</b> unusable below the "
        "respectively configured receiver sensitivity; here radio {radio} and "
        "repeater {repeater}. Right at the threshold, fading and interference can "
        "still cause dropouts despite a computationally sufficient level.",
    "✗ Außerhalb des geometrischen Funkhorizonts ({horizon_km:.1f} km) – "
    "Entfernung {distance_km:.1f} km, keine Geländeberechnung.":
        "✗ Outside the geometric radio horizon ({horizon_km:.1f} km) – "
        "distance {distance_km:.1f} km, no terrain calculation.",
    "Geländeprofil erscheint nach der Berechnung.": "Terrain profile appears after calculation.",
    "{distance:.1f} km · Relais": "{distance:.1f} km · Repeater",
    "0 m N.N.": "0 m AMSL",
    "{low:.0f} m N.N.": "{low:.0f} m AMSL",
    "Sichtlinie {mark}": "Line of sight {mark}",
    "1. Fresnelzone ({percent:.0f} %)": "1st Fresnel zone ({percent:.0f} %)",
    "Gelände inkl. Erdkrümmung": "Terrain incl. Earth curvature",
    "RX {power:.1f} dBm · {quality:.0f} % · {margin:.1f} dB Reserve":
        "RX {power:.1f} dBm · {quality:.0f} % · {margin:.1f} dB margin",
    "Klick: Position des Funkgeräts": "Click: position of the radio",
    "Zonenrelais": "Zone repeaters",
    "unbearbeitet": "unprocessed",
    "innerhalb der Zone": "inside the zone",
    "außerhalb, erreichbar": "outside, reachable",
    "außerhalb, nicht erreichbar": "outside, unreachable",
    "Zonengrenze": "Zone boundary",
    "Maximalabstand": "Maximum distance",
    "Funkhorizont ohne Hindernisse": "Radio horizon without obstacles",
    "Globale Geräte-Standardwerte": "Global device defaults",
    "Relaislisten werden geladen …": "Loading repeater lists …",
    "Zonen werden nach dem Laden der Relais ermittelt …":
        "Zones are determined after the repeaters have loaded …",
    "Relais der Zone ermitteln": "Determine zone repeaters",
    "Funkgerät Breitengrad:": "Radio latitude:",
    "Funkgerät Längengrad:": "Radio longitude:",
    "Relaisliste wird geladen. Danach ein Relais wählen und die Funkgerätposition anklicken.":
        "Loading repeater list. Then pick a repeater and click the radio position.",
    "Funkgerät/Codeplug:": "Radio/codeplug:",
    "Bekanntes Relais:": "Known repeater:",
    "GEO-/DOK-/Distriktzone:": "GEO/DOK/district zone:",
    "Qt WebEngine ist nicht installiert; Koordinaten können manuell eingegeben werden.":
        "Qt WebEngine is not installed; coordinates can be entered manually.",
    "Keine Länder konfiguriert und keine bekannten Ländercaches vorhanden.":
        "No countries configured and no known country caches present.",
    "Funkgerät-\nparameter …\n{power:g} W · {height:g} m":
        "Radio\nparameters …\n{power:g} W · {height:g} m",
    "Relais-\nparameter …\n{power:g} W · {height:g} m":
        "Repeater\nparameters …\n{power:g} W · {height:g} m",
    "Funkgerät-Parameter": "Radio parameters",
    "Relais-Parameter": "Repeater parameters",
    "{count} bekannte Relais mit Koordinaten geladen. "
    "Relais wählen und die Funkgerätposition auf der Karte anklicken.":
        "{count} known repeaters with coordinates loaded. "
        "Pick a repeater and click the radio position on the map.",
    "Keine bekannten Relais mit Frequenz und Koordinaten gefunden.":
        "No known repeaters with frequency and coordinates found.",
    "Relaislisten konnten nicht geladen werden": "Repeater lists could not be loaded",
    "Relaislisten konnten nicht geladen werden: {message}":
        "Repeater lists could not be loaded: {message}",
    "Keine Relais für diese Zone ermittelt": "No repeaters determined for this zone",
    "Zonen werden ermittelt …": "Determining zones …",
    "Keine aktivierte GEO-, DOK- oder Distriktzone vorhanden":
        "No enabled GEO, DOK, or district zone present",
    "Zonen konnten nicht ermittelt werden": "Zones could not be determined",
    "Zonenkatalog fehlgeschlagen: {message}": "Zone catalog failed: {message}",
    "Zonenraster und Funkabdeckung werden berechnet. Das kann beim ersten Lauf "
    "wegen vieler Geländeprofile lange dauern …":
        "Zone grid and radio coverage are being calculated. This can take a long time on "
        "the first run due to many terrain profiles …",
    "Ergebnis: {total} Relais; {inside} innerhalb, "
    "{outside} außerhalb per Funkabdeckung. "
    "Dämpfungen: {cached} aus Cache, "
    "{calculated} neu berechnet, "
    "{assumed} nach Funkhorizont-Vorfilter "
    "als 0 %/200 dB angenommen.":
        "Result: {total} repeaters; {inside} inside, "
        "{outside} outside via radio coverage. "
        "Attenuations: {cached} from cache, "
        "{calculated} newly calculated, "
        "{assumed} assumed as 0 %/200 dB after the radio-horizon pre-filter.",
    "Cache-Hitrate: Relaiserreichbarkeit {reachability}; Dämpfungswerte {attenuation}.":
        "Cache hit rate: repeater reachability {reachability}; attenuation values {attenuation}.",
    "Zonenberechnung fehlgeschlagen: {message}": "Zone calculation failed: {message}",
    "Zuerst wird der geometrische Funkhorizont geprüft. Nur wenn die Entfernung "
    "innerhalb dieser Grenze liegt, wird das Geländeprofil aus Copernicus DEM geladen.":
        "The geometric radio horizon is checked first. Only if the distance is within "
        "this limit is the terrain profile loaded from Copernicus DEM.",
    "Berechnung fehlgeschlagen: {message}": "Calculation failed: {message}",
    "Hintergrundarbeit läuft": "Background work in progress",
    "Bitte warten, bis Relaislisten beziehungsweise Geländeprofil geladen sind.":
        "Please wait until the repeater lists or terrain profile have loaded.",
    "Expert-Modus (zeigt Codeplug-eigene Überschreibungen der globalen Einstellungen "
    "und macht sie bei der Codeplug-Generierung nutzbar)":
        "Expert mode (shows codeplug-specific overrides of the global settings "
        "and makes them usable during codeplug generation)",
    "Ausführliches Generierungsprotokoll": "Verbose generation log",
    "Detaillierte Zonen- und Rust-Meldungen. Fortschrittsbalken bleiben immer aktiv.":
        "Detailed zone and Rust messages. Progress bars always stay active.",
    "Aus: blendet auf Codeplug-Ebene alle Bereiche aus, in denen globale "
    "Einstellungen überschrieben werden können (inkl. deren Aktivieren-Checkbox), "
    "und die eigentliche Codeplug-Generierung baut jedes Codeplug so, als gäbe es "
    "diese Überschreibungen gar nicht - nur die globalen Einstellungen zählen dann. "
    "Bereits konfigurierte Überschreibungen bleiben dabei unverändert in der "
    "gespeicherten Konfiguration erhalten, sie werden nur nicht angezeigt und nicht "
    "verwendet, solange der Expert-Modus aus ist.":
        "Off: hides every codeplug-level area where global settings can be overridden "
        "(including their own enable checkbox), and codeplug generation itself builds "
        "every codeplug as if these overrides didn't exist at all - only the global "
        "settings count then. Already-configured overrides stay unchanged in the saved "
        "configuration; they're just not shown and not used while expert mode is off.",
    "Durchsuchen…": "Browse…",
    "Reset auf Standard": "Reset to default",
    "Setzt zurück auf {default} - denselben Wert, den eine neu angelegte Konfiguration verwendet.":
        "Resets to {default} - the same value a newly created configuration uses.",
    " Tage": " days",
    "🔒 Token hinterlegt (zum Ändern neues eingeben)": "🔒 Token stored (enter a new one to change it)",
    "🔒 Key hinterlegt (zum Ändern neuen eingeben)": "🔒 Key stored (enter a new one to change it)",
    "Ortsnamen in geo_zones/OV-Frequenzen": "place names in geo_zones/OV frequencies",
    "Quelle": "Source",
    "Status": "Status",
    "noch nicht geprüft": "not yet checked",
    "🔌 Zugänge prüfen": "🔌 Check connectivity",
    "Prüft live, ob jede Datenquelle mit den aktuellen Zugangsdaten erreichbar ist - "
    "eine kleine, gezielte Anfrage je Quelle, kein voller Datenabruf. Läuft nur auf "
    "Knopfdruck, nie automatisch.":
        "Live-checks whether every data source is reachable with the currently entered "
        "credentials - one small, targeted request per source, never a full data fetch. "
        "Only runs on an explicit click, never automatically.",
    "Überschreibt den Standard-User-Agent (\"{default}\") bei JEDER "
    "Anfrage an repeaterbook.com, repeatermap.de, radioid.net, geoapi.world und "
    "BrandMeister - nicht nur eine einzelne Quelle.":
        "Overrides the default User-Agent (\"{default}\") on EVERY "
        "request to repeaterbook.com, repeatermap.de, radioid.net, geoapi.world, and "
        "BrandMeister - not just a single source.",
    "Ein neu eingegebener Token/Key wird erst beim Speichern der Konfiguration übernommen "
    "(\"💾 Speichern\" neben dem Feld) - bis dahin zeigt \"🔒 ... hinterlegt\" weiterhin "
    "den zuletzt gespeicherten Stand.":
        "A newly entered token/key only takes effect once the configuration is saved "
        "(\"💾 Save\" next to the field) - until then, \"🔒 ... stored\" still shows the "
        "last saved state.",
    "Nachbar-DOK einer Zone (heller)": "Neighbour DOK of a zone (lighter)",
    "Auf diesem Gerät nicht verfügbar: {features}. Diese Schalter sind ausgegraut; bereits "
    "gesetzte Haken bleiben in der Konfiguration, wirken für dieses Gerät aber nicht.":
        "Not available on this device: {features}. These switches are greyed out; ticks already "
        "set stay in the configuration but have no effect for this device.",
    "Nachbar-DOKs einbeziehen": "Include neighbouring DOKs",
    "Die Zone kann zusätzlich die Gebiete der benachbarten Ortsverbände umfassen. "
    "Grad 1: alle Ortsverbände, deren Gebiet an Ihres grenzt oder ihm bis auf 1 km nahekommt (auf der Karte wie eine gemeinsame Ecke). Grad 2: auch deren "
    "Nachbarn, und so weiter. Das ergibt EINE größere Zone mit allen Relais dieser "
    "Gebiete - nicht für jeden Nachbarn eine eigene Zone. Warum? Jede Zone belegt "
    "einen Zonenplatz im Gerät, und jede Zone wiederholt die Relais, die sie mit den "
    "Nachbarzonen teilt. Viele einzelne Zonen passen deshalb oft nicht ins Gerät; "
    "eine gemeinsame Zone braucht nur einen Platz. Sie bleibt aber auf die "
    "Kanalzahl pro Zone begrenzt - wird sie zu groß, einen kleineren Grad wählen.":
        "The zone can also cover the areas of the neighbouring Ortsverbände. Degree 1: "
        "every Ortsverband whose area borders yours or comes within 1 km of it (on the map like a shared corner). Degree 2: their neighbours too, and so "
        "on. This makes ONE larger zone with all repeaters of these areas - not a zone of "
        "its own for every neighbour. Why? Every zone takes a zone slot in the radio, and "
        "every zone repeats the repeaters it shares with the neighbouring zones. Many single "
        "zones therefore often do not fit the radio; one joint zone needs only one slot. It "
        "is still limited to the channels per zone - if it gets too big, choose a smaller "
        "degree.",
    "Kommen hinzu ({count}): {doks}": "Added ({count}): {doks}",
    "Keine Nachbar-DOKs - die Zone ist nur das Gebiet von {dok}.":
        "No neighbouring DOKs - the zone is only the area of {dok}.",
    "Benachbarte DOKs einschließen, Grad:": "Include neighbouring DOKs, degree:",
    "Jede DOK-Zone umfasst zusätzlich die benachbarten DOKs bis zu diesem Grad: 1 = alle "
    "angrenzenden oder bis auf 1 km nahen OVs, 2 = auch deren Nachbarn, usw. Gilt für alle DOK-Zonen.":
        "Every DOK zone also takes in the neighbouring DOKs up to this degree: 1 = every "
        "bordering OV or one within 1 km, 2 = their neighbours too, and so on. Applies to all DOK zones.",
    "Speichert die gesamte Konfiguration einschließlich des neuen Tokens/Keys.":
        "Saves the whole configuration, including the new token/key.",
    "Token: auf repeaterbook.com registrieren, dann My Dashboard → API Access → "
    "API Apps & Tokens, App \"cpgen – amateur radio codeplug generator\". "
    "Ohne Token wird repeaterbook.com als Quelle übersprungen (keine Anfrage, kein "
    "Cache) - die anderen Quellen (BrandMeister, radioid.net, repeatermap.de) "
    "liefern weiterhin Daten.":
        "Token: register at repeaterbook.com, then My Dashboard → API Access → "
        "API Apps & Tokens, app \"cpgen – amateur radio codeplug generator\". "
        "Without a token, repeaterbook.com is skipped as a source (no request, no "
        "cache) - the other sources (BrandMeister, radioid.net, repeatermap.de) "
        "keep providing data.",
    "parallel zu repeaterbook.com, nur Deutschland": "parallel to repeaterbook.com, Germany only",
    "Token auf Anfrage über das Kontaktformular auf repeatermap.de - keine "
    "Selbstregistrierung. Ohne Token wird diese Quelle einfach übersprungen.":
        "Token on request via the contact form on repeatermap.de - no "
        "self-registration. Without a token, this source is simply skipped.",
    "Optional - radioid.net liefert auch ohne Token Ergebnisse (anonyme Anfrage). "
    "Ein Token erhöht nur das Anfragelimit.":
        "Optional - radioid.net also returns results without a token (anonymous "
        "request). A token only raises the request limit.",
    "Optional - geoapi.world liefert auch ohne Key Ergebnisse (anonyme Anfrage). "
    "Ein Key erhöht nur das Anfragelimit.":
        "Optional - geoapi.world also returns results without a key (anonymous "
        "request). A key only raises the request limit.",
    "Zugänge zu den Datenquellen": "Access to the data sources",
    "Repeater-Datenquellen": "Repeater data sources",
    "Abgeschaltete Quellen werden weder für Codeplugs noch für den Quellenvergleich "
    "abgerufen. Ohne Token übersprungene Quellen (RepeaterBook, repeatermap.de, "
    "Open Repeater) bleiben ohnehin ungenutzt.":
        "Disabled sources are fetched neither for codeplugs nor for the source comparison. "
        "Sources skipped for lack of a token (RepeaterBook, repeatermap.de, Open Repeater) "
        "stay unused anyway.",
    "Kostenloser API-Key nach Registrierung auf openrepeater.org (30 Anfragen pro Tag, "
    "cpgen fragt einmal pro Land und Cache-Alter). Ohne Key wird diese Quelle übersprungen.":
        "Free API key after registering on openrepeater.org (30 requests per day; cpgen asks "
        "once per country and cache age). Without a key this source is skipped.",
    "Repeater-Daten u.a. von:": "Repeater data from, among others:",
    "prüfe…": "checking…",
    "✓ erreichbar": "✓ reachable",
    "○ übersprungen": "○ skipped",
    "✗ nicht erreichbar": "✗ not reachable",
    "Cache-Verzeichnis wählen": "Select cache directory",
    "Codeplug-Ausgabeverzeichnis wählen": "Select codeplug output directory",
    "APRS-Symbol auswählen": "Select APRS symbol",
    "Suchen (z.B. \"Relais\", \"Auto\", \"/>\")…": 'Search (e.g. "repeater", "car", "/>")…',
    "Karte: tatsächlich generierte Kanäle": "Map: actually generated channels",
    "APRS\nSymbol\nauswählen": "Select\nAPRS\nsymbol",
    "Öffnet eine durchsuchbare Liste aller 188 APRS-Symbole (94 in der Standard- "
    "und 94 in der Alternativ-Tabelle) und übernimmt Tabelle und Code der Auswahl.":
        "Opens a searchable list of all 188 APRS symbols (94 in the primary and 94 in "
        "the alternate table) and takes over the table and code of the selection.",
    "Eigene APRS-Talkgroups (statt der globalen)": "Own APRS talkgroups (instead of the global ones)",
    "Eigene generische Geräte-Standardwerte (statt der globalen)":
        "Own generic device defaults (instead of the global ones)",
    "Eigene Radiohorizont-Funkgerätwerte (statt der globalen)":
        "Own Radio Horizon radio values (instead of the global ones)",
    "Eigene Radiohorizont-Relaiswerte (statt der globalen)":
        "Own Radio Horizon repeater values (instead of the global ones)",
    "Rufzeichen:": "Callsign:",
    "Gerätename:": "Device name:",
    "Hersteller:": "Manufacturer:",
    "Modell:": "Model:",
    "DMR-ID:": "DMR ID:",
    "Die SSID (-0 bis -15 hinter dem Rufzeichen) unterscheidet mehrere Stationen desselben Rufzeichens: Zwei Geräte, die gleichzeitig senden, brauchen verschiedene SSIDs, sonst vermischen APRS-Karten ihre Positionen. Die Liste folgt den Empfehlungen von Bob Bruninga, WB4APR, dem Erfinder von APRS („APRS SSID Recommendations“, aprs.org/aprs11/SSIDs.txt, Stand 6. Februar 2012). Sie sind nur ein Hinweis, keine Pflicht; das Kartensymbol kommt nicht von der SSID, sondern aus Symboltabelle und -code. Typisch: -7 Handfunkgerät, -9 Fahrzeug, -0 oder keine SSID für die feste Station; ein Einweg-Tracker ohne Nachrichtenempfang nimmt -12 statt -9.\n\nGilt nur für analoges APRS (2m, 144.800 MHz). Die SSID für digitales APRS über DMR/BrandMeister kommt nicht von hier, sondern aus der DMR-ID selbst.": "The SSID (-0 to -15 after the callsign) tells several stations of the same callsign apart: two radios transmitting at the same time need different SSIDs, or APRS maps mix up their positions. The list follows the recommendations of Bob Bruninga, WB4APR, the inventor of APRS (\"APRS SSID Recommendations\", aprs.org/aprs11/SSIDs.txt, as of 6 February 2012). They are a hint, not a rule; the map symbol does not come from the SSID but from the symbol table and code. Typical: -7 handheld, -9 vehicle, -0 or no SSID for the fixed station; a one-way tracker that cannot receive messages uses -12 instead of -9.\n\nOnly applies to analog APRS (2m, 144.800 MHz). The SSID for digital APRS over DMR/BrandMeister doesn't come from here but from the DMR ID itself.",
    "Analog-APRS-SSID:": "Analog APRS SSID:",
    "APRS-Symboltabelle:": "APRS symbol table:",
    "APRS-Symbolcode:": "APRS symbol code:",
    "Eigene Zonen-Einstellung (statt der globalen)": "Own zone settings (instead of the global ones)",
    "Eigene manuelle Kanäle (statt der globalen)": "Own manual channels (instead of the global ones)",
    "Eigene Kontaktliste (statt der globalen)": "Own contact list (instead of the global one)",
    "(globale Einstellung übernehmen)": "(use global setting)",
    "An": "On",
    "Aus": "Off",
    "Automatisch": "Automatic",
    "Ob jeder digitale Kanal seine \"Receive Group List\"/\"TG List\" auf die "
    "gepinnten Talkgroups setzt (globaler Schalter im \"Kontakte "
    "(global)\"-Tab) oder leer lässt (nur der Kanal-Kontakt selbst wird empfangen).":
        "Whether every digital channel sets its \"Receive Group List\"/\"TG List\" to the "
        "pinned talkgroups (global switch in the \"Contacts "
        "(global)\" tab) or leaves it empty (only the channel's own contact is received).",
    "Gepinnte Talkgroups als Receive Group List/TG List:":
        "Pinned talkgroups as Receive Group List/TG List:",
    "Eigene Talkgroup-Liste (statt der globalen)": "Own talkgroup list (instead of the global one)",
    "Geräte-Standardwerte": "Device defaults",
    "Kontakte": "Contacts",
    "Talkgroups": "Talkgroups",
    "APRS-Talkgroups": "APRS talkgroups",
    "Manuelle Kanäle": "Manual channels",
    "leer = globaler Wert / Hersteller-Default": "empty = global value / manufacturer default",
    "Default-Talkgroup (ID oder Name, überschreibt global):":
        "Default talkgroup (ID or name, overrides global):",
    "Codeplug-Einstellungen": "Codeplug settings",
    "wird bei radioid.net nachgeschlagen ...": "looking up at radioid.net ...",
    "keine DMR-ID zum Rufzeichen {callsign} bei radioid gefunden":
        "no DMR ID found for callsign {callsign} at radioid",
    "radioid.net hat für dieses Rufzeichen keine DMR-ID registriert. Eine eigene "
    "DMR-ID kann kostenlos unter https://radioid.net/register beantragt werden "
    "(Registrierung, danach i.d.R. innerhalb weniger Tage freigeschaltet).":
        "radioid.net has no DMR ID registered for this callsign. One's own "
        "DMR ID can be requested for free at https://radioid.net/register "
        "(registration, then usually activated within a few days).",
    "DMR-ID-Abfrage bei radioid.net fehlgeschlagen": "DMR ID lookup at radioid.net failed",
    "+ Neuer Codeplug": "+ New codeplug",
    "📲 Codeplug installieren…": "📲 Install codeplug…",
    "Talkgroups der Relais und gehörte Kontakte fehlen in dieser Zählung - sie kommen erst beim Erzeugen dazu.":
        "This count leaves out the repeaters' talkgroups and the heard contacts - they are added when generating.",
    "Nur diesen Codeplug erzeugen": "Generate only this codeplug",
    "Diesen Codeplug anschauen": "View this codeplug",
    "Codeplug klonen": "Clone codeplug",
    "Codeplug löschen": "Delete codeplug",
    "dieses Codeplug": "this codeplug",
    "Codeplug entfernen": "Remove codeplug",
    "Wirklich löschen? \"{name}\" wird aus der Konfiguration entfernt.":
        "Really delete? \"{name}\" will be removed from the configuration.",
    "Diese bereits erzeugten Dateien werden dabei ebenfalls gelöscht:\n{listing}":
        "These already-generated files will be deleted along with it:\n{listing}",
    "Max. Kanäle in einer Zone": "Max. channels in one zone",
    "Kontakte/TGs": "Contacts/TGs",
    "Roaming-Kanäle": "Roaming channels",
    "Max. Roaming-Kanäle je Zone": "Max. roaming channels per zone",
    "Scanlisten": "Scan lists",
    "Max. Kanäle je Scanliste": "Max. channels per scan list",
    "Keine gespeicherten Statistiken (bitte neu generieren)":
        "No saved statistics (please regenerate)",
    "Größte Zone: {name} mit {max} Kanälen. Kleinste: {min}. Ø {avg:.1f}.":
        "Largest zone: {name} with {max} channels. Smallest: {min}. Avg {avg:.1f}.",
    "Größte Roaming-Zone: {name} mit {count} Mitgliedern.":
        "Largest roaming zone: {name} with {count} members.",
    "Größte automatisch erkannte Scanliste - vorläufige Schätzung vor der "
    "Länder-Aufteilung, siehe cpgen._check_device_limits() für die "
    "endgültige Prüfung beim echten Erzeugen.":
        "Largest automatically detected scan list - a preliminary estimate before "
        "country splitting, see cpgen._check_device_limits() for the "
        "final check during actual generation.",
    "Allgemein": "General",
    "Zonen (global)": "Zones (global)",
    "Kontakte (global)": "Contacts (global)",
    "Talkgroups (global)": "Talkgroups (global)",
    "APRS-Talkgroups (global)": "APRS Talkgroups (global)",
    "Kanäle (Quellenvergleich)": "Channels (Source Comparison)",
    "Keine Datei geladen.": "No file loaded.",
    "Kein Codeplug gefunden": "No codeplug found",
    "Keine generierten CSV-Dateien unter {output_dir} gefunden.":
        "No generated CSV files found under {output_dir}.",
    '"{name}" wurde noch nicht generiert (kein Ordner unter {codeplug_dir}).':
        '"{name}" has not been generated yet (no folder under {codeplug_dir}).',
    "Automatisches Öffnen wird nur unter Windows unterstützt. Codeplug-Ordner: {output_dir}":
        "Automatic opening is only supported on Windows. Codeplug folder: {output_dir}",
    "Aktionen": "Actions",
    "💾 Speichern": "💾 Save",
    "Neue Konfiguration": "New Configuration",
    "Neue Konfiguration - Dateiname": "New Configuration - File Name",
    "&Konfiguration neu einlesen ({path})": "&Reload Configuration ({path})",
    "Ungespeicherte Änderungen": "Unsaved Changes",
    "Es gibt ungespeicherte Änderungen. Vor dem Beenden speichern?\n\n"
    "Der Unterschied zwischen gespeicherter und aktueller Konfiguration steht "
    "unter „Details anzeigen“.":
        "There are unsaved changes. Save before exiting?\n\n"
        "The difference between the saved and current configuration is shown "
        "under \"Show Details\".",
    "Speichern": "Save",
    "Verwerfen": "Discard",
    "Es gibt ungespeicherte Änderungen. Vor dem Generieren speichern?":
        "There are unsaved changes. Save before generating?",
    "Konfigurationsdatei öffnen": "Open configuration file",
    "Konfigurationsdatei speichern unter": "Save configuration file as",
    "Fehler beim Laden": "Error loading",
    "Geladen: {path}": "Loaded: {path}",
    "Neu (Datei existiert noch nicht): {path}": "New (file does not exist yet): {path}",
    "Unbekannte Konfigurationsbereiche": "Unknown configuration sections",
    "{path} enthält Bereiche, die dieser Editor nicht kennt:\n\n  {unknown_list}":
        "{path} contains sections this editor doesn't know:\n\n  {unknown_list}",
    "Beim Speichern würden sie sonst stillschweigend verloren gehen. Vor dem "
    "Entfernen wird die Originaldatei gesichert unter:\n\n  {backup_path}":
        "Otherwise they would be silently lost when saving. Before removing them, "
        "the original file is backed up to:\n\n  {backup_path}",
    "Entfernen und fortfahren": "Remove and continue",
    "Abbrechen (Programm beenden)": "Cancel (exit program)",
    "Codeplug {label!r} hat keine Länder - weder in seiner eigenen "
    "Zonen-Überschreibung noch global.":
        "Codeplug {label!r} has no countries - neither in its own "
        "zones override nor globally.",
    "Keine Länder konfiguriert": "No countries configured",
    "Jede Zonen-Definition (global oder je Codeplug) braucht mindestens ein Land "
    "- ohne das wird beim Erzeugen gar nichts generiert:\n\n{errors}":
        "Every zone definition (global or per codeplug) needs at least one country "
        "- without one, nothing at all gets generated:\n\n{errors}",
    "Fehler beim Speichern": "Error saving",
    "Gespeichert: {path} (vorherige Version als .bak gesichert)":
        "Saved: {path} (previous version backed up as .bak)",
    "Es gibt ungespeicherte Änderungen - beim erneuten Einlesen gehen sie verloren.":
        "There are unsaved changes - they will be lost when reloading.",
    "Neu einlesen": "Reload",
    "Über cpgen Radio": "About cpgen Radio",
    "Lizenziert unter der GNU General Public License v3 (GPLv3) - siehe die "
    "LICENSE-Datei im Repository.":
        "Licensed under the GNU General Public License v3 (GPLv3) - see the "
        "LICENSE file in the repository.",
    "Fehler oder Feature-Wünsche bitte als Issue im GitHub-Repository melden.":
        "Please report bugs or feature requests as an issue in the GitHub repository.",
    "Es gibt ungespeicherte Änderungen. Vor dem Öffnen speichern?":
        "There are unsaved changes. Save before opening?",
    "Neue Standardkonfiguration für {callsign} angelegt - noch nicht gespeichert "
    "(Speichern fragt zuerst nach einem Dateinamen, Vorschlag: {suggested_path}).":
        "New default configuration created for {callsign} - not yet saved "
        "(Save will first ask for a filename, suggestion: {suggested_path}).",

    # --- Geo-zones: final_country_split (GeoZoneDialog) - added/updated alongside the
    # final_country_split feature itself, closing the gap audit_i18n.py found afterward ---
    "Teilt diese Route zuerst nach Ländern auf, bevor - falls ein Land-Anteil "
    "immer noch zu groß ist - weiter zerlegt wird (statt wie sonst erst nach "
    "Größe zu splitten und danach nach Land). Nur bei Modus \"waypoints\". "
    "Die abschließende Ländertrennung aller Geo-Zonen (siehe unten) wird dadurch "
    "nicht ein- oder ausgeschaltet.":
        "Splits this route by country first, before further subdividing - if a "
        "country's own share is still too large - instead of splitting by size "
        "first and by country afterward as usual. Only for \"waypoints\" mode. "
        "This does not enable or disable the final country split of all "
        "geo-zones (see below).",
    "Zone bei mehreren abgedeckten Ländern in je eine Zone pro Land aufteilen":
        "Split the zone into one zone per country when it covers several countries",
    "Standardmäßig aus: Eine Zone, deren Relais mehrere Länder abdecken, bleibt "
    "eine einzige, gemeinsame Zone über alle abgedeckten Länder hinweg - "
    "einzelne Relais, deren Sendefrequenz (Empfangsfrequenz des Relais) nicht "
    "in jedem abgedeckten Land erlaubt ist, werden stattdessen anhand der "
    "CEPT-Frequenzliste aus der Zonen-Auswahl entfernt (mit Warnung im "
    "Generierungs-Log). Aktiviert: Die Zone wird stattdessen in je eine Zone "
    "pro Land aufgeteilt (z. B. \"+ALPEN DL\"/\"+ALPEN OE\"); jede wird nur nach "
    "den Regeln ihres eigenen Landes geprüft und verliert so keine Kanäle wegen des "
    "Nachbarlandes. Betrifft nur diese Zone selbst - abgeleitete Roaming- und Scanlisten "
    "trennt cpgen nur dann nach Ländern, wenn eine Sendefrequenz nicht in allen erlaubt ist.":
        "Off by default: a zone whose repeaters cover several countries stays "
        "one single, combined zone across every country it covers - individual "
        "repeaters whose transmit frequency (the repeater's own receive "
        "frequency) isn't permitted in every covered country are instead "
        "excluded from the zone's selection based on the CEPT frequency list "
        "(with a warning in the generation log). Enabled: the zone is instead "
        "split into one zone per country (e.g. \"+ALPINE DL\"/\"+ALPINE OE\"); each "
        "is checked against its own country's rules only, so it loses no channels "
        "because of the neighbouring country. Only affects this zone itself - derived "
        "roaming and scan lists are split by country only where a transmit frequency "
        "isn't permitted in all of them.",
    "Grau, weil diese Option nur die Reihenfolge bei Wegpunkt-Routen steuert. "
    "Ob eine Zone mit Relais aus mehreren Ländern abschließend pro Land "
    "getrennt wird, steuert stattdessen die Option \"Automatisch nach Ländern "
    "aufteilen\" unten.":
        "Grayed out because this option only controls the ordering for "
        "waypoint routes. Whether a zone with repeaters from several countries "
        "is finally split by country is instead controlled by the \"Split "
        "automatically by country\" option below.",
    "Ob Geo-Zonen mit Relais aus mehreren Ländern abschließend pro Land "
    "getrennt werden, steuert die Option \"Automatisch nach Ländern aufteilen\" "
    "unten. Diese Option verschiebt bei Routen nur die Reihenfolge dieser "
    "Trennung vor den Größen-Split.":
        "Whether geo-zones with repeaters from several countries are finally "
        "split by country is controlled by the \"Split automatically by "
        "country\" option below. For routes, this option only moves that "
        "split before the capacity split.",

    # --- Scan-list activation labels (RoamingZonesEditor) ---
    "Geo-Zonen: Scanlist aktivieren": "Geo-zones: enable scan list",
    "DOK-Zonen: Scanlist aktivieren": "DOK zones: enable scan list",
    "Distrikt-Zonen: Scanlist aktivieren": "Distrikt zones: enable scan list",

    # --- PDF documentation actions (CodeplugActionsWidget / Codeplugs tab context menu) ---
    "PDF-Dokumentation anzeigen": "Show PDF documentation",
    "📄 PDF-Dokumentation anzeigen": "📄 Show PDF documentation",
    "Übersichtskarte, Detailkarten und vollständige Zonen-/Listen-Tabellen aus diesem Lauf.":
        "Overview map, detail maps and complete zone/list tables from this run.",
    "Dieser Codeplug hat noch keine PDF-Dokumentation. Bitte (neu) erzeugen.":
        "This codeplug has no PDF documentation yet. Please (re)generate it.",
    "Keine PDF-Dokumentation vorhanden": "No PDF documentation available",
    "\"{name}\" hat noch keine PDF-Dokumentation. Bitte den Codeplug (neu) erzeugen.":
        "\"{name}\" has no PDF documentation yet. Please (re)generate the codeplug.",
    "Für die Kanal-Berechnung werden Länder benötigt - bitte zuerst in der "
    "Länder-Positivliste mindestens ein Land aktivieren.":
        "Countries are needed for the channel calculation - please first "
        "activate at least one country in the countries allowlist.",

    # --- codeplug_pdf.py (PDF documentation generator - localized like the rest of the UI,
    # using the same i18n.tr(); a plain, Qt-independent module, so this also works from
    # cpgen.py's CLI path, just without ever switching away from the "de" default there) ---
    "Übersicht - alle Relais und Zonen": "Overview - all repeaters and zones",
    "Tabellen aller Zonen und Listen": "Tables of all zones and lists",
    "Kanäle ohne Kartendarstellung": "Channels without map display",
    "Keine PDF-Daten vorhanden. Codeplug bitte neu erzeugen.":
        "No PDF data available. Please regenerate the codeplug.",
    "R = Mitglied einer Roaming-Liste, S = Mitglied einer Scanliste":
        "R = member of a roaming list, S = member of a scan list",
    "Leerseite für doppelseitigen Druck": "Blank page for duplex printing",
    "Netz": "Network",
    "Enthaltene Kanäle": "Included channels",
    "Keine Geokoordinaten": "No geo-coordinates",
    "Kanal": "Channel",
    "Rufzeichen: {callsign}  |  DMR-ID: {radio_id}": "Callsign: {callsign}  |  DMR ID: {radio_id}",
    "Seite {number}": "Page {number}",
    "Keine": "None",
    "{title} (Fortsetzung)": "{title} (continued)",
    "Mode": "Mode",

    # --- Radio Horizon dialog (RadioHorizonDialog and friends) ---
    "Klicken, um Punkt in der Karte zu zeigen": "Click to show point on the map",
    "🔍 Ausgangszone": "🔍 Origin zone",
    "Zoomt auf die geografische Ausdehnung der Ausgangszone(n) (Geo-/OV-/"
    "Distrikt-Zone) - ohne eine daraus abgeleitete Roaming-/GPS-Roaming-Zone, "
    "deren eigener Umriss nicht die Zone selbst, sondern die Abdeckung ihrer "
    "Mitglieds-Relais zeigt.":
        "Zooms to the geographic extent of the origin zone(s) (geo-/OV-/"
        "Distrikt zone) - not a roaming/GPS-roaming zone derived from it, "
        "whose own outline shows the coverage of its member repeaters rather "
        "than the zone itself.",
    "🔍 Alle Relais": "🔍 All repeaters",
    "Zoomt auf alle aktuell auf der Karte gezeigten Relais.":
        "Zooms to all repeaters currently shown on the map.",
    "🔍 Kanäle im Codeplug": "🔍 Channels in the codeplug",
    "Zoomt nur auf die Relais, die tatsächlich als Kanal im Codeplug gelandet "
    "sind - anders als \"Alle Relais\" nie auf die grau gezeigten, nicht "
    "übernommenen Relais.":
        "Zooms only to the repeaters that actually ended up as a channel in "
        "the codeplug - unlike \"All repeaters\", never to the gray, "
        "not-included repeaters.",
    "2. Fresnelzone": "2nd Fresnel zone",
    "Beugungspunkt": "Diffraction point",
    "(folgen der echten Zonenform, kein Kreis - außer bei einer reinen Kreis-Geo-Zone)":
        "(follow the real zone shape, not a circle - except for a purely "
        "circular geo-zone)",
    "Bitte warten, Berechnung läuft …": "Please wait, calculation in progress …",
    "Erreichbare Relais:": "Reachable repeaters:",
    "Abbruch angefordert - der aktuell laufende Kandidat wird noch zu Ende "
    "berechnet. Bei erneuter Auswahl wird neu berechnet.":
        "Cancellation requested - the candidate currently running will still "
        "finish calculating. Selecting again will recalculate.",
    "DEBUG: detaillierte Zonen-/Rust-Meldungen (frühere \"Ausführliches "
    "Generierungsprotokoll\"-Option). INFO: normale Fortschrittsmeldungen. "
    "WARNING: nur Probleme, die die Generierung nicht verhindern. ERROR: nur "
    "Meldungen, die die Codeplug-Erzeugung tatsächlich verhindern. "
    "Fortschrittsbalken bleiben in jeder Stufe aktiv.":
        "DEBUG: detailed zone/Rust messages (the former \"Verbose generation "
        "log\" option). INFO: normal progress messages. WARNING: only "
        "problems that don't prevent generation. ERROR: only messages that "
        "actually prevent codeplug generation. Progress bars stay active at "
        "every level.",
    "Log-Level:": "Log level:",
    "Zwischenergebnisse im Arbeitsspeicher:": "Interim results in memory:",
    "belegt: {size} MB": "in use: {size} MB",
    "Automatisch: cpgen behält fertige Zwischenergebnisse im Arbeitsspeicher, damit "
    "weitere Zonen und Codeplugs schneller fertig sind. Wie viel, richtet sich nach dem "
    "eingebauten Speicher, höchstens ein Viertel des gerade freien. Wird der Speicher "
    "knapp oder rechnet cpgen 15 Minuten lang nichts, gibt es ihn wieder frei. "
    "Aus: nichts behalten. Das Ergebnis ist in beiden Fällen dasselbe.":
        "Automatic: cpgen keeps finished interim results in memory, so that further zones and "
        "codeplugs are done faster. How much depends on the installed memory, at most a quarter "
        "of what is free right now. When memory runs low, or cpgen has computed nothing for 15 "
        "minutes, it is given back. Off: keep nothing. The result is the same either way.",
    "Token löschen": "Delete token",
    "Gespeicherten Token/Key wirklich löschen?": "Really delete the saved token/key?",
    "Dateien in Hytera CPS importieren": "Import files into Hytera CPS",
    "--- Abgebrochen (Fenster geschlossen) ---": "--- Cancelled (window closed) ---",
    "Relais-Bereich": "Repeater range",
    "Fläche: {area:.0f} km²": "Area: {area:.0f} km²",
    "Relaisseitige Standardannahmen für die Reichweitenberechnung. Die Werte "
    "des Funkgeräts stehen unter Geräte-Standardwerte und sind pro Codeplug "
    "überschreibbar. ERP/EIRP können direkt angegeben werden; bei Komponenten "
    "gilt Sendeleistung minus Kabelverlust plus Antennengewinn. Die "
    "Preset-Kabelverluste sind Näherungen für 430 MHz.":
        "Repeater-side default assumptions for the range calculation. The "
        "radio's own values are under Device Defaults and can be overridden "
        "per codeplug. ERP/EIRP can be entered directly; for components, "
        "transmit power minus cable loss plus antenna gain applies. The "
        "preset cable losses are approximations for 430 MHz.",
    "Beugung: {method}": "Diffraction: {method}",
    "Sechsecke (FM-Qualität)": "Hexagons (FM quality)",
    "erreichbar": "reachable",
    "unerreichbar": "unreachable",
    "🔍 Zone": "🔍 Zone",
    "🔍 Relais + Zone": "🔍 Repeater + zone",
    "🔍 Erreichbare Relais": "🔍 Reachable repeaters",
    "🔍 Funkgerät + Relais": "🔍 Radio + repeater",
    "Abdeckung:": "Coverage:",
    "Sechseck-Raster fehlgeschlagen: {message}": "Hexagon grid failed: {message}",
    "Auflösung {r} (Standard) - ca. {count} Sechsecke":
        "Resolution {r} (default) - approx. {count} hexagons",
    "Auflösung {r} - ca. {count} Sechsecke ({percent:+d} % ggü. Standard)":
        "Resolution {r} - approx. {count} hexagons ({percent:+d}% vs. default)",
    " · bezogen auf Zonenfläche: ca. {count} Sechsecke":
        " · relative to zone area: approx. {count} hexagons",

    # --- New Codeplug Wizard (NewCodeplugWizard and its pages) ---
    "Grunddaten für den Codeplug - weitere Einstellungen verwenden sinnvolle "
    "Standardwerte und lassen sich danach jederzeit anpassen.":
        "Basic data for the codeplug - further settings use sensible defaults "
        "and can be adjusted at any time afterward.",
    "Einsatz:": "Used as:",
    "Mobil- oder Handfunkgerät": "Mobile or handheld radio",
    "Feststation (immer am selben Ort)": "Fixed station (always at the same place)",
    "Feststation": "Fixed station",
    "Standort der Feststation": "Location of the fixed station",
    "Koordinaten eintippen oder den Ort auf der Karte anklicken.":
        "Type the coordinates or click the place on the map.",
    "z. B. 49.4521, 11.0767 oder JN59NK": "e.g. 49.4521, 11.0767 or JN59NK",
    "Koordinaten oder Locator:": "Coordinates or locator:",
    "Nicht erkannt. Breite und Länge in Grad oder ein Locator mit 6 Zeichen.":
        "Not recognized. Latitude and longitude in degrees, or a 6-character locator.",
    "Der Codeplug bekommt eine Geo-Zone „{zone}“ um diesen Punkt. Hinein kommen die nächstgelegenen "
    "Relais, das nächste zuerst, bis die Zone voll ist ({model}: {count} Kanäle je Zone).":
        "The codeplug gets a geo zone \"{zone}\" around this point. It takes the nearest repeaters, "
        "nearest first, until the zone is full ({model}: {count} channels per zone).",
    "Alle Codeplugs dieser Konfiguration nutzen dieselben Zonen: Auch die anderen bekommen diese "
    "Zone. Eine Zone nur für diesen Codeplug geht im Expert-Modus.":
        "All codeplugs of this configuration use the same zones: the others get this zone too. "
        "A zone for this codeplug only needs expert mode.",
    "Feststation: Zone füllen, bis das Gerät voll ist": "Fixed station: fill the zone up to the radio's limit",
    "Für ein Funkgerät, das immer an diesem einen Punkt steht: Die nächstgelegenen Relais kommen "
    "in die Zone, bis sie die Kanalzahl pro Zone des Geräts erreicht, das nächste zuerst. Der "
    "Radius ist nur noch die äußerste Grenze. Relais von außerhalb ergänzt cpgen hier nicht.":
        "For a radio that always stays at this one point: the nearest repeaters go into the zone "
        "until it reaches the radio's channels per zone, nearest first. The radius is only the "
        "outermost limit. cpgen adds no repeaters from outside here.",
    "Zone mit den nächsten Relais füllen, bis das Gerät voll ist (nur bei genau einem Punkt)":
        "Fill the zone with the nearest repeaters up to the radio's limit (only with exactly one point)",
    "Feststation '{name}': Zone voll mit den nächsten {count} Kanälen, bis {km} km Entfernung.":
        "Fixed station '{name}': zone full with the nearest {count} channels, up to {km} km away.",
    "Heimat-DOK": "Home Ortsverband",
    "Optional: Dein DARC-Ortsverband bekommt dann automatisch eine eigene Zone mit "
    "seiner OV-Frequenz, falls vorhanden.":
        "Optional: your DARC Ortsverband then automatically gets its own zone with its "
        "round-table frequency, if it has one.",
    "Kein DOK / nicht in Deutschland": "No Ortsverband / not in Germany",
    "Heimat-DOK:": "Home Ortsverband:",
    "Was passiert?": "What happens?",
    "Neuer Codeplug": "New Codeplug",
    "Klicken: alle Quellen, Daten korrigieren": "Click: all sources, correct data",
    "Alle Quellen": "All sources",
    "Alle Quellen / Daten korrigieren…": "All sources / correct data…",
    "Rechtsklick auf einen Kanal: zeigt das Relais bei allen Quellen. Ist dort etwas "
    "falsch (z. B. der Standort), meldest du es mit „Daten korrigieren“ der Quelle.":
        "Right-click a channel: shows the repeater at every source. If something there is "
        "wrong (e.g. the location), report it to the source with \"Correct data\".",
    "Hohe CPU-Last ist normal - cpgen berechnet im Hintergrund die Funkreichweite vor.": "High CPU load is normal - cpgen is precomputing radio coverage in the background.",
    "Alle DOKs vorberechnen": "Precompute all DOKs",
    "ohne Länderzonen, nur Relais aus GEO-/DOK-/Distrikt-Zonen: {countries}":
        "no country zones, only repeaters of geo/DOK/Distrikt zones: {countries}",
    "ganz weggelassen: {countries}": "left out entirely: {countries}",
    "Wirkt hier ohnehin: Der Kanal- oder Zonenspeicher dieses Geräts reicht nicht für ganze Länder "
    "(letzte Berechnung) - {details}.":
        "Applies here anyway: this radio's channel or zone memory cannot hold whole countries "
        "(last calculation) - {details}.",
    "Kanäle je Zone:": "Channels per zone:",
    "Zonen (Kanäle):": "Zones (channels):",
    "Mitglieder je Roaming-Zone:": "Members per roaming zone:",
    "Scanlisten (Kanäle):": "Scan lists (channels):",
    "Kanäle je Scanliste:": "Channels per scan list:",
    "Nur Codeplug-Zonen vorberechnen": "Precompute codeplug zones only",
    "Alle DOKs": "All DOKs",
    "Alle DOKs: berechnet jede OV-Zelle vor und ergänzt die mitgelieferte Liste um Relais "
    "aus Quellen mit eigenem API-Schlüssel (RepeaterBook, repeatermap.de). Danach kommen "
    "DOK-Zonen jeder Nachbarschaftstiefe aus dem Cache. Der erste Lauf lastet die CPU "
    "lange aus - Geduld.\nNur Codeplug-Zonen: berechnet nur die Zonen der vorhandenen "
    "Codeplugs.":
        "All DOKs: precomputes every OV cell and adds repeaters from sources with your own "
        "API key (RepeaterBook, repeatermap.de) to the shipped list. DOK zones of any "
        "neighbour degree then come from the cache. The first run keeps the CPU busy for a "
        "long time - be patient.\nCodeplug zones only: computes only the zones of the "
        "existing codeplugs.",
    "cpgen berechnet im Hintergrund vorab, welche Relais von jeder Zone aus erreichbar "
    "sind. Dafür nutzt es die Hälfte der Prozessorkerne mit niedriger Priorität - der "
    "Lüfter kann anlaufen, das ist normal. Erzeugen und Karten gehen danach schneller.":
        "cpgen works out in the background which repeaters can be reached from each zone. "
        "It uses half the processor cores at low priority - the fan may spin up, this is "
        "normal. Generating and maps are faster afterward.",
    "🧭 Neuer-Codeplug-Assistent": "🧭 New Codeplug Wizard",
    # --- Completed in the i18n audit (2026-12-22): progress rows, map legends, geo-zone
    # table, VR-N76 Bluetooth, cache management, source names, comparison conflicts
    # (repeaters.py i18n.message() templates) ---
    'Kein Cache vorhanden für: {countries} - nichts zu invalidieren.':
        'No cache for: {countries} - nothing to invalidate.',
    'Kein API-Token für {source} konfiguriert - Invalidieren/Aktualisieren ist ohne Token nicht möglich.':
        'No API token configured for {source} - invalidating/refreshing is not possible without a token.',
    '{source} hat aktuell keinen Cache zu invalidieren.':
        '{source} currently has no cache to invalidate.',
    '[{label}] Kanal-Generierung fehlgeschlagen.':
        '[{label}] Channel generation failed.',
    'Zoneninhalt: Relais- und Anruf/OV-Frequenzen':
        'Zone content: repeater and calling/OV frequencies',
    '{callsign}: {missing} von {total} Sechsecken noch nicht berechnet - starte Rust-Prewarm ...':
        '{callsign}: {missing} of {total} hexagons not calculated yet - starting Rust prewarm ...',
    '{callsign}: {missing} Sechsecke bleiben ohne Ergebnis (kein Rust-Prewarm verfügbar oder Berechnung fehlgeschlagen).':
        '{callsign}: {missing} hexagons remain without a result (no Rust prewarm available or calculation failed).',
    'Zone':
        'Zone',
    ' · Zone {name!r}: {area:.0f} km²':
        ' · Zone {name!r}: {area:.0f} km²',
    'Hintergrundberechnung aktiv':
        'Background calculation enabled',
    'Radiohorizont-Hintergrundberechnung':
        'Radio Horizon background calculation',
    'Vergleicht die Datenquellen, ohne sie zusammenzuführen - Widersprüche bleiben sichtbar. Kritisch (rot), Mittel (orange), Harmlos (gelb). ⓘ Details: Maus hierher.':
        'Compares the data sources without merging them - disagreements stay visible. Critical (red), medium (orange), harmless (yellow). ⓘ Details: hover here.',
    'Fehler: {error}':
        'Error: {error}',
    'Abgebrochen - im geöffneten Hytera CPS ist kein Codeplug geladen.':
        'Cancelled - no codeplug is loaded in the open Hytera CPS.',
    'Lesen vom Funkgerät fehlgeschlagen: {error}':
        'Reading from the radio failed: {error}',
    'Noch immer kein Codeplug im CPS erkannt.':
        'Still no codeplug detected in the CPS.',
    'Dieser Codeplug wurde mit einer älteren Version erzeugt - für die Konfliktliste bitte neu erzeugen.':
        'This codeplug was generated with an older version - generate it again for the conflict list.',
    'gespeichert':
        'saved',
    'aktuell':
        'current',
    'Hintergrundberechnung fehlgeschlagen':
        'Background calculation failed',
    'Die Radiohorizont-Hintergrundberechnung wurde angehalten.\n\n{error}\n\nBeheben Sie die Ursache und klicken Sie danach auf „Start“.':
        'The Radio Horizon background calculation was stopped.\n\n{error}\n\nFix the cause, then click “Start”.',
    '{source}: {status}':
        '{source}: {status}',
    'Bandpläne in der Konfiguration geändert':
        'Band plans changed in the configuration',
    '{path} ändert oder ergänzt unter „bandplans:“ die mitgelieferten Bandpläne. Diese Werte bestimmen Bandgrenzen, Anruf- und APRS-Frequenzen und werden nicht geprüft:':
        '{path} changes or extends the bundled band plans under “bandplans:”. These values set band edges, calling and APRS frequencies and are not checked:',
    'GitHub-Antwort unerwartet: HTTP {code}':
        'Unexpected GitHub response: HTTP {code}',
    'GitHub-Antwort unerwartet: keine Release-Angabe':
        'Unexpected GitHub response: no release information',
    'abgebrochen':
        'cancelled',
    'Download fehlgeschlagen':
        'Download failed',
    'Pfad kopiert':
        'Path copied',
    'in "Repeater-Datenquellen" abgeschaltet':
        'switched off in "Repeater data sources"',
    'Keine Länder in "Zonen (global)" oder den Codeplugs konfiguriert - es gibt nichts zum Vergleichen.':
        'No countries configured in "Zones (global)" or the codeplugs - there is nothing to compare.',
    '"Invalidieren" löscht nur die Cache-Datei(en) - die jeweilige Quelle wird erst bei der nächsten tatsächlichen Nutzung (Codeplug generieren, "Kanäle berechnen", Kanäle-Quellenvergleich, ...) neu abgerufen. "Aktualisieren" ruft die Daten sofort live neu ab. Der Rate-Limit-Schutz von RepeaterBook bleibt in beiden Fällen unberührt. Mehrfachauswahl in den Länderlisten über Strg/Umschalt-Klick. Schriftschnitt in den Länderlisten: <b>fett</b> = wird aktuell in "Zonen (global)" oder einem Codeplug verwendet, <i>kursiv</i> = hat einen Cache, wird aber aktuell nirgends verwendet, normal = weder verwendet noch gecacht. Quellen mit nur einer gemeinsamen Datei (z.B. repeatermap.de, ÖVSV, EchoLink) haben keine Länderliste und werden deshalb immer fett angezeigt.':
        '"Invalidate" only deletes the cache file(s) - the source is fetched again on its next real use (generate codeplug, "Calculate Channels", channel source comparison, ...). "Refresh" fetches the data live right away. RepeaterBook\'s rate-limit protection stays untouched either way. Select several countries with Ctrl/Shift-click. Font in the country lists: <b>bold</b> = currently used in "Zones (global)" or a codeplug, <i>italic</i> = cached but currently not used, normal = neither used nor cached. Sources with one shared file (e.g. repeatermap.de, ÖVSV, EchoLink) have no country list and are therefore always shown in bold.',
    'Berechnet den Codeplug dieses Geräts und zeigt je Geo-Zone, wie viele Kanäle sie bekommt (wie „🛰️ Kanäle berechnen“ in der Kanalkarte).':
        "Calculates this device's codeplug and shows how many channels each geo-zone gets (like “🛰️ Calculate Channels” in the channel map).",
    'Anfassen und ziehen, um die Zone zu verschieben':
        'Grab and drag to move the zone',
    'Die Kanalzahlen werden gerade berechnet.':
        'The channel counts are being calculated.',
    'berechne…':
        'calculating…',
    'nicht berechnet':
        'not calculated',
    'Noch keine Kanalzahl - „🛰️ Kanäle berechnen“ unter der Tabelle klicken.':
        'No channel count yet - click “🛰️ Calculate Channels” below the table.',
    '{count} Anruf/OV':
        '{count} calling/OV',
    '0 (keine Zone)':
        '0 (no zone)',
    '{text} (veraltet)':
        '{text} (outdated)',
    'Die Zone wurde seit der Berechnung geändert - neu berechnen.':
        'The zone was changed since the calculation - calculate again.',
    'Kanäle aus der letzten Berechnung.':
        'Channels from the last calculation.',
    '{name} (Kopie)':
        '{name} (copy)',
    '{name} (Kopie {number})':
        '{name} (copy {number})',
    'Sortieren nach Kanälen geht erst, wenn die Kanalzahl für alle Zonen berechnet ist („🛰️ Kanäle berechnen“).':
        'Sorting by channels only works once the channel count is calculated for every zone (“🛰️ Calculate Channels”).',
    'Nach Abstand':
        'By distance',
    'Kanäle nach Abstand zu diesem Punkt sortieren (nur bei genau einem Punkt)':
        'Sort channels by distance to this point (only with exactly one point)',
    'Route nach Ländern':
        'Route by country',
    'Bei Routen zuerst nach Ländern aufteilen (nur waypoints)':
        'For routes, split by country first (waypoints only)',
    'Pro Land':
        'Per country',
    'Statische TGs':
        'Static TGs',
    'Kontakte 90 T.':
        'Contacts 90 d',
    'Bänder':
        'Bands',
    'Netzwerke':
        'Networks',
    'Zusätzlicher Filter, durch Komma getrennt (leer = keiner)':
        'Additional filter, comma-separated (empty = none)',
    'Zeile am Griff ⠿ anfassen und an eine andere Stelle ziehen':
        'Grab the row by its handle ⠿ and drag it to another place',
    'Klick sortiert nach Name (auf-/absteigend)':
        'Click sorts by name (ascending/descending)',
    'Klick sortiert nach Kanalzahl (auf-/absteigend) - nur wenn sie für alle Zonen berechnet ist':
        'Click sorts by channel count (ascending/descending) - only once it is calculated for every zone',
    'Wie die Punkte zur Zonenfläche werden:\n\narea - eine einzige Fläche: die Hülle um die Radius-Kreise ALLER Punkte zusammen. Bei mehreren Punkten wird alles dazwischen mit abgedeckt (wie ein Gummiband um alle Kreise) - auch Gebiete weit weg von jedem einzelnen Punkt.\n\nwaypoints - eine Route: je zwei aufeinanderfolgende Punkte bilden einen Korridor (Radius breit) entlang der Strecke; die Reihenfolge der Punkte zählt. Abgedeckt ist nur die Umgebung der Strecke. Zu große Routen werden entlang der Strecke in mehrere Zonen geteilt.\n\nBei nur einem Punkt sind beide gleich: ein Kreis mit dem Radius um den Punkt.':
        'How the points become the zone area:\n\narea - one single area: the hull around the radius circles of ALL points together. With several points everything in between is covered too (like a rubber band around all circles) - including places far from every single point.\n\nwaypoints - a route: each two consecutive points form a corridor (radius wide) along the way; the order of the points matters. Only the surroundings of the route are covered. Routes that are too large are split into several zones along the way.\n\nWith just one point both are the same: a circle of the radius around the point.',
    'Doppelklick zum Bearbeiten. Mehrere Punkte mit Semikolon „;“ trennen, z. B.:\nBayreuth, Germany; Nürnberg, Germany; 49.45, 11.08\n\nJeder Punkt ist ein Ortsname oder „Breite, Länge“ (das Komma gehört zum Punkt, nur „;“ trennt Punkte). Bei waypoints zählt die Reihenfolge: die Route läuft von Punkt zu Punkt.':
        'Double-click to edit. Separate several points with a semicolon “;”, e.g.:\nBayreuth, Germany; Nürnberg, Germany; 49.45, 11.08\n\nEach point is a place name or “latitude, longitude” (the comma belongs to the point, only “;” separates points). With waypoints the order matters: the route runs from point to point.',
    'Standard':
        'Default',
    '(keine Zonen)':
        '(no zones)',
    'Getrennt: die Anruf- und OV-Frequenzen einer Zone kommen in eine zweite Zone (Name mit „.“ davor) - jede Zone zählt dann doppelt gegen die Zonenzahl des Geräts.':
        "Separate: a zone's calling and OV frequencies go into a second zone (name prefixed with “.”) - each zone then counts twice against the device's zone count.",
    'Standard (wie globale Zone)':
        'Default (like the global zone)',
    'Ohne Geoposition ({total})':
        'Without geoposition ({total})',
    'Alphabetische Zonen ({count})':
        'Alphabetical zones ({count})',
    'In Roaming-Zone':
        'In roaming zone',
    'Geschätzter Standort (Ort geokodiert)':
        'Estimated location (place geocoded)',
    'Scan-Liste (dickerer Umriss)':
        'Scan list (thicker outline)',
    'GPS-Roaming-Zone (echter Geofence-Kreis)':
        'GPS roaming zone (real geofence circle)',
    'DOK-/Distrikt-Voronoi-Zone':
        'DOK/Distrikt Voronoi zone',
    'DOK-Voronoi-Zone':
        'DOK Voronoi zone',
    'Distrikt-Voronoi-Zone':
        'Distrikt Voronoi zone',
    'Dieses Codeplug wurde nicht gefunden (Liste hat sich evtl. geändert).':
        'This codeplug was not found (the list may have changed).',
    'Codeplug {name!r} in der aktuellen Konfiguration nicht gefunden.':
        'Codeplug {name!r} not found in the current configuration.',
    '[{label}] unbekannter Hersteller {manufacturer!r}.':
        '[{label}] unknown manufacturer {manufacturer!r}.',
    'ETA —':
        'ETA —',
    'ETA {eta}':
        'ETA {eta}',
    'ETA 0 s · Keine Funkabdeckungsprüfung':
        'ETA 0 s · No radio coverage check',
    'Fehler / Abgebrochen':
        'Error / cancelled',
    'n/a (0/0)':
        'n/a (0/0)',
    'Aus Cache':
        'From cache',
    'Übersprungen':
        'Skipped',
    'Wartet':
        'Waiting',
    'Unvollständig — Python übernimmt':
        'Incomplete — Python takes over',
    'Wird vorbereitet …':
        'Preparing …',
    'Zonen werden vorbereitet …':
        'Preparing zones …',
    'Zonen abgeschlossen':
        'Zones completed',
    'Relais im Umkreis bestimmen':
        'Find repeaters in range',
    'Rechenaufträge vorbereiten':
        'Prepare calculation jobs',
    'Ausbreitungsrechnung':
        'Propagation calculation',
    'Erreichbarkeitsprüfung':
        'Reachability check',
    'PDF-Dokumentation':
        'PDF documentation',
    'Neues Gerät koppeln…':
        'Pair new device…',
    'Funkgerät:':
        'Radio:',
    'Gerät prüfen':
        'Check device',
    'Sichern…':
        'Back up…',
    '📡 Codeplug übertragen':
        '📡 Transfer codeplug',
    'Sicherung zurückspielen…':
        'Restore backup…',
    'Per Bluetooth auf das Funkgerät schreiben':
        'Write to the radio over Bluetooth',
    'Schreibt alle {zones} Zonen mit je {channels} Kanälen; Platz {aprs} ist in jeder Zone der APRS-Kanal (144,800 MHz). Vorher wird das ganze Funkgerät gesichert. Am Funkgerät: Bluetooth an, Handy-Bluetooth aus (das Funkgerät erlaubt nur eine Verbindung).':
        'Writes all {zones} zones with {channels} channels each; slot {aprs} in every zone is the APRS channel (144.800 MHz). The whole radio is backed up first. On the radio: Bluetooth on, phone Bluetooth off (the radio allows only one connection).',
    'klassisches Bluetooth':
        'classic Bluetooth',
    'Kein gekoppeltes Funkgerät gefunden - „Neues Gerät koppeln…“ verwenden.':
        'No paired radio found - use “Pair new device…”.',
    'Funkgerät koppeln':
        'Pair radio',
    'Am Funkgerät vorbereiten:\n\n1. Menü General Settings → Connection → „Pairing“ einschalten.\n2. Am Handy Bluetooth ausschalten (oder die App schließen) - das Funkgerät erlaubt nur eine Verbindung.\n3. Funkgerät in der Nähe des PCs lassen.\n\nDanach sucht cpgen ca. 8 Sekunden nach Funkgeräten. Fragt das Funkgerät während des Koppelns nach, dort bestätigen.\n\nEin Funkgerät ohne Bluetooth LE wird hier nicht gefunden: es in den Bluetooth-Einstellungen des Betriebssystems koppeln, dann „Aktualisieren“.':
        "Prepare the radio:\n\n1. Menu General Settings → Connection → switch on “Pairing”.\n2. Switch off Bluetooth on the phone (or close the app) - the radio allows only one connection.\n3. Keep the radio near the PC.\n\ncpgen then searches for radios for about 8 seconds. If the radio asks during pairing, confirm there.\n\nA radio without Bluetooth LE is not found here: pair it in the operating system's Bluetooth settings, then “Refresh”.",
    'Suche Funkgeräte…':
        'Searching for radios…',
    'Kein Funkgerät gefunden. Pairing am Funkgerät an und Handy-Bluetooth aus?':
        'No radio found. Pairing on at the radio and phone Bluetooth off?',
    'gekoppelt':
        'paired',
    'Gefundene Funkgeräte:':
        'Radios found:',
    'Kopple {name}…':
        'Pairing {name}…',
    'Gekoppelt: {name} ({address}). Pairing am Funkgerät kann wieder aus.':
        'Paired: {name} ({address}). Pairing on the radio can be switched off again.',
    'Verbunden über {via}: Firmware {fw}, {zones} Zonen x {slots} Plätze.':
        'Connected via {via}: firmware {fw}, {zones} zones x {slots} slots.',
    'Verbinde mit {port}…': 'Connecting to {port}…',
    'An {port} antwortet kein Funkgerät, der Anschluss schickt nur die Anfrage zurück. Funkgerät eingeschaltet, Kabel fest, richtiger Anschluss? „Anschluss suchen…“ hilft.':
        'No radio answers on {port}, the port only sends the request back. Is the radio on, the cable plugged in firmly, the port the right one? "Find port…" helps.',
    'An {port} antwortet kein Funkgerät ({reason}). Funkgerät eingeschaltet, Kabel fest, richtiger Anschluss? „Anschluss suchen…“ hilft.':
        'No radio answers on {port} ({reason}). Is the radio on, the cable plugged in firmly, the port the right one? "Find port…" helps.',
    '📋 Änderungen anzeigen…': '📋 Show changes…',
    'Änderungen der Firmware': 'Firmware changes',
    'Neueste zuerst. Die Texte stammen von RadioFoundry und sind englisch.': 'Newest first. The texts are RadioFoundry\'s own.',
    'GitHub liefert nur {shown} der {count} Änderungen; alle stehen auf der Webseite.': 'GitHub lists only {shown} of the {count} changes; the web page has all of them.',
    'Keine weitere Beschreibung.': 'No further description.',
    '🌐 Auf GitHub ansehen': '🌐 View on GitHub',
    'Verbinde…':
        'Connecting…',
    'Funkgerät sichern':
        'Back up radio',
    'Gesichert: {path}':
        'Backed up: {path}',
    'Sichere…':
        'Backing up…',
    'Codeplug-Abbild nicht lesbar: {error}':
        'Codeplug image not readable: {error}',
    'Codeplug übertragen':
        'Transfer codeplug',
    'Alle {zones} Zonen des Funkgeräts werden überschrieben ({channels} Kanäle + APRS auf Platz {aprs}):\n{names}\n\nVorher wird das Funkgerät nach\n{backup_dir}\ngesichert. Funkgerät während der Übertragung nicht bedienen. Fortfahren?':
        'All {zones} zones of the radio will be overwritten ({channels} channels + APRS in slot {aprs}):\n{names}\n\nThe radio is backed up first to\n{backup_dir}\nDo not operate the radio during the transfer. Continue?',
    'FERTIG - Codeplug ist im Funkgerät und geprüft. Das Funkgerät kann wieder benutzt werden.':
        'DONE - the codeplug is in the radio and verified. The radio can be used again.',
    'Sicherung des vorherigen Stands: {path}':
        'Backup of the previous state: {path}',
    'Übertrage…':
        'Transferring…',
    'Sicherung zurückspielen':
        'Restore backup',
    'Sicherung nicht lesbar: {error}':
        'Backup not readable: {error}',
    '\n\nAchtung: Die Sicherung stammt von einem anderen Gerät ({address}).':
        '\n\nCaution: the backup comes from a different device ({address}).',
    'Alle Zonen des Funkgeräts mit der Sicherung vom {created} überschreiben?':
        'Overwrite all zones of the radio with the backup from {created}?',
    'FERTIG - Sicherung ist im Funkgerät und geprüft. Das Funkgerät kann wieder benutzt werden.':
        'DONE - the backup is in the radio and verified. The radio can be used again.',
    'Spiele zurück…':
        'Restoring…',
    'Funkgerät war schon auf diesem Stand - nichts geschrieben.':
        'The radio was already up to date - nothing written.',
    '{written} geänderte Kanalplätze geschrieben.':
        '{written} changed channel slots written.',
    'APRS-Einstellungen geschrieben.':
        'APRS settings written.',
    'APRS-Einstellungen des Funkgeräts bleiben unverändert.':
        "The radio's APRS settings stay unchanged.",
    'bleibt':
        'unchanged',
    'ohne':
        'none',
    'APRS: Rufzeichen {callsign}, SSID {ssid}, Symbol {symbol}, Pfad {path}, Kommentar {comment}, Sendekanal Platz {slot}, Paketformat {format}.':
        'APRS: callsign {callsign}, SSID {ssid}, symbol {symbol}, path {path}, comment {comment}, transmit channel slot {slot}, packet format {format}.',
    'Die APRS-Einstellungen gehen ebenfalls auf diesen Stand zurück.':
        'The APRS settings go back to that state as well.',
    'Breche nach dem aktuellen Kanal ab…':
        'Stopping after the current channel…',
    '0 – Hauptstation, meist fest und nachrichtenfähig':
        '0 – primary station, usually fixed and message capable',
    '1 – weitere Station (Digi, Mobil, Wetter …)':
        '1 – additional station (digi, mobile, weather …)',
    '2 – weitere Station (Digi, Mobil, Wetter …)':
        '2 – additional station (digi, mobile, weather …)',
    '3 – weitere Station (Digi, Mobil, Wetter …)':
        '3 – additional station (digi, mobile, weather …)',
    '4 – weitere Station (Digi, Mobil, Wetter …)':
        '4 – additional station (digi, mobile, weather …)',
    '5 – andere Netze (D-Star, Smartphone-Apps)':
        '5 – other networks (D-Star, smartphone apps)',
    '6 – Sonderbetrieb (Satellit, Camping, 6 m)':
        '6 – special activity (satellite, camping, 6 m)',
    '7 – Handfunkgerät / tragbar':
        '7 – handheld / portable',
    '8 – Boot, Wohnmobil oder zweites Fahrzeug':
        '8 – boat, RV or second vehicle',
    '9 – Hauptfahrzeug, meist nachrichtenfähig':
        '9 – primary mobile, usually message capable',
    '10 – Internet, IGate, EchoLink, Winlink':
        '10 – internet, IGate, EchoLink, Winlink',
    '11 – Ballon, Flugzeug, Raumfahrzeug':
        '11 – balloon, aircraft, spacecraft',
    '12 – APRStt, DTMF, Einweg-Tracker':
        '12 – APRStt, DTMF, one-way trackers',
    '13 – Wetterstation':
        '13 – weather station',
    '14 – Lkw / Berufsfahrer':
        '14 – truckers / full-time drivers',
    '15 – weitere Station (Digi, Mobil, Wetter …)':
        '15 – additional station (digi, mobile, weather …)',
    '(nicht belegt)':
        '(unassigned)',
    'radioid.net Repeaterliste':
        'radioid.net repeater list',
    'BrandMeister Geräteliste (brandmeister.network)':
        'BrandMeister device list (brandmeister.network)',
    'ÖVSV Repeaterliste (repeater.oevsv.at), CC BY 4.0':
        'ÖVSV repeater list (repeater.oevsv.at), CC BY 4.0',
    'USKA Relaisliste (uska.ch)':
        'USKA repeater list (uska.ch)',
    'DL3EL-Relaisliste über die DF6AX-Relaiskarte (df6ax.de)':
        'DL3EL repeater list via the DF6AX repeater map (df6ax.de)',
    'DF6AX-Relaiskarte (df6ax.de)':
        'DF6AX repeater map (df6ax.de)',
    'EchoLink-Knotenliste (echolink.org)':
        'EchoLink node list (echolink.org)',
    'FM-Funknetz-Dashboard (fmdash.dg7aa.de)':
        'FM-Funknetz dashboard (fmdash.dg7aa.de)',
    'SRAL Toistinlista (automatic.sral.fi), nur nichtkommerzielle Nutzung':
        'SRAL Toistinlista (automatic.sral.fi), non-commercial use only',
    'DF6AX (Netze)':
        'DF6AX (networks)',
    'ÖVSV':
        'ÖVSV',
    'Optional Settings können den Startbanner mit Rufzeichen und Geräte-ID setzen, setzen beim CPS-Import aber alle Tastenbelegungen auf Off zurück.':
        'Optional Settings can set the boot banner with callsign and device ID, but reset every key assignment to Off on CPS import.',
    'nie':
        'never',
    'zuletzt {date}':
        'last {date}',
    'D-Star bei ircDDB seit über {days} Tagen nicht gesehen ({when}) - Modus evtl. veraltet (nicht jedes D-Star-Relais ist bei ircDDB).':
        'D-Star not seen at ircDDB for over {days} days ({when}) - mode may be outdated (not every D-Star repeater is at ircDDB).',
    '{source} listet {callsign} auch bei {frequencies} - vermutlich ein eigenständiger weiterer Kanal, kein Widerspruch.':
        '{source} also lists {callsign} on {frequencies} - probably a separate further channel, not a disagreement.',
    '{source}: TX {tx} MHz liegt außerhalb jedes bekannten Amateurfunkbands (auch mit umgekehrtem Offset-Vorzeichen nicht behebbar).':
        '{source}: TX {tx} MHz lies outside every known amateur band (not fixable by reversing the offset sign either).',
    '{source} kennt das Relais, {expected} nicht - jedes Relais bei {source} sollte bei {expected} registriert sein (falsches Rufzeichen, falsche Frequenz oder fehlende Registrierung).':
        '{source} knows the repeater, {expected} does not - every repeater at {source} should be registered at {expected} (wrong callsign, wrong frequency or missing registration).',
    '{note} - {sources}':
        '{note} - {sources}',
    'Keine Eingabefrequenz gelistet ({sources}), der Bandplan ergibt keine eindeutige - Kanal wird simplex (TX = RX) erzeugt. Ist es kein Simplex-Relais, der Quelle die Eingabe melden.':
        'No input frequency listed ({sources}) and the band plan gives no unique one - the channel is generated simplex (TX = RX). If it is not a simplex repeater, report the input to the source.',
    'Rufzeichen-Schreibweise weicht ab - {detail}':
        'Callsign spelling differs - {detail}',
    'Mehrheit':
        'majority',
    'keine Mehrheit':
        'no majority',
    'RX/TX-Frequenzen vertauscht ({majority}) - {detail}':
        'RX/TX frequencies swapped ({majority}) - {detail}',
    'Unterschiedliche RX-Frequenz (Mehrheit {value} MHz: {sources}) - {detail}':
        'Different RX frequency (majority {value} MHz: {sources}) - {detail}',
    'Unterschiedliche RX-Frequenz (keine Mehrheit) - {detail}':
        'Different RX frequency (no majority) - {detail}',
    'Keine Eingabefrequenz gelistet ({missing}) - von {sources} übernommen.':
        'No input frequency listed ({missing}) - taken from {sources}.',
    'Unterschiedliche TX-Frequenz (Mehrheit {value} MHz: {sources}) - {detail}':
        'Different TX frequency (majority {value} MHz: {sources}) - {detail}',
    'Unterschiedliche TX-Frequenz (keine Mehrheit) - {detail}':
        'Different TX frequency (no majority) - {detail}',
    'Unterschiedlicher Farbcode (Mehrheit {value}: {sources}) - {detail}':
        'Different color code (majority {value}: {sources}) - {detail}',
    'Unterschiedlicher Farbcode (keine Mehrheit) - {detail}':
        'Different color code (no majority) - {detail}',
    '{source}: fehlt {modes}':
        '{source}: lacks {modes}',
    'Modi unvollständig (alle werden übernommen) - {detail} ({listed})':
        'Modes incomplete (all are used) - {detail} ({listed})',
    'FM ohne CTCSS-Subton an einem FM/DMR-Relais (Subton {tone} Hz von anderer Quelle übernommen) - {sources}':
        'FM without CTCSS subtone at an FM/DMR repeater (subtone {tone} Hz taken from another source) - {sources}',
    'FM/DMR-Relais ohne bekannten CTCSS-Subton - FM ist dort nur mit CTCSS-Subton sinnvoll - {sources}':
        'FM/DMR repeater without a known CTCSS subtone - FM only makes sense there with a CTCSS subtone - {sources}',
    'Unterschiedlicher CTCSS-Ton (Anreicher-Quelle weicht ab) - {detail}':
        'Different CTCSS tone (enriching source differs) - {detail}',
    'Unterschiedlicher CTCSS-Ton (Mehrheit {chosen}) - {detail}':
        'Different CTCSS tone (majority {chosen}) - {detail}',
    'Unterschiedlicher CTCSS-Ton (Gleichstand, {sources} bestätigt {chosen}) - {detail}':
        'Different CTCSS tone (tie, {sources} confirms {chosen}) - {detail}',
    'Unterschiedlicher CTCSS-Ton (keine Mehrheit, Rang entscheidet: {chosen}) - {detail}':
        'Different CTCSS tone (no majority, rank decides: {chosen}) - {detail}',
    'QRT':
        'QRT',
    'geplant':
        'planned',
    'aktiv':
        'active',
    'gelistet':
        'listed',
    '?':
        '?',
    'Kanal bleibt':
        'channel stays',
    'Kanal entfällt':
        'channel dropped',
    'Gleichstand, online gesehen entscheidet':
        'tie, seen online decides',
    'Gleichstand, beste Quelle entscheidet':
        'tie, best source decides',
    'Betriebsstatus weicht ab ({how}: {decision}, {outcome}) - {detail}':
        'Operating status differs ({how}: {decision}, {outcome}) - {detail}',
    '{source}: Rufzeichenfeld enthält Zusatztext ({listed}) - nur {kept} übernommen.':
        '{source}: callsign field contains extra text ({listed}) - only {kept} used.',
    '{source}: 1750 Hz im CTCSS-Feld - das ist ein Tonruf (1750 Hz), kein CTCSS-Ton; als Tonruf übernommen, CTCSS bleibt leer.':
        '{source}: 1750 Hz in the CTCSS field - that is a tone burst (1750 Hz), not a CTCSS tone; used as tone burst, CTCSS stays empty.',
    '{source}: TX {listed_tx} MHz liegt außerhalb des Amateurfunkbands - mit umgekehrtem Offset liegen beide Frequenzen im Band; die höhere ({rx} MHz) wird als Relais-Ausgabe (RX), die niedrigere ({tx} MHz) als TX verwendet.':
        '{source}: TX {listed_tx} MHz lies outside the amateur band - with the offset reversed both frequencies are in the band; the higher one ({rx} MHz) is used as repeater output (RX), the lower one ({tx} MHz) as TX.',
    '{source}: Locator {locator}, eigene Koordinaten ergeben {computed}':
        '{source}: locator {locator}, its own coordinates give {computed}',
    '{source}: Locator {locator}, übernommene Koordinaten ({located}) ergeben {computed}':
        '{source}: locator {locator}, the coordinates used ({located}) give {computed}',
    'Locator passt nicht zu den Koordinaten - {problems}':
        'Locator does not match the coordinates - {problems}',
    'ja':
        'yes',
    'nein':
        'no',
    '{count} Talkgroups geladen':
        '{count} talkgroups loaded',
    'kein Treffer für {place!r} - unerwartet für einen bekannten Ort':
        'no match for {place!r} - unexpected for a known place',
    'kein Rufzeichen konfiguriert':
        'no callsign configured',
    '{explanation} Noch {minutes} Minuten aktiv.':
        '{explanation} Still active for {minutes} minutes.',
    'radioid.net blockiert Anfragen vorübergehend (HTTP 429 "Too Many Requests" - zu viele Anfragen in kurzer Zeit von diesem Netzwerk/Konto). Das ist keine Störung von cpgen selbst - nach Ablauf der Sperre funktionieren Anfragen wieder normal.':
        'radioid.net is temporarily blocking requests (HTTP 429 "Too Many Requests" - too many requests in a short time from this network/account). This is not a fault in cpgen itself - once the block expires, requests work normally again.',
    'DMR-ID(s) für {callsign}: {ids}':
        'DMR ID(s) for {callsign}: {ids}',
    'erreichbar, aber keine DMR-ID für {callsign} registriert':
        'reachable, but no DMR ID registered for {callsign}',
    'kein API-Token konfiguriert (repeaterbook.com wird übersprungen)':
        'no API token configured (repeaterbook.com is skipped)',
    '{count} Relais für {country} geladen':
        '{count} repeaters loaded for {country}',
    'kein API-Token konfiguriert (repeatermap.de wird übersprungen)':
        'no API token configured (repeatermap.de is skipped)',
    '{count} Relais geladen':
        '{count} repeaters loaded',
    '{count} Einträge geladen':
        '{count} entries loaded',
    'kein API-Key konfiguriert (Open Repeater wird übersprungen)':
        'no API key configured (Open Repeater is skipped)',
    'keine Verbindung':
        'no connection',
    'sehr unsicher, kaum verständlich':
        'very unreliable, barely intelligible',
    'schwach, stark verrauscht':
        'weak, very noisy',
    'brauchbar, deutliches Rauschen':
        'usable, noticeable noise',
    'gut, wenig Rauschen':
        'good, little noise',
    'sehr gut, modelliert rauschfrei':
        'very good, modelled noise-free',
    'Kopie':
        'copy',
    # APRS symbol descriptions (German source; English = WB4APR symbolsX.txt original).
    '#-Kreis (veraltet)':
        '# circle (obsolete)',
    '#-NWS-Station (NWS-Optionen)':
        '# NWS site (NWS options)',
    '#-Wetterstation (grüner Digipeater)':
        '# WX site (green digi)',
    '802.11- oder anderer Netzknoten':
        '802.11 or other network node',
    'ARRL, ARES, Winlink, D-STAR usw.':
        'ARRL,ARES,WinLINK,Dstar, etc',
    'ATV (Amateurfunkfernsehen)':
        'ATV',
    'Apotheke':
        'Pharmacy Rx (Apothicary)',
    'Augapfel (Veranstaltungen usw.)':
        'EYEBALL (Events, etc!)',
    'Auto (SSID-9)':
        'CAR (SSID-9)',
    'Autohof':
        'TRUCK STOP',
    'Autos und Fahrzeuge mit Overlay':
        'OVERLAYED CARs & Vehicles',
    'Ballon (SSID-11)':
        'BALLOON (SSID-11)',
    'Bank oder Geldautomat (grünes Kästchen)':
        'Bank or ATM (green box)',
    'Baustelle (Bagger)':
        'WorkZone (Steam Shovel)',
    'Bewölkt (andere Wolken mit Overlay)':
        'CLOUDY (other clouds w ovrly)',
    'Bus (SSID-2)':
        'BUS (SSID-2)',
    'DX-Cluster':
        'DX CLUSTER',
    'DX-Spot nach Rufzeichen':
        'DX spot by callsign',
    'Dateiserver':
        'SERVER for Files',
    "Depots (Nieselregen ==> ' mit Overlay D)":
        "DEPOTS (Drizzle ==> ' ovly D)",
    'Digipeater (weiße Mitte)':
        'DIGI (white center)',
    'Dreieck (Peilstation)':
        'TRIANGLE(DF station)',
    'Dunst (und Overlay-Gefahren)':
        'Haze (& Overlay Hazards)',
    'Einsatzleitung':
        'Incident Command Post',
    'Erdbeben':
        'QUAKE',
    'Fahrrad (SSID-4)':
        'BIKE (SSID-4)',
    'Feuer':
        'FIRE',
    'Feuerwehr':
        'Fire dept',
    'Feuerwehrauto (SSID-3)':
        'FIRE TRUCK (SSID-3)',
    'Firenet MEO, MODIS-Erdbeobachtung':
        'Firenet MEO, MODIS Earth Obs.',
    'Flächen (Kästchen, Kreise usw.)':
        'Areas (box,circles,etc)',
    'Funkgeräte und Geräte':
        'Radios and devices',
    'Geländewagen (SSID-12)':
        'JEEP (SSID-12)',
    'Geschäft oder Amateurfunkmesse, Hh=Funkladen':
        'Store. or HAMFST Hh=HAM store',
    'Gewitter':
        'Thunderstorm',
    'Graupel (und künftige Overlay-Codes)':
        'Sleet (& future ovrly codes)',
    'Großflugzeug':
        'LARGE AIRCRAFT',
    'HC-Vorhersage (Punkt)':
        'HC FUTURE predict (dot)',
    'Haus (H=KW) (O=Operator anwesend)':
        'House (H=HF) (O = Op Present)',
    'Haus-QTH (UKW)':
        'House QTH (VHF)',
    'Hilfsstation':
        'Aid Station',
    'Hochwasser (Lawinen/Erdrutsche)':
        'Flooding (Avalanches/Slides)',
    'Hotel (blaues Bett)':
        'HOTEL (blue bed symbol)',
    'Hubschrauber (SSID-6)':
        'HELO (SSID-6)',
    'Hurrikan/Tropensturm':
        'HURICANE/Trop-Storm',
    'I=I-Gate R=RX T=1-Hop-TX 2=2-Hop-TX':
        'I=Igte R=RX T=1hopTX 2=2hopTX',
    'IOTA (Inseln)':
        'IOTA (islands on the air)',
    'Info-Kiosk (blaues Kästchen mit ?)':
        'INFO Kiosk (Blue box with ?)',
    'KW-Gateway':
        'HF GATEway',
    'Kanu':
        'Canoe',
    'Kenwood-Handfunkgerät (W)':
        'Kenwood HT (W)',
    'Kirche':
        'Church',
    'Kleinflugzeug (SSID-11)':
        'Small AIRCRAFT (SSID-11)',
    'Knoten (schwarze Zielscheibe)':
        'Node (black bulls-eye)',
    'Kraftwerk mit Overlay':
        'Power Plant with overlay',
    'Krankenhaus':
        'HOSPITAL',
    'Kreis (IRLP/Echolink/WIRES)':
        'CIRCLE (IRLP/Echolink/WIRES)',
    'Krisenstab (EOC)':
        'EOC',
    'Kästchen oder Sehenswürdigkeiten':
        'BOX or points of Interest',
    'Küstenwache':
        'Coast Guard',
    'Landmaschine (Traktor)':
        'Farm Vehicle (tractor)',
    'Leuchtturm':
        'Lighthouse',
    'Lkw (SSID-14)':
        'TRUCK (SSID-14)',
    'Lkw mit Overlay':
        'OVERLAYED TRUCK',
    'Locator (6-stellig)':
        'Grid Square (6 digit)',
    'Locator, ab 128 m angezeigt':
        'GRID SQ shown above 128 m',
    'Lokomotive':
        'RAILROAD ENGINE',
    'MARS (A=Heer, N=Marine, F=Luftwaffe)':
        'MARS (A=Army,N=Navy,F=AF)',
    'Mailbox (BBS oder PBBS)':
        'BBS or PBBS',
    'Mensch/Person (SSID-7)':
        'Human/Person (SSID-7)',
    'Mic-E-Relais':
        'Mic-E Repeater',
    'Mobile Satellitenstation':
        'Mobile Satellite Station',
    'Motorrad (SSID-10)':
        'Motorcycle (SSID-10)',
    'NTS-Station':
        'NTS Station',
    'Navigationstonne':
        'Navigation Buoy',
    'Neues GPS-Symbol mit Overlay':
        'New overlayable GPS symbol',
    'Notfall (mit Overlays)':
        'EMERGENCY (and overlays)',
    'Overlay-Ballon (Rakete = \\O)':
        'Overlay Balloon (Rocket = \\O)',
    'Overlay-Digipeater (grüner Stern)':
        'OVERLAY DIGI (green star)',
    'Overlay-Dreieck':
        'OVERLAY TRIANGLE',
    'Overlay-Kästchen DTMF, RFID und XO':
        'overlayBOX DTMF & RFID & XO',
    'PC-Nutzer (Jan 03)':
        'PC user (Jan 03)',
    'Parabolantenne':
        'Dish Antenna',
    'Park/Picknick + Overlay-Ereignisse':
        'Park/Picnic + overlay events',
    'Parkplatz':
        'Parking',
    'Pfadfinder':
        'Boy Scouts',
    'Pfadfinderinnen':
        'Girl Scouts',
    'Pferd (Reiter)':
        'HORSE (equestrian)',
    'Polizei':
        'Police',
    'Polizei, Sheriff':
        'Police, Sheriff',
    'Post/Postamt (früher PBBS)':
        'MAIL/PostOffice(was PBBS)',
    'Rauch (und andere Sichtcodes)':
        'Smoke (& other vis codes)',
    'Raumfähre':
        'SHUTTLE',
    'Regen (alle Arten mit Overlay)':
        'Rain (all types w ovrly)',
    'Regenschauer':
        'Rain Shower',
    'Relais (Feb 07)':
        'Repeater (Feb 07)',
    'Rettungswagen (SSID-1)':
        'AMBULANCE (SSID-1)',
    'Rollstuhl (behindert)':
        'Wheelchair (handicapped)',
    'Roter Punkt':
        'Red Dot',
    'Rotes Kreuz':
        'Red Cross',
    'Rover (Welpe oder Hund)':
        'ROVER (puppy, or dog)',
    'Satellit/Pacsat':
        'Satellite/Pacsat',
    'Sattelzug':
        'TRUCK (18 wheeler)',
    'Schiff (Motorboot) (SSID-8)':
        'SHIP (pwr boat) (SSID-8)',
    'Schiffe/Boote mit Overlay':
        'OVERLAY SHIP/boats',
    'Schneemobil':
        'SnowMobile',
    'Schule':
        'School',
    'Schutzraum mit Overlay':
        'OVERLAYED Shelter',
    'Segelflugzeug':
        'Glider',
    'Segelyacht (SSID-5)':
        'YACHT (sail) (SSID-5)',
    'Sonderfahrzeug SUV, Quad, 4x4':
        'Special Vehicle SUV,ATV,4x4',
    'Sonnig':
        'SUNNY',
    'Station des nationalen Wetterdienstes':
        'National WX Service Site',
    'Sturmflaggen':
        'Gale Flags',
    'TCP/IP-Funknetzstation':
        'TcpIp on air network stn',
    'TNC-Kanalumschaltung':
        'TNC Stream Switch',
    'Tankstelle (blaue Zapfsäule)':
        'Gas Station (blue pump)',
    'Telefon':
        'PHONE',
    'Toiletten':
        'Restrooms',
    'Transporter (SSID-15)':
        'VAN (SSID-15)',
    'Transporter mit Overlay':
        'OVERLAYED Van',
    'Trichterwolke':
        'Funnel Cloud',
    'Unbestimmt (großes Fragezeichen)':
        'Ambiguous (Big Question mark)',
    'Unfall (auch Einsatzorte)':
        'Crash (& now Incident sites)',
    'VORTAC-Funkfeuer':
        'VORTAC Nav Aid',
    'Wasserstation':
        'WATER station',
    'Wegpunkt-Ziel':
        'Waypoint Destination',
    'Wertanzeige (3-stellig)':
        'Value Sign (3 digit display)',
    'Wetterhinweis (eine Flagge)':
        'ADVISORY (one WX flag)',
    'Wetterstation (blau)':
        'WEATHER Station (blue)',
    'Wohnmobil (SSID-13)':
        'REC. VEHICLE (SSID-13)',
    'Wolke (und Menschen mit Overlay)':
        'W.Cloud (& humans w Ovrly)',
    'Wrack oder Hindernis ->X<-':
        'Wreck or Obstruction ->X<-',
    'Yagi am QTH':
        'YAGI @ QTH',
    'Zeltplatz (Portabelbetrieb)':
        'Campground (Portable ops)',
    'Zivilschutz-Dreieck RACES/SATERN usw.':
        'CD triangle RACES/SATERN/etc',
    'andere Flugzeuge mit Overlay (2014)':
        'other Aircraft ovrlys (2014)',
    'frei':
        'AVAIL',
    'frei (Blitz ==> I mit Overlay L)':
        'AVAIL (Lightening ==> I ovly L)',
    'frei (Hagel ==> ` mit Overlay H)':
        'AVAIL (Hail ==> ` ovly H)',
    'frei (Schnee jetzt ` mit Overlay S)':
        'AVAIL (SNOW moved to ` ovly S)',
    'frei (Schneeschauer ==> I mit Overlay S)':
        'AVAIL (Snow Shwr ==> I ovly S)',
    'frei (Schneetreiben ==> E mit Overlay B':
        'AVAIL (BlwngSnow ==> E ovly B',
    'frei (Staub-/Sandtreiben => E mit Overlay)':
        'AVAIL(Blwng Dst/Snd => E ovly)',
    'frei (gefrierender Regen ==> `F)':
        'AVAIL (FrzngRain ==> `F)',
    'frei (teils bewölkt => ( mit Overlay P':
        'AVAIL (PrtlyCldy => ( ovly P',
    'frei? (Nebel ==> E mit Overlay F)':
        'AVAIL? (Fog ==> E ovly F)',
    'frei? (vielleicht)':
        'AVAIL? (maybe)',
    'freie Symbol-Overlay-Gruppe':
        'avail. symbol overlay group',
    'kleiner Kreis':
        'small circle',
    'offen':
        'TBD',
    'offen (Kreise wie Billard-)':
        'TBD (circles like pool)',
    'offen (Overlays lassen sich)':
        'TBD (overlays, we can)',
    'offen (alle Ziffern auf einen)':
        "TBD (put all #'s on one)",
    'offen (also sind 1-9 frei)':
        'TBD (So 1-9 are available)',
    'offen (früher nummerierte)':
        'TBD (these were numbered)',
    'offen (für Mobile bei Events)':
        'TBD (as mobiles at events)',
    'offen (für neue Zwecke?)':
        'TBD (for new uses?)',
    'offen (kugeln. Mit)':
        'TBD (balls. But with)',
    'offen (oft genutzt)':
        'TBD (They are often used)',
    'reserviert':
        'reserved',
    'reserviert (früher Regen)':
        'reserved (was rain)',
    # Viewer: loading instructions for AnyTone/OpenGD77 (CpsInstructionsWidget).
    'Ins Funkgerät laden':
        'Load into the radio',
    'AnyTone-CPS starten und das Funkgerät per USB anschließen.':
        'Start the AnyTone CPS and connect the radio via USB.',
    'Empfohlen: zuerst den Codeplug aus dem Gerät lesen und als Sicherung speichern.':
        'Recommended: first read the codeplug from the radio and save it as a backup.',
    'Im CPS „Tools“ → „Import“ → „Import from File List“ wählen und diese Datei öffnen:':
        'In the CPS choose "Tools" → "Import" → "Import from File List" and open this file:',
    'Den importierten Codeplug kurz prüfen (Kanäle, Zonen) und dann ins Gerät schreiben.':
        'Check the imported codeplug briefly (channels, zones), then write it to the radio.',
    'OpenGD77-CPS starten und das Funkgerät per USB anschließen.':
        'Start the OpenGD77 CPS and connect the radio via USB.',
    'Die CSV-Dateien aus diesem Ordner in das OpenGD77-CPS importieren:':
        'Import the CSV files from this folder into the OpenGD77 CPS:',
    'Den RadioFoundry Codeplug Editor (radiofoundry.org) in Chrome oder Edge öffnen und das Funkgerät per Kabel anschließen.':
        'Open the RadioFoundry Codeplug Editor (radiofoundry.org) in Chrome or Edge and connect the radio with its cable.',
    'Im Editor „Open File“ wählen und diese Datei öffnen:':
        'In the editor choose "Open File" and open this file:',
    'Anschluss:':
        'Port:',
    "Netzwerk (IP)": "Network (IP)",
    "IP-Adresse:": "IP address:",
    "IP-Adresse oder Name, z. B. 192.168.1.20 oder 192.168.1.1:4000":
        "IP address or name, e.g. 192.168.1.20 or 192.168.1.1:4000",
    "Ohne Port: das Funkgerät selbst ist im Netz - USB-Netz (Tools > USB network, CDC-NCM) oder PPP über "
    "das Programmierkabel (UDP 3334). Seine Adresse ist 12.x.y.z aus der DMR-ID.\n"
    "Mit Port: ein Router oder Rechner gibt den seriellen Anschluss des Funkgeräts per TCP weiter, z. B. "
    "ser2net mit 115200 Baud. Für ser2net mit RFC 2217: rfc2217://Adresse:Port.\n"
    "Die Verbindung ist unverschlüsselt: nur im eigenen Netz benutzen.":
        "Without a port: the radio itself is on the network - USB network (Tools > USB network, CDC-NCM) or PPP "
        "over the programming cable (UDP 3334). Its address is 12.x.y.z from the DMR ID.\n"
        "With a port: a router or computer passes the radio's serial port on over TCP, e.g. ser2net at 115200 "
        "baud. For ser2net with RFC 2217: rfc2217://address:port.\n"
        "The connection is not encrypted: use it in your own network only.",
    "Hängt das Funkgerät an einem anderen Rechner oder Router: als Anschluss „Netzwerk (IP)“ wählen.":
        "If the radio is connected to another computer or router: choose \"Network (IP)\" as the port.",
    "Neue DMR-ID, darum neue Netzadresse des Funkgeräts: {address}":
        "New DMR ID, so the radio has a new network address: {address}",
    "„USB network at start“ ist jetzt eingeschaltet und ließ sich nicht zurückstellen: "
    "{message} - am Funkgerät unter Settings > Connections ausschalten, wenn nicht gewünscht.":
        "\"USB network at start\" is now on and could not be set back: {message} - switch it off on the radio "
        "under Settings > Connections if you do not want it.",
    "Das Funkgerät unter {address} ist erreichbar (sein Webserver antwortet), auf UDP-Port "
    "3334 kommt aber keine Antwort. Nichts wurde geschrieben. Auf dem Router prüfen: 1. Lässt die Firewall "
    "UDP-Port 3334 zum Funkgerät durch? 2. Hilft das nicht, Masquerading (NAT) für die Schnittstelle zum "
    "Funkgerät einschalten: Es nimmt den Codeplug nur von der Adresse seines direkten Nachbarn an.\n"
    "OpenWrt: Netzwerk > Firewall, Zone dieser Schnittstelle, „Masquerading“ anhaken.":
        "The radio at {address} can be reached (its web server answers), but nothing answers on UDP port 3334. "
        "Nothing was written. Check on the router: 1. Does the firewall let UDP port 3334 through to the radio? "
        "2. If that does not help, switch on masquerading (NAT) for the interface to the radio: it takes the "
        "codeplug only from the address of its direct neighbour.\n"
        "OpenWrt: Network > Firewall, zone of that interface, tick \"Masquerading\".",
    "Unter {port} antwortet kein Funkgerät ({reason}). Nichts wurde geschrieben. Prüfen: Adresse und "
    "Port richtig, Funkgerät eingeschaltet, im Netzmodus (Tools > USB network) oder der serielle "
    "Server (z. B. ser2net, 115200 Baud) läuft, und kommt dieser Rechner dorthin (Route, Firewall)?":
        "No radio answers at {port} ({reason}). Nothing was written. Check: address and port right, radio "
        "switched on, in network mode (Tools > USB network) or the serial server (e.g. ser2net, 115200 baud) "
        "running, and can this computer get there (route, firewall)?",
    'Per Kabel oder USB auf das Funkgerät schreiben':
        'Write to the radio by cable or USB',
    'Schreibt Kanäle, Zonen, Kontakte, RX-Gruppenlisten, APRS, Rufzeichen und DMR-ID; Kalibrierung und Einstellungen des Funkgeräts bleiben. Vorher wird der Codeplug des Funkgeräts gesichert. Funkgerät mit {firmware} einschalten und per USB oder Programmierkabel anschließen.':
        "Writes channels, zones, contacts, RX group lists, APRS, callsign and DMR ID; the radio's calibration and settings stay. The radio's codeplug is backed up first. Switch on the radio running {firmware} and connect it by USB or programming cable.",
    'Alternativ: {file} im RadioFoundry Codeplug Editor öffnen.':
        'Alternatively: open {file} in the RadioFoundry Codeplug Editor.',
    'Alternativ: {file} mit qdmr schreiben.':
        'Alternatively: write {file} with qdmr.',
    'teilweise am Gerät getestet':
        'partly tested on the radio',
    'in Entwicklung, noch ohne Release':
        'in development, no release yet',
    'in der Inbetriebnahme':
        'in bring-up',
    'RadioFoundry führt dieses Gerät als „{status}“ - Ergebnis am Gerät prüfen.':
        'RadioFoundry lists this radio as "{status}" - check the result on the radio.',
    'Funkgerät-USB':
        'radio USB',
    'Kein serieller Anschluss gefunden - Kabel oder Funkgerät angeschlossen?':
        'No serial port found - is the cable or the radio connected?',
    'Anschluss suchen…':
        'Find port…',
    'Anschluss suchen':
        'Find port',
    'Findet den Anschluss, indem das Kabel kurz ab- und wieder angesteckt wird.':
        'Finds the port by unplugging the cable briefly and plugging it in again.',
    'Kabel oder USB-Leitung jetzt vom Computer abziehen.':
        'Unplug the cable or USB lead from the computer now.',
    'Ist schon abgezogen':
        'Already unplugged',
    'Jetzt wieder einstecken.':
        'Now plug it in again.',
    'Anschluss gefunden: {port}':
        'Port found: {port}',
    'Verbunden: {firmware} {git} vom {build}, Gerätetyp {kind}.':
        'Connected: {firmware} {git} of {build}, radio type {kind}.',
    'Codeplug nicht lesbar: {error}':
        'Codeplug not readable: {error}',
    'Kanäle, Zonen, Kontakte, RX-Gruppenlisten und APRS-Einstellungen des Funkgeräts werden durch diesen Codeplug ersetzt ({channels} Kanäle, {zones} Zonen).\n\nVorher wird das Funkgerät nach\n{backup_dir}\ngesichert. Funkgerät während der Übertragung nicht bedienen; danach startet es neu. Fortfahren?':
        "The radio's channels, zones, contacts, RX group lists and APRS settings are replaced by this codeplug ({channels} channels, {zones} zones).\n\nThe radio is backed up to\n{backup_dir}\nfirst. Do not use the radio during the transfer; it restarts afterwards. Continue?",
    'FERTIG - Codeplug ist im Funkgerät und geprüft; es startet neu.':
        'DONE - the codeplug is in the radio and verified; it restarts.',
    '{count} geänderte Sektoren geschrieben.':
        '{count} changed sectors written.',
    'FERTIG - Sicherung ist im Funkgerät und geprüft; es startet neu.':
        'DONE - the backup is in the radio and verified; it restarts.',
    'Den Codeplug des Funkgeräts mit der Sicherung {name} überschreiben?':
        "Overwrite the radio's codeplug with the backup {name}?",
    'lese':
        'reading',
    'schreibe':
        'writing',
    'Zoneneinstellung {key}: {value}':
        'Zone setting {key}: {value}',
    'OV-Zone {dok} hinzufügen':
        'Add OV zone {dok}',
    'Distrikt-Zone {distrikt} hinzufügen':
        'Add Distrikt zone {distrikt}',
    '{flag} für Zone {zone} an':
        '{flag} on for zone {zone}',
    '{flag} für Zone {zone} aus':
        '{flag} off for zone {zone}',
    'Geo-Zone {zone} setzen':
        'Set geo zone {zone}',
    'Geo-Zone {zone} entfernen':
        'Remove geo zone {zone}',
    '🗺️ Roadmap (TODO, englisch)':
        '🗺️ Roadmap (TODO)',
    'Gerät: {device}':
        'Device: {device}',
    '{feature}: ja':
        '{feature}: yes',
    '{feature}: nein':
        '{feature}: no',
    'unbekannt':
        'unknown',
    'warte auf das Funkgerät':
        'waiting for the radio',
    'lese Einstellungen':
        'reading settings',
    'setze Roaming-Zonen':
        'setting roaming zones',
    'Roaming-Zonen und APRS-Frequenz nicht geprüft: {message} - Roaming im Funkgerät je Zone einschalten (Tools > Roaming) und die APRS-Frequenz prüfen (Tools > APRS > Frequenz).':
        'Roaming zones and APRS frequency not checked: {message} - switch roaming on per zone on the radio '
        '(Tools > Roaming) and check the APRS frequency (Tools > APRS > Frequency).',
    'keine':
        'none',
    'APRS-Frequenz im Funkgerät: {radio}, im Codeplug: {codeplug}.':
        'APRS frequency on the radio: {radio}, in the codeplug: {codeplug}.',
    'APRS-Frequenz':
        'APRS frequency',
    'Das Funkgerät sendet APRS auf {radio}, der Codeplug sieht {codeplug} vor (Bandplan Ihres Rufzeichens).\n\nRadioFoundry übernimmt die Frequenz aus dem Codeplug beim ersten Mal nicht und behält seine eigene Region (ab Werk Nordamerika).\n\nAbhilfe: am Funkgerät Tools > APRS > Frequenz die Region wählen (Europa: 144,800 MHz) - oder cpgen setzt sie jetzt. Jetzt setzen?':
        "The radio sends APRS on {radio}, the codeplug has {codeplug} (the band plan of your callsign).\n\n"
        "RadioFoundry does not take the codeplug's frequency the first time and keeps its own region "
        "(North America from the factory).\n\nFix: on the radio, pick the region under Tools > APRS > "
        "Frequency (Europe: 144.800 MHz) - or let cpgen set it now. Set it now?",
    'APRS-Frequenz im Funkgerät gesetzt: {frequency}.':
        'APRS frequency set on the radio: {frequency}.',
    'Setze APRS-Frequenz…':
        'Setting the APRS frequency…',
    'Roaming: {count} Roaming-Zonen, {switched} Zonen umgeschaltet.':
        'Roaming: {count} roaming zones, {switched} zones switched.',
    'Breche ab - nur beim Lesen möglich, Schreiben läuft zu Ende…':
        'Cancelling - only possible while reading, a write runs to its end…',
    '📂 Ordner öffnen':
        '📂 Open folder',
    'Mit qdmr statt Hersteller-CPS: qdmr/codeplug.yaml im selben Ordner.':
        'With qdmr instead of the vendor CPS: qdmr/codeplug.yaml in the same folder.',
    'Für CPSProgrammer (DL5MCC): die CSV-Dateien im Unterordner cpsprogrammer.':
        'For CPSProgrammer (DL5MCC): the CSV files in the subfolder cpsprogrammer.',
    # Backend texts the GUI shows (geo-zone adjustments, background status, band plan edits).
    "Geo-Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - in {pieces} Teilstücke entlang der Route zerlegt (größtes Teilstück jetzt {worst} Kanäle).":
        "Geo-zone '{name}' had {total} channels (limit {limit} per zone) - split into {pieces} pieces along the route (largest piece now {worst} channels).",
    "Geo-Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - Radius von {old_radius:g} km auf {radius:g} km verkleinert (jetzt {now} Kanäle).":
        "Geo-zone '{name}' had {total} channels (limit {limit} per zone) - radius reduced from {old_radius:g} km to {radius:g} km (now {now} channels).",
    "Geo-Zone '{name}' hat {total} Kanäle (Limit {limit} pro Zone) und konnte weder durch Zerlegen noch durch Verkleinern des Radius klein genug gemacht werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen.":
        "Geo-zone '{name}' has {total} channels (limit {limit} per zone) and could not be made small enough by splitting or by reducing the radius - generated as is anyway; please check the configuration.",
    "Geo-Zone '{name}' (ein Punkt, 'split_by_country') behält nur {country} ({count} Kanäle) - andere Länder verworfen: {dropped}.":
        "Geo-zone '{name}' (one point, 'split_by_country') keeps only {country} ({count} channels) - other countries dropped: {dropped}.",
    "Geo-Zone '{name}' hatte danach noch {total} Kanäle (Limit {limit} pro Zone) - Radius von {old_radius:g} km auf {radius:g} km verkleinert (jetzt {now} Kanäle).":
        "Geo-zone '{name}' then still had {total} channels (limit {limit} per zone) - radius reduced from {old_radius:g} km to {radius:g} km (now {now} channels).",
    "Geo-Zone '{name}' hat danach immer noch {total} Kanäle (Limit {limit} pro Zone) und konnte auch durch Verkleinern des Radius nicht klein genug gemacht werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen.":
        "Geo-zone '{name}' then still has {total} channels (limit {limit} per zone) and could not be made small enough by reducing the radius either - generated as is anyway; please check the configuration.",
    "Geo-Zone '{name}' zuerst nach Land aufgeteilt: {summary}.":
        "Geo-zone '{name}' first split by country: {summary}.",
    "{country}-Teil von '{name}' hat {total} Kanäle (Limit {limit} pro Zone) und konnte auch entlang der Route nicht klein genug zerlegt werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen.":
        "{country} part of '{name}' has {total} channels (limit {limit} per zone) and could not be split small enough along the route either - generated as is anyway; please check the configuration.",
    "{country}-Teil von '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - zusätzlich in {pieces} Teilstücke entlang der Route zerlegt (größtes Teilstück jetzt {worst} Kanäle).":
        "{country} part of '{name}' had {total} channels (limit {limit} per zone) - additionally split into {pieces} pieces along the route (largest piece now {worst} channels).",
    'GPS-Roaming-Zone':
        'GPS Roaming Zone',
    'Planung wird vorbereitet …':
        'Preparing plan …',
    '{codeplug}: Last Heard (vorab)':
        '{codeplug}: Last Heard (ahead)',
    'Vordergrund':
        'Foreground',
    'Hintergrund':
        'Background',
    '{where}: {value} (neu)':
        '{where}: {value} (new)',
    '{where}: {value} (statt {old})':
        '{where}: {value} (was {old})',
    'Zwischenspeicher (Cache): Jede Quelle wird nach dem ersten Abruf auf der Festplatte gespeichert. Abgerufen wird sie erst wieder, wenn ein Lauf (Erzeugen, Vorschau, Quellenvergleich, Hintergrundberechnung) ihre Daten braucht und die gespeicherte Kopie älter ist als: Relaislisten {days} Tage („Max. Cache-Alter“, im Expert-Modus einstellbar), ircDDB 24 Stunden, EchoLink und FM-Funknetz 4 Stunden. Neue, geänderte oder abgeschaltete Relais erscheinen deshalb bis zu {days} Tage später - vorher von Hand aktualisieren: Tools → 🗄️ Cache-Management. Schlägt ein Abruf fehl, nutzt cpgen die ältere Kopie.':
        'Cache: every source is stored on disk after the first download. It is downloaded again only when a run (generation, preview, source comparison, background computation) needs its data and the stored copy is older than: repeater lists {days} days ("Max. Cache Age", adjustable in expert mode), ircDDB 24 hours, EchoLink and FM-Funknetz 4 hours. New, changed or switched-off repeaters therefore show up up to {days} days later - refresh by hand before that: Tools → 🗄️ Cache Management. If a download fails, cpgen uses the older copy.',
    'Die neue Konfiguration bekommt die Ortsverband-Zone „{dok}“. „Funkabdeckung außerhalb der Zonengrenzen“ wird aktiviert.':
        'The new configuration gets the Ortsverband zone "{dok}". "Radio coverage outside zone boundaries" is switched on.',
    'Ohne DOK bekommt die neue Konfiguration eine Demo-Zone: {radius} km um {capital}. Sie dient nur der Vorführung und muss angepasst werden - im Tab „Zonen“ unter „Geo-Zonen“ durch den eigenen Standort ersetzen oder hier einen DOK wählen. „Funkabdeckung außerhalb der Zonengrenzen“ wird aktiviert.':
        'Without a DOK the new configuration gets a demo zone: {radius} km around {capital}. It is only a demonstration and must be adjusted - replace it with your own location in the tab "Zones" under "Geo-Zones", or pick a DOK here. "Radio coverage outside zone boundaries" is switched on.',
    'Was bedeutet das?':
        'What does this mean?',
    'Die Zone „{dok}“ ist für die Gegend um diesen Ortsverband. Sie nutzen sie, wenn Sie dort mit dem Funkgerät sind.':
        'The zone "{dok}" is for the area around this Ortsverband. You use it when you are there with your radio.',
    'In die Zone kommen:':
        'The zone holds:',
    'alle Relais in dieser Gegend,':
        'all repeaters in this area,',
    'Relais weiter weg, die Sie von dort aus noch erreichen,':
        'repeaters further away that you can still reach from there,',
    'die OV-Frequenz, falls bekannt.':
        "the Ortsverband's round-table frequency, if known.",
    'Wo endet die Gegend? Jeder Ort gehört zum geographisch nächstgelegenen Ortsverband. Die Grenze liegt also in der Mitte zwischen zwei Ortsverbänden.':
        'Where does the area end? Every place belongs to the geographically nearest Ortsverband. So the border lies halfway between two Ortsverbände.',
    'Und wenn Sie woanders sind? Dann passiert nichts Besonderes: Die Zone bleibt im Gerät, alle ihre Relais lassen sich direkt anwählen. Es sind eben die Relais für die Gegend um diesen Ortsverband - von woanders erreichen Sie vielleicht nicht alle. Für eine andere Gegend können Sie später eine weitere Zone anlegen.':
        'And if you are somewhere else? Then nothing special happens: the zone stays in the radio, and all its repeaters can be selected directly. They are simply the repeaters for the area around this Ortsverband - from elsewhere you may not reach all of them. For another area you can add another zone later.',
    "Relais mit diesen Rufzeichen kommen in keine Zone - unabhängig von allen anderen Einstellungen. Die Vorschau-Karte und die Empfehlungen nennen sie weiter als \"ausgeschlossen\".": "Repeaters with these callsigns go into no zone - regardless of every other setting. The preview map and the recommendations still list them as \"excluded\".",
    "Nie aufnehmen:": "Never include:",
    "&Bearbeiten": "&Edit",
    "(Ohne Radio-Horizon-Abdeckung gerechnet - sie ist noch nicht berechnet.)": "(Computed without Radio Horizon coverage - it has not been calculated yet.)",
    "Aktuell: {channels} Kanäle, {zones} Zonen - passt ins Gerät.": "Currently: {channels} channels, {zones} zones - fits the device.",
    "Aktuell: {channels} Kanäle, {zones} Zonen - {count} Grenzen überschritten.": "Currently: {channels} channels, {zones} zones - {count} limits exceeded.",
    "Die Empfehlungen probieren Änderungen an der Konfiguration aus und rechnen jede vollständig durch (ohne Live-Abfragen bei BrandMeister). Sie sehen jede Änderung mit ihren Folgen, bevor Sie sie übernehmen; danach speichern und neu generieren.": "The recommendations try changes to the configuration and compute each one completely (without live BrandMeister lookups). You see every change with its consequences before you apply it; then save and generate again.",
    "Die Konfiguration lässt sich nicht durchrechnen: {error}": "The configuration cannot be computed: {error}",
    "Die Konfiguration wurde seit der Berechnung geändert. Bitte neu berechnen.": "The configuration has changed since the computation. Please compute again.",
    "Distrikt-Zone {distrikt} entfernen": "Remove district zone {distrikt}",
    "Distrikt-Zonen: {distrikte}": "District zones: {distrikte}",
    "Empfehlungen": "Recommendations",
    "Empfehlungen berechnen": "Compute recommendations",
    "Empfehlungen konnten nicht berechnet werden: {error}": "Recommendations could not be computed: {error}",
    "Ergebnis: {channels} Kanäle, {zones} Zonen.": "Result: {channels} channels, {zones} zones.",
    "Geo-Zone {zone}: Radius {old} km -> {new} km": "Geo zone {zone}: radius {old} km -> {new} km",
    "Geo-Zone {zone}: {mode}, {radius} km um {points}": "Geo zone {zone}: {mode}, {radius} km around {points}",
    "Geschrieben in: {target}": "Written to: {target}",
    "Kein Vorschlag gefunden, der die Reserve einhält.": "No proposal found that keeps the reserve.",
    "Keine Länderzonen - nur gezielte Zonen": "No country zones - targeted zones only",
    "Keine Länderzonen mehr (nur Geo-/OV-/Distrikt-Zonen)": "No more country zones (geo/OV/district zones only)",
    "Keine automatische Lösung gefunden - siehe Log für die Einzelheiten.": "No automatic solution found - see the log for details.",
    "Konfiguration gespeichert": "Configuration saved",
    "Konfiguration geändert": "Configuration changed",
    "Land {country} entfernen": "Remove country {country}",
    "Länder (alle Relais als Länderzonen): {countries}": "Countries (all repeaters as country zones): {countries}",
    "Länder: {countries}": "Countries: {countries}",
    "Länderzonen nur mit Relais, die keine andere Zone schon hat": "Country zones only with repeaters no other zone already has",
    "Länderzonen wieder erzeugen": "Generate country zones again",
    "Aktuelle Konfiguration (Ausgangspunkt)": "Current configuration (starting point)",
    "Variante übernehmen": "Apply variant",
    "Herunterladen: {links}": "Download: {links}",
    "KI-Integration": "AI integration",
    "🤖 KI-Integration …": "🤖 AI integration …",
    "Antennenhöhe Relais {value} m statt {default} m": "Repeater antenna height {value} m instead of {default} m",
    "Antennenhöhe Funkgerät {value} m statt {default} m": "Radio antenna height {value} m instead of {default} m",
    "Sendeleistung/Antenne der Relais weichen vom Standard ab": "Repeater power/antenna differ from the defaults",
    "Sendeleistung/Antenne des Funkgeräts weichen vom Standard ab": "Radio power/antenna differ from the defaults",
    "Mindestqualität {value} % statt {default} %": "Minimum quality {value} % instead of {default} %",
    "{text} ({scope})": "{text} ({scope})",
    "lokal": "local",
    "global": "global",
    "Funkparameter auf Standard zurückgesetzt: {codeplug}": "Radio parameters reset to defaults: {codeplug}",
    "⚠️ Nicht-Standard-Funkparameter bei {codeplug}: {details}.": "⚠️ Non-default radio parameters in {codeplug}: {details}.",
    "Die mitgelieferte DOK-Vorberechnung wird dafür nicht genutzt, die Berechnung dauert deutlich länger.": "The shipped DOK precalculation is not used for it; the calculation takes much longer.",
    "Auf Standard zurücksetzen": "Reset to defaults",
    "Zurückgesetzt (noch nicht gespeichert). Speichern und neu berechnen, damit es wirkt.": "Reset (not saved yet). Save and calculate again for it to take effect.",
    "Trägt den MCP-Server von cpgen (cpgen-mcp) in die Konfiguration eines KI-Werkzeugs ein. Danach kann der Assistent Ihre Codeplugs prüfen, Änderungen vorschlagen und - nach Ihrer Zustimmung - übernehmen und generieren. Vor der ersten Änderung wird die Originaldatei gesichert; \"Rückgängig\" stellt sie wieder her.": "Registers cpgen's MCP server (cpgen-mcp) in an AI tool's configuration. The assistant can then check your codeplugs, propose changes and - after you agree - apply them and generate. Before the first change the original file is backed up; \"Undo\" restores it.",
    "Assistent darf Codeplugs generieren": "Assistant may generate codeplugs",
    "Einrichten": "Set up",
    "Rückgängig (Original wiederherstellen)": "Undo (restore original)",
    "📂 Ordner öffnen": "📂 Open folder",
    "Beispiel kopieren": "Copy example",
    "Wird für cpgen eingetragen (alles andere in der Datei bleibt):": "Entered for cpgen (everything else in the file stays):",
    "Danach im Werkzeug:": "Then, in the tool:",
    "Beispiel-Fragen an den Assistenten:": "Example questions for the assistant:",
    "Anleitung zum Eintragen von Hand: README, Abschnitt KI-Werkzeuge.": "Manual setup: README, section on AI tools.",
    "eingerichtet": "set up",
    "gefunden": "found",
    "nicht gefunden": "not found",
    "Datei: {path}": "File: {path}",
    "cpgen ist dort eingetragen.": "cpgen is registered there.",
    "{tool} scheint nicht installiert zu sein (Ordner fehlt) - Einrichten legt die Datei trotzdem an.": "{tool} does not seem to be installed (folder missing) - setting up creates the file anyway.",
    "Original gesichert: {path}": "Original backed up: {path}",
    "cpgen in {tool} eintragen?\n\nDatei: {path}\nDas Original wird vorher gesichert, falls noch nicht geschehen. {tool} sollte dabei geschlossen sein.": "Register cpgen in {tool}?\n\nFile: {path}\nThe original is backed up first, unless that was done before. {tool} should be closed meanwhile.",
    "Schreiben fehlgeschlagen: {error}": "Writing failed: {error}",
    "cpgen ist in {tool} eingetragen. Jetzt die Schritte unter \"Danach im Werkzeug\" ausführen.": "cpgen is registered in {tool}. Now follow the steps under \"Then, in the tool\".",
    "{path} auf den Stand vor cpgen zurücksetzen?\n\nAlles, was {tool} oder Sie seitdem in dieser Datei geändert haben, geht verloren.": "Reset {path} to its state before cpgen?\n\nEverything {tool} or you changed in this file since then is lost.",
    "Wiederherstellen fehlgeschlagen: {error}": "Restoring failed: {error}",
    "Original wiederhergestellt. {tool} neu starten.": "Original restored. Restart {tool}.",
    "{path} ist kein reines JSON (z. B. Kommentare) - nicht verändert. Bitte den Eintrag von Hand einfügen (README). Fehler: {error}": "{path} is not plain JSON (e.g. comments) - not changed. Please add the entry by hand (README). Error: {error}",
    "{path} enthält kein JSON-Objekt - nicht verändert.": "{path} contains no JSON object - not changed.",
    "{path} lässt sich nicht lesen - nicht verändert. Fehler: {error}": "{path} cannot be read - not changed. Error: {error}",
    "{path}: \"{key}\" ist kein JSON-Objekt - nicht verändert.": "{path}: \"{key}\" is not a JSON object - not changed.",
    "Claude Desktop ganz beenden - auch das Symbol im Infobereich der Taskleiste bzw. in der Menüleiste (Beenden, nicht nur das Fenster schließen).": "Quit Claude Desktop completely - also its icon in the taskbar notification area or menu bar (Quit, not just closing the window).",
    "Claude Desktop neu starten.": "Start Claude Desktop again.",
    "Im Eingabefeld zeigt das Werkzeug-Symbol (Search and tools) jetzt \"cpgen\"; dort lässt es sich ein- und ausschalten.": "In the input field the tools icon (Search and tools) now shows \"cpgen\"; it can be switched on and off there.",
    "Fehlt cpgen: Settings > Developer zeigt den Server mit seiner Fehlermeldung.": "If cpgen is missing: Settings > Developer shows the server with its error message.",
    "Laufende Claude-Code-Sitzungen beenden, bevor Sie hier einrichten - Claude Code schreibt dieselbe Datei und könnte den Eintrag sonst überschreiben.": "End running Claude Code sessions before setting up here - Claude Code writes the same file and could otherwise overwrite the entry.",
    "Eine neue Sitzung starten (claude im Terminal oder in VS Code).": "Start a new session (claude in a terminal or in VS Code).",
    "/mcp zeigt cpgen als verbunden.": "/mcp shows cpgen as connected.",
    "In VS Code: Befehlspalette (Strg+Umschalt+P) > \"Developer: Reload Window\", oder VS Code neu starten.": "In VS Code: Command Palette (Ctrl+Shift+P) > \"Developer: Reload Window\", or restart VS Code.",
    "Chat öffnen und den Modus \"Agent\" wählen.": "Open the chat and choose the \"Agent\" mode.",
    "Beim ersten Mal fragt VS Code, ob es dem Server vertrauen darf - bestätigen.": "The first time, VS Code asks whether to trust the server - confirm.",
    "Das Werkzeug-Symbol im Chat listet die Werkzeuge von cpgen; dort lassen sie sich ein- und ausschalten.": "The tools icon in the chat lists cpgen's tools; they can be switched on and off there.",
    "Cursor neu starten.": "Restart Cursor.",
    "Cursor Settings > MCP (Tools & MCP): cpgen einschalten, falls es aus ist.": "Cursor Settings > MCP (Tools & MCP): switch cpgen on if it is off.",
    "Im Chat den Agent-Modus nutzen.": "Use the agent mode in the chat.",
    "Codex: eine neue Sitzung starten; /mcp zeigt cpgen.": "Codex: start a new session; /mcp shows cpgen.",
    "ChatGPT Desktop teilt diese Einstellung mit Codex: die App ganz beenden und neu starten; die MCP-Server-Einstellungen zeigen cpgen.": "ChatGPT Desktop shares this setting with Codex: quit the app completely and start it again; the MCP server settings show cpgen.",
    "Taucht cpgen in einem ChatGPT-Chat nicht auf, Codex nehmen - lokale Werkzeuge erscheinen dort noch nicht in jeder Art von Chat.": "If cpgen does not show up in a ChatGPT chat, use Codex - local tools do not appear in every kind of chat there yet.",
    "ChatGPT im Browser kann kein Programm auf diesem Rechner starten und funktioniert daher nicht.": "ChatGPT in the browser cannot start a program on this computer and therefore does not work.",
    "Welche Codeplugs gibt es in meiner cpgen-Konfiguration, und wie voll sind sie?": "Which codeplugs are in my cpgen configuration, and how full are they?",
    "Warum passt mein Codeplug nicht ins Funkgerät? Schlag Änderungen vor.": "Why does my codeplug not fit into the radio? Propose changes.",
    "Nutze den freien Platz meines Codeplugs, aber lass 10 % Reserve.": "Use the free space of my codeplug, but keep a 10 % reserve.",
    "Warum ist das Relais DB0XYZ nicht in meinem Codeplug?": "Why is the repeater DB0XYZ not in my codeplug?",
    "Zeig mir die Änderung als Diff, übernimm sie und generiere den Codeplug neu.": "Show me the change as a diff, apply it and generate the codeplug again.",
    "(Näherung ohne Radio-Horizon-Abdeckung, noch nicht berechnet; Ausgangspunkt ebenso gerechnet: {channels} Kanäle)": "(approximation without Radio Horizon coverage, not computed yet; starting point computed the same way: {channels} channels)",
    "🛰️ Kanäle berechnen ({count} aus der Generierung)": "🛰️ Compute channels ({count} from the generation)",
    "Die Kanäle stammen aus der letzten Generierung dieses Codeplugs mit genau dieser Konfiguration (heute) - keine Neuberechnung nötig.": "The channels come from this codeplug's last generation with exactly this configuration (today) - no recomputation needed.",
    "Funkgeräte-Alias": "Radio alias",
    "Max. Kanäle je Roaming-Zone": "Max. channels per roaming zone",
    "Reserve {percent:.0f} %": "Reserve {percent:.0f} %",
    "Übernimmt die ausgewählte Variante, auch wenn sie nicht unter den besten Vorschlägen ist.": "Applies the selected variant, even if it is not among the best proposals.",
    "Länderzonen wieder mit allen Relais": "Country zones with all repeaters again",
    "Nichts zu beheben - vielleicht wurde die Konfiguration seit dem Generieren schon geändert.": "Nothing to fix - perhaps the configuration has already been changed since generating.",
    "Nie aufnehmen: {callsigns}": "Never include: {callsigns}",
    "Noch keine Einträge.": "No entries yet.",
    "Noch überschritten: {key} {used}/{maximum} {scope}": "Still exceeded: {key} {used}/{maximum} {scope}",
    "Näherung: ohne Radio-Horizon-Abdeckung gerechnet.": "Approximation: computed without Radio Horizon coverage.",
    "OV-Zone {dok} entfernen": "Remove OV zone {dok}",
    "OV-Zonen: Nachbar-OVs bis Grad {old} -> {new}": "OV zones: neighbour OVs up to degree {old} -> {new}",
    "OV-Zonen: {doks}": "OV zones: {doks}",
    "Platz nutzen": "Use free space",
    "Variante {done} von höchstens {total}: {change} (noch bis zu ca. {eta})": "Variant {done} of at most {total}: {change} (up to about {eta} left)",
    "Variante {done} von höchstens {total}: {change}": "Variant {done} of at most {total}: {change}",
    "Varianten, die durchgerechnet werden:": "Variants being simulated:",
    "Beste Vorschläge:": "Best proposals:",
    "Runde {round}: Kombination mit dem bisher besten Schritt": "Round {round}: combined with the best step so far",
    "nicht durchrechenbar": "could not be simulated",
    "passt, {channels} Kanäle": "fits, {channels} channels",
    "{count} Grenzen überschritten, {channels} Kanäle": "{count} limits exceeded, {channels} channels",
    "{count} Grenze überschritten, {channels} Kanäle": "{count} limit exceeded, {channels} channels",
    "Rechne die aktuelle Konfiguration durch …": "Computing the current configuration …",
    "Relais {callsign} nie aufnehmen": "Never include repeater {callsign}",
    "Vorschläge berechnen": "Compute proposals",
    "Vorschläge, den freien Platz zu nutzen - jeder lässt mindestens 10 % Reserve bei Kanälen und Zonen, damit neue Relais aus den Live-Daten noch passen.": "Proposals to use the free space - each leaves at least 10 % reserve for channels and zones, so new repeaters from the live data still fit.",
    "Abgebrochen.": "Cancelled.",
    "Automatisch speichern (1 Minute nach der letzten Änderung)": "Save automatically (1 minute after the last change)",
    "Automatisches Speichern fehlgeschlagen: {error}": "Automatic save failed: {error}",
    "Automatisch gespeichert: {path}": "Saved automatically: {path}",
    "Nicht automatisch gespeichert: Die Datei wurde von einem anderen Programm geändert. Bitte selbst speichern oder neu einlesen.": "Not saved automatically: the file was changed by another program. Please save yourself or reload.",
    "⚙️ Vorberechnung und CPU-Last": "⚙️ Precalculation and CPU load",
    "CPU-Last": "CPU load",
    "Hintergrund-Generierung von {name} pausiert (andere Berechnung läuft).": "Background generation of {name} paused (another computation is running).",
    "{name} geändert - Hintergrund-Generierung beginnt neu.": "{name} changed - background generation starts again.",
    "Hintergrund: generiere {name} …": "Background: generating {name} …",
    "Hintergrund-Generierung von {name} unterbrochen.": "Background generation of {name} interrupted.",
    "Hintergrund: {name} generiert.": "Background: {name} generated.",
    "Übernommen aus der laufenden Hintergrund-Generierung.": "Taken over from the running background generation.",
    "Empfehlungen für {name} berechnet - zu sehen unter Codeplugs anzeigen.": "Recommendations for {name} computed - see View Codeplugs.",
    "Gespeichertes Ergebnis (Konfiguration seitdem unverändert):": "Saved result (configuration unchanged since):",
    "Wartet, bis die Empfehlungen eines anderen Codeplugs berechnet sind …": "Waiting until the recommendations of another codeplug are computed …",
    "globale Zonen": "global zones",
    "passt": "fits",
    "passt noch nicht": "does not fit yet",
    "{channels} Kanäle (+{gained})": "{channels} channels (+{gained})",
    "{channels} Kanäle (-{lost})": "{channels} channels (-{lost})",
    "{name}: {manufacturer} {model}": "{name}: {manufacturer} {model}",
    "Änderung an der Konfiguration:": "Change to the configuration:",
    "Änderungsprotokoll": "Change log",
    "Änderungsprotokoll anzeigen": "Show change log",
    "Übernehmen": "Apply",
    "Übernommen (noch nicht gespeichert): {change}": "Applied (not saved yet): {change}",
    "Übernommen und gespeichert: {change}.": "Applied and saved: {change}.",
    "Übernommen: {change}. Rückgängig mit Strg+Z im Hauptfenster; speichern und neu generieren, damit es wirkt.": "Applied: {change}. Undo with Ctrl+Z in the main window; save and generate again for it to take effect.",
    "Übernommene Änderung &rückgängig": "&Undo applied change",
    "Übernommene Änderung &wiederherstellen": "&Redo applied change",
    "Übernommene Änderung rückgängig gemacht.": "Applied change undone.",
    "Übernommene Änderung wiederhergestellt.": "Applied change redone.",
    "Neue Kanäle": "New channels",
    "Entfernte Kanäle": "Removed channels",
    "Geänderte Kanäle": "Changed channels",
    "Neue Zonen": "New zones",
    "Entfernte Zonen": "Removed zones",
    "Änderungen seit der vorigen Generierung:": "Changes since the previous generation:",
    "Änderungen": "Changes",
    "Analog (FM)": "Analog (FM)",
    "DMR (BrandMeister)": "DMR (BrandMeister)",
    "Analog und DMR": "Analog and DMR",
    "APRS senden über:": "Send APRS via:",
    "Wie das Funkgerät seine Position sendet. Analog: alle Kanäle (FM und DMR) senden auf der "
    "APRS-Frequenz. DMR: alle Kanäle senden über DMR an das APRS-Gateway von BrandMeister (Ziel: "
    "APRS-Talkgroup, ohne Eintrag im Tab APRS-Talkgroups aus dem Land des Rufzeichens). Beides: "
    "FM-Kanäle analog, DMR-Kanäle über DMR. AnyTone: steht im Codeplug je Kanal. RadioFoundry: "
    "eine Einstellung des Funkgeräts, cpgen setzt sie beim Übertragen per Kabel (Aktionen).":
        "How the radio sends its position. Analog: every channel (FM and DMR) sends on the APRS "
        "frequency. DMR: every channel sends over DMR to BrandMeister's APRS gateway (destination: "
        "the APRS talkgroup; without an entry in the APRS talkgroups tab, from the callsign's "
        "country). Both: FM channels analog, DMR channels over DMR. AnyTone: written per channel "
        "into the codeplug. RadioFoundry: a setting of the radio, cpgen sets it when transferring "
        "over the cable (Actions).",
    "Einstellungen des Funkgeräts (Roaming je Zone, APRS) nicht gesichert: {message}":
        "Radio settings (roaming per zone, APRS) not saved: {message}",
    "Einstellungen des Funkgeräts (Roaming je Zone, APRS): {path}":
        "Radio settings (roaming per zone, APRS): {path}",
    "APRS senden über: im Funkgerät gesetzt.": "Send APRS via: set on the radio.",
    "Kanäle erzeugen für:": "Generate channels for:",
    "Sendeleistung:": "Transmit power:",
    "Maximum: {level}": "Maximum: {level}",
    "Automatisch (fester Ort: nach Erreichbarkeit)": "Automatic (fixed place: by reachability)",
    "Sendeleistung je Stufe:": "Transmit power per level:",
    "Watt nicht bekannt": "watts not known",
    "Die Leistungsstufe, mit der alle Kanäle dieses Codeplugs senden. Zur Auswahl stehen die Stufen "
    "des gewählten Funkgeräts; Standard ist die höchste. „Automatisch“ rechnet für einen "
    "festen Ort, also eine Geozone mit Feststation oder mit einem Punkt und höchstens 2 km Radius: "
    "Jedes Relais dieser Zone bekommt die kleinste Stufe, mit der es noch so gut "
    "erreichbar ist wie mit voller Leistung, mit 10 dB Reserve. Gerechnet wird mit den "
    "Radiohorizont-Werten des Funkgeräts (Antenne, Kabel, Höhe). Alle anderen Kanäle behalten "
    "die höchste Stufe. PMR446, Freenet, LPD433 und Betriebsfunk "
    "bleiben bei ihrer erlaubten Leistung und senden nie mit mehr als der hier gewählten Stufe. "
    "Nach dem Wechsel auf ein Funkgerät ohne diese Stufe gilt wieder die höchste.":
        "The power level all channels of this codeplug transmit with. The choices are the levels of the "
        "selected radio; the default is the highest. \"Automatic\" calculates for a fixed place, that is "
        "a geo zone with fixed station or with one point and a radius of at most 2 km: every repeater of this zone gets the lowest level that still reaches it as well as full power does, with "
        "10 dB in reserve. It uses the radio's Radio Horizon values (antenna, cable, height). All other "
        "channels keep the highest level. PMR446, Freenet, LPD433 and business radio keep their "
        "allowed power and never transmit with more than the level chosen here. After a change to a radio "
        "without that level, the highest applies again.",
    "Nicht jede RadioFoundry-Firmware enthält alle Betriebsarten: DMR, C4FM, P25 und NXDN lassen sich beim Bauen der Firmware weglassen. Nur einschalten, was die Firmware auf dem Funkgerät hat. Für eine ausgeschaltete Betriebsart erzeugt cpgen keine Kanäle; die anderen Betriebsarten eines Relais bleiben. C4FM, P25 und NXDN brauchen DMR in der Firmware: Ohne DMR entsteht ein reiner FM-Codeplug.": "Not every RadioFoundry firmware contains all modes: DMR, C4FM, P25 and NXDN can be left out when the firmware is built. Switch on only what the firmware on the radio has. cpgen generates no channels for a mode that is off; a repeater's other modes stay. C4FM, P25 and NXDN need DMR in the firmware: without DMR the codeplug is FM only.",
    "Standard-Tastenbelegung beim Übertragen setzen": "Set the standard key assignment on transfer",
    "Standard-Tastenbelegung (ersetzt die im Funkgerät eingestellte):":
        "Standard key assignment (replaces the one set on the radio):",
    "Tasten: Standard-Tastenbelegung gesetzt.": "Keys: standard key assignment set.",
    "A/B umschalten": "switch A/B",
    "Kanal/VFO umschalten": "switch channel/VFO",
    "Tonruf 1750 Hz (sendet)": "1750 Hz tone burst (transmits)",
    "Obere Seitentaste (P1)": "Upper side key (P1)",
    "Untere Seitentaste (P2)": "Lower side key (P2)",
    "Die Tastenbelegung auch.": "So does the key assignment.",
    "Tastenbelegung geschrieben.": "Key assignment written.",
    "Tastenbelegung nicht gesetzt: Das Funkgerät gibt sie nicht aus.": "Key assignment not set: the radio does not report it.",
    "Dual Watch an/aus": "dual watch on/off",
    "Tonruf 1750 Hz, solange gedrückt (sendet, nur FM)": "1750 Hz tone burst while held (transmits, FM only)",
    "Monitor an/aus (DMR: alle Talkgroups, beide Zeitschlitze)":
        "monitor on/off (DMR: all talkgroups, both timeslots)",
    "Scan starten/stoppen": "start/stop scan",
    "lang: {function}": "long: {function}",
    "Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - {count} Relais mit dem "
    "geringsten Flächenanteil gestrichen (jetzt {now} Kanäle).":
        "Zone '{name}' had {total} channels (limit {limit} per zone) - dropped {count} repeaters "
        "with the smallest coverage share (now {now} channels).",
    "Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - {count} am weitesten "
    "entfernte Relais gestrichen (jetzt {now} Kanäle).":
        "Zone '{name}' had {total} channels (limit {limit} per zone) - dropped the {count} "
        "farthest repeaters (now {now} channels).",
    "Flächenanteil (Radio Horizon)": "Coverage share (Radio Horizon)",
    "Entfernung": "Distance",
    "Volle Zonen kürzen nach:": "Cut full zones by:",
    "Hat eine Geo-, OV- oder Distrikt-Zone mehr Kanäle als das Gerät je Zone erlaubt, "
    "fallen Relais heraus. Flächenanteil: die Relais, die von den wenigsten Sechsecken der "
    "Zone erreicht werden (dann geringere mittlere Qualität, dann Entfernung); ohne Radio "
    "Horizon nach Entfernung. Entfernung: die am weitesten entfernten, wie bisher (eine "
    "Geo-Zone mit einem Punkt nur mit \"Kanäle nach Abstand zu diesem Punkt sortieren\").":
        "When a geo, OV or Distrikt zone has more channels than the device allows per zone, "
        "repeaters are dropped. Coverage share: those the fewest of the zone's hexagons reach "
        "(then lower mean quality, then distance); without Radio Horizon by distance. Distance: "
        "the farthest, as before (a one-point geo zone only with \"Sort channels by distance to this point\").",
    "Einstellungen des Funkgeräts (Roaming je Zone, APRS) zurückgespielt.":
        "Radio settings (roaming per zone, APRS) restored.",
    "Einstellungen des Funkgeräts (Roaming je Zone, APRS) nicht zurückgespielt: {message}":
        "Radio settings (roaming per zone, APRS) not restored: {message}",
    "wird berechnet…": "calculating…",
    "noch nicht berechnet": "not calculated yet",
    "keine Zonen": "no zones",
    "(gekürzt)": "(cut)",
    "Nicht in der Roamingliste, aber in der Zone ({count}):": "Not in the roaming list, but in the zone ({count}):",
    "Roamingliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} Kanäle mit dem "
    "geringsten Flächenanteil herausgenommen; sie bleiben in der Zone.":
        "Roaming list '{name}' had {total} channels (limit {limit}) - removed the {count} channels with "
        "the smallest coverage share; they stay in the zone.",
    "Roamingliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} am weitesten "
    "entfernte Kanäle herausgenommen; sie bleiben in der Zone.":
        "Roaming list '{name}' had {total} channels (limit {limit}) - removed the {count} farthest "
        "channels; they stay in the zone.",
    "Scanliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} Kanäle mit dem "
    "geringsten Flächenanteil herausgenommen; sie bleiben in der Zone.":
        "Scan list '{name}' had {total} channels (limit {limit}) - removed the {count} channels with "
        "the smallest coverage share; they stay in the zone.",
    "Scanliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} am weitesten "
    "entfernte Kanäle herausgenommen; sie bleiben in der Zone.":
        "Scan list '{name}' had {total} channels (limit {limit}) - removed the {count} farthest "
        "channels; they stay in the zone.",
    "Hinweis: Dieses Gerät beherrscht kein analoges APRS. Der APRS-Kanal dient nur "
    "zum Mithören der APRS-Frequenz - das Gerät selbst sendet keine Positionsmeldungen "
    "und wertet empfangene APRS-Meldungen nicht aus.":
        "Note: this radio has no analog APRS. The APRS channel is only for listening to the "
        "APRS frequency - the radio itself sends no position reports and does not decode "
        "received APRS messages.",
    "Wegen des Kanallimits weggefallen ({count}):": "Dropped for the channel limit ({count}):",
    "Nicht in der Scanliste, aber in der Zone ({count}):": "Not in the scan list, but in the zone ({count}):",
    '🛰 Satelliten installieren': '🛰 Install satellites',
    'Schreibt die in den Codeplug-Einstellungen gewählten Satelliten mit frischen Bahndaten (TLE, AMSAT) und ihren FM-Frequenzen (SatNOGS) ins Funkgerät - ohne den Codeplug. Bahndaten altern: alle ein bis zwei Wochen erneuern.': 'Writes the satellites chosen in the codeplug settings with fresh orbital data (TLE, AMSAT) and their FM frequencies (SatNOGS) into the radio - without the codeplug. Orbital data ages: renew it every one or two weeks.',
    'Satelliten installieren': 'Install satellites',
    'Lade Bahndaten und schreibe Satelliten…': 'Loading orbital data and writing satellites…',
    'Satelliten': 'Satellites',
    'Liste laden': 'Load list',
    'Lädt Bahndaten (AMSAT) und FM-Frequenzen (SatNOGS) neu.': 'Downloads orbital data (AMSAT) and FM frequencies (SatNOGS) again.',
    '🛰 Jetzt ins Funkgerät…': '🛰 Into the radio now…',
    'Schreibt die gewählten Satelliten mit frischen Bahndaten ins Funkgerät, ohne den Codeplug.': 'Writes the chosen satellites with fresh orbital data into the radio, without the codeplug.',
    'AMSAT-Statusmeldungen je Tag (UTC):': 'AMSAT status reports per day (UTC):',
    '🛰 Satelliten installieren…': '🛰 Install satellites…',
    'Satelliten per Kabel oder USB ins Funkgerät schreiben': 'Write satellites into the radio by cable or USB',
    'Keine Satelliten gewählt - in den Codeplug-Einstellungen unter „Satelliten“ auswählen und speichern.': 'No satellites chosen - choose them in the codeplug settings under "Satellites" and save.',
    'FERTIG - Satelliten sind im Funkgerät und geprüft.': 'DONE - the satellites are in the radio and verified.',
    'FM-Satelliten für den Satelliten-Bildschirm des Funkgeräts: Überflüge und Doppler-Korrektur. Nur Satelliten mit Bändern und Betriebsarten dieses Geräts, dazu die Statusmeldungen des letzten Tages (Tooltip: je Tag). Bahndaten: AMSAT; Frequenzen: SatNOGS DB (db.satnogs.org), CC BY-SA 4.0; Status: AMSAT Satellite Status (status.amsat.org), CC BY 4.0.': "FM satellites for the radio's satellite screen: passes and Doppler correction. Only satellites with this radio's bands and modes, with the latest day's status reports (tooltip: per day). Orbital data: AMSAT; frequencies: SatNOGS DB (db.satnogs.org), CC BY-SA 4.0; status: AMSAT Satellite Status (status.amsat.org), CC BY 4.0.",
    'Lade Satellitenliste…': 'Loading satellite list…',
    '{count} von {capacity} gewählt': '{count} of {capacity} chosen',
    'Die Satelliten des Funkgeräts werden durch {count} gewählte ersetzt (Bahndaten von AMSAT, Frequenzen von SatNOGS, beides wird jetzt geladen). Der Codeplug bleibt. Vorher werden die Satellitendaten des Funkgeräts nach\n{backup_dir}\ngesichert. Fortfahren?': "The radio's satellites are replaced by {count} chosen ones (orbital data from AMSAT, frequencies from SatNOGS, both downloaded now). The codeplug stays. The radio's satellite data is backed up to\n{backup_dir}\nfirst. Continue?",
    'Keiner der gewählten Satelliten passt zu Bändern und Betriebsarten des Funkgeräts oder hat aktuelle Bahndaten.': "None of the chosen satellites fits the radio's bands and modes or has current orbital data.",
    'Liste noch nicht geladen': 'list not loaded yet',
    'Satelliten: {names}': 'Satellites: {names}',
    'Sicherung der vorherigen Satellitendaten: {path}': 'Backup of the previous satellite data: {path}',
    'Uhr des Funkgeräts auf UTC gestellt.': "Radio's clock set to UTC.",
    'Keine AMSAT-Statusmeldungen in den letzten {days} Tagen.': 'No AMSAT status reports in the last {days} days.',
    'Liste nicht geladen: {message}': 'List not loaded: {message}',
    'Schreibt nur die Satelliten (Bahndaten und Frequenzen); Codeplug und Einstellungen bleiben. Funkgerät mit {firmware} einschalten und per USB oder Programmierkabel anschließen.': 'Writes only the satellites (orbital data and frequencies); codeplug and settings stay. Switch on the radio with {firmware} and connect it by USB or programming cable.',
    '{count} gewählte Satelliten übersprungen (Band oder Betriebsart des Funkgeräts, Kapazität oder keine Bahndaten).': "{count} chosen satellites skipped (the radio's band or mode, capacity, or no orbital data).",
    'Achtung: die ältesten Bahndaten sind {days:.0f} Tage alt.': 'Note: the oldest orbital data is {days:.0f} days old.',
    'Uhr des Funkgeräts nicht gestellt: {message} - Datum und Uhrzeit (UTC) am Funkgerät prüfen, sonst stimmen die Überflüge nicht.': "Radio's clock not set: {message} - check date and time (UTC) on the radio, or the passes are wrong.",
    'Bahndaten im Cache älter als {days:.0f} Tage': 'cached orbital data older than {days:.0f} days',
    'Katalognummer {number} (nicht in der Liste)': 'Catalog number {number} (not in the list)',
    'Das Funkgerät fasst höchstens {capacity} Satelliten.': 'The radio holds at most {capacity} satellites.',
    'auf {up:.3f} / ab {down:.3f} MHz': 'up {up:.3f} / down {down:.3f} MHz',
    'nur Bake': 'beacon only',
    'nicht gehört': 'not heard',
    'Crew aktiv': 'crew active',
    'APRS über Satellit: Positionsbake nur während eines Überflugs und höchstens alle 1-2 Minuten senden (PTT auf dem Satelliten-Bildschirm sendet sofort eine); der Pfad ist der Alias des Satelliten, kein WIDE.': "APRS via satellite: send a position beacon only during a pass and at most every 1-2 minutes (PTT on the satellite screen sends one at once); the path is the satellite's alias, no WIDE.",
    'Lizenziert unter der GNU General Public License v3 (GPLv3) - die Datei LICENSE liegt dem Programm bei.': 'Licensed under the GNU General Public License v3 (GPLv3) - the LICENSE file comes with the program.',
    'Geländedaten: Copernicus WorldDEM-30 © DLR e.V. 2010-2014 und © Airbus Defence and Space GmbH 2014-2018, bereitgestellt unter COPERNICUS von der Europäischen Union und der ESA; alle Rechte vorbehalten.': 'Terrain data: produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.',
    'DOK-Positionen: GeoNames (CC BY 4.0). APRS-Symbole: hessu/aprs-symbols über OK-DMR/aprs-symbols.': 'DOK positions: GeoNames (CC BY 4.0). APRS symbols: hessu/aprs-symbols via OK-DMR/aprs-symbols.',
    'Lizenzen Dritter…': 'Third-party licenses…',
    'Lizenzen Dritter': 'Third-party licenses',
    'Über Qt…': 'About Qt…',
    'Über Qt': 'About Qt',
    'cpgen steht unter der GPLv3. Diese Programme und Daten anderer liegen bei, jeweils unter ihrer eigenen Lizenz.': 'cpgen is licensed under the GPLv3. These programs and data by others come with it, each under its own license.',
    '⬆ Firmware aktualisieren…': '⬆ Update firmware…',
    'Liest den Firmware-Stand des Funkgeräts, zeigt ob es einen neueren gibt und übergibt an das offizielle Werkzeug des Projekts.': "Reads the radio's firmware version, shows whether a newer one exists and hands over to the project's official tool.",
    'Firmware aktualisieren': 'Update firmware',
    'Firmware-Stand': 'Firmware version',
    'Prüfe den neuesten Stand…': 'Checking the newest version…',
    'Lade herunter…': 'Downloading…',
    'Vorher den Codeplug des Funkgeräts sichern.': "Back up the radio's codeplug first.",
    'OpenGD77-CPS (Windows) starten, unter „Extras“ den „Firmware Loader“ öffnen und den Funkgerätetyp wählen.': 'Start the OpenGD77 CPS (Windows), open "Firmware Loader" under "Extras" and pick the radio type.',
    'Danach das Funkgerät neu starten und den Codeplug wieder übertragen, falls er fehlt.': 'Then restart the radio and transfer the codeplug again if it is missing.',
    'Firmware-Stand lesen': 'Read firmware version',
    'Firmware-Stand per Kabel oder USB lesen': 'Read the firmware version over cable or USB',
    '🌐 Web-Flasher öffnen (Update)': '🌐 Open the web flasher (Update)',
    '⬇ Firmware und Spenderdatei herunterladen': '⬇ Download firmware and donor file',
    'Im Funkgerät: noch nicht gelesen.': 'In the radio: not read yet.',
    'Der Stand dieses Funkgeräts lässt sich nicht lesen (keine Kabelverbindung in cpgen).': "This radio's version cannot be read (no cable connection in cpgen).",
    'Funkgerät in den Modus zum Aktualisieren der Firmware bringen (Tasten: siehe OpenGD77-Anleitung).': 'Put the radio into firmware update mode (keys: see the OpenGD77 user guide).',
    'Windows braucht dafür den STM-DFU-Treiber (DfuSe), falls er fehlt.': 'Windows needs the STM DFU driver (DfuSe) for this, if it is missing.',
    'Der RadioFoundry Web-Flasher baut die Firmware passend zum Funkgerät (Variante, Sprachen) und spielt sie ein. Er braucht Chrome oder Edge. cpgen hat den Anschluss geschlossen; im Web-Flasher „Update“ denselben Anschluss wählen.': 'The RadioFoundry web flasher builds the firmware for the radio (variant, languages) and installs it. It needs Chrome or Edge. cpgen has closed the port; in the web flasher\'s "Update" pick the same port.',
    'Firmware-Datei:': 'Firmware file:',
    'Im Funkgerät: {git} vom {build}.': 'In the radio: {git} of {build}.',
    'Nur beim ersten Mal: „Select official firmware (donor) file“ und die Spenderdatei wählen: {file}': 'First time only: "Select official firmware (donor) file" and pick the donor file: {file}',
    '„Select Open firmware file & Update“ und die Firmware-Zip wählen: {file}': '"Select Open firmware file & Update" and pick the firmware zip: {file}',
    'cpgen flasht keine Firmware selbst: Es liest den Stand des Funkgeräts, vergleicht ihn mit dem neuesten und übergibt an das offizielle Werkzeug von {firmware}. Eine Firmware-Installation geschieht auf eigenes Risiko - vorher den Codeplug sichern.': "cpgen flashes no firmware itself: it reads the radio's version, compares it with the newest and hands over to {firmware}'s official tool. Installing firmware is at your own risk - back up the codeplug first.",
    'Neuester Stand (RadioFoundry main): {git} vom {date}.': 'Newest version (RadioFoundry main): {git} of {date}.',
    'Neue Firmware einspielen': 'Install new firmware',
    'Aktuell - nichts zu tun.': 'Up to date - no update needed.',
    '(noch nicht heruntergeladen)': '(not downloaded yet)',
    'Liest nur, welche Firmware läuft; am Funkgerät ändert sich nichts. Funkgerät mit {firmware} einschalten und per USB oder Programmierkabel anschließen.': 'Only reads which firmware runs; nothing on the radio changes. Switch the radio with {firmware} on and connect it by USB or programming cable.',
    'Neuester Stand nicht abrufbar: {message}': 'Newest version not available: {message}',
    'Stand im Funkgerät ist GitHub unbekannt (selbst gebaut?) - Vergleich nicht möglich.': "GitHub does not know the radio's version (own build?) - no comparison possible.",
    'Neueste Version (opengd77.com): {name} vom {date}.': 'Newest version (opengd77.com): {name} of {date}.',
    'Neuere Firmware vorhanden.': 'Newer firmware available.',
    'Erstellungsdatum der Firmware im Funkgerät nicht erkannt - Vergleich nicht möglich.': "Build date of the radio's firmware not recognized - no comparison possible.",
    'Neuere Firmware vorhanden: {count} Änderungen seit dem Stand im Funkgerät.': "Newer firmware available: {count} changes since the radio's version.",
    'Die zwei kleinen Tasten neben der PTT halten und das Funkgerät einschalten.': 'Hold the two small buttons next to the PTT and switch the radio on.',
    'Die zwei kleinen Tasten unter der PTT halten und das Funkgerät einschalten.': 'Hold the two small buttons below the PTT and switch the radio on.',
    'Die orange Taste S1 (Call) und die schwarze Taste Fn (Moni/S2) neben der PTT halten und das Funkgerät einschalten.': 'Hold the orange S1 (Call) and the black Fn (Moni/S2) buttons beside the PTT and switch the radio on.',
    'P1 und die orange Taste halten und 12 V anlegen (beim Aktualisieren reicht: beide halten und mit der grünen Taste einschalten).': 'Hold P1 and the orange button while applying 12 V (for an update it is enough to hold both and switch on with the green button).',
    'Die zwei oberen Seitentasten (S1 und PTT) halten und das Funkgerät einschalten.': 'Hold the two upper side buttons (S1 and PTT) and switch the radio on.',
    'Aktualisieren': 'Refresh',
    "Keine Rechtsberatung. Maßgeblich ist die aktuelle Fassung der Bundesnetzagentur.": "Not legal advice. The current version published by the Bundesnetzagentur is what counts.",
    "PMR446 (446,0-446,2 MHz): Allgemeinzuteilung Vfg. 91/2025 für Funkanwendungen geringer Reichweite (Band 83, gültig bis 31.12.2035). 500 mW ERP. Nur Handfunkgeräte mit fest eingebauter Antenne; keine Basisstation, kein Relais, nur direkt von Gerät zu Gerät.": "PMR446 (446.0-446.2 MHz): general assignment Vfg. 91/2025 for short-range devices (band 83, valid until 2035-12-31). 500 mW ERP. Handheld radios with a built-in antenna only; no base station, no repeater, device to device only.",
    "Freenet (149,025-149,1125 MHz): Allgemeinzuteilung Vfg. 45/2025 (korrigiert durch Mitt. 193/2025), gültig vom 01.10.2025 bis 30.09.2035. 12,5-kHz-Kanäle analog oder digital, 1 W ERP (0,5 W im 10-km-Streifen an der Grenze zu Belgien und Polen). Nur Handfunkgeräte mit eigener Stromversorgung und eingebauter oder aufgesteckter Antenne; keine ortsfesten Stationen, kein Relais, kein Gateway, keine Internetanbindung, keine Dauersendung.": "Freenet (149.025-149.1125 MHz): general assignment Vfg. 45/2025 (corrected by Mitt. 193/2025), valid from 2025-10-01 to 2035-09-30. 12.5 kHz channels, analog or digital, 1 W ERP (0.5 W within 10 km of the Belgian and Polish borders). Handheld radios with their own power supply and a built-in or plug-in antenna only; no fixed stations, no repeater, no gateway, no internet link, no continuous transmission.",
    "LPD433 (433,05-434,79 MHz): Allgemeinzuteilung Vfg. 91/2025 für Funkanwendungen geringer Reichweite, 10 mW ERP mit begrenzter Sendedauer.": "LPD433 (433.05-434.79 MHz): general assignment Vfg. 91/2025 for short-range devices, 10 mW ERP with a limited transmit time.",
    "Trotzdem erlauben": "Allow anyway",
    "Jede Allgemeinzuteilung gilt nur für Funkgeräte, die dafür nach dem Funkanlagengesetz (FuAG) konform sind (§ 99 Abs. 6 TKG). Ein Amateurfunkgerät mit abnehmbarer Antenne und höherer Leistung ist das nicht: Senden damit ist in Deutschland verboten. Empfangen ist erlaubt. In anderen Ländern gelten eigene Regeln.": "Every general assignment covers only radios that conform for that use under the Radio Equipment Act (FuAG, § 99 (6) TKG). An amateur radio with a detachable antenna and more power does not: transmitting with it is forbidden in Germany. Receiving is allowed. Other countries have their own rules.",
    "Rechtslage: {band}": "Legal frame: {band}",
    "Senden auf {band} erlauben?": "Allow transmitting on {band}?",
    "Senden erlauben (in DL verboten)": "Allow transmitting (forbidden in Germany)",
    "Aus: nur Empfang (Standard). An: die Kanäle dürfen senden. cpgen wählt die höchste Leistungsstufe, die mit einer 40-cm-Gummiantenne erlaubt bleibt, sonst die kleinste des Geräts. In Deutschland mit einem Amateurfunkgerät verboten. Keine Rechtsberatung.": "Off: receive only (default). On: the channels may transmit. cpgen picks the highest power level that stays allowed with a 40 cm rubber whip antenna, else the radio's lowest. Forbidden in Germany with an amateur radio. Not legal advice.",
    "Rechtslage": "Legal frame",
    "Du erlaubst das Senden auf {band}. In Deutschland ist das mit einem Amateurfunkgerät verboten: Die Allgemeinzuteilung gilt nur für Geräte, die für diesen Funkdienst zugelassen sind. cpgen wählt die höchste Leistungsstufe, die mit einer 40-cm-Gummiantenne erlaubt bleibt, sonst die kleinste des Geräts; die erlaubte Leistung kann trotzdem überschritten sein (LPD433: 10 mW). Du allein bist verantwortlich.": "You are allowing transmitting on {band}. In Germany this is forbidden with an amateur radio: the general assignment covers only radios approved for this service. cpgen picks the highest power level that stays allowed with a 40 cm rubber whip antenna, else the radio's lowest; the allowed power can still be exceeded (LPD433: 10 mW). You alone are responsible.",
    "Rechtslage bei der Bundesnetzagentur": "Legal frame at the Bundesnetzagentur",
    "Wählt alle Satelliten der Liste, so viele das Funkgerät fasst.": "Selects every satellite in the list, as many as the radio holds.",
    "Punkt: Status des letzten Tages - grün aktiv, gelb nur Bake, rot nicht gehört, blau Crew aktiv, grau keine Meldung.": "Dot: status of the latest day - green heard, yellow telemetry only, red not heard, blue crew active, grey no report.",
    "keine Bahndaten": "no orbit data",
    "{hours:.0f} h": "{hours:.0f} h",
    "{days:.0f} Tage": "{days:.0f} days",
    "Bahndaten {age} alt": "orbit data {age} old",
    "⛔ Bahndaten {age} alt - zu alt": "⛔ orbit data {age} old - too old",
    "Bahndaten älter als {days:.0f} Tage: Überflüge und Doppler stimmen nicht mehr. AMSAT liefert für diesen Satelliten keine neueren.": "Orbit data older than {days:.0f} days: passes and Doppler are no longer right. AMSAT has no newer data for this satellite.",
    "⚠ Bahndaten {age} alt": "⚠ orbit data {age} old",
    "Bahndaten älter als {days:.0f} Tage: Überflugzeiten werden ungenau.": "Orbit data older than {days:.0f} days: pass times become inaccurate.",
    "Achtung: alte Bahndaten bei AMSAT (keine neueren): {names}": "Note: old orbit data at AMSAT (no newer): {names}",
    "{count} davon mit alten Bahndaten (⚠/⛔)": "{count} of them with old orbit data (⚠/⛔)",
    "{name} {days:.0f} Tage": "{name} {days:.0f} days",
    "Betriebsfunk einschalten": "Switch business radio on",
    "Betriebsfunk ausschalten": "Switch business radio off",
    "Betriebsfunk: {count} aktive Kanäle": "Business radio: {count} active channels",
    "Seefunkkanäle in den Betriebsfunk übernommen (nur Empfang)": "Marine channels moved into business radio (receive only)",
    "Senden auf Betriebsfunkfrequenzen ist nur mit einer eigenen Frequenzzuteilung der Bundesnetzagentur und einem für diesen Einsatz konformen Funkgerät erlaubt. cpgen stellt die höchste Leistungsstufe ein, die die zulässige Strahlungsleistung (ERP) einhält, sonst die kleinste, und nennt die zulässige Höchstleistung. Keine Rechtsberatung.": "Transmitting on business radio frequencies is allowed only with your own frequency assignment from the Bundesnetzagentur and a radio that conforms for this use. cpgen sets the highest power level that keeps the allowed radiated power (ERP), else the lowest, and names the maximum allowed power. Not legal advice.",
    "Eigene Betriebsfunk-Liste (statt der globalen)": "Own business radio list (instead of the global one)",
    "Betriebsfunk": "Business radio",
    "Betriebsfunk aktivieren (kein Amateurfunk)": "Enable business radio (not amateur radio)",
    "Betriebsfunk aktivieren": "Enable business radio",
    "Betriebsfunk ist kein Amateurfunk. Senden nur mit eigener Frequenzzuteilung der Bundesnetzagentur und einem für diesen Einsatz konformen Funkgerät; hören nur, was für die Allgemeinheit bestimmt ist (§ 5 TDDDG). Alle Kanäle sind zunächst aus und nur Empfang; sie kommen nie in eine Scanliste. Keine Rechtsberatung.\n\nDie Tabs „Betriebsfunk“ erscheinen danach global und in jedem Codeplug.": "Business radio is not amateur radio. Transmit only with your own frequency assignment from the Bundesnetzagentur and a radio that conforms for this use; listen only to what is meant for the general public (§ 5 TDDDG). All channels start off and receive only; they never go into a scan list. Not legal advice.\n\nThe \"Business radio\" tabs then appear globally and in every codeplug.",
    "Aktivieren": "Enable",
    "+ Eigener Kanal": "+ Own channel",
    "Eigenen Kanal entfernen": "Remove own channel",
    "Rechtslage…": "Legal frame…",
    "eigener Kanal": "own channel",
    "Senden auf Betriebsfunk": "Transmitting on business radio",
    "Betriebsfunk (global)": "Business radio (global)",
    "Betriebsfunk ist kein Amateurfunk. Senden nur mit eigener Frequenzzuteilung der Bundesnetzagentur und einem für diesen Einsatz konformen Funkgerät (EU-Konformitätserklärung) - ein zum Senden freigeschaltetes Amateurfunkgerät genügt nicht. Hören nur, wo die Aussendung für die Allgemeinheit bestimmt ist (§ 5 TDDDG), etwa vom Veranstalter für Zuschauer veröffentlichte Frequenzen; Inhalt und Tatsache des Empfangs anderer Nachrichten nie weitergeben. Betriebsfunkkanäle kommen nie in eine Scanliste. Keine Rechtsberatung - jede Nutzung selbst prüfen.": "Business radio is not amateur radio. Transmit only with your own frequency assignment from the Bundesnetzagentur and a radio that conforms for this use (EU declaration of conformity) - an amateur radio unlocked for transmitting is not enough. Listen only where the transmission is meant for the general public (§ 5 TDDDG), such as frequencies an organizer published for spectators; never pass on the content of other messages or the fact that you received them. Business radio channels never go into a scan list. Not legal advice - check every use yourself.",
    "Eigener Kanal": "Own channel",
    "Quelle: {source}, Stand {edition}, abgerufen {retrieved}": "Source: {source}, edition {edition}, retrieved {retrieved}",
    "{radio} ist nicht für Betriebsfunk erklärt: die Konformitätserklärung deckt nur Amateurfunk, oder die Firmware ist nicht die des Herstellers. Mit diesem Gerät darf auf Betriebsfunk nicht gesendet werden.": "{radio} is not declared for business radio: its declaration of conformity covers amateur radio only, or the firmware is not the manufacturer's. This radio must not transmit on business radio.",
    "Gilt für jedes Codeplug ohne eigene Betriebsfunk-Liste - auch für Funkgeräte, die nicht für Betriebsfunk erklärt sind.": "Applies to every codeplug without its own business radio list - also to radios not declared for business radio.",
    "Dieses Funkgerät": "This radio",
    "Für {radio} ist keine Konformitätserklärung für Betriebsfunk bekannt. Konformitätserklärung prüfen.": "No declaration of conformity for business radio is known for {radio}. Check the declaration of conformity.",
    "dieses Funkgerät": "this radio",
    "{radio} gilt als Betriebsfunkgerät (angenommen, nicht geprüft).": "{radio} counts as a business radio (assumed, not checked).",
    "bis {date}": "until {date}",
    "Senden": "Transmit",
    "Abschnitt": "Section",
    "Bandbreite (kHz)": "Bandwidth (kHz)",
    "max. ERP (W)": "max. ERP (W)",
    "CTCSS RX (Hz)": "CTCSS RX (Hz)",
    "CTCSS TX (Hz)": "CTCSS TX (Hz)",
    "CTCSS/DCS RX": "CTCSS/DCS RX",
    "CTCSS/DCS TX": "CTCSS/DCS TX",
    "Zeitschlitz": "Timeslot",
    "Kontakt (ID)": "Contact (ID)",
    "CTCSS in Hz (67.0) oder DCS (D023N, invertiert D023I)": "CTCSS in Hz (67.0) or DCS (D023N, inverted D023I)",
    "DMR-Zeitschlitz 1 oder 2": "DMR timeslot 1 or 2",
    "DMR-Gruppenruf-ID, an die der Kanal sendet": "DMR group call ID the channel transmits to",
    "Eigene Position auf der Karte": "Own position on the map",
    "Am Funkgerät eintragen: Radio info > Location - {where} (Nord/Süd mit Hoch/Runter, Ost/West mit SK2 + Hoch/Runter). cpgen kann die Position nicht ins Gerät schreiben.": "Enter on the radio: Radio info > Location - {where} (north/south with Up/Down, east/west with SK2 + Up/Down). cpgen cannot write the position into the radio.",
    "Eigene Position": "Own position",
    "Feste Position verwenden": "Use a fixed position",
    "Auf der Karte wählen…": "Pick on the map…",
    "Dieses Funkgerät hat kein GPS: erst unter „Satelliten“ > „Eigene Position“ die feste Position eintragen - ohne sie berechnet es keine Überflüge.": "This radio has no GPS: first enter the fixed position under \"Satellites\" > \"Own position\" - without it the radio computes no passes.",
    "Klick in die Karte setzt die eigene Position.": "A click on the map sets your own position.",
    "Noch keine Position gewählt.": "No position picked yet.",
    "N": "N",
    "S": "S",
    "O": "E",
    "W": "W",
    "Breite": "Latitude",
    "Länge": "Longitude",
    "Höhe": "Altitude",
    "Pflicht: Dieses Funkgerät hat kein GPS und kennt seine Position nur von hier - ohne sie berechnet es keine Überflüge. Erst dann lassen sich Satelliten installieren.": "Required: this radio has no GPS and knows its position only from here - without it the radio computes no passes. Satellites can be installed only once it is set.",
    "Optional: für ein Funkgerät ohne GPS-Empfang (z. B. im Haus). Ohne GPS ist sie Pflicht.": "Optional: for a radio without GPS reception (e.g. indoors). Without GPS it is required.",
    "Edge gehört zu Windows 10 und 11; fehlt es, Chrome installieren: https://www.google.com/chrome/ - oder in der Eingabeaufforderung: winget install Google.Chrome": "Edge comes with Windows 10 and 11; if it is missing, install Chrome: https://www.google.com/chrome/ - or in a command prompt: winget install Google.Chrome",
    "Chrome von https://www.google.com/chrome/ laden und in „Programme“ ziehen - oder mit Homebrew: brew install --cask google-chrome": "Download Chrome from https://www.google.com/chrome/ and drag it into \"Applications\" - or with Homebrew: brew install --cask google-chrome",
    "Chrome von https://www.google.com/chrome/ laden: Debian/Ubuntu das .deb-Paket (sudo apt install ./google-chrome-stable_current_amd64.deb), Fedora/openSUSE das .rpm-Paket (sudo dnf install ./google-chrome-stable_current_x86_64.rpm). Danach cpgen neu öffnen.": "Download Chrome from https://www.google.com/chrome/: on Debian/Ubuntu the .deb package (sudo apt install ./google-chrome-stable_current_amd64.deb), on Fedora/openSUSE the .rpm package (sudo dnf install ./google-chrome-stable_current_x86_64.rpm). Then open cpgen again.",
    "Chrome oder Edge nicht gefunden": "Chrome or Edge not found",
    "Diese Seite braucht WebSerial, das nur Chrome und Edge haben (Firefox und Safari nicht).": "This page needs WebSerial, which only Chrome and Edge have (Firefox and Safari do not).",
    "Trotzdem im Standardbrowser öffnen": "Open in the default browser anyway",
    "Welche Datei? Der Name ohne Zusatz ist die richtige für die meisten Geräte - mit und ohne GPS dieselbe, es gibt keine eigene GPS-Firmware. „_Japanese“ hat nur japanische und englische Menüs (für deutsche Menüs die Datei ohne „_Japanese“). „_10W_PLUS“ nur für die Ausführung „10W Plus“ des MD-UV380 (Typenschild prüfen); ein RT3S oder MD-UV380 mit 5 W nimmt die Datei ohne Zusatz.": "Which file? The name without a suffix is the right one for most radios - the same with or without GPS, there is no separate GPS firmware. \"_Japanese\" has Japanese and English menus only (for other menu languages take the file without \"_Japanese\"). \"_10W_PLUS\" only for the MD-UV380's \"10W Plus\" version (check the type label); an RT3S or MD-UV380 with 5 W takes the file without a suffix.",
    "DM-1801/DM-1801A: nur Hardware Version 1 - die Geräte ab 2022 haben andere Elektronik und vertragen OpenGD77 nicht.": "DM-1801/DM-1801A: hardware version 1 only - the radios from 2022 on have different electronics and do not take OpenGD77.",
    ", Menüs nur Japanisch und Englisch": ", Japanese and English menus only",
    "Mehrere Gerätenamen: die Datei zum Namen auf dem Typenschild wählen ({names}).": "Several radio names: pick the file for the name on the type label ({names}).",
    ", Ausführung „10W Plus“": ", \"10W Plus\" version",
    "Diese Datei: für {radio}": "This file: for {radio}",
    "Neuer Codeplug (Assistent)": "New codeplug (wizard)",
    "erlaubt": "allowed",
    "nur Empfang": "receive only",
    "Betriebsfunk (kein Amateurfunk)": "Business radio (not amateur radio)",
    "Kein Amateurfunk. Senden nur mit einer Frequenzzuteilung der Bundesnetzagentur und einem Gerät, dessen EU-Konformitätserklärung den nichtöffentlichen mobilen Landfunk abdeckt - ein für Amateurfunk gebautes oder freigeschaltetes Gerät erfüllt das nicht.": "Not amateur radio. Transmit only with a frequency assignment of the Bundesnetzagentur and a radio whose EU declaration of conformity covers private land mobile radio - a radio built for or unlocked from amateur radio does not.",
    "Mithören (§ 5 TDDDG): nur Nachrichten, die für einen selbst, für Funkamateure, die Allgemeinheit oder einen unbestimmten Personenkreis bestimmt sind. Den Inhalt anderer Nachrichten und die Tatsache ihres Empfangs nie weitergeben.": "Listening (§ 5 TDDDG): only messages meant for you, for radio amateurs, for the general public or an indefinite group of people. Never pass on the content of other messages, nor the fact that you received them.",
    "Diese Kanäle sind in keiner Scanliste. „nur Empfang“: das Gerät sendet auf dem Kanal nicht. „erlaubt“: Senden ist eingestellt - mit der Leistungsstufe, die zur zulässigen Strahlungsleistung (ERP) passt, sonst mit der kleinsten; die ERP der Zuteilung prüfen.": "These channels are in no scan list. \"receive only\": the radio does not transmit on the channel. \"allowed\": transmitting is set - at the power level that fits the allowed radiated power (ERP), else at the lowest; check the ERP your assignment allows.",
    "Keine Rechtsberatung; es gelten die aktuellen Texte der Bundesnetzagentur.": "Not legal advice; the current texts of the Bundesnetzagentur count.",
    "Geo-Zone {zone} an": "Geo zone {zone} on",
    "Geo-Zone {zone} aus": "Geo zone {zone} off",
    "{codeplug}: {key} = {value}": "{codeplug}: {key} = {value}",
    "Neuer Codeplug {name}": "New codeplug {name}",
    "{codeplug}: Gerät {manufacturer} {model}": "{codeplug}: radio {manufacturer} {model}",
    "Codeplug {source} kopiert als {name}": "Codeplug {source} copied as {name}",
    "Codeplug {name} entfernen": "Remove codeplug {name}",
    "Position nicht gesetzt: {message} - am Funkgerät unter Settings > Location > Fixed position eintragen.": "Position not set: {message} - enter it on the radio under Settings > Location > Fixed position.",
    "cpgen schreibt die Position {where} beim Installieren der Satelliten als feste Position ins Funkgerät. Die Höhe ({altitude} m) einmal am Funkgerät unter Settings > Location > Fixed position eintragen - ohne Höhe berechnet es keine Überflüge.": "cpgen writes the position {where} into the radio as its fixed position when it installs the satellites. Enter the altitude ({altitude} m) once on the radio under Settings > Location > Fixed position - without it the radio computes no passes.",
    "Feste Position im Funkgerät gesetzt: {where}. Die Höhe ({altitude} m) einmal am Funkgerät unter Settings > Location > Fixed position eintragen - ohne Höhe berechnet es keine Überflüge.": "Fixed position set in the radio: {where}. Enter the altitude ({altitude} m) once on the radio under Settings > Location > Fixed position - without it the radio computes no passes.",
    "Höhe über dem Meeresspiegel; ein Klick in die Karte setzt sie aus dem Geländemodell (Copernicus DEM).": "Altitude above sea level; a click on the map sets it from the terrain model (Copernicus DEM).",
    "Höhe wird aus dem Geländemodell geholt…": "Fetching the altitude from the terrain model…",
    "Höhe nicht aus dem Geländemodell: {message} - bitte eintragen.": "No altitude from the terrain model: {message} - please enter it.",
    "keine Daten für diesen Punkt": "no data for this point",
    "Geländehöhe aus Copernicus DEM GLO-30.": "Ground altitude from Copernicus DEM GLO-30.",
    "APRS:": "APRS:",
    "Betriebsfunk-Konformität:": "Business radio conformity:",
    "Eigenschaften des Funkgeräts": "Radio properties",
    "Portierung läuft, noch kein Release": "port in progress, not released",
    "geplant, noch keine Firmware": "planned, no firmware yet",
    "Betriebsarten:": "Modes:",
    "Sendebereiche:": "Transmit ranges:",
    "Kanäle:": "Channels:",
    "Zonen × Kanäle je Zone:": "Zones × channels per zone:",
    "Kontakte:": "Contacts:",
    "RX-Gruppenlisten × Einträge:": "RX group lists × entries:",
    "Namenslänge:": "Name length:",
    "Scanlisten × Kanäle:": "Scan lists × channels:",
    "DMR-Roaming-Zonen:": "DMR roaming zones:",
    "GPS-Roaming-Zonen:": "GPS roaming zones:",
    "GPS:": "GPS:",
    "Satelliten:": "Satellites:",
    "Programmierung:": "Programming:",
    "Bluetooth": "Bluetooth",
    "Firmware-Stand:": "Firmware status:",
    "DMR-Roaming:": "DMR roaming:",
    "analog": "analog",
    "Gerade dran: die Zonen der geladenen Codeplugs.": "Working on: the zones of the loaded codeplugs.",
    "Gerade dran: alle DOKs (jede OV-Zelle), damit jede DOK- und Distrikt-Zone später sofort aus dem Cache kommt.": "Working on: all DOKs (every OV cell), so every DOK and district zone later comes straight from the cache.",
    "{done} von {total} fertig, {eta} (Tempo der letzten zwei Stunden).": "{done} of {total} done, {eta} (rate of the last two hours).",
    "{lists} (zurzeit aus)": "{lists} (currently off)",
    "{zones}, {channels} Roaming-Kanäle": "{zones}, {channels} roaming channels",
    "auf normalen Zonen, {channels} Kanäle je Liste": "on normal zones, {channels} channels per list",
    "Gesamt %p%": "Total %p%",
    "Gesamt: %v/%m Zonen und OV-Zellen (%p%)": "Total: %v/%m zones and OV cells (%p%)",
    "Nachgerechnet wird, was die Liste nicht abdeckt:": "Computed again is what the list does not cover:",
    "Relais, die neuer sind als die Liste.": "Repeaters newer than the list.",
    "Mitgeliefert: eine fertige Liste der erreichbaren Relais für jede der {cells} OV-Zellen (Stand {built}), gerechnet mit den Standard-Antennenhöhen, gültig für jede Sendeleistung, aus den Quellen ohne API-Schlüssel ({sources}). Sie wird beim Bauen von cpgen erstellt, wo es keine persönlichen Schlüssel gibt.": "Shipped: a ready list of the reachable repeaters for each of the {cells} OV cells (as of {built}), computed with the default antenna heights, valid for any transmit power, from the sources without an API key ({sources}). It is made when cpgen is built, where no personal keys exist.",
    "Jede Einheit ist eine OV-Zelle mit einem Parametersatz ({sets} Sätze aus den Codeplugs). Fertige Einheiten bleiben im Cache; ein Neustart rechnet nur den Rest.": "Each unit is one OV cell with one parameter set ({sets} sets from the codeplugs). Finished units stay in the cache; a restart computes only the rest.",
    "noch {eta}": "{eta} left",
    "Gleiche Eigenschaften:": "Same properties:",
    "Relais aus weiteren eingeschalteten Quellen ({sources}) - die Liste kennt sie nicht.": "Repeaters from further enabled sources ({sources}) - the list does not know them.",
    "{custom} von {sets} Parametersätzen haben eine andere Antennenhöhe oder eine bessere Funkstrecke, als die Liste abdeckt (mehr Antennengewinn, weniger Mindestqualität): Für sie wird jede OV-Zelle gerechnet - das dauert am längsten.": "{custom} of {sets} parameter sets have another antenna height or a better link than the list covers (more antenna gain, less minimum quality): every OV cell is computed for them - this takes longest.",
    "Höchste Leistung des Funkgeräts verwenden": "Use the radio's highest power",
    "Rechnet mit der höchsten Sendeleistung des Geräts im Codeplug, getrennt für 2 m und 70 cm. Ist sie nicht bekannt, gilt die eingetragene Leistung.": "Calculates with the highest transmit power of the codeplug's radio, separately for 2 m and 70 cm. If it is not known, the entered power applies.",
    "kein anderes Gerät": "no other radio",
    "Anruffrequenz": "Calling frequency",
    "Behandelt den Kanal wie die Anruffrequenzen des Bandplans: er kommt in jede GEO-, DOK- und Distrikt-Zone mit Anruffrequenzen und in die CALL/APRS-Zone, steht am Zonenende und wird beim Kürzen einer vollen Zone nie gestrichen. Er wird nicht nach seinem Ort einer Zone zugeteilt und kommt in keine Länderzone.\n\nNutzen, wenn die Frequenz nicht nach dem Ort zugeteilt werden soll - z.B. eine Vereins- oder Treffpunkt-Frequenz, die überall gebraucht wird.": "Treats the channel like the band plan's calling frequencies: it goes into every GEO, DOK and Distrikt zone with calling frequencies and into the CALL/APRS zone, sits at the end of the zone and is never removed when a full zone is cut. It is not assigned to a zone by its location and goes into no country zone.\n\nUse it when the frequency should not be assigned by location - e.g. a club or meeting frequency needed everywhere.",
    "Fest zugeordnete Zonen": "Pinned zones",
    "Der Kanal gehört immer zu den angehakten Zonen, egal wo er liegt; beim Kürzen einer vollen Zone wird er dort nie gestrichen. Er muss in einem Land des Codeplugs liegen. Die Liste zeigt die GEO-, DOK- und Distrikt-Zonen der aktuellen Konfiguration.": "The channel always belongs to the checked zones, wherever it is; when a full zone is cut it is never removed there. It must lie in one of the codeplug's countries. The list shows the GEO, DOK and Distrikt zones of the current configuration.",
    "Keine GEO-, DOK- oder Distrikt-Zonen konfiguriert.": "No GEO, DOK or Distrikt zones configured.",
    "DOK: {name}": "DOK: {name}",
    "Distrikt: {name}": "Distrikt: {name}",
    "GEO: {name}": "GEO: {name}",
    "So kommt der Kanal in Zonen:\n• Er läuft durch die Band-, Modus- und Netzfilter des Codeplugs wie jedes Relais aus den Datenbanken und kommt in eine Länderzone (#) seines Landes.\n• Mit Koordinaten: in jede GEO-Zone, in der er liegt, und in Deutschland in die DOK-Zone des nächsten Ortsverbands (und dessen Distrikt). Mit Ausbreitungsrechnung wird er wie ein Relais gerechnet (Relais-Werte der Geräte-Standardwerte) und kommt zusätzlich in jede GEO-, DOK- und Distrikt-Zone, die er ausreichend versorgt.\n• Ohne Koordinaten, aber mit Ort: Die Position wird aus dem Ortsnamen geschätzt (auf der Karte ein Quadrat) und dann genauso verwendet.\n• Ohne Koordinaten und Ort: nur die Länderzone - keine GEO-, DOK-, Distrikt-Zone und keine Ausbreitungsrechnung.\n• Ist „Zone für alle manuellen Kanäle generieren“ an, kommt er in die Zone „!MANUELLE KANALE“ statt in Länder- und DOK-Zonen.\n• „Anruffrequenz“ (unten): statt nach dem Ort in jede Zone mit Anruffrequenzen.\n• „Fest zugeordnete Zonen“ (unten): immer in den angehakten Zonen.\n• Heißt ein Kanal aus den Datenbanken genauso, bekommt dieser Kanal ein „!“ vorn.\n\nBrandMeister-Hotspots nicht hier anlegen: Ein Hotspot, der bei BrandMeister online ist, kommt automatisch in seine Hotspot-Zone (*) - ohne Einstellung die Zone „My Hotspots“ mit dem eigenen Rufzeichen.": "How the channel gets into zones:\n• It goes through the codeplug's band, mode and network filters like every repeater from the databases, and into a country zone (#) of its country.\n• With coordinates: into every GEO zone it lies in, and in Germany into the DOK zone of the nearest Ortsverband (and its Distrikt). With Radio Horizon it is computed like a repeater (the repeater values of the device defaults) and also goes into every GEO, DOK and Distrikt zone it serves well enough.\n• Without coordinates, with a place: the position is estimated from the place name (a square on the map) and then used the same way.\n• Without coordinates and place: only the country zone - no GEO, DOK or Distrikt zone and no Radio Horizon.\n• With \"Generate a zone for all manual channels\" on, it goes into the zone \"!MANUELLE KANALE\" instead of the country and DOK zones.\n• \"Calling frequency\" (below): into every zone with calling frequencies instead of by location.\n• \"Pinned zones\" (below): always in the checked zones.\n• If a channel from the databases has the same name, this channel gets a \"!\" in front.\n\nDo not enter BrandMeister hotspots here: a hotspot that is online at BrandMeister goes into its hotspot zone (*) by itself - without settings the zone \"My Hotspots\" with your own callsign.",
    "Weicht vom Standard ab: Für diese Werte liefert cpgen keine vorberechneten DOK-Daten mit. Codeplugs mit DOK- oder Distrikt-Zonen rechnen dann jede OV-Zelle selbst - das verlangsamt die Berechnung deutlich (die Hintergrund-Vorberechnung aller DOKs dauert dann Tage).": "Differs from the default: cpgen ships no precomputed DOK data for these values. Codeplugs with DOK or Distrikt zones then compute every OV cell themselves - that slows the calculation down considerably (the background precalculation of all DOKs then takes days).",
    "Logfenster schließen": "Close log window",
    "keins (globale Zonen gelten für jeden Codeplug)": "none (global zones apply to every codeplug)",
    "Danach werden die {count} gewählten Satelliten mit frischen Bahndaten (AMSAT) installiert.": "Afterwards the {count} chosen satellites are installed with fresh orbital data (AMSAT).",
    "Satelliten nicht installiert: {message} - mit „Satelliten installieren“ erneut versuchen.": "Satellites not installed: {message} - try again with \"Install satellites\".",
    "Die Firmware im Funkgerät hat keinen Satellitenspeicher ({message}). RadioFoundry baut ihn für Geräte mit Display ein; fehlt er, ist die Firmware älter oder ohne ihn gebaut, oder der Speicherchip wurde nicht erkannt. Abhilfe: Firmware aktualisieren („Firmware aktualisieren…“), dann erneut installieren.": "The radio's firmware has no satellite store ({message}). RadioFoundry builds it in for radios with a display; without it the firmware is older or built without it, or the memory chip was not recognized. Remedy: update the firmware (\"Update firmware…\"), then install again.",
    "Das Funkgerät meldet keinen nutzbaren Datenspeicher (Speicherchip nicht erkannt oder zu klein) und verweigert darum jedes Schreiben: Codeplug, C4FM-Kanäle und Satelliten kommen nicht ins Gerät. Abhilfe: Firmware aktualisieren; bleibt es so, unter Tools > Diagnostics am Funkgerät den Speicher prüfen und den Fehler bei RadioFoundry melden.": "The radio reports no usable data memory (memory chip not recognized or too small) and therefore refuses every write: the codeplug, C4FM channels and satellites do not reach the radio. Fix: update the firmware; if it stays that way, check the memory under Tools > Diagnostics on the radio and report the fault to RadioFoundry.",
    "Das Funkgerät hat in seinem Einstellungsbereich Daten einer anderen Firmware gefunden (z. B. von OpenGD77 vor RadioFoundry). RadioFoundry löscht sie nicht von selbst und verweigert darum jedes Schreiben: Codeplug, C4FM-Kanäle, Einstellungen und Satelliten kommen nicht ins Gerät, Einstellungen gehen beim Neustart verloren. Abhilfe: den Bereich einmal an RadioFoundry übergeben mit „Speicher übergeben…“ (sichert erst den alten Inhalt und die Kalibrierung, dann löscht RadioFoundry den Bereich). Danach erneut übertragen.": "The radio found another firmware's data in its settings area (for example from OpenGD77 before RadioFoundry). RadioFoundry does not erase it by itself and therefore refuses every write: the codeplug, C4FM channels, settings and satellites do not reach the radio, and settings are lost on restart. Fix: hand the area over to RadioFoundry once with \"Hand over storage…\" (it first saves the old contents and the calibration, then RadioFoundry erases the area). Then transfer again.",
    "Speicher übergeben…": "Hand over storage…",
    "Nur nötig, wenn das Funkgerät jedes Schreiben verweigert, weil noch Daten einer anderen Firmware (z. B. OpenGD77) in seinem Einstellungsbereich liegen. Sichert den Bereich und die Kalibrierung, dann löscht RadioFoundry ihn und nutzt ihn selbst.": "Only needed when the radio refuses every write because another firmware's data (for example OpenGD77) is still in its settings area. Saves the area and the calibration, then RadioFoundry erases it and uses it itself.",
    "Speicher übergeben": "Hand over storage",
    "Sichere und übergebe den Einstellungsbereich…": "Saving and handing over the settings area…",
    "FERTIG - der Einstellungsbereich gehört jetzt RadioFoundry. Jetzt den Codeplug übertragen.": "DONE - the settings area now belongs to RadioFoundry. Now transfer the codeplug.",
    "Liegen im Einstellungsbereich des Funkgeräts noch Daten einer anderen Firmware, verweigert RadioFoundry jedes Schreiben. cpgen liest diesen Bereich und die Kalibrierung, sichert sie nach\n{backup_dir}\nund lässt RadioFoundry den Bereich dann löschen und selbst nutzen. Die Daten der anderen Firmware im Bereich gehen dabei im Funkgerät verloren (die Sicherung bleibt), die Kalibrierung bleibt. Gehört der Bereich schon RadioFoundry, geschieht nichts. Fortfahren?": "If another firmware's data is still in the radio's settings area, RadioFoundry refuses every write. cpgen reads this area and the calibration, saves them to\n{backup_dir}\nand then lets RadioFoundry erase the area and use it itself. The other firmware's data in the area is lost in the radio (the backup stays); the calibration stays. If the area already belongs to RadioFoundry, nothing happens. Continue?",
    "Nichts zu tun: der Einstellungsbereich gehört schon RadioFoundry.": "Nothing to do: the settings area already belongs to RadioFoundry.",
    "Sicherung: {path}": "Backup: {path}",
    "Am Anschluss hängt ein anderes Funkgerät (Gerätetyp {radio}), der Codeplug ist für {model}. Darum wurde nichts gelesen oder geschrieben. Abhilfe: in den Codeplug-Einstellungen das Modell des angeschlossenen Funkgeräts wählen (z. B. „GD77“) und neu erzeugen - oder das Funkgerät anschließen, für das der Codeplug gedacht ist.": "A different radio is connected (radio type {radio}); the codeplug is for {model}. So nothing was read or written. Fix: choose the connected radio's model in the codeplug settings (for example \"GD77\") and generate again - or connect the radio the codeplug is meant for.",
    "🌐 OpenGD77-CPS herunterladen…": "🌐 Download the OpenGD77 CPS…",
    "Anschluss {old} gibt es nicht mehr - nehme das Funkgerät an {new}.": "Port {old} is gone - using the radio on {new}.",
    "Anschluss {old} gibt es nicht mehr. Liste neu gelesen - bitte den Anschluss des Funkgeräts wählen (oder „Anschluss suchen…“).": "Port {old} is gone. List read again - please choose the radio's port (or \"Find port…\").",
    "Startmelodie: das Rufzeichen in Morse.": "Boot melody: the callsign in Morse.",
    "Öffnet den CPS-Bereich des OpenGD77-Forums: Dort steht der Link zum neuesten CPS-Installer (Windows). Eine portable Fassung gibt es nicht.\n\nDas CPS braucht man für:\n• ein Firmware-Update (Firmware-Loader im CPS)\n• den Codeplug aus den hier erzeugten Dateien laden - schneller geht das hier mit „Codeplug übertragen“": "Opens the CPS section of the OpenGD77 forum, which links the latest CPS installer (Windows). There is no portable version.\n\nThe CPS is needed for:\n• a firmware update (the CPS's firmware loader)\n• loading the codeplug from the files generated here - faster here with \"Transfer codeplug\"",
    "Warte, bis die Hintergrund-Generierung von {name} angehalten hat …": "Waiting for the background generation of {name} to stop …",
    "Hintergrund: erzeuge {name}": "Background: generating {name}",
    "Die Radiohorizont-Vorberechnung ist fertig; jetzt erzeugt der Hintergrund einen Codeplug nach dem anderen ({name}), damit Anzeige und Generierung sie fertig vorfinden. Eine Generierung von Hand hält das an.": "The Radio Horizon precomputation is done; the background now generates one codeplug after another ({name}), so the viewer and generation find them ready. A manual generation stops it.",
    "Hintergrund fertig": "Background done",
    "Hintergrund fertig: Alle Zonen der geladenen Konfiguration sind berechnet und alle Codeplugs auf dem Stand der gespeicherten Konfiguration. Nach dem Speichern einer Änderung startet die Hintergrundberechnung von selbst wieder.": "Background done: every zone of the loaded configuration is computed and every codeplug matches the saved configuration. After saving a change the background computation starts again by itself.",
    "VFO {letter}": "VFO {letter}",
    "Zone und Kanal von vorher nicht wieder eingestellt: {message} - bitte am Funkgerät wählen.": "Zone and channel from before not set again: {message} - please choose them on the radio.",
    "Wie vor der Übertragung eingestellt: {where}.": "Set as before the transfer: {where}.",
    "Wie vor der Übertragung eingestellt: Dual Watch {a} und {b}, gewählt {sel}.": "Set as before the transfer: dual watch {a} and {b}, {sel} selected.",
    "Kanal wie vor der Übertragung eingestellt: {where}. Dual Watch über zwei Zonen (oder VFO und Kanal) kann cpgen über das Kabel nicht einschalten - am Funkgerät wieder starten: {a} und {b}, gewählt {sel}.": "Channel set as before the transfer: {where}. Dual watch across two zones (or of a VFO and a channel) can't be switched on by cpgen over the cable - start it again on the radio: {a} and {b}, {sel} selected.",
    "Jede Zone steht wieder auf ihrem Kanal von vorher.": "Every zone is on its channel from before again.",
    "Die Kanalliste ist neu: das Funkgerät zeigt jetzt „Alle Kanäle“ (so macht es die Firmware) - die Zone von vorher am Funkgerät wählen, ihr Kanal ist schon eingestellt.": "The channel list is new: the radio now shows “All Channels” (the firmware does that) - pick the zone from before on the radio, its channel is already set.",
    "Erzeuge {name}": "Generating {name}",
    "Zone {done}/{total}": "Zone {done}/{total}",
    "PDF": "PDF",
    "Grün: Die Hintergrundberechnung rechnet gerade Funkverbindungen, die noch nicht im Cache sind. Der Prozentwert ist der Gesamtfortschritt: der Anteil der fertig berechneten Kombinationen aus Zone und Geräteparametern über alle Codeplugs und, bei „Alle DOKs vorberechnen“, über alle OV-Zellen - nicht der Stand des einzelnen Codeplugs oder der einzelnen Zone.": "Green: the background computation is computing radio links that are not in the cache yet. The percentage is the overall progress: the share of finished combinations of zone and device parameters over all codeplugs and, with “Precompute all DOKs”, over all OV cells - not the state of the single codeplug or the single zone.",
    "Blau: Die Hintergrundberechnung läuft und prüft gerade nur: Relais, Pläne und Funkverbindungen kommen aus dem Cache, gerechnet wird nichts. Der Prozentwert ist der Gesamtfortschritt über alle Codeplugs und, bei „Alle DOKs vorberechnen“, über alle OV-Zellen.": "Blue: the background computation runs and is only checking right now: repeaters, plans and radio links come from the cache, nothing is computed. The percentage is the overall progress over all codeplugs and, with “Precompute all DOKs”, over all OV cells.",
    "Hintergrund ruht: Es steht keine Berechnung an - alle Zonen der geladenen Konfiguration sind im Cache, oder es wurde noch nichts angestoßen. Die Hintergrundberechnung startet von selbst wieder, sobald die Konfiguration geladen oder gespeichert wird und Ergebnisse fehlen. Solange sie läuft, erscheint hier ein Fortschrittsbalken (grün: rechnet, blau: prüft nur den Cache).": "Background idle: nothing is pending - all zones of the loaded configuration are cached, or nothing has been triggered yet. The background calculation restarts by itself when the configuration is loaded or saved and results are missing. While it runs, a progress bar appears here (green: computing, blue: only checking the cache).",
    "unbekannt": "unknown",
    "keine NXDN-ID zum Rufzeichen {callsign} bei radioid gefunden": "no NXDN ID found at radioid for callsign {callsign}",
    "radioid.net hat für dieses Rufzeichen keine NXDN-ID registriert. Ohne eigene NXDN-ID senden die NXDN-Kanäle die Kennung 1: Hotspots, Relais und das NXDN-Reflektornetz zeigen dann kein Rufzeichen, und manche lassen nur registrierte IDs zu. Die NXDN-ID (4 bis 5 Stellen) ist von der DMR-ID getrennt und wird im eigenen Konto bei https://radioid.net beantragt.": "radioid.net has no NXDN ID registered for this callsign. Without an NXDN ID of your own the NXDN channels send ID 1: hotspots, repeaters and the NXDN reflector network then show no callsign, and some admit only registered IDs. The NXDN ID (4 to 5 digits) is separate from the DMR ID and is requested in your account at https://radioid.net.",
    "NXDN-ID-Abfrage bei radioid.net fehlgeschlagen": "NXDN ID lookup at radioid.net failed",
    "NXDN-ID:": "NXDN ID:",
    "Kanäle und Zonen bauen": "Building channels and zones",
    "Kontakte und Talkgroups abfragen": "Looking up contacts and talkgroups",
    "Läuft …": "Running …",
    " (wie global)": " (same as global)",
    "Übernimmt die globalen Einstellungen. Eigene Werte für diesen Codeplug: Reiter öffnen und die eigenen Einstellungen einschalten.": "Uses the global settings. For values of its own for this codeplug, open the tab and switch its own settings on.",
}
