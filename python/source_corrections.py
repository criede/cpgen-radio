"""Correction reports: what one source's record of a compared channel gets wrong, judged
against the merged channel (repeaters.resolve_comparison()), with the reasons the fusion
gives for the merged value - shared by the comparison detail window's field table, its
prepared correction mails and its form fill-in help, so all three show the same values.

The reasons only restate what the comparison knows (which sources agree, source rank,
the band plan's repeater shift, a dashboard's online sighting); how the sender confirmed
the data is left as a placeholder - cpgen cannot know it, and a report must not claim it.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import quote

import bandplan
import i18n
import repeaters
from i18n import tr


def repeater_input_text(repeater: Any, source_name: str = "") -> str:
    """A repeater's input for display: "–" when the source gave none (tx == rx) and the band
    plan could not fill it unambiguously, a short "guessed" note naming the source (owner:
    short, never anonymous) when it was filled from the band plan
    (repeaters.complete_missing_inputs()) - without a name where the column already is the
    source."""
    if getattr(repeater, "tx_from_bandplan", False):
        note = tr("(geraten, {source} ohne Eingabe)").format(source=source_name) if source_name else tr("(geraten)")
        return f"{repeater.tx_frequency:.4f} {note}"
    if abs(repeater.tx_frequency - repeater.rx_frequency) < 1e-6:
        return "–"
    return f"{repeater.tx_frequency:.4f}"


# (label, getter, field group for RepeaterSource.rank() or None = not checked for errors).
# Modes and networks are a union across sources, place and notes free text: a difference
# there is no evidence of a wrong entry.
FIELDS: list[tuple[str, Callable[[Any], str], str | None]] = [
    ("Rufzeichen", lambda r: r.callsign, None),
    ("RX MHz (Ausgabe)", lambda r: f"{r.rx_frequency:.4f}", "frequency"),
    ("TX MHz (Eingabe)", repeater_input_text, "frequency"),
    ("Band", lambda r: r.band, None),
    ("Modi", lambda r: ", ".join(sorted(r.modes)), None),
    ("Netze", lambda r: ", ".join(sorted(r.networks)), None),
    ("Farbcode", lambda r: "" if r.color_code is None else str(r.color_code), "color_code"),
    ("CTCSS TX", lambda r: "" if r.ctcss_uplink is None else f"{r.ctcss_uplink:.1f}", "ctcss"),
    ("CTCSS RX", lambda r: "" if r.ctcss_downlink is None else f"{r.ctcss_downlink:.1f}", "ctcss"),
    ("1750 Hz (Tonruf)", lambda r: "" if r.tone_burst is None else (tr("ja") if r.tone_burst else tr("nein")), None),
    ("Status", lambda r: r.status or "", "status"),
    ("Online", lambda r: "" if r.online is None else (tr("ja") if r.online else tr("nein")), None),
    ("Ort", lambda r: ", ".join(part for part in (r.city, r.state) if part), None),
    ("Koordinaten", lambda r: "" if r.latitude is None or r.longitude is None
        else f"{r.latitude:.5f}, {r.longitude:.5f}", "location"),
    ("Locator", lambda r: r.grid_square, "location"),
    ("Notizen", lambda r: r.notes, None),
]
# FIELDS row -> the Repeater attribute (repeaters.PROVIDABLE_FIELDS) a source must deliver
# for the row to mean anything; the detail window marks rows a source never fills.
FIELD_ATTRIBUTES = {
    "Rufzeichen": "callsign", "RX MHz (Ausgabe)": "rx_frequency", "TX MHz (Eingabe)": "tx_frequency",
    "Modi": "modes", "Netze": "networks", "Farbcode": "color_code", "CTCSS TX": "ctcss_uplink",
    "CTCSS RX": "ctcss_downlink", "1750 Hz (Tonruf)": "tone_burst", "Status": "status", "Online": "online",
    "Ort": "city", "Koordinaten": "latitude", "Locator": "grid_square", "Notizen": "notes",
}


def delivers(comparison: Any, source_key: str, field_label: str) -> bool:
    """Whether `source_key` delivers this row's value at all (ChannelComparison.provided);
    True when unknown (an older cached comparison) or the row needs no field."""
    provided = (getattr(comparison, "provided", None) or {}).get(source_key)
    attribute = FIELD_ATTRIBUTES.get(field_label)
    return provided is None or attribute is None or attribute in provided


# repeaters.ChannelConflict.field -> the FIELDS rows it concerns (detail window coloring).
CONFLICT_ROWS: dict[str, tuple[str, ...]] = {
    "rx_frequency": ("RX MHz (Ausgabe)",),
    "frequency_direction": ("RX MHz (Ausgabe)", "TX MHz (Eingabe)"),
    "tx_frequency": ("TX MHz (Eingabe)",), "tx_out_of_band": ("TX MHz (Eingabe)",),
    "tx_offset_sign": ("TX MHz (Eingabe)",),
    "color_code": ("Farbcode",),
    "ctcss": ("CTCSS TX", "CTCSS RX"), "tone_burst": ("CTCSS TX",), "modes": ("Modi",), "locator": ("Locator", "Koordinaten"),
    "status": ("Status",), "callsign": ("Rufzeichen",),
    "missing_listing": ("Rufzeichen",),
    "location_outside": ("Locator", "Koordinaten"),
}
# Positions closer than this are the same site written differently, not an error.
_SAME_SITE_KM = 1.0


@dataclass(frozen=True)
class Sender:
    """The operator ("Allgemein" tab: callsign, operator_name, operator_email); an empty
    part stays a placeholder in the text."""

    callsign: str = ""
    name: str = ""
    email: str = ""

    def signature(self, translate: Callable[[str], str]) -> list[str]:
        name = self.name or translate("[Name]")
        callsign = self.callsign or translate("[Rufzeichen]")
        lines = [f"{name}, {callsign}"]
        if self.email:
            lines.append(self.email)
        return lines


@dataclass
class Difference:
    label: str
    listed: str  # "" = the source gives no value
    correct: str
    # (German template, its parameters) - translated per reader: tr() in the GUI, the
    # source's own language in a mail.
    reasons: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def reason_texts(self, translate: Callable[[str], str] = tr) -> list[str]:
        return [i18n.render(i18n.message(template, **params), translate) for template, params in self.reasons]


def conflict_fault_sources(comparison: Any, merged: Any, sources: list[Any]) -> list[dict[str, set[str]]]:
    """Per conflict of `comparison` (same order): {source key at fault: the FIELDS rows it
    is at fault in} - one attribution for the "Fehlerquelle" filter, the detail window's
    cell colors and the correction report. A rule that knows the culprit names it
    (ChannelConflict.sources; all the conflict's rows); otherwise the sources whose
    correction report (differences()) changes a row the conflict concerns (CONFLICT_ROWS),
    falling back to any record that disagrees with the merged channel there (callsign
    spelling: differences() skips that row)."""
    if merged is None:
        return [{key: set(CONFLICT_ROWS.get(conflict.field, ())) for key in conflict.sources}
                for conflict in comparison.conflicts]
    by_key = {source.key: source for source in sources}
    changed = {
        key: {difference.label for difference in differences(key, comparison, merged, sources, {})}
        for key in comparison.per_source
    }
    getters = {label: getter for label, getter, _group in FIELDS}
    result: list[dict[str, set[str]]] = []
    for conflict in comparison.conflicts:
        rows = set(CONFLICT_ROWS.get(conflict.field, ()))
        if conflict.sources:
            result.append({key: set(rows) for key in conflict.sources})
            continue
        faulty = {key: labels & rows for key, labels in changed.items() if labels & rows}
        if not faulty:
            for key, record in comparison.per_source.items():
                wrong = {
                    label for label in rows if label in getters and getters[label](record) not in ("", "–")
                    and not agrees(label, getters[label], record, merged, getattr(by_key.get(key), "listed_modes", None))
                }
                if wrong:
                    faulty[key] = wrong
        result.append(faulty)
    return result


_SEVERITY_ORDER = {"critical": 0, "medium": 1, "low": 2}


def fault_cells(comparison: Any, merged: Any, sources: list[Any]) -> dict[tuple[str, str], str]:
    """{(source key, FIELDS row): worst severity} of the conflicts that source causes there -
    the detail window colors exactly these cells, even where the value equals the merged
    one (ES3DMR: every source and the result out of Estonia's band)."""
    cells: dict[tuple[str, str], str] = {}
    for conflict, faults in zip(comparison.conflicts, conflict_fault_sources(comparison, merged, sources)):
        for key, rows in faults.items():
            for row in rows:
                known = cells.get((key, row))
                if known is None or _SEVERITY_ORDER.get(conflict.severity, 9) < _SEVERITY_ORDER.get(known, 9):
                    cells[(key, row)] = conflict.severity
    return cells


def tone_gap_sources(comparison: Any, sources: list[Any]) -> set[str]:
    """Keys of the sources lacking the FM tone at an FM+DMR repeater - their empty CTCSS
    cell is a conflict, not just a missing value."""
    return set(repeaters.fm_tone_gaps(comparison.per_source, {source.key: source for source in sources},
                                      getattr(comparison, "provided", None)))


# FIELDS rows whose source value the importer may have corrected (Repeater.listed).
_LISTED_FIELDS = {
    "RX MHz (Ausgabe)": ("rx_frequency", "{:.4f}"), "TX MHz (Eingabe)": ("tx_frequency", "{:.4f}"),
    "CTCSS TX": ("ctcss_uplink", "{:.1f}"), "CTCSS RX": ("ctcss_downlink", "{:.1f}"),
    "Rufzeichen": ("callsign", "{}"),
}


def listed_text(field_label: str, record: Any) -> str | None:
    """What the source itself lists in this row where the importer corrected it (a reversed
    offset, a 1750 Hz burst in a tone field, text after the callsign) - else None. Shown and reported instead of
    the corrected value, so a conflict found in the raw data stays visible next to it
    (DECISIONS #443)."""
    name, form = _LISTED_FIELDS.get(field_label, ("", ""))
    value = (getattr(record, "listed", None) or {}).get(name)
    if value is None or whole_tone_note(field_label, record):
        return None
    return form.format(value)


def whole_tone_note(field_label: str, record: Any, translate: Callable[[str], str] = tr) -> str:
    """" (Quelle: 118)" behind a tone completed from a whole number
    (repeaters.complete_whole_tones()), else "". Not listed_text(): the source agrees with
    the tone, so it must be neither marked as deviating nor sent a correction."""
    if not field_label.startswith("CTCSS"):
        return ""
    name = _LISTED_FIELDS[field_label][0]
    value = (getattr(record, "listed", None) or {}).get(name)
    if value is None or getattr(record, name) is None or repeaters.complete_ctcss(value) != getattr(record, name):
        return ""
    return " " + translate("(Quelle: {value})").format(value=f"{value:g}")


def agrees(
    field_label: str, getter: Callable[[Any], str], record: Any, merged: Any,
    listed_modes: "frozenset[str] | None" = None,
) -> bool:
    """Whether `record` has the merged channel's value in this field - what the detail
    window marks as taken over by the fusion. Modes: every merged mode the source can list
    at all (`listed_modes`, RepeaterSource) - radioid.net's "DMR" for a DMR+FM repeater is
    complete, it cannot know FM."""
    if field_label == "Modi":
        return bool(record.modes) and _missing_modes(record, merged, listed_modes) == set()
    if listed_text(field_label, record) is not None:
        return False
    return _same(field_label, record, merged, getter(record), getter(merged))


def _missing_modes(record: Any, merged: Any, listed_modes: "frozenset[str] | None") -> set[str]:
    expected = set(merged.modes) if listed_modes is None else set(merged.modes) & set(listed_modes)
    return expected - set(record.modes)


def _same(field_label: str, mine: Any, other: Any, mine_text: str, other_text: str) -> bool:
    if field_label == "Koordinaten":
        if mine.latitude is None or other.latitude is None:
            return mine.latitude is None and other.latitude is None
        return _distance_km(mine.latitude, mine.longitude, other.latitude, other.longitude) < _SAME_SITE_KM
    if field_label == "TX MHz (Eingabe)":
        return abs(mine.tx_frequency - other.tx_frequency) < 1e-6
    return mine_text.casefold() == other_text.casefold()


def _name(labels: dict[str, str], key: str) -> str:
    return labels.get(key) or str(key)


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, a)))


