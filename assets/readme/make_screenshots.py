"""Regenerates the GUI screenshots in assets/readme/ (gui-*.de.png, gui-*.en.png).

    python assets/readme/make_screenshots.py WORKDIR [--lang de en] [--out DIR]

Why a sandbox: MainWindow loads/saves the config through recent_files in the user's own
settings file and writes window state there too - a tour run against the real home
directory would overwrite the user's own config. So each run points HOME/USERPROFILE/
APPDATA at WORKDIR/home, writes a sample config there (the example callsign DL9XMPL - a
four-letter suffix the BNetzA does not issue, so no real person is shown) and copies the
repeater caches read-only into WORKDIR (Radio Horizon/DEM caches are left out - several
GB and not needed for these pictures). The real cache is only read, never written.

Not offscreen: the offscreen platform has no fonts. The window shows up briefly on the
desktop; do not use the mouse while the tour runs (about 6 minutes per language).

The tour is a fixed list of timed steps (QTimer); modal dialogs are grabbed from a timer
started just before they open. Delays are generous because the channel build and the
generation run read the copied caches. If a GUI label changes, adjust it in STEPS below -
labels are looked up through i18n.tr(), so use the German source text.

Check every picture before committing: no user name, path or real callsign may show.
The status bar is cleared before each grab because it can show the sandbox path.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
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
codeplugs:
- callsign: DL9XMPL
  device_id: HT
  manufacturer: Anytone
  model: AT-D878UV II Plus
"""


def prepare(work: Path) -> None:
    """Fresh home + config every run (the GUI edits both); the cache copy is kept between
    runs because copying it is the slow part."""
    sys.path.insert(0, str(REPO / "python"))
    import config  # noqa: E402 - real default cache dir, read before HOME is redirected
    real_cache = Path(config.DEFAULT_CACHE_DIR)
    cache = work / "cache"
    for name in CACHE_SUBDIRS:
        if (real_cache / name).is_dir() and not (cache / name).exists():
            shutil.copytree(real_cache / name, cache / name)
    home = work / "home"
    shutil.rmtree(home, ignore_errors=True)
    (home / ".config" / "cpgen").mkdir(parents=True)
    (home / ".config" / "cpgen" / "cpgen-config.yaml").write_text(
        SAMPLE_CONFIG.format(out=(work / "out").as_posix(), cache=cache.as_posix()), encoding="utf-8")


