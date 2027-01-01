"""Regenerates the GUI screenshots in assets/readme/ (gui-*.de.png, gui-*.en.png).

    python assets/readme/make_screenshots.py WORKDIR [--lang de en] [--out DIR] [--only STEP ...]

Why a sandbox: MainWindow loads/saves the config through recent_files in the user's own
settings file and writes window state there too - a tour run against the real home
directory would overwrite the user's own config. So each language points HOME/USERPROFILE/
APPDATA at its own WORKDIR/home-<lang>, writes a sample config there (the example callsign
DL9XMPL - a four-letter suffix the BNetzA does not issue, so no real person is shown) and
the repeater caches are copied read-only into WORKDIR once (Radio Horizon/DEM caches are
left out - several GB and not needed for these pictures). The real cache is only read,
never written.

Not offscreen: the offscreen platform has no fonts. The windows show up briefly on the
desktop; do not use the mouse while the tour runs (about 2 minutes, both languages at once
in separate processes - the i18n catalog and Qt translators are process-wide).

Each step waits for what it needs (channel build done, wizard cells ready, generation
finished), then a short settle time for map tiles - owner: "warum dauert das 12 min?".
The sample config needs its country (cpgen skips a codeplug without one). If a GUI label changes, adjust it in the steps
below - labels are looked up through i18n.tr(), so use the German source text.

Check every picture before committing: no user name, path or real callsign may show.
The status bar is cleared before each grab because it can show the sandbox path, and a
file path under the sandbox is shown as the default output folder instead.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CACHE_SUBDIRS = ("brandmeister", "comparison", "df6ax", "echolink", "fmfunknetz", "geoapiworld",
                 "hearham", "ircddb", "oevsv", "openrepeater", "przemienniki", "radioid",
                 "repeaterbook", "repeatermap", "uska", "map_tiles")

SAMPLE_CONFIG = """\
callsign: DL9XMPL
output_dir: {out}
cache_dir: {cache}
expert_mode: false
radiohorizon_background_enabled: false
zones:
  countries:
  - Germany
  coverage_for_geo_zones: false
  coverage_for_dok_zones: false
  coverage_for_dok_distrikt_zones: false
  geo_zones:
  - name: Bayreuth
    mode: area
    radius_km: 30
    points:
    - - 49.9456
      - 11.5713
  roaming_zone_names:
  - Bayreuth
  scan_zone_names:
  - Bayreuth
  dok_zones:
  - B01
  dok_neighbor_degree: 1
codeplugs:
- callsign: DL9XMPL
  device_id: HT
  manufacturer: Anytone
  model: AT-D878UV II Plus