def differences(
    source_key: str, comparison: Any, merged: Any, sources: list[Any], labels: dict[str, str],
) -> list[Difference]:
    """Fields where `source_key`'s record has a value other than the merged channel's - or
    no input where the merged channel has one - each with the fusion's reasons (German;
    translate via i18n). Empty when the record agrees, or there is no merged channel."""
    record = comparison.per_source.get(source_key)
    if record is None or merged is None:
        return []
    by_key = {source.key: source for source in sources}
    others = {key: value for key, value in comparison.per_source.items() if key != source_key}
    result = []
    mode_difference = _mode_difference(record, merged, by_key.get(source_key), others, labels)
    tone_gap = source_key in repeaters.fm_tone_gaps(comparison.per_source, by_key, getattr(comparison, "provided", None))
    for label, getter, group in FIELDS:
        if label == "Modi" and mode_difference is not None:
            result.append(mode_difference)
        if label == "CTCSS TX" and tone_gap:
            result.append(_tone_difference(merged, others, labels))
            continue
        if group is None:
            continue
        is_input = label == "TX MHz (Eingabe)"
        raw = listed_text(label, record)
        listed = raw or getter(record)
        correct = f"{merged.tx_frequency:.4f}" if is_input else getter(merged)
        if not correct or correct == "–" or merged.tx_frequency == merged.rx_frequency and is_input:
            continue
        if (not listed or listed == "–") and not is_input:
            continue  # a source without this field is incomplete, not wrong
        if raw is None and _same(label, record, merged, listed, correct):
            continue
        stating = [key for key, other in others.items() if getter(other) not in ("", "–")]
        agreeing = sorted(_name(labels, key) for key in stating
                          if _same(label, others[key], merged, getter(others[key]), correct))
        reasons: list[tuple[str, dict[str, str]]] = []
        sign_error_tx = record.listed.get("tx_frequency") if is_input else None
        if sign_error_tx is not None:
            reasons.append(("Mit dem gelisteten Offset liegt die Eingabe bei {tx} MHz, außerhalb des "
                            "Amateurfunkbands; mit umgekehrtem Offset liegen beide Frequenzen im Band.",
                            {"tx": f"{sign_error_tx:.4f}"}))
        if agreeing:
            reasons.append(("Gemeldet von {sources} ({count} von {total} Quellen mit Angabe zu diesem Feld).", {
                "sources": ", ".join(agreeing), "count": str(len(agreeing)), "total": str(len(stating) + 1),
            }))
        mine = by_key.get(source_key)
        better = sorted(
            _name(labels, key) for key in stating
            if key in by_key and mine is not None and by_key[key].rank(group) < mine.rank(group)
            and _name(labels, key) in agreeing
        )
        if better:
            reasons.append(("{sources} gilt für dieses Feld als verlässlichere Quelle.", {"sources": ", ".join(better)}))
        if is_input:
            reasons.extend(_input_reasons(merged, comparison.country))
        if label == "Status" and merged.status == "active":
            online = sorted(_name(labels, key) for key, other in others.items() if other.online)
            if online:
                reasons.append(("Von {sources} kürzlich online gesehen.", {"sources": ", ".join(online)}))
        result.append(Difference(label, "" if listed == "–" else listed, correct, reasons))
    # A conflict a rule blames on this source although its value equals the merged one
    # (all sources out of the band plan): still reported, with no "correct" value to offer.
    covered = {difference.label for difference in result}
    getters = {label: getter for label, getter, _group in FIELDS}
    for conflict in comparison.conflicts:
        if source_key not in conflict.sources:
            continue
        for label in CONFLICT_ROWS.get(conflict.field, ()):
            if label in covered or label not in getters:
                continue
            covered.add(label)
            listed = listed_text(label, record) or getters[label](record)
            correct = "[leer - 1750 Hz als Tonruf angeben]" if conflict.field == "tone_burst" else "[bitte prüfen]"
            result.append(Difference(label, "" if listed == "–" else listed, correct,
                                     [(conflict.description, conflict.params)]))
    return result


