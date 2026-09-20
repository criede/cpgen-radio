"""Cache inspection/invalidation/refresh across every live data source (BrandMeister/
radioid.net, RepeaterBook, repeatermap.de) - powers config_gui.py's "Cache-Management"
dialog (Tools menu). Thin orchestration only: each source's own on-disk cache format stays
fully owned by that source's own module (brandmeister.py/repeaterbook.py/repeatermapde.py/
radioid.py) - this module just picks the right client and calls its own public
cached_countries()/cache_status()/invalidate_country()/invalidate_all() methods.

Copernicus DEM (copernicus_dem.py) is deliberately NOT part of SOURCES/the per-country
model above - its cache is keyed by 1x1-degree map tile, not by country (there is no fixed,
enumerable "every possible tile" list the way COUNTRY_SUGGESTIONS is for the others, and a
tile is never something a user would pick by name), it needs no api_token, and it never
goes stale the way a live repeater database can (so there's no "Aktualisieren"/refresh
concept either - see copernicus_dem.py's own module docstring). See
elevation_cache_status()/elevation_invalidate_all() below instead - config_gui.py's
CacheManagerDialog gives it its own, simpler UI section rather than forcing it through the
generic per-source loop.

Radio Horizon's terrain-path and whole-zone membership caches are likewise independent of
countries and live refresh. Their status and separate invalidation functions operate only
on the two exact cache subdirectories owned by radiohorizon_zones.py.
"""

from __future__ import annotations

from pathlib import Path

import brandmeister
import copernicus_dem
import repeaterbook
import repeatermapde

SOURCE_BRANDMEISTER = "brandmeister"
SOURCE_REPEATERBOOK = "repeaterbook"
SOURCE_REPEATERMAP = "repeatermap"
SOURCES = [SOURCE_BRANDMEISTER, SOURCE_REPEATERBOOK, SOURCE_REPEATERMAP]

SOURCE_LABELS = {
    SOURCE_BRANDMEISTER: "radioid.net / BrandMeister",
    SOURCE_REPEATERBOOK: "RepeaterBook",
    SOURCE_REPEATERMAP: "repeatermap.de",
}

# True for a source with one cache file per country (BrandMeister, RepeaterBook, each
# enumerable via cached_countries()); repeatermap.de caches a single shared file instead -
# it contains the token's entire multinational region, filtered by country on read,
# so refreshing/deleting that source's cache remains a single shared operation.
SOURCE_HAS_PER_COUNTRY_CACHE = {
    SOURCE_BRANDMEISTER: True,
    SOURCE_REPEATERBOOK: True,
    SOURCE_REPEATERMAP: False,
}


class CacheAdminError(RuntimeError):
    """Raised when a requested cache operation can't proceed as asked - e.g. invalidating a
    country with no cache file to invalidate in the first place."""


def _require_api_token(
    source: str,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None",
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None",
) -> None:
    """Raises CacheAdminError for SOURCE_REPEATERBOOK/SOURCE_REPEATERMAP when no api_token
    is configured. Both invalidate() and refresh() are explicit, user-initiated actions that
    lead straight to a live refetch (refresh() directly; invalidate() indirectly, via the
    next normal use) - without a token, repeatermap.de's own API returns no data at all (see
    RepeaterMap.get_country()) and repeaterbook.com falls back to a stricter keyless rate
    limit, so there is nothing useful either action would accomplish. Never applies to
    SOURCE_BRANDMEISTER (radioid.net/BrandMeister need no token to begin with)."""
    if source == SOURCE_REPEATERBOOK:
        token = (repeaterbook_config or repeaterbook.RepeaterBookConfig()).api_token
        if not token:
            raise CacheAdminError(
                "Kein API-Token für RepeaterBook konfiguriert - Invalidieren/Aktualisieren "
                "ist ohne Token nicht möglich."
            )
    elif source == SOURCE_REPEATERMAP:
        token = (repeatermap_config or repeatermapde.RepeaterMapConfig()).api_token
        if not token:
            raise CacheAdminError(
                "Kein API-Token für repeatermap.de konfiguriert - Invalidieren/Aktualisieren "
                "ist ohne Token nicht möglich."
            )


def cached_countries(
    source: str,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
) -> list[str]:
    """Countries with an on-disk cache file for `source` - always empty for
    SOURCE_REPEATERMAP (see SOURCE_HAS_PER_COUNTRY_CACHE)."""
    if source == SOURCE_BRANDMEISTER:
        return brandmeister.Brandmeister(brandmeister_config).cached_countries()
    if source == SOURCE_REPEATERBOOK:
        return repeaterbook.RepeaterBook(repeaterbook_config).cached_countries()
    if source == SOURCE_REPEATERMAP:
        return []
    raise ValueError(f"Unknown source: {source!r}")