def tour(work: Path, lang: str, out: Path) -> None:
    home = work / "home"
    for key, value in {"USERPROFILE": home, "HOME": home, "APPDATA": home / "AppData" / "Roaming",
                       "LOCALAPPDATA": home / "AppData" / "Local"}.items():
        os.environ[key] = str(value)
    (home / ".config" / "cpgen" / "cpgen-settings.yaml").write_text(
        f"language: {lang}\nrecent_files:\n  - {(home / '.config' / 'cpgen' / 'cpgen-config.yaml').as_posix()}\n",
        encoding="utf-8")
    log_file = open(work / f"tour.{lang}.log", "w", encoding="utf-8", buffering=1)

    def log(*parts: object) -> None:
        log_file.write(" ".join(str(p) for p in parts) + "\n")

    sys.path.insert(0, str(REPO / "python"))
    import config
    import config_gui
    import i18n
    import radiohorizon_background
    if Path(config.USER_CONFIG_PATH).resolve().parent != (home / ".config" / "cpgen").resolve():
        raise SystemExit(f"not sandboxed: {config.USER_CONFIG_PATH}")
    radiohorizon_background.request_replan = lambda *a, **k: None
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QAbstractButton, QApplication, QTabWidget, QWidget

    app = QApplication(sys.argv)
    i18n.load_language_preference()
    config_gui._install_qt_translations(app)
    config_gui.install_wheel_guard(app)
    tr = config_gui.tr
    w = config_gui.MainWindow()
    w.move(20, 20)
    w.resize(1300, 900)
    w.show()

    def grab(widget: QWidget | None, name: str) -> None:
        if widget is None:
            log("nothing to grab", name)
            return
        w.statusBar().clearMessage()
        widget.grab().save(str(out / f"{name}.{lang}.png"))
        log("saved", name)

    def main_tab(label: str) -> None:
        for tabs in w.findChildren(QTabWidget):
            for i in range(tabs.count()):
                if tabs.tabText(i) == tr(label):
                    tabs.setCurrentIndex(i)
                    return
        log("tab not found", label)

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

    def grab_modal_later(seconds: float, name: str) -> None:
        def go() -> None:
            m = QApplication.activeModalWidget()
            grab(m, name)
            if m is not None:
                m.close()
        QTimer.singleShot(int(seconds * 1000), go)

    def grab_dialog_later(seconds: float, cls: type, name: str) -> None:
        def go() -> None:
            found = [d for d in QApplication.topLevelWidgets() if isinstance(d, cls) and d.isVisible()]
            grab(found[-1] if found else None, name)
            if found:
                found[-1].close()
        QTimer.singleShot(int(seconds * 1000), go)

    def build_channels() -> None:
        panels = [p for p in w.findChildren(config_gui.CodeplugChannelsMapPanel) if p.isVisible()]
        if panels:
            panels[0].build_btn.click()

    def geo_dialog() -> None:
        grab_modal_later(12, "gui-geo-zone-dialog")
        editor = [e for e in w.findChildren(config_gui.GeoZonesEditor) if e.isVisible()][0]
        editor.table.setCurrentCell(0, 0)
        editor._edit()

    def dok_picker() -> None:
        grab_modal_later(12, "gui-dok-map")
        click("🗺️ Einzelne DOKs auf der Karte auswählen")

    def wizard() -> None:
        def page(n: int) -> None:
            m = QApplication.activeModalWidget()
            grab(m, f"gui-wizard-{n}")
            if m is not None and n < 2:
                m.next()  # type: ignore[attr-defined]
                QTimer.singleShot(2500, lambda: page(n + 1))
            elif m is not None:
                m.close()
        QTimer.singleShot(3000, lambda: page(1))
        config_gui.NewCodeplugWizard(w).exec()

    def generate() -> None:
        grab_dialog_later(150, config_gui.GenerationDialog, "gui-generation")
        click("▶ Alle Codeplugs generieren")

    def viewer() -> None:
        grab_dialog_later(10, config_gui.CodeplugViewerDialog, "gui-codeplug-viewer")
        click("📄 Codeplugs anzeigen")

    # (seconds to wait before the step, step)
    steps = [
        (4, lambda: (main_tab("Codeplugs"), click("Alle aufklappen"))),
        (3, build_channels),
        (70, lambda: grab(w, "gui-codeplug-map")),
        (1, lambda: main_tab("Zonen (global)")),
        (4, lambda: grab(w, "gui-zones-global")),
        (1, geo_dialog),
        (3, dok_picker),
        (3, wizard),
        (3, generate),
        (160, viewer),
        (15, lambda: main_tab("Kanäle (Quellenvergleich)")),
        (25, lambda: grab(w, "gui-source-comparison")),
    ]

    def run(i: int = 0) -> None:
        if i >= len(steps):
            log("done")
            app.quit()
            return
        delay, step = steps[i]

        def go() -> None:
            try:
                step()
            except Exception:
                log(traceback.format_exc())
            run(i + 1)
        QTimer.singleShot(int(delay * 1000), go)

    run()
    app.exec()
    log_file.close()
    os._exit(0)  # skip Qt teardown: running map/web workers are irrelevant here


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--lang", nargs="+", default=["de", "en"])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--tour", help=argparse.SUPPRESS)
    args = parser.parse_args()
    work = args.workdir.resolve()
    out = args.out.resolve()
    if args.tour:
        tour(work, args.tour, out)
        return
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    for lang in args.lang:
        prepare(work)
        # One process per language: the i18n catalog and Qt translators are process-wide.
        subprocess.run([sys.executable, __file__, str(work), "--tour", lang, "--out", str(out)], check=True)
        print("log:", work / f"tour.{lang}.log")


if __name__ == "__main__":
    main()