def _tone_difference(merged: Any, others: dict[str, Any], labels: dict[str, str]) -> Difference:
    """The FM access tone a source lists FM without, at an FM+DMR repeater
    (repeaters.fm_tone_gaps())."""
    reasons: list[tuple[str, dict[str, str]]] = [
        ("Das Relais arbeitet in FM und DMR; FM ist dort nur mit CTCSS-Subton sinnvoll.", {}),
    ]
    if merged.ctcss_uplink is None:
        return Difference("CTCSS TX", "", "[CTCSS-Subton bitte ergänzen]", reasons)
    tone = f"{merged.ctcss_uplink:.1f}"
    stating = sorted(_name(labels, key) for key, other in others.items()
                     if other.ctcss_uplink is not None and f"{other.ctcss_uplink:.1f}" == tone)
    if not stating:
        # Only a withheld source (WITHHELD_SOURCE) knows the tone: it may not be passed on.
        return Difference("CTCSS TX", "", "[CTCSS-Subton bitte ergänzen]", reasons)
    reasons.append(("CTCSS-Subton {tone} Hz gemeldet von {sources}.", {"tone": tone, "sources": ", ".join(stating)}))
    return Difference("CTCSS TX", "", tone, reasons)


def _mode_difference(
    record: Any, merged: Any, source: Any, others: dict[str, Any], labels: dict[str, str],
) -> "Difference | None":
    """Modes the merged channel has and this source could list but does not - the other
    sources reporting each one are the reason. None for a source without any mode (an
    incomplete record, not a wrong one) or with nothing missing."""
    if not record.modes:
        return None
    # A mode only a withheld source (WITHHELD_SOURCE) reports is not named.
    missing = {mode for mode in _missing_modes(record, merged, getattr(source, "listed_modes", None))
               if any(mode in other.modes for other in others.values())}
    if not missing:
        return None
    reasons = [
        ("{mode} gemeldet von {sources}.", {
            "mode": mode,
            "sources": ", ".join(sorted(_name(labels, key) for key, other in others.items() if mode in other.modes)),
        })
        for mode in sorted(missing)
    ]
    return Difference("Modi", ", ".join(sorted(record.modes)), ", ".join(sorted(set(record.modes) | missing)), reasons)