def cache_status(
    source: str,
    country: str | None = None,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None" = None,
) -> dict:
    """{"exists", "age_days", "max_age_days", "remaining_days", "expired"} for one cache
    file. `country` is required for SOURCE_BRANDMEISTER/SOURCE_REPEATERBOOK, ignored for
    SOURCE_REPEATERMAP (its one shared file, regardless of country)."""
    if source == SOURCE_BRANDMEISTER:
        if country is None:
            raise ValueError("country is required for the BrandMeister cache")
        return brandmeister.Brandmeister(brandmeister_config).cache_status(country)
    if source == SOURCE_REPEATERBOOK:
        if country is None:
            raise ValueError("country is required for the RepeaterBook cache")
        return repeaterbook.RepeaterBook(repeaterbook_config).cache_status(country)
    if source == SOURCE_REPEATERMAP:
        return repeatermapde.RepeaterMap(repeatermap_config).cache_status()
    raise ValueError(f"Unknown source: {source!r}")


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


def invalidate(
    source: str,
    countries: list[str] | None = None,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None" = None,
) -> int:
    """Deletes the on-disk cache file(s) for `source` - `countries` (each of which must
    already have a cache file - see CacheAdminError below), or every file for that source
    (every country plus every non-country-specific file, e.g. BrandMeister's own
    talkgroups.json) if `countries` is None - WITHOUT fetching anything new. The next real
    use (a codeplug generation, "Kanäle berechnen", the channel comparison tab, ...)
    refetches live and rebuilds the cache from scratch, same as any other cold-cache fetch.
    Returns how many files were deleted. `countries` is ignored for SOURCE_REPEATERMAP - it
    only ever has the one shared file, so any invalidation clears all of it (still raises
    CacheAdminError if there's nothing there to invalidate). Never touches RepeaterBook's
    own rate-limit marker file (see RepeaterBook.invalidate_all()) - deliberately: bypassing
    a real rate limit could get the configured callsign/IP blocked.

    Raises CacheAdminError instead of silently doing nothing if any requested country has
    no cache to invalidate - there's nothing useful "invalidating" would do for it, and
    silently reporting "0 files deleted" back is easy to misread as success. Also raises
    CacheAdminError up front for SOURCE_REPEATERBOOK/SOURCE_REPEATERMAP without a configured
    api_token - see _require_api_token().
    """
    _require_api_token(source, repeaterbook_config, repeatermap_config)

    if source == SOURCE_REPEATERMAP:
        client = repeatermapde.RepeaterMap(repeatermap_config)
        if not client.is_cached():
            raise CacheAdminError("repeatermap.de hat aktuell keinen Cache zu invalidieren.")
        return 1 if client.invalidate() else 0

    if source == SOURCE_BRANDMEISTER:
        client = brandmeister.Brandmeister(brandmeister_config)
    elif source == SOURCE_REPEATERBOOK:
        client = repeaterbook.RepeaterBook(repeaterbook_config)
    else:
        raise ValueError(f"Unknown source: {source!r}")

    if countries is None:
        return client.invalidate_all()

    already_cached = set(cached_countries(source, brandmeister_config, repeaterbook_config))
    missing = [country for country in countries if country not in already_cached]
    if missing:
        raise CacheAdminError(
            f"Kein Cache vorhanden für: {', '.join(missing)} - nichts zu invalidieren."
        )
    return sum(1 for country in countries if client.invalidate_country(country))


def refresh(
    source: str,
    countries: list[str] | None = None,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None" = None,
) -> list[str]:
    """Immediately re-fetches `source` live (force_refresh=True), overwriting whatever
    cache exists - `countries`, or every country already cached for `source`
    (cached_countries()) if `countries` is None. repeatermap.de has no country concept -
    always just refetches its one shared file, regardless of `countries`, returning
    SOURCE_LABELS[SOURCE_REPEATERMAP] as a stand-in. Returns the countries (or that
    stand-in) actually refetched. A fetch failure aborts immediately (not swallowed the way
    build_country_repeaters()'s own multi-source merge tolerates one source failing) - this
    is an explicit, user-initiated action, so a real failure should surface directly rather
    than being silently skipped. Also raises CacheAdminError up front for
    SOURCE_REPEATERBOOK/SOURCE_REPEATERMAP without a configured api_token - see
    _require_api_token().
    """
    _require_api_token(source, repeaterbook_config, repeatermap_config)

    if source == SOURCE_REPEATERMAP:
        repeatermapde.RepeaterMap(repeatermap_config).get_country("Germany", force_refresh=True)
        return [SOURCE_LABELS[SOURCE_REPEATERMAP]]
    target_countries = countries if countries is not None else cached_countries(
        source, brandmeister_config, repeaterbook_config
    )
    if source == SOURCE_BRANDMEISTER:
        client = brandmeister.Brandmeister(brandmeister_config)
    elif source == SOURCE_REPEATERBOOK:
        client = repeaterbook.RepeaterBook(repeaterbook_config)
    else:
        raise ValueError(f"Unknown source: {source!r}")
    for country in target_countries:
        client.get_country(country, force_refresh=True)
    return target_countries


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
    directory = Path(cache_dir) / name
    if not directory.is_dir():
        return 0
    deleted = 0
    for path in directory.glob("*.json"):
        try:
            path.unlink()
            deleted += 1
        except FileNotFoundError:
            pass
    return deleted


def invalidate_radiohorizon_path_loss(cache_dir: Path) -> int:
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
