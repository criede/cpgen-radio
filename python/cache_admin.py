"""Cache inspection/invalidation/refresh across every repeater data source - powers
config_gui.py's "Cache-Management" dialog (Tools menu). Thin orchestration only: the
sources come from the registry (repeater_sources.py, CpgenConfig.repeater_sources()), and
each source's own on-disk cache format stays owned by its client module.

Copernicus DEM (copernicus_dem.py) is deliberately NOT part of the per-source model above -
its cache is keyed by 1x1-degree map tile, not by country (there is no fixed, enumerable
"every possible tile" list the way COUNTRY_SUGGESTIONS is for the others, and a tile is
never something a user would pick by name), it needs no api_token, and it never goes stale
the way a live repeater database can (so there's no "Aktualisieren"/refresh concept either -
see copernicus_dem.py's own module docstring). See elevation_cache_status()/
elevation_invalidate_all() below instead - config_gui.py's CacheManagerDialog gives it its
own, simpler UI section rather than forcing it through the generic per-source loop.

Radio Horizon's terrain-path and whole-zone membership caches are likewise independent of
countries and live refresh. Their status and separate invalidation functions operate only
on the two exact cache subdirectories owned by radiohorizon_zones.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import brandmeister
import copernicus_dem
import i18n
from i18n import tr


class CacheAdminError(RuntimeError):
    """Raised when a requested cache operation can't proceed as asked - e.g. invalidating a
    country with no cache file to invalidate in the first place."""


def cache_sources(cpgen_config) -> list[Any]:
    """The sources with a cache of their own, in display order - a source that only reads
    another source's cache (owns_cache False, e.g. DF6AX's network part) is left out so the
    cache is not listed twice."""
    return [source for source in cpgen_config.repeater_sources(include_disabled=True) if source.owns_cache]


def source_by_key(cpgen_config, key: str) -> Any:
    """The cache-owning source with `key` (fresh config, like every dialog action)."""
    for source in cache_sources(cpgen_config):
        if source.key == key:
            return source
    raise ValueError(f"Unknown source: {key!r}")


def _require_api_token(source: Any) -> None:
    """Raises CacheAdminError for a token source without a configured api_token. Both
    invalidate() and refresh() are explicit, user-initiated actions that lead straight to a
    live refetch (refresh() directly; invalidate() indirectly, via the next normal use) -
    without a token, repeatermap.de returns no data at all and repeaterbook.com falls back
    to a stricter keyless rate limit, so there is nothing useful either action would do."""
    if not source.has_token():
        raise CacheAdminError(tr(
            "Kein API-Token für {source} konfiguriert - Invalidieren/Aktualisieren "
            "ist ohne Token nicht möglich."
        ).format(source=source.label))


def expected_countries(cpgen_config) -> set[str]:
    """Every country the current Zonen-/Codeplug-config actually references - the global
    "Zonen (global)" countries plus every codeplug's own zones-override countries (same
    resolution config.CpgenConfig.codeplugs() itself already does for each entry's own
    zone_filters). Used to warn before refreshing a country nothing in the config currently
    wants - not wrong to do, just probably not what was intended."""
    countries = set(cpgen_config.zone_settings.get("countries") or [])
    for _backend_config, codeplug in cpgen_config.codeplugs():
        countries.update(codeplug.zone_filters.get("countries") or [])
    return countries


def invalidate(source: Any, countries: list[str] | None = None) -> int:
    """Deletes the on-disk cache file(s) of `source` - `countries` (each of which must
    already have a cache file - see CacheAdminError below), or every file for that source
    if `countries` is None - WITHOUT fetching anything new. The next real use (a codeplug
    generation, "Kanäle berechnen", the channel comparison tab, ...) refetches live and
    rebuilds the cache from scratch. Returns how many files were deleted. `countries` is
    ignored for a source with one shared file. Never touches RepeaterBook's own rate-limit
    marker file (see RepeaterBook.invalidate_all()) - deliberately: bypassing a real rate
    limit could get the configured callsign/IP blocked.

    Raises CacheAdminError instead of silently doing nothing if there is nothing to
    invalidate - silently reporting "0 files deleted" is easy to misread as success. Also
    raises CacheAdminError up front for a token source without a configured api_token -
    see _require_api_token()."""
    _require_api_token(source)
    if not source.per_country_cache:
        if not source.is_cached():
            raise CacheAdminError(tr("{source} hat aktuell keinen Cache zu invalidieren.").format(source=source.label))
        return source.invalidate(None)
    if countries is None:
        return source.invalidate(None)
    already_cached = set(source.cached_countries())
    missing = [country for country in countries if country not in already_cached]
    if missing:
        raise CacheAdminError(
            tr("Kein Cache vorhanden für: {countries} - nichts zu invalidieren.").format(countries=", ".join(i18n.country(c) for c in missing))
        )
    return source.invalidate(countries)


def refresh(source: Any, countries: list[str] | None = None) -> list[str]:
    """Immediately re-fetches `source` live, overwriting whatever cache exists -
    `countries`, or every country already cached for it if `countries` is None. A source
    with one shared file refetches that file, returning its label as a stand-in. Returns
    what was actually refetched. A fetch failure aborts immediately (not swallowed the way
    build_country_repeaters() tolerates one source failing) - this is an explicit,
    user-initiated action, so a real failure should surface directly. Also raises
    CacheAdminError up front for a token source without a configured api_token."""
    _require_api_token(source)
    return source.refresh(countries if source.per_country_cache else None)


def elevation_cache_status(config: "copernicus_dem.CopernicusDemConfig | None" = None) -> dict:
    """{"tile_count", "missing_count", "total_bytes"} for the Copernicus DEM cache - see
    copernicus_dem.cache_status()'s own docstring for why there's no age/expiry field here,
    unlike cache_status() above for the other three sources."""
    return copernicus_dem.cache_status(config)


def elevation_invalidate_all(config: "copernicus_dem.CopernicusDemConfig | None" = None) -> int:
    """Deletes every cached Copernicus DEM tile/marker file. Unlike invalidate() above,
    there's no per-item selection (a tile isn't something a user picks by name the way a
    country is) and no api_token gate (Copernicus DEM needs none) - always the whole cache.
    Returns how many files were deleted."""
    return copernicus_dem.invalidate_all(config)


RADIOHORIZON_PATH_CACHE = "radiohorizon-path-loss"
RADIOHORIZON_MEMBERSHIP_CACHE = "radiohorizon-zone-result"
RADIOHORIZON_PLAN_CACHE = "radiohorizon-candidate-plan"


def _directory_cache_status(cache_dir: Path, name: str) -> dict:
    directory = Path(cache_dir) / name
    files = list(directory.glob("*.json")) if directory.is_dir() else []
    sizes = []
    for path in files:
        try:
            sizes.append(path.stat().st_size)
        except FileNotFoundError:
            pass
    return {"file_count": len(sizes), "total_bytes": sum(sizes)}


def radiohorizon_cache_status(cache_dir: Path) -> dict[str, dict]:
    """Independent size/count status for attenuation and zone-membership caches."""
    return {
        "path_loss": _directory_cache_status(cache_dir, RADIOHORIZON_PATH_CACHE),
        "membership": _directory_cache_status(cache_dir, RADIOHORIZON_MEMBERSHIP_CACHE),
        "plans": _directory_cache_status(cache_dir, RADIOHORIZON_PLAN_CACHE),
    }


def _invalidate_directory_cache(cache_dir: Path, name: str) -> int:
    import memory_store

    memory_store.STORE.clear()  # or the next run would go on using what was just deleted
    directory = Path(cache_dir) / name
    if not directory.is_dir():
        return 0
    deleted = 0
    for path in (entry for entry in directory.iterdir() if entry.is_file()):
        try:
            path.unlink()
            deleted += 1
        except FileNotFoundError:
            pass
    return deleted


def invalidate_radiohorizon_path_loss(cache_dir: Path) -> int:
    import radiohorizon_zones

    # The index only lists what the path-loss files hold - it goes with them.
    _invalidate_directory_cache(cache_dir, radiohorizon_zones.PATH_LOSS_INDEX_DIR)
    _invalidate_directory_cache(cache_dir, radiohorizon_zones.LEGACY_PATH_LOSS_INDEX_DIR)
    return _invalidate_directory_cache(cache_dir, RADIOHORIZON_PATH_CACHE)


def invalidate_radiohorizon_plans(cache_dir: Path) -> int:
    """Per-candidate planning results ("Relais im Umkreis bestimmen"). Entries are keyed by
    repeater callsign/frequency/position, so a source update already invalidates exactly the
    changed repeaters; this drops everything."""
    return _invalidate_directory_cache(cache_dir, RADIOHORIZON_PLAN_CACHE)


def invalidate_radiohorizon_membership(cache_dir: Path) -> int:
    return _invalidate_directory_cache(cache_dir, RADIOHORIZON_MEMBERSHIP_CACHE)


def last_heard_cache_entries(
    config: "brandmeister.BrandmeisterConfig | None" = None,
) -> dict[str, list]:
    """Retained daily Last Heard snapshot dates and repeater IDs for the dedicated UI."""
    client = brandmeister.Brandmeister(config)
    return {"days": client.last_heard_snapshot_days(), "repeaters": client.last_heard_repeaters()}


def invalidate_last_heard_day(
    snapshot_day: str, config: "brandmeister.BrandmeisterConfig | None" = None,
) -> int:
    return brandmeister.Brandmeister(config).invalidate_last_heard_day(snapshot_day)


def invalidate_last_heard_repeater(
    device_id: int, config: "brandmeister.BrandmeisterConfig | None" = None,
) -> int:
    return brandmeister.Brandmeister(config).invalidate_last_heard_repeater(device_id)


def invalidate_all_last_heard(
    config: "brandmeister.BrandmeisterConfig | None" = None,
) -> int:
    return brandmeister.Brandmeister(config).invalidate_all_last_heard()