def _input_reasons(merged: Any, country: str) -> list[tuple[str, dict[str, str]]]:
    if getattr(merged, "tx_from_bandplan", False):
        return [("Keine Quelle nennt die Eingabe; sie folgt eindeutig aus der Relaisablage des Bandplans.", {})]
    plan_input = bandplan.shipped_for_country(country).repeater_input(merged.rx_frequency)
    if plan_input is not None and abs(plan_input - merged.tx_frequency) < 1e-6:
        shift = merged.tx_frequency - merged.rx_frequency
        return [("Entspricht der Standard-Relaisablage des Bandplans ({shift} MHz).", {"shift": f"{shift:+.1f}"})]
    return []


def _frequency_text(megahertz: float) -> str:
    return f"{megahertz:.4f}".rstrip("0").rstrip(".")


def entry_text(repeater: Any) -> str:
    """One line identifying an entry the way the source shows it: callsign, output,
    input, locator, place."""
    parts = [repeater.callsign, _frequency_text(repeater.rx_frequency)]
    if abs(repeater.tx_frequency - repeater.rx_frequency) > 1e-6:
        parts.append(_frequency_text(repeater.tx_frequency))
    parts += [part for part in (repeater.grid_square, repeater.city) if part]
    return " ".join(parts)


# RepeaterBook's data-use policy (https://www.repeaterbook.com/wiki/doku.php?id=data_use)
# forbids using its data to build or refresh another repeater directory without written
# permission - a correction mail to another source must carry none of its values.
WITHHELD_SOURCE = "repeaterbook"
_WITHHELD_CHECK = "Der Fehler kann auch bei RepeaterBook liegen - bitte prüfe den Eintrag dort auch."


