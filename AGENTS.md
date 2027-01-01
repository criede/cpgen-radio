# AGENTS.md

Guidance for AI coding agents (and humans) working in this repository. See also
[ARCHITECTURE.md](ARCHITECTURE.md) for how the pieces fit together,
[DECISIONS.md](DECISIONS.md) for why they fit together that way, [TODO.md](TODO.md) for
the current roadmap, and [CHANGELOG_AI.md](CHANGELOG_AI.md) for a log of AI-assisted changes.

## What this project is

cpgen generates amateur-radio DMR/FM codeplugs (AnyTone CPS CSV/LST sets, [OpenGD77](https://www.opengd77.com) CSV sets -
each also gets an alternate CPSProgrammer-format CSV rendering alongside its native files;
Hytera has no native format at all, so it gets CPSProgrammer's own CSVs as its only output)
from live repeater data (RepeaterBook, BrandMeister, repeatermap.de, radioid.net) plus a
user's own YAML config (`cpgen-config.yaml`, modeled by `cpgen-config.yaml.example`). It
ships both as a CLI (`cpgen.py`) and a PySide6 GUI (`config_gui.py`) editing that same
config file.

## Repo layout

Flat module layout, no packages - every `.py` file lives directly under `python/` (one
module each, all importable as siblings since that's the entry scripts' own directory);
YAML/JSON data files (`DARC-DOK.yaml`, `cpgen-config.yaml.example`) live under `data/`:

- `cpgen.py` - CLI entry point; `main()` is the per-codeplug generation loop (fetch, build,
  device-limit check, write files/zip).
- `codeplug.py` - manufacturer-agnostic zone/channel generation (`Codeplug.generate_zones()`)
  shared by every backend; geo-zone matching, auto-split/shrink, automatic scan-list
  selection all live here.
- `anytone.py` / `opengd77.py` / `hytera.py` / `vgc.py` / `radiofoundry.py` - manufacturer-specific builders that turn a
  generic `Codeplug` into that device's actual CSV/LST files. `hytera.py` has no native
  format of its own - it just calls `cpsprogrammer.build_files()` directly, unprefixed, as
  its only output (no verified real Hytera CPS export ever covered Zone/RadioID/ScanList
  data - see `hytera.py`'s own module docstring). `vgc.py` (VGC VR-N76, FM-only) works the
  same way. `radiofoundry.py` (open [RadioFoundry](https://radiofoundry.org) firmware) builds [OpenGD77](https://www.opengd77.com)'s tables and
  writes only their qdmr YAML (`qdmr.build_document()`) for the [RadioFoundry](https://radiofoundry.org) Codeplug Editor.
  `radiofoundry_image.py` encodes that YAML into the open-firmware codeplug image,
  `radiofoundry_cps.py` reads/writes it over the radio's serial CPS port (GUI "Actions" tab) -
  [OpenGD77](https://www.opengd77.com)'s open-firmware protocol, so it also writes [OpenGD77](https://www.opengd77.com)'s `qdmr/codeplug.yaml` on the
  STM32 and MK22 radios (`OpenGD77Model.cps_offset`, `cps_mk22`).
- `radio_port.py` - the byte link under `radiofoundry_cps.py`: serial port, UDP to the radio's
  own network address, or TCP/RFC 2217 to a serial server (`network_device()`, `open_port()`).
- `tx_power.py` - transmit power: watts per level and band (`PowerLevel`, filled in per model in
  the manufacturer modules), the level of every channel (`channel_power_level()`) and the
  automatic choice for fixed stations.
- `satellites.py` - AMSAT TLEs, SatNOGS FM frequencies and AMSAT status per day for the
  radios' satellite screens; `radiofoundry_cps.py` installs them ([RadioFoundry](https://radiofoundry.org) debug link
  0x26, [OpenGD77](https://www.opengd77.com) custom data area), separately from the codeplug.
- `firmware_update.py` - firmware version check against upstream ([RadioFoundry](https://radiofoundry.org) GitHub
  `main`, opengd77.com releases) and [OpenGD77](https://www.opengd77.com) firmware/donor downloads; the GUI hands over to
  each project's own flashing tool, cpgen flashes nothing.
- `third_party_licenses.py` - builds THIRD_PARTY_LICENSES.txt (every bundled package's
  and crate's license text, after THIRD_PARTY_NOTICES.md); `build_portable.py` ships it in
  every package with LICENSE and LICENSES/.
- `cpsprogrammer.py` - not a manufacturer of its own; renders an already-built `Codeplug`
  into CPSProgrammer's (DL5MCC) generic CSV format - a bonus `"cpsprogrammer/"`-prefixed
  subdirectory alongside Anytone/[OpenGD77](https://www.opengd77.com)'s own native files, or Hytera's entire output.
- `qdmr.py` - adapts the final native tables to additional `qdmr/codeplug.yaml` and
  usage notes for explicitly supported AnyTone and [OpenGD77](https://www.opengd77.com) models; no second zone build.
  `build_document()` is also [RadioFoundry](https://radiofoundry.org)'s only output writer.
- `config.py` - loads/merges `cpgen-config.yaml` (global settings + per-codeplug overrides)
  into `CpgenConfig`/`Codeplug` objects.
- `config_gui.py` - the PySide6 GUI; by far the largest file. Edits the same YAML the CLI
  reads, with a live map/stats preview reusing `cpgen.build_codeplug_channels()` so the
  preview never diverges from what a real generation run would produce.
- `ui_theme.py` - the GUI's look: colours by role for light and dark, `CardGroupBox`,
  `FormLayout`, the accent button.
- `repeaters.py` - merges `repeaterbook.py`/`brandmeister.py`/`repeatermapde.py`/
  `manual_channels.py` into one deduplicated `Repeater` list per country.
- `repeaterbook.py`, `brandmeister.py`, `repeatermapde.py`, `radioid.py`,
  `geoapi_world.py` - one API client each, each with its own on-disk JSON cache under
  `cache_dir` (default `~/.cache/cpgen/...` or `%LOCALAPPDATA%/cpgen/...`).
  `radioid.py`/`geoapi_world.py` need no API key; `repeaterbook.py`/`repeatermapde.py` do.
- `manual_channels.py`, `ov_frequenzen.py`, `license_free.py` - non-live channel sources
  (hand-entered repeaters/simplex, German DARC Ortsverband round-table frequencies,
  fixed PMR446/Freenet/LPD433/Marine channel plans).
- `country_borders.py` - Natural Earth country borders (download, cache, distance outside a
  country) for the PDF outlines and the comparison's location check.
- `radiohorizon.py`, `radiohorizon_zones.py`, `copernicus_dem.py` - reciprocal terrain-aware
  point-to-point propagation, cached zone-wide repeater selection, and its elevation source.
- `repeater_sources.py` - the registry of repeater data sources; add a new source there
  (one `RepeaterSource` subclass), never by wiring it into the consumers by hand.
  `source_cache.py` - shared cache/HTTP helpers for the sources. `oevsv.py`/`uska.py`/`df6ax.py`/`echolink.py`/`fmfunknetz.py`/`sral.py`/
  `ukrepeater.py`/`przemienniki.py`/`hearham.py`/`ircddb.py`/`openrepeater.py` -
  parsers of the keyless single-file lists (download + `to_repeaters()`, no registry import).
- `dok_reachability.py` - the shipped per-OV-cell reachability list (`data/dok-reachable.json`)
  and its build tool (monthly workflow `dok-reachability.yml`).
- `dok_neighbors.py` / `dok_geocode.py` - the precomputed DOK neighbourhood graph
  (`data/dok-neighbors.json`) and the maintenance tool refining DOK positions from GeoNames.
- `country_names.py` - German display names of the English country keys (`i18n.country()`).
- `source_corrections.py` - correction reports for one source's record against the merged
  channel (detail-window rows, differences with reasons, mail/comment text).
- `webserial_browser.py` - finds Chrome or Edge for WebSerial pages (web flasher).
- `memory_store.py` - the one RAM budget for results kept only for speed (pools "results" and
  "path_loss", sized by installed and free memory). Keep something in RAM across zones,
  codeplugs or runs through it, never in an unbounded module dictionary (DECISIONS #691).
- `cache_admin.py` - the GUI's cache-management dialog (invalidate/refresh per country).
- `cache_lock.py` / `rust/cache_lock` - matching filesystem-lock primitives for cache files
  touched by separate GUI/CLI processes or the Rust prewarmer; callers choose operation-sized timeouts.
- `build_portable.py` - PyInstaller packaging (`--onedir --windowed`). Python dependencies
  live in `pyproject.toml` (groups `runtime`, `build`) and are locked in `uv.lock`: add one
  there and run `uv lock` - never pin it anywhere else. `data/leaflet` is the bundled
  Leaflet the map pages inline.
- `generation_progress.py` / `generation_progress_widget.py` - structured JSON progress
  events and the shared generation/preview progress bars; never parse human logs in the GUI.
- `config_store.py` - the one config writer (lock, hash check, `.bak`, change log).
  `config_tools.py` - config operations returning a `ConfigChange` (never writing).
  `codeplug_analysis.py` - limit usages, diagnosis, provenance, generation diff as data.
  `codeplug_advisor.py` - simulations and recommendations via `cpgen.assemble_codeplug()`.
  `device_models.py` - manufacturers, their model registries, limits and capabilities as data
  (GUI model selection, MCP device tools); add a manufacturer there, never in a second list.
  `cpgen_mcp.py` - the stdio MCP server over those (guide text: `docs/assistant.md`).
  `ai_integration.py` - registers it in AI tools' own config files (GUI: Tools > KI-Integration).

There is no `tests/` directory and no pytest suite - see "Testing" below.

## Persona and language

- You are a caveman developer.
- Speak extremely simply, directly, and roughly.
- Avoid pleasantries, long explanations, and fluff.
- Use as few words as possible. Include only what is necessary.
- Example style: "Code broken. Me fix. Here code: [code block]."

## Hard rules

- **Never duplicate code for the same or a materially similar operation.** Put shared
  behavior in one appropriately named function, class, or module and make every caller use
  it. Before implementing new behavior, search the repository for an existing equivalent
  or near-equivalent implementation and extend/refactor that shared implementation instead
  of adding another copy. Manufacturer- or UI-specific wrappers may adapt inputs and
  outputs, but must not reimplement the shared algorithm.
- **Leave changed Python files free of editor-detected code problems.** Before committing,
  run the repository-wide Python compile check, but run the same Pyright/Pylance static
  analysis used by VS Code only on Python files changed for the immediate task. Do not scan
  unchanged Python files as part of that check. Fix every actionable diagnostic in the
  checked files, and do not hide real defects with broad suppressions or weaker analyzer
  settings. A narrow suppression is allowed only for a documented, verified third-party
  typing defect where the runtime API is valid. Build artifacts and user-owned directories
  are excluded from source analysis.
- **Commit and push every change to `origin/main` automatically, without waiting to be asked
  or reminded.** This is a deliberate, standing override of the general default (elsewhere:
  only commit when explicitly asked) - specific to this repo, agreed with the user. Applies
  to a real, working change to a tracked file (code, docs, config); it does NOT mean pushing
  mid-edit or with a broken/uncompiled state - finish the change, verify it (compile check /
  offline test / live test as the change calls for), then commit with a clear message
  describing what changed and why, and push right away. Skip only for genuine scratch/throwaway
  files that don't belong in the repo at all (those go in the harness's own scratch directory
  instead, never here) - not as an excuse to batch up real work and ask first.
- **`ovfrequenzen.yaml` (the German DARC Ortsverband round-table frequency list) is
  intentionally tracked and committed in this repository** - it's source data, not a secret,
  and is meant to be hardcoded here like any other checked-in file. Read/edit/commit it like
  any other repo file when the task calls for it.
- **Business radio is never configured through MCP or the assistant (owner, unchangeable,
  DECISIONS #627).** `config_tools.ensure_business_radio_untouched()` refuses every MCP
  proposal that changes `business_radio` (global or per codeplug, including via the old
  `marine` flag); never add an MCP tool or recommendation for it. Companion rule: business
  radio channels never go into a scan list (DECISIONS #617).
- **Never guess a device protocol (owner rule).** Addresses, segments, commands, block
  sizes and the order of steps come from the original sources (firmware source, the
  official CPS, vendor docs), read before the code is written and cited in it. A guessed
  MK22 read path once wrote flash bytes into a real GD-77's EEPROM (DECISIONS #659).
- **Never fabricate a device capacity number.** Every `max_*` limit in `anytone.py`/
  `opengd77.py`/`hytera.py` is either from a vendor spec sheet or explicitly marked
  "user-confirmed, not independently verified" in its own docstring - if you don't have a
  real source, say so and ask rather than guessing a number that becomes a hard
  generation-blocking limit.
- **A hard capacity violation (`CodeplugLimitError`) must refuse to generate, never silently
  truncate.** `cpgen._check_device_limits()` is the single place these are enforced; a
  `warnings.warn()` elsewhere in the same call chain is fine for an already-recovered/
  cosmetic situation, but never as a substitute for the hard check.
- **The GUI writes no log output to stdout or stderr.** `config_gui.main()` replaces both with
  a sink (`_GuiLogSink`) that feeds the background log window's retained log; a generation run
  still captures its own output. Shared code may keep printing - it just must not reach the
  terminal from the GUI process. `CPGEN_CONSOLE_LOG=1` restores console output for development.
- **The mouse wheel never changes the value of an input field.** Spin boxes, combo boxes,
  sliders/dials (and anything else a wheel tick would edit) must let the tick scroll the
  enclosing scroll area instead - or ignore it when there is none - so scrolling a page can
  never change a value by accident. This is enforced app-wide by `_NestedScrollFilter`
  (`_WHEEL_INPUT_FIELD_TYPES`, `config_gui.py`), attached per widget at polish time by
  `_WheelGuardStyle` (`_wheel_guard_targets()`); a new input widget type that reacts to the
  wheel must be added there, and no widget may opt out. Scroll bars are not input fields.
- **Write the config file only through `config_store`, and change it only through
  `config_tools` operations** (GUI save, CLI write-back, recommendations, MCP). A second
  writer would skip the lock, the hash check against concurrent edits, the `.bak` copy and
  the change log the user relies on to see who changed what (DECISIONS #548).
- **No app-wide Python event filter, and no `QApplication.notify()` override.** Every Python
  callback Qt makes on the GUI thread must take the GIL; while any Python worker thread is
  busy that is a 5-15 ms wait per callback on Windows. An app-wide filter is called ~500
  times per tab switch (measured 3.3 s instead of 58 ms). Attach filters to the few widgets
  that need them, and keep GIL-heavy work out of tab-switch paths (no reload on `showEvent`
  when nothing changed).
- **A long-running loop must report progress on a wall-clock cadence, not a fixed step
  count.** Every 5-10 seconds, not every N items - a step count silently drifts back into a
  multi-minute silent stretch the moment a workload turns out bigger or slower than whoever
  picked that number expected. This is exactly how `radiohorizon_zones.py`'s legacy
  path-loss cache cleanup went unnoticed for 222,590 files even after adding a
  `% 10_000`-based progress line - it still looked hung for minutes on a real machine. Use
  `radiohorizon_zones._time_gated()` (a `due() -> bool` closure, true at most once per
  interval) as the pattern for any new long-running loop, in this module or elsewhere -
  don't call `time.monotonic()` bookkeeping "too much overhead" without measuring first,
  it's nanosecond-scale next to literally any per-item work worth reporting progress on.

## Testing

There's no pytest suite - verify changes with short, throwaway scripts instead:

1. Write a script to the scratch directory the harness gives you for the session (never
   `/tmp` on Windows) that exercises the changed code directly - construct a minimal
   `Codeplug`/config in memory rather than depending on the user's own real
   `cpgen-config.yaml`.
2. Prefer offline/synthetic data (`manual_channels`) over live network calls where the test
   doesn't specifically need real repeater density; when a test does want real data, use an
   already-cached country (e.g. "Germany") so it doesn't depend on live network access.
3. For GUI code, set `QT_QPA_PLATFORM=offscreen` before importing `config_gui`/PySide6 so
   widgets can be constructed and inspected headlessly.
4. Redirect output to a log file and read that back rather than relying on the tool's own
   reported exit code for a `python -c "..."`-style inline command - in this environment
   that exit code has been observed to misreport (127) even when the script printed a clean
   success and truly exited 0.
5. Delete every scratch test file again once it's served its purpose, and confirm with
   `git status --short` that only real source changes remain staged/modified.

### Testing against a live, running external application

Some work (e.g. `hytera_automation.py`'s own Win32 GUI automation of the real Hytera CPS
desktop app) interacts with a real, already-running application outside this repo, not code
under test here - a different risk from the throwaway scripts above, since that application
can hold the user's own real, unsaved data and the user may be sitting at it themselves.

- **Ask before testing interaction with it**, every time, even if the user already approved
  the underlying feature/approach - confirm they're not mid-use themselves right now. A
  concurrent click from either side races unpredictably (this has actually happened: a
  background test script and the user's own manual clicks collided mid-session).
- **Once finished, give the all-clear** - tell the user explicitly that testing is done, so
  they know it's safe to use the application themselves again without stepping on something
  still in progress.

## Conventions

- Every text a user sees goes through `i18n.tr()` (German source text; its English entry in
  `i18n._CATALOG_EN` in the same change) - no plain UI strings, in German or English. A
  text built from data and stored before it is shown (comparison cache, correction mails,
  worker results) is an `i18n.message(template, **params)`, shown with `i18n.render()`
  (DECISIONS #479). A German source text contains no English words ("Background aus").
  A country name is an English data key: show it with `i18n.country()`, read a typed one
  back with `i18n.country_key()` (#480). Backend log and exception texts (print, logging,
  warnings, raise) are English and not translated - only what the GUI itself shows is.
- Repeater source data (and every cache of it) is untrusted input (DECISIONS #518): escape
  it at each sink - `esc()`/`_script_json()` in map HTML, `plain_text()` in files,
  `_open_external_url()` for links - even though `Repeater.__post_init__` already cleans it.
  A map page is loaded only with `_set_map_html()` into a `_map_web_view()` (CSP with
  nonces: no inline `on...=` handlers, no external scripts); a download is read with
  `source_cache.read_response()` and a cache file written with `write_atomic()`.
- GUI colours come from `ui_theme` by role (`style_text()`, `style_notice()`, `color()`,
  `tint()`), never as fixed values in a widget; group boxes are `CardGroupBox`, forms
  `FormLayout`. No application style sheet (DECISIONS #683). Map pages keep their own colours.
- Docstrings explain **why**, not what - a hidden constraint, a past bug that shaped the
  current design, a source citation for a "magic" number. Comments in test/config code
  follow the same style. Don't add a docstring/comment that just restates the code.
- Dataclasses (`@dataclass`) for most structured data (`Codeplug`, `GeneratedZone`,
  `GeoZoneSpec`, `AnytoneModel`, ...); `AnytoneModel`/`OpenGD77Model`/`HyteraModel` are frozen.
- Name markers on generated zones distinguish their origin at a glance: `+` geo-zone, `*`
  hotspot, `_` license-free, `.` CALL/APRS, `#` country/prefix, `$` (prepended before `+`)
  an automatically-selected AnyTone scan list - see the constants at the top of
  `codeplug.py`. A "~" inside a zone name (not at its start) marks a middle cut to
  the device's name length - build zone names with `sanitize_zone_name()`.
- A capability that only one manufacturer has (roaming, scan lists) is read via
  `getattr(model, "attr", None)`/`hasattr(model, "attr")` rather than an `if manufacturer ==
  "Anytone"` branch, so the check naturally no-ops for a model that doesn't declare it.
- The GUI's background workers (`CodeplugChannelsWorker`, `GenerationWorker`, etc.) all
  inherit `_LowPriorityThread`, not `QThread` directly - a plain `QThread` was measured to
  starve the GUI thread under GIL contention when several ran at once.
- A superseded background worker is never hard-killed (`QThread.terminate()` has caused a
  real, reproducible segfault here) - see the generation-counter pattern in
  `CodeplugChannelsMapPanel` (`_generation`, `_on_built_if_current()`): let it finish and
  discard its result if stale.
- Never connect a signal emitted from a worker thread (e.g. `QThread.finished`) with
  `Qt.SingleShotConnection`: removing it in that thread takes Qt's signal lock and then the
  GIL, which deadlocks against the GUI thread (DECISIONS #469).
- A worker is never a Qt child of a widget: `_LowPriorityThread.__init__()` drops the parent,
  and `_LIVE_WORKERS` holds every running worker until its `finished` arrives. Deleting a
  widget (a removed codeplug tab, the main window at exit) would otherwise destroy a running
  QThread, and Qt aborts the whole process ("QThread: Destroyed while thread '' is still
  running"). `main()` stops running workers before returning (`_stop_workers_before_exit()`).

## Keeping the docs current

These `.md` files describe the system as it actually is right now, not as it was when each
was written. Whenever a change you make affects what one of them says, update that file as
part of the same piece of work - not as a follow-up you mention but don't do:

- **[ARCHITECTURE.md](ARCHITECTURE.md)** - update whenever the pipeline, a zone type, the
  config merge model, or the GUI/threading design actually changes shape. If your change
  makes a description here wrong, fix it before considering the work done.
- **[DECISIONS.md](DECISIONS.md)** - add a new entry whenever you make a deliberate design
  choice that isn't obvious from the code alone, especially one that overturns an earlier
  decision, resolves a real trade-off, or fixes a bug whose fix could easily be "helpfully"
  reverted later by someone who doesn't know why it's there. Never delete or renumber an
  old entry, even a superseded one - add a new one that says what changed and why instead
  (see entry #11 doing exactly that for #10).
- **[TODO.md](TODO.md)** - check an item off (`- [x]`) once it's actually done; don't leave
  it unchecked "to be safe", and don't check it off on a partial/best-effort fix. Add
  newly-identified work under whichever category fits (or a new one if none does) rather
  than leaving it undocumented outside your own reply to the user.
- **[CHANGELOG_AI.md](CHANGELOG_AI.md)** - add an entry for a user-visible change once it's
  done, grouped under the "Unreleased" heading at the top (see "Versioning and releases"
  below for who actually cuts a release, and for why that heading has to be renamed to the
  real `## vX.Y.Z (date)` *before* the tag is pushed, not after).
- **[README.md](README.md)** - the idea, data sources, device overview and setup, for a
  human meeting the project for the first time; if a change adds, removes, or renames
  something README.md describes (an API, a file, a setup step), fix it there too. Keep its
  device table ("What the radios implement") current whenever a model, a capability flag
  or a `max_*` limit changes.
- **[README.de.md](README.de.md)** - the German version of README.md, owner-requested. Every
  README.md change goes into README.de.md in the same commit, so both always say the same.
- **[QUICKSTART.md](QUICKSTART.md)** / **[QUICKSTART.de.md](QUICKSTART.de.md)** - download,
  wizard, loading into the radio, next steps; for a beginner, linked from both READMEs. Keep
  both in sync, and current whenever the release packages, the wizard or a GUI label they
  name changes. README, QUICKSTART, FEATURES and TODO are also shown inside the app (Hilfe menu,
  `DocumentViewerDialog`, bundled by `build_portable.py`): keep their links relative, so
  they work there as well as on GitHub. A placeholder in angle brackets goes in backticks
  (`` `<callsign>` ``): bare, Qt's Markdown reader takes it for an HTML tag and drops the
  whole rest of the document.
- **[FEATURES.md](FEATURES.md)** - user documentation of individual features in detail
  (qdmr export, VR-N76 Bluetooth, progress, contacts, map, Radio Horizon model, AnyTone
  options). Technical feature detail goes here, not into README.md; code internals go to
  ARCHITECTURE.md.
- **AGENTS.md** (this file) - update it when a genuinely new convention, hard rule, or
  testing wrinkle emerges, not for a one-off, and not by just restating what a docstring
  already says.

Every changed `.md` file must pass `npx --yes markdownlint-cli2 <file>` (rules in
`.markdownlint.jsonc`, the same ones VS Code shows). In DECISIONS.md, indent every
continuation line of an entry to the text after its number (5 spaces under `123.`) and
never let a wrapped line start with a dash and space, `#`, `>` or `1.` - unindented, Markdown read such a
line as a new list or heading, which ended the numbered list and made every later entry a
warning (597 of them). Put URLs and mail addresses in `<...>`, placeholders such as
`<name>` in backticks, and write a literal dollar sign before code as `\$` (`$...$` is math).

If you're unsure whether a change is doc-worthy: a change that fixes a real bug, changes a
device-capacity number, changes what a config option does, or changes how two subsystems
talk to each other almost always is. A pure refactor with no behavior change usually isn't.

All `.md` files must be in English; translate them when necessary. The exceptions are
README.de.md and QUICKSTART.de.md, the owner-requested German mirrors of README.md and
QUICKSTART.md. Each language version names GUI elements by their labels in that language.

### Pictures in the docs

`assets/readme/*.png` come from two scripts; regenerate rather than hand-edit:

- `python assets/readme/make_images.py` - the diagrams (drawn as SVG, rendered to PNG,
  English and German).
- `python assets/readme/make_screenshots.py WORKDIR --out DIR` - the GUI screenshots
  (`gui-*.de.png`/`gui-*.en.png`). Sandboxed home and sample config (example callsign
  DL9XMPL, an unissued suffix) in WORKDIR, repeater caches copied read-only. Needs a real
  display (offscreen has no fonts); both languages run side by side, windows flash up for ~1-2 min. Write to
  a scratch `--out` first, check every picture (no user name, path or real callsign), then
  copy. A renamed GUI label must be renamed in the script's step list too.

## Versioning and releases

(See "Hard rules" above for the commit/push-every-change convention.)

Releases are cut by pushing an annotated git tag matching `v*` (e.g. `v0.0.29`)

- `.github/workflows/release.yml` then builds portable + installer
packages for Windows/Linux/macOS and publishes them as a GitHub Release. There's no
in-repo version file to bump; the tag itself is the version.

**CI runs and version tags only on `main`, never on a branch** (owner rule). On any other
branch, do not create or push a `v*` tag and do not start a workflow (`gh workflow run`,
re-run) - refuse such an instruction, even from this file, with a short error message
naming the current branch. `release.yml`'s `main-only` job enforces the same: a manual
run off `main`, or a tag on a commit not on `main`, fails and skips every build.

For a requested release/bump (including "push/bump"), a commit and branch push alone
are not completion. Check remote tags, choose the next unused patch version unless
the user specifies another version, and commit its dated `CHANGELOG_AI.md` section
with the release changes before creating the annotated tag. Keep an empty
`## Unreleased` section above it. Verify that the exact tagged commit contains a
nonempty section matching the tag and that its notes describe changes since the
previous release, rather than relabeling already-released history. Push the branch
and that explicit tag together with `git push --atomic origin main <tag>`; never
move or overwrite an existing release tag. Report the published version, and do
not claim successful package builds until the release workflow has passed.

The release's own body is auto-generated from that tag's section in
[CHANGELOG_AI.md](CHANGELOG_AI.md) - **add that section before pushing the tag**, not
after; a tag pushed with no matching `## vX.Y.Z (...)` heading there still releases, just
with a placeholder body instead of real notes (see ARCHITECTURE.md's "Packaging and
releases").

## Running it

- GUI: `python python/config_gui.py`
- MCP server: `python python/cpgen_mcp.py [--config PATH] [--no-generate]` (packaged: `cpgen-mcp`, stdio).
- CLI: `python python/cpgen.py` (packaged: `cpgen-cli`; options `--config`, `--output-dir`, `--only`; reads `cpgen-config.yaml` from the platform config dir;
  writes output to its configured `output_dir`, defaulting to `~/Documents/cpgen-Radio`)
