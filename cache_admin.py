"""Cache inspection/invalidation/refresh across every live data source (BrandMeister/
radioid.net, RepeaterBook, repeatermap.de) - powers config_gui.py's "Cache verwalten"
dialog (Tools menu). Thin orchestration only: each source's own on-disk cache format stays
fully owned by that source's own module (brandmeister.py/repeaterbook.py/repeatermapde.py/
radioid.py) - this module just picks the right client and calls its own public
cached_countries()/invalidate_country()/invalidate_all() methods.
"""

from __future__ import annotations

import brandmeister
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
# see repeatermapde.py, it only ever has data for Germany, its own API's one documented
# default region - so there's nothing to pick a country from for that source.
SOURCE_HAS_PER_COUNTRY_CACHE = {
    SOURCE_BRANDMEISTER: True,
    SOURCE_REPEATERBOOK: True,
    SOURCE_REPEATERMAP: False,
}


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


def invalidate(
    source: str,
    country: str | None,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None" = None,
) -> int:
    """Deletes the on-disk cache file(s) for `source` - one `country`, or every file for
    that source (every country plus every non-country-specific file, e.g. BrandMeister's
    own talkgroups.json) if `country` is None - WITHOUT fetching anything new. The next real
    use (a codeplug generation, "Kanäle berechnen", the channel comparison tab, ...)
    refetches live and rebuilds the cache from scratch, same as any other cold-cache fetch.
    Returns how many files were deleted. `country` is ignored for SOURCE_REPEATERMAP - it
    only ever has the one shared file, so any invalidation clears all of it. Never touches
    RepeaterBook's own rate-limit marker file (see RepeaterBook.invalidate_all()) -
    deliberately: bypassing a real rate limit could get the configured callsign/IP blocked.
    """
    if source == SOURCE_BRANDMEISTER:
        client = brandmeister.Brandmeister(brandmeister_config)
        return client.invalidate_country(country) if country else client.invalidate_all()
    if source == SOURCE_REPEATERBOOK:
        client = repeaterbook.RepeaterBook(repeaterbook_config)
        if country:
            return 1 if client.invalidate_country(country) else 0
        return client.invalidate_all()
    if source == SOURCE_REPEATERMAP:
        client = repeatermapde.RepeaterMap(repeatermap_config)
        return 1 if client.invalidate() else 0
    raise ValueError(f"Unknown source: {source!r}")


def refresh(
    source: str,
    country: str | None,
    brandmeister_config: "brandmeister.BrandmeisterConfig | None" = None,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig | None" = None,
    repeatermap_config: "repeatermapde.RepeaterMapConfig | None" = None,
) -> list[str]:
    """Immediately re-fetches `source` live (force_refresh=True), overwriting whatever
    cache exists - `country` alone, or every country already cached for `source`
    (cached_countries()) if `country` is None. repeatermap.de has no country concept -
    always just refetches its one shared file, regardless of `country`, returning
    SOURCE_LABELS[SOURCE_REPEATERMAP] as a stand-in. Returns the countries (or that
    stand-in) actually refetched. A fetch failure aborts immediately (not swallowed the way
    build_country_repeaters()'s own multi-source merge tolerates one source failing) - this
    is an explicit, user-initiated action, so a real failure should surface directly rather
    than being silently skipped.
    """
    if source == SOURCE_REPEATERMAP:
        repeatermapde.RepeaterMap(repeatermap_config).get_country("Germany", force_refresh=True)
        return [SOURCE_LABELS[SOURCE_REPEATERMAP]]
    countries = [country] if country else cached_countries(source, brandmeister_config, repeaterbook_config)
    if source == SOURCE_BRANDMEISTER:
        client = brandmeister.Brandmeister(brandmeister_config)
    elif source == SOURCE_REPEATERBOOK:
        client = repeaterbook.RepeaterBook(repeaterbook_config)
    else:
        raise ValueError(f"Unknown source: {source!r}")
    for one_country in countries:
        client.get_country(one_country, force_refresh=True)
    return countries