@dataclass
class Report:
    """Everything a correction to one source says - built by report()."""

    record: Any
    diffs: list[Difference]
    compared: list[str]
    found: list[str]
    links: list[tuple[str, str]]  # (source label, entry page) of every compared source
    withheld: bool  # WITHHELD_SOURCE's values were left out


def _shareable(comparison: Any, recipient: str, sources: list[Any]) -> Any:
    """`comparison` without WITHHELD_SOURCE's record, its conflicts recomputed without it
    (repeaters.comparison_without()) and its warnings dropped, unless the report goes to
    that source itself (its own data back to it)."""
    if recipient == WITHHELD_SOURCE or WITHHELD_SOURCE not in comparison.per_source:
        return comparison
    shared = repeaters.comparison_without(comparison, sources, WITHHELD_SOURCE)
    return dataclasses.replace(shared, warnings=[
        warning for warning in shared.warnings if WITHHELD_SOURCE not in i18n.render(warning).casefold()
    ])


def report(
    key: str, comparison: Any, merged: Any, sources: list[Any], labels: dict[str, str], german: bool,
) -> Report:
    """The correction to source `key`. A merged value no shared source backs (no reason
    left once WITHHELD_SOURCE is removed) can only stem from it: it becomes "[bitte prüfen]"."""
    import repeater_sources

    shared = _shareable(comparison, key, sources)
    withheld = shared is not comparison
    diffs = differences(key, shared, merged, sources, labels)
    if withheld:
        diffs = [diff if diff.reasons or diff.correct.startswith("[")
                 else dataclasses.replace(diff, correct="[bitte prüfen]") for diff in diffs]
    links: list[tuple[str, str]] = []
    for record in comparison.per_source.values():
        for label, url in repeater_sources.record_links(record):
            if all(label != known for known, _url in links):
                links.append((label, url))
    return Report(
        record=comparison.per_source[key],
        diffs=diffs,
        compared=[_name(labels, other) for other in sorted(shared.per_source)],
        found=findings(key, shared, merged, sources, german),
        links=links,
        withheld=withheld,
    )


