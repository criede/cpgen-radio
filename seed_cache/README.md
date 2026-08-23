# seed_cache/

A checked-in snapshot of BrandMeister/radioid.net/RepeaterBook/repeatermap.de/geoapi.world
cache data, bundled into every release package by `build_portable.py`'s `seed_cache()` (see
its own docstring and `config.bootstrap_cache_from_bundle()`) so a fresh install starts out
with usable repeater/talkgroup/geocoding data instead of an empty cache.

Currently a DACH-focused snapshot (Germany/Austria/Switzerland/Liechtenstein, plus whatever
other countries happened to be cached when this was last refreshed) - not exhaustive. A
country with no file here just falls back to the normal live fetch on first use, same as
before this existed.

## Refreshing

Copy the relevant subset of your own local cache directory (`~/.cache/cpgen`, or the
platform equivalent - see `config.DEFAULT_CACHE_DIR`) over the matching folders here, then
commit. Do **not** copy `radioid/user_*.json` - those are per-callsign DMR-ID lookups
(`Radioid.get_dmr_ids()`), specific to whoever ran that lookup locally, not generically
useful seed data, and not something to publish.

Freshness (`max_cache_age_days`) is judged by each file's on-disk mtime, not any embedded
timestamp - a git checkout/PyInstaller copy resets that to build time, so a shipped seed
always looks "fresh" to a new install regardless of how old the underlying data actually is
when the release was cut. Refresh this before cutting a release if it's grown noticeably
stale.