"""


def copy_cache(work: Path) -> None:
    """Kept between runs: copying it is the slow part."""
    sys.path.insert(0, str(REPO / "python"))
    import config  # noqa: E402 - real default cache dir, read before HOME is redirected
    real_cache = Path(config.DEFAULT_CACHE_DIR)
    cache = work / "cache"
    for name in CACHE_SUBDIRS:
        if (real_cache / name).is_dir() and not (cache / name).exists():
            shutil.copytree(real_cache / name, cache / name)


def prepare(work: Path, lang: str) -> None:
    """Fresh home + config + output folder per language every run (the GUI edits them)."""
    home = work / f"home-{lang}"
    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(work / f"out-{lang}", ignore_errors=True)
    (home / ".config" / "cpgen").mkdir(parents=True)
    (home / ".config" / "cpgen" / "cpgen-config.yaml").write_text(
        SAMPLE_CONFIG.format(out=(work / f"out-{lang}").as_posix(), cache=(work / "cache").as_posix()),
        encoding="utf-8")


def tour(work: Path, lang: str, out: Path, x: int, only: list[str]) -> None:
    home = work / f"home-{lang}"
    for key, value in {"USERPROFILE": home, "HOME": home, "APPDATA": home / "AppData" / "Roaming",
                       "LOCALAPPDATA": home / "AppData" / "Local"}.items():
        os.environ[key] = str(value)
    (home / ".config" / "cpgen" / "cpgen-settings.yaml").write_text(
        f"language: {lang}\nrecent_files:\n  - {(home / '.config' / 'cpgen' / 'cpgen-config.yaml').as_posix()}\n",
        encoding="utf-8")
    log_file = open(work / f"tour.{lang}.log", "w", encoding="utf-8", buffering=1)
    started = time.monotonic()

    def log(*parts: object) -> None:
        log_file.write(f"{time.monotonic() - started:6.1f}s " + " ".join(str(p) for p in parts) + "\n")

    sys.path.insert(0, str(REPO / "python"))
    import config
    import config_gui
    import i18n
    import radiohorizon_background
    if Path(config.USER_CONFIG_PATH).resolve().parent != (home / ".config" / "cpgen").resolve():
        raise SystemExit(f"not sandboxed: {config.USER_CONFIG_PATH}")
    radiohorizon_background.request_replan = lambda *a, **k: None
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLineEdit, QTabWidget, QWidget

    app = QApplication(sys.argv)
    i18n.load_language_preference()
    config_gui._install_qt_translations(app)
    config_gui.install_wheel_guard(app)
    tr = config_gui.tr
    w = config_gui.MainWindow()
    w.move(x, 20)
    w.resize(1300, 900)
    w.show()
    sandbox_out = str(work / f"out-{lang}")

    def grab(widget: QWidget | None, name: str) -> None:
        if widget is None:
            log("nothing to grab", name)
            return
        w.statusBar().clearMessage()
        # The sandbox lies under the user's own profile: show the default output folder
        # instead (the codeplug viewer's file path).
        for edit in widget.findChildren(QLineEdit):
            text = edit.text()
            if text.startswith(sandbox_out):
                edit.setText("~/Documents/cpgen-Radio" + text[len(sandbox_out):].replace("\\", "/"))
        app.processEvents()
        widget.grab().save(str(out / f"{name}.{lang}.png"))
        log("saved", name)

    def after(seconds: float, action) -> None:
        QTimer.singleShot(int(seconds * 1000), action)

    def when(condition, action, settle: float = 0.0, timeout: float = 300.0, what: str = "") -> None:
        """`action` once `condition()` holds (polled), after `settle` seconds for map tiles;
        on timeout it runs anyway, logged."""
        deadline = time.monotonic() + timeout

        def poll() -> None:
            try:
                ready = bool(condition())
            except Exception:  # noqa: BLE001 - a widget not built yet
                ready = False
            if ready or time.monotonic() > deadline:
                if not ready:
                    log("timeout waiting for", what)
                after(settle, action)
            else:
                after(0.25, poll)
        poll()

    def main_tab(*labels: str) -> None:
        """The first of `labels` that exists - "Zonen (global)" is only "Zonen" without expert
        mode (MainWindow._global_tab_labels)."""
        def depth(widget: QWidget) -> int:
            n = 0
            parent = widget.parentWidget()
            while parent is not None:
                parent, n = parent.parentWidget(), n + 1
            return n

        # Main tabs first, with every label: a codeplug's own tab widget also has a "Zonen" tab.
        all_tabs = sorted(w.findChildren(QTabWidget), key=depth)
        for tabs in all_tabs:
            for label in labels:
                for i in range(tabs.count()):
                    if tabs.tabText(i) == tr(label):
                        tabs.setCurrentIndex(i)
                        return
        log("tab not found", labels)

    def button(text: str) -> QAbstractButton | None:
        for b in w.findChildren(QAbstractButton):
            if b.text() == tr(text) and b.isVisible():
                return b
        log("button not found", text)
        return None

    def click(text: str) -> None:
        b = button(text)
        if b is not None:
            b.click()

    def grab_modal_when_open(name: str, settle: float) -> None:
        def go() -> None:
            m = QApplication.activeModalWidget()
            grab(m, name)
            if m is not None:
                m.close()
        when(lambda: QApplication.activeModalWidget() is not None, go, settle, 60, name)

    # Each step gets `nxt` and calls it when done; a modal step returns from exec() once
    # its own grab closed the dialog.
    def codeplug_map(nxt) -> None:
        main_tab("Codeplugs")
        panels = [p for p in w.findChildren(config_gui.CodeplugChannelsMapPanel) if p.isVisible()]
        if not panels:
            log("no channel panel")
            nxt()
            return
        panel = panels[0]
        panel.build_btn.click()
        when(lambda: panel.build_btn.isEnabled(), lambda: (grab(w, "gui-codeplug-map"), nxt()),
             settle=4, timeout=300, what="channel build")

    def geo_dialog(nxt) -> None:
        main_tab("Zonen (global)", "Zonen")
        app.processEvents()
        grab_modal_when_open("gui-geo-zone-dialog", 10)
        editor = [e for e in w.findChildren(config_gui.GeoZonesEditor) if e.isVisible()][0]
        editor.table.setCurrentCell(0, 0)
        editor._edit()
        nxt()

    def dok_picker(nxt) -> None:
        grab_modal_when_open("gui-dok-map", 5)
        click("🗺️ Einzelne DOKs auf der Karte auswählen")
        nxt()

    def wizard(nxt) -> None:
        # fresh=True: the wizard as for a first configuration, so page 2 is the Heimat-DOK
        # page with the neighbour degree and its map (B01 with degree 1).
        def first() -> None:
            m = QApplication.activeModalWidget()
            if m is None:
                return
            for identity in m.findChildren(config_gui._WizardIdentityPage):
                identity.callsign_edit.setText("DL9XMPL")
            grab(m, "gui-wizard-1")
            identity = m.findChildren(config_gui._WizardIdentityPage)[0]
            identity.fixed_radio.setChecked(True)
            m.next()  # type: ignore[attr-defined]
            station = m.findChildren(config_gui._WizardStationPage)[0]
            station.position_edit.setText("49.4521, 11.0767")
            app.processEvents()
            grab(m, "gui-wizard-station")
            m.back()  # type: ignore[attr-defined]
            identity.mobile_radio.setChecked(True)
            m.next()  # type: ignore[attr-defined]
            page = m.findChildren(config_gui._WizardDokPage)[0]
            when(lambda: page._area_cells is not None, lambda: pick(m, page), 0.5, 120, "wizard cells")

        def pick(m, page) -> None:
            page.dok_combo.setCurrentIndex(page.dok_combo.findData("B01"))
            page.neighbor_degree_spin.setValue(1)
            after(5, lambda: (grab(m, "gui-wizard-2"), m.close()))  # map tiles

        when(lambda: QApplication.activeModalWidget() is not None, first, 1, 60, "wizard")
        dialog = config_gui.NewCodeplugWizard(w, fresh=True)
        kept.append(dialog)  # its map view must not be torn down while the generation starts
        dialog.exec()
        after(3, nxt)  # generating right after closing the wizard's map crashed Chromium

    def generate(nxt) -> None:
        # Once done, the dialog shows the finished codeplug - the same view as
        # "📄 Codeplugs anzeigen", with its source conflicts.
        def finished_dialog():
            found = [d for d in QApplication.topLevelWidgets()
                     if isinstance(d, config_gui.GenerationDialog) and d.isVisible()]
            return found[-1] if found and getattr(found[-1], "_viewer", None) is not None else None

        def go() -> None:
            dialog = finished_dialog()
            grab(dialog, "gui-codeplug-viewer")
            if dialog is not None:
                dialog.close()
        when(lambda: finished_dialog() is not None, go, settle=10, timeout=600, what="generation")  # large map: many tiles
        click("▶ Alle Codeplugs generieren")
        nxt()

    def ai_integration(nxt) -> None:
        # Tools > KI-Integration with Claude Desktop selected. Its config path and planned
        # entry name the sandbox home and the repo (the user's own profile): shown as "~"
        # and "cpgen" instead.
        def go() -> None:
            m = QApplication.activeModalWidget()
            if m is not None:
                m.tool_list.setCurrentRow(0)  # type: ignore[attr-defined]
                app.processEvents()
                for old, new in ((str(home), "~"), (str(REPO), "cpgen"),
                                 (home.as_posix(), "~"), (REPO.as_posix(), "cpgen")):
                    for label in (m.path_label, m.state_label):  # type: ignore[attr-defined]
                        label.setText(label.text().replace(old, new))
                    view = m.planned_view  # type: ignore[attr-defined]
                    view.setPlainText(view.toPlainText().replace(old, new).replace(
                        old.replace("\\", "\\\\"), new))
            after(1, lambda: (grab(m, "gui-ai-integration"), m.close() if m is not None else None))
        when(lambda: QApplication.activeModalWidget() is not None, go, 1, 60, "ai integration")
        config_gui.AiIntegrationDialog(w.current_path, w).exec()
        nxt()

    kept: list = []
    steps = [codeplug_map, geo_dialog, dok_picker, wizard, generate, ai_integration]
    if only:
        steps = [step for step in steps if step.__name__ in only]

    def run(i: int = 0) -> None:
        if i >= len(steps):
            log("done")
            after(2, app.quit)  # quitting right after closing a map dialog crashed Chromium
            return
        log("step", steps[i].__name__)
        try:
            steps[i](lambda: after(0.5, lambda: run(i + 1)))
        except Exception:
            log(traceback.format_exc())
            after(0.5, lambda: run(i + 1))

    after(3, run)
    app.exec()
    log_file.close()
    os._exit(0)  # skip Qt teardown: running map/web workers are irrelevant here


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--lang", nargs="+", default=["de", "en"])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--only", nargs="*", default=[], metavar="STEP",
                        help="only these steps: codeplug_map geo_dialog dok_picker wizard generate ai_integration")
    parser.add_argument("--tour", help=argparse.SUPPRESS)
    parser.add_argument("--x", type=int, default=20, help=argparse.SUPPRESS)
    args = parser.parse_args()
    work = args.workdir.resolve()
    out = args.out.resolve()
    if args.tour:
        tour(work, args.tour, out, args.x, args.only)
        return
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    copy_cache(work)
    runs = []
    for index, lang in enumerate(args.lang):
        prepare(work, lang)
        # One process per language, side by side: the i18n catalog and Qt translators are
        # process-wide.
        runs.append(subprocess.Popen([sys.executable, __file__, str(work), "--tour", lang, "--out", str(out),
                                      "--x", str(20 + 60 * index), "--only", *args.only]))
    for run, lang in zip(runs, args.lang):
        if run.wait() != 0:
            raise SystemExit(f"tour {lang} failed")
        print("log:", work / f"tour.{lang}.log")


if __name__ == "__main__":
    main()