def _text(german: bool, text: str) -> str:
    return text if german else i18n.english(text)


def findings(key: str, comparison: Any, merged: Any, sources: list[Any], german: bool) -> list[str]:
    """cpgen's own findings against source `key` (the conflicts conflict_fault_sources()
    blames on it), in the recipient's language - the mail names them as the reason the
    sender looked, not as proof (owner: "das reicht nicht als Nachweis, dass es wirklich so
    ist. Immer selbst prüfen.")."""
    translate = (lambda text: text) if german else i18n.english
    faults = conflict_fault_sources(comparison, merged, sources)
    return [
        i18n.render(conflict.message, translate)
        for conflict, faulty in zip(comparison.conflicts, faults) if key in faulty
    ]


def explanation(report: Report, german: bool) -> str:
    """The report text shared by the mail body and the fill-in help's comment field: how the
    deviation was found (cpgen's `found` findings - the reason to look, not proof), the
    presumably correct data with reasons, and placeholders for the sender's own check and
    signature."""
    t = lambda text: _text(german, text)  # noqa: E731
    record, diffs, found = report.record, report.diffs, report.found
    lines = [
        t("Beim Abgleich mehrerer Relaislisten mit cpgen ist mir eine Abweichung in deinem Eintrag "
          "aufgefallen. Verglichen wurden die Einträge aus diesen Quellen: {sources}.").format(
              sources=", ".join(report.compared)),
        "",
        t("Dein Eintrag: {entry}").format(entry=entry_text(record)),
        "",
    ]
    if report.links:
        lines.append(t("Links zu den Quellen:"))
        lines += [f"- {label}: {url}" for label, url in report.links]
        lines.append("")
    if report.withheld:
        lines += [
            t("Aufgrund der Nutzungsbedingungen von RepeaterBook dürfen keine RepeaterBook-Daten in "
              "dieser Mail stehen; der Eintrag dort ist nur verlinkt."),
            t(_WITHHELD_CHECK),
            "",
        ]
    if found:
        lines.append(t("cpgen hat dazu gemeldet:"))
        lines += [f"- {text}" for text in found]
        lines.append("")
    if diffs:
        lines.append(t("Vermutlich korrekte Daten:"))
        for diff in diffs:
            lines.append(t("- {field}: bei dir {listed}, vermutlich richtig {correct}").format(
                field=t(diff.label), listed=diff.listed or t("(keine Angabe)"),
                correct=t(diff.correct) if diff.correct.startswith("[") else diff.correct))
            for reason in diff.reason_texts(t):
                lines.append("  " + t("Grund: {reason}").format(reason=reason))
    else:
        lines.append(t("Falsch ist: [bitte ergänzen - welches Feld, und was ist richtig]"))
    lines += [
        "",
        t("Die Hinweise von cpgen waren nur der Anlass, nachzusehen - ein Nachweis sind sie nicht. "
          "Selbst geprüft habe ich es so: [bitte ergänzen - z. B. eigene Verbindung über das "
          "Relais, Auskunft des Sysops, Webseite des Relaisbetreibers]"),
    ]
    return "\n".join(lines)


def comment(report: Report, german: bool, sender: Sender) -> str:
    """The text for a web form's comment field: the report plus who sends it - the form
    may not ask for a name, and the operator needs a way to reply."""
    t = lambda text: _text(german, text)  # noqa: E731
    lines = [explanation(report, german), "", t("Gemeldet von:")]
    return "\n".join(lines + sender.signature(t))


def mail_url(address_url: str, report: Report, german: bool, sender: Sender) -> str:
    """The prepared mail: `address_url` ("mailto:<address>") with subject and body."""
    t = lambda text: _text(german, text)  # noqa: E731
    record = report.record
    subject = t("Korrektur Relaisliste: {entry}").format(entry=f"{record.callsign} {_frequency_text(record.rx_frequency)} MHz")
    text = explanation(report, german)
    if german:
        text = text[:1].lower() + text[1:]  # a German letter continues after "Hallo," in lower case
    body = "\n".join([
        t("Hallo,"),
        "",
        text,
        "",
        t("Vielen Dank und 73"),
        *sender.signature(t),
    ]).replace("\n", "\r\n")
    return f"{address_url}?subject={quote(subject)}&body={quote(body)}"


def _field_value(label: str, getter: Callable[[Any], str], record: Any, translate: Callable[[str], str]) -> str:
    value = listed_text(label, record) or str(getter(record) or "")
    if value in (tr("ja"), tr("nein")):  # the getters speak the GUI language
        value = translate("ja" if value == tr("ja") else "nein")
    return value + whole_tone_note(label, record, translate)


@dataclass
class FullReport:
    """The whole detail window as one mail: plain text for the mailto: draft, HTML (a table
    like the window, clickable links) for the clipboard - mailto: carries text only."""

    subject: str
    text: str
    html: str


def full_report(
    comparison: Any, sources: list[Any], labels: dict[str, str], german: bool, sender: Sender,
) -> FullReport:
    """The detail window as one mail to anyone - typically the repeater's operator, asked to
    correct the sources or send the correct data back. Not addressed to a source, so
    WITHHELD_SOURCE's values are left out (its data-use policy, see above) and the result is
    merged again without them; its entry is only linked."""
    import html as html_module

    import repeater_sources

    t = lambda text: _text(german, text)  # noqa: E731
    e = html_module.escape
    shared = _shareable(comparison, "", sources)
    withheld = shared is not comparison
    merged = repeaters.resolve_comparison(shared, sources)[0] if shared.per_source else None
    keys = sorted(shared.per_source)
    render = (lambda text: text) if german else i18n.english  # countries too (i18n.render())
    country = i18n.render(i18n.country_message(comparison.country), render)
    greeting = t("Hallo,")
    intro = t("beim Abgleich mehrerer Relaislisten mit cpgen habe ich mir das Relais {callsign} ({country}) "
              "angesehen. Die Quellen geben dazu Folgendes an:").format(callsign=comparison.callsign, country=country)
    lines = [greeting, "", intro, ""]
    columns = ([t("Ergebnis")] if merged is not None else []) + [_name(labels, key) for key in keys]
    table = ["<table border='1' cellspacing='0' cellpadding='3' style='border-collapse:collapse'>",
             "<tr><th></th>" + "".join(f"<th>{e(column)}</th>" for column in columns) + "</tr>"]
    for label, getter, _group in FIELDS:
        groups: dict[str, list[str]] = {}
        silent: list[str] = []
        cells = []
        if merged is not None:
            cells.append(f"<td><b>{e(_field_value(label, getter, merged, t) or '–')}</b></td>")
        for key in keys:
            value = _field_value(label, getter, shared.per_source[key], t)
            if value or delivers(shared, key, label):
                groups.setdefault(value or t("(keine Angabe)"), []).append(_name(labels, key))
                cells.append(f"<td>{e(value or '–')}</td>")
            else:
                silent.append(_name(labels, key))
                cells.append(f"<td style='color:#888'>{e(t('n. v.'))}</td>")
        parts = []
        if merged is not None:
            parts.append(t("Ergebnis: {value}").format(value=_field_value(label, getter, merged, t) or "–"))
        parts += [f"{value} ({', '.join(names)})" for value, names in groups.items()]
        if silent:
            parts.append(t("nicht geliefert von: {sources}").format(sources=", ".join(silent)))
        lines.append(f"- {t(label)}: " + " | ".join(parts))
        table.append(f"<tr><th align='left'>{e(t(label))}</th>" + "".join(cells) + "</tr>")
    table.append("</table>")
    lines.append("")
    body_html = [f"<p>{e(greeting)}</p>", f"<p>{e(intro)}</p>", *table]
    paragraphs: list[str] = []
    if merged is not None:
        paragraphs.append(t("\"Ergebnis\" ist das, was cpgen daraus macht (Mehrheit bzw. verlässlichste Quelle) - "
                            "das muss nicht stimmen, auch die Mehrheit kann irren."))
    lines += [*paragraphs, ""]
    # Only the table has "n. v." cells; the text says "nicht geliefert von" instead.
    paragraphs.append(t("\u201e–\u201c = fehlt in der Quelle, \u201en. v.\u201c = liefert die Quelle nicht."))
    body_html += [f"<p>{e(text)}</p>" for text in paragraphs]
    notes = [i18n.render(conflict.message, render) for conflict in shared.conflicts]
    notes += [i18n.render(warning, render) for warning in shared.warnings]
    if notes:
        lines += [t("Konflikte und Warnungen:"), *(f"- {note}" for note in notes), ""]
        body_html += [f"<p>{e(t('Konflikte und Warnungen:'))}</p><ul>",
                      *(f"<li>{e(note)}</li>" for note in notes), "</ul>"]
    by_key = {source.key: source for source in sources}
    heading = t("Einträge und Korrekturwege der Quellen:")
    lines.append(heading)
    body_html += [f"<p>{e(heading)}</p><ul>"]
    for key in sorted(comparison.per_source):
        record = comparison.per_source[key]
        source = by_key.get(key)
        correction = source.correction(record) if source is not None else None
        pages = [url for _label, url in repeater_sources.record_links(record)]
        text_parts, html_parts = list(pages), [f"<a href='{e(url)}'>{e(t('Eintrag'))}</a>" for url in pages]
        if correction is not None and correction.url.startswith("mailto:"):
            address = correction.url[len("mailto:"):]
            text_parts.append(t("Korrektur per Mail an {address}").format(address=address))
            html_parts.append(e(t("Korrektur per Mail an {address}")).format(
                address=f"<a href='mailto:{e(address)}'>{e(address)}</a>"))
        elif correction is not None and correction.url and correction.url not in pages:
            text_parts.append(t("Korrektur: {url}").format(url=correction.url))
            html_parts.append(f"<a href='{e(correction.url)}'>{e(t('Korrektur'))}</a>")
        elif correction is not None and not correction.url:
            text_parts.append(t(correction.hint))
            html_parts.append(e(t(correction.hint)))
        lines.append(f"- {_name(labels, key)}: " + "; ".join(text_parts))
        body_html.append(f"<li>{e(_name(labels, key))}: " + " · ".join(html_parts) + "</li>")
    lines.append("")
    body_html.append("</ul>")
    closing: list[str] = []
    if withheld:
        closing.append(t("Aufgrund der Nutzungsbedingungen von RepeaterBook dürfen keine RepeaterBook-Daten in "
                         "dieser Mail stehen; der Eintrag dort ist nur verlinkt.") + " " + t(_WITHHELD_CHECK))
    closing.append(t("Falls etwas davon nicht stimmt: bitte die Einträge über die Links oben korrigieren - oder "
                     "mir die richtigen Daten schicken, dann korrigiere ich sie selbst."))
    for text in closing:
        lines += [text, ""]
        body_html.append(f"<p>{e(text)}</p>")
    signature = [t("Vielen Dank und 73"), *sender.signature(t)]
    lines += signature
    body_html.append("<p>" + "<br>".join(e(line) for line in signature) + "</p>")
    subject = t("Relaisdaten {callsign}: Abgleich der Quellen").format(callsign=comparison.callsign)
    return FullReport(subject, "\n".join(lines), "<html><body>" + "\n".join(body_html) + "</body></html>")


def full_report_mail_url(subject: str, body: str) -> str:
    """A mail draft without a recipient - the user picks one (e.g. the repeater's operator)."""
    return f"mailto:?subject={quote(subject)}&body={quote(body.replace(chr(10), chr(13) + chr(10)))}"
