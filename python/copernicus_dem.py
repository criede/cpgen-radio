"""Ground elevation lookup via Copernicus DEM GLO-30 (ESA/Copernicus' ~30m-resolution
global digital elevation model), fetched as public Cloud-Optimized GeoTIFFs from AWS Open
Data (https://registry.opendata.aws/copernicus-dem/, bucket "copernicus-dem-30m") - plain
HTTPS GET, no AWS account/credentials needed. One 1x1-degree tile per request (named
"Copernicus_DSM_COG_10_<N/S><lat>_00_<E/W><lon>_00_DEM", <lat>/<lon> the tile's own
south-west corner - confirmed against a real download, not assumed), several MB to a few
tens of MB depending on terrain complexity.

Downloaded tiles are cached under `cache_dir` FOREVER - unlike every other live source in
this project, there is no max_cache_age_days here: this is static terrain data, it does
not go stale the way a repeater database can. A cell with no coverage at all (open ocean
far from any coastline) gets its own on-disk "<tile>.missing" marker after the first
confirmed 404, so a later lookup there costs no repeated network round trip either - just
noticing the marker file exists.

Reading a tile's pixels needs `tifffile` (a pure-Python GeoTIFF reader) plus `imagecodecs`
(a compiled dependency tifffile delegates actual decoding to) - Copernicus DEM's own COGs
use TIFF's "floating point predictor" (predictor 3), which tifffile has no pure-Python
fallback for. Both were added to the runtime dependencies (pyproject.toml) specifically for this module.

Elevation values are relative to the EGM2008 geoid (Copernicus DEM's own vertical datum),
not the WGS84 ellipsoid - fine for the antenna-height/coverage estimates this module
exists to support (a few tens of meters at most, well below EGM2008-vs-ellipsoid
divergence anywhere relevant), just not interchangeable with a raw GPS altitude reading.
"""

from __future__ import annotations

import math
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import tifffile

from cache_lock import cross_process_file_lock
from config import DEFAULT_CACHE_DIR
from source_cache import read_response

TILE_HOST = "https://copernicus-dem-30m.s3.amazonaws.com"
MISSING_MARKER_SUFFIX = ".missing"
PARTIAL_DOWNLOAD_SUFFIX = ".part"
DOWNLOAD_LOCK_MIN_STALE_AFTER_S = 300.0
DOWNLOAD_LOCK_GRACE_S = 30.0
# A cached tile is checked before it is decoded (rust/copernicus_dem has the same rule):
# a broken or hostile file must neither fill memory nor yield nonsense heights. GLO-30
# tiles are at most 3600 x 3600 float32 (~50 MB); fewer columns at high latitudes.
MAX_TILE_BYTES = 100 * 1024 * 1024
MAX_TILE_SIDE = 4096


class ElevationError(RuntimeError):
    """Raised when a Copernicus DEM tile can't be fetched or read - anything other than a
    real "no coverage here" 404, which elevation() reports as None instead, not an error."""


class _TileMissingError(Exception):
    """Internal control-flow only - Copernicus DEM genuinely has no tile for this cell
    (confirmed via a 404, or a previously-written ".missing" marker from one). Caught
    inside elevation() and turned into a plain None return, never raised past this module."""


@dataclass
class CopernicusDemConfig:
    cache_dir: Path = DEFAULT_CACHE_DIR / "copernicus_dem"
    # A tile download is several MB to several tens of MB - a real file transfer, not a
    # quick API call, so this defaults well above every other source's own
    # DEFAULT_REQUEST_TIMEOUT (30s).
    request_timeout: float = 120.0
    user_agent_override: str = ""

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()


def _default_config() -> CopernicusDemConfig:
    from config import CpgenConfig

    return CpgenConfig.load().copernicus_dem_config()


def _tile_name(lat_deg: int, lon_deg: int) -> str:
    """The tile covering the 1x1-degree cell whose south-west corner is (lat_deg, lon_deg)
    - e.g. _tile_name(52, 13) for anywhere in [52,53) x [13,14), matching AWS's own
    "Copernicus_DSM_COG_10_<N/S><lat:02d>_00_<E/W><lon:03d>_00_DEM" naming (verified
    against a real downloaded tile, not assumed from documentation alone)."""
    ns = "N" if lat_deg >= 0 else "S"
    ew = "E" if lon_deg >= 0 else "W"
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat_deg):02d}_00_{ew}{abs(lon_deg):03d}_00_DEM"


def _tile_url(name: str) -> str:
    return f"{TILE_HOST}/{name}/{name}.tif"


def _tile_cell(lat: float, lon: float) -> tuple[int, int]:
    """The (lat_deg, lon_deg) south-west corner of the 1x1-degree cell containing (lat,
    lon)."""
    return math.floor(lat), math.floor(lon)


@dataclass
class _TileGeoTransform:
    origin_lon: float
    origin_lat: float
    pixel_width: float  # degrees per column
    pixel_height: float  # degrees per row (positive - latitude DECREASES as row increases)
    nodata: float | None


def _read_geotransform(page: "tifffile.TiffPage") -> _TileGeoTransform:
    """Computes the tile's own pixel<->lat/lon mapping from its GeoTIFF tags
    (ModelPixelScaleTag/ModelTiepointTag - the standard, minimal georeferencing pair for an
    axis-aligned raster with no rotation, which every Copernicus DEM tile is) rather than
    hardcoding a fixed tile width/height: Copernicus DEM reduces column count (not row
    count) at higher latitudes to keep pixel spacing roughly constant in meters, so two
    tiles can have genuinely different shapes - reading the real tags is the only way to
    get this right for every tile, not just ones near the equator."""
    tags = page.tags
    scale = tags["ModelPixelScaleTag"].value
    tiepoint = tags["ModelTiepointTag"].value
    # Tiepoint is (pixel_i, pixel_j, pixel_k, x, y, z): pixel (pixel_i, pixel_j) maps to
    # world (x, y) - every observed Copernicus DEM tile ties pixel (0, 0) to its own
    # north-west corner, but this still holds for any tiepoint pixel, not just (0, 0).
    origin_lon = tiepoint[3] - tiepoint[0] * scale[0]
    origin_lat = tiepoint[4] + tiepoint[1] * scale[1]
    nodata = None
    if "GDAL_NODATA" in tags:
        try:
            nodata = float(str(tags["GDAL_NODATA"].value).strip())
        except (TypeError, ValueError):
            nodata = None
    return _TileGeoTransform(origin_lon, origin_lat, scale[0], scale[1], nodata)


class CopernicusDem:
    """Looks up ground elevation for a (lat, lon) via Copernicus DEM GLO-30 - see this
    module's own docstring for caching/coverage/vertical-datum details."""

    # Bounds how many decoded tile arrays (each up to several tens of MB) are kept in
    # memory at once - unbounded growth across, say, a whole country's worth of geo-zones
    # spanning dozens of tiles would add up fast for no benefit. An evicted tile is simply
    # re-decoded from its still-on-disk cached .tif the next time it's needed, not
    # re-downloaded - eviction only ever costs a bit of CPU, never a network request.
    ARRAY_CACHE_SIZE = 8

    def __init__(self, config: CopernicusDemConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)
        self._arrays: "OrderedDict[str, tuple[np.ndarray, _TileGeoTransform]]" = OrderedDict()
        self._loading: dict[str, Future[tuple[np.ndarray, _TileGeoTransform]]] = {}
        # Guards cache/load bookkeeping and invalidation (never held across a tile
        # download/decode) - see _load_tile()'s own docstring for why. Makes one
        # CopernicusDem instance safe to share across worker threads, e.g.
        # select_repeaters_for_zone()'s own parallel per-repeater evaluation.
        self._lock = threading.Lock()

    def elevation(self, lat: float, lon: float, force_refresh: bool = False) -> float | None:
        """Elevation in meters at (lat, lon), or None if Copernicus DEM has no coverage
        there (open ocean far from any coastline) or the matched pixel is itself a nodata
        void within an otherwise-covered tile (rare - occasional gaps over water bodies
        inside a mostly-land tile). Raises ElevationError for anything else that goes wrong
        (network failure, corrupt cache file, ...) - unlike "no coverage", those are real
        problems a caller shouldn't silently treat as "no elevation data here".
        `force_refresh` re-downloads the tile (and clears any ".missing" marker for it)
        even if already cached - there's normally no reason to, since this data is static,
        but see cache_admin.py's own "Aktualisieren" if a tile is ever suspected corrupt."""
        lat_deg, lon_deg = _tile_cell(lat, lon)
        name = _tile_name(lat_deg, lon_deg)
        if force_refresh:
            self._invalidate_tile(name)
        elif self._is_known_missing(name):
            return None
        try:
            array, geo = self._load_tile(name)
        except _TileMissingError:
            return None
        row = int((geo.origin_lat - lat) / geo.pixel_height)
        col = int((lon - geo.origin_lon) / geo.pixel_width)
        # Clamp rather than reject - a point exactly on a tile's own edge can round just
        # outside [0, size) due to floating-point error, and the true value one pixel over
        # is a far better answer than refusing outright.
        row = min(max(row, 0), array.shape[0] - 1)
        col = min(max(col, 0), array.shape[1] - 1)
        value = float(array[row, col])
        if geo.nodata is not None and value == geo.nodata:
            return None
        return value

    def elevation_profile(self, points: Sequence[tuple[float, float]]) -> list[float | None]:
        """Batched equivalent of calling elevation() once per (lat, lon) in `points` - same
        missing/nodata handling, same result order, but one tile load and one vectorized
        numpy lookup per DISTINCT tile touched instead of a separate Python call (with its
        own `_is_known_missing()` filesystem stat and OrderedDict bookkeeping) per point.
        A terrain profile along a single path can need thousands of points, most of which
        share only a handful of tiles - see radiohorizon.calculate()'s own profile loop,
        the actual caller this exists for."""
        if not points:
            return []
        coordinates = np.asarray(points, dtype=float)
        results = np.full(len(points), None, dtype=object)
        if not np.isfinite(coordinates).all():
            raise ValueError("DEM coordinates must be finite")
        cells = np.floor(coordinates)
        order = np.lexsort((cells[:, 1], cells[:, 0]))
        sorted_cells = cells[order]
        boundaries = np.flatnonzero(np.any(sorted_cells[1:] != sorted_cells[:-1], axis=1)) + 1
        for indices in np.split(order, boundaries):
            lat_deg, lon_deg = (int(value) for value in cells[indices[0]])
            name = _tile_name(lat_deg, lon_deg)
            if self._is_known_missing(name):
                continue
            try:
                array, geo = self._load_tile(name)
            except _TileMissingError:
                continue
            tile_coordinates = coordinates[indices]
            # Clipping before the integer cast preserves elevation()'s truncation and
            # edge clamp, including coordinates just outside the raster's own extent.
            rows = np.clip(
                (geo.origin_lat - tile_coordinates[:, 0]) / geo.pixel_height,
                0, array.shape[0] - 1,
            ).astype(np.int64)
            cols = np.clip(
                (tile_coordinates[:, 1] - geo.origin_lon) / geo.pixel_width,
                0, array.shape[1] - 1,
            ).astype(np.int64)
            values = array[rows, cols]
            # float64 matches scalar float(pixel), including nodata comparison when
            # the decoded raster uses a lower-precision dtype.
            values = values.astype(float)
            valid = values != geo.nodata if geo.nodata is not None else np.ones(len(indices), dtype=bool)
            results[np.asarray(indices)[valid]] = values[valid]
        return results.tolist()

    def _tile_path(self, name: str) -> Path:
        return self.config.cache_dir / f"{name}.tif"

    def _missing_marker_path(self, name: str) -> Path:
        return self.config.cache_dir / f"{name}{MISSING_MARKER_SUFFIX}"

    def _is_known_missing(self, name: str) -> bool:
        return self._missing_marker_path(name).exists()

    def _invalidate_tile(self, name: str) -> None:
        # A refresh must not unlink an active download or let its stale decode
        # repopulate the cache after invalidation.
        while True:
            with self._lock:
                pending = self._loading.get(name)
                if pending is None:
                    self._arrays.pop(name, None)
                    for path in (self._tile_path(name), self._missing_marker_path(name)):
                        path.unlink(missing_ok=True)
                    return
            try:
                pending.result()
            except Exception:
                pass  # Refresh must also be able to replace a failed/missing tile.

    def _load_tile(self, name: str) -> tuple[np.ndarray, _TileGeoTransform]:
        """Share one in-flight download/decode per tile within this DEM instance.

        Waiting outside the cache lock keeps different tiles parallel. Futures retain
        the result for existing waiters even if the LRU evicts it, and broadcast failures
        without permanently caching them: a later request can retry.
        """
        with self._lock:
            cached = self._arrays.get(name)
            if cached is not None:
                self._arrays.move_to_end(name)
                return cached
            pending = self._loading.get(name)
            owner = pending is None
            if pending is None:
                pending = Future()
                self._loading[name] = pending
        if not owner:
            return pending.result()
        try:
            if self._is_known_missing(name):
                raise _TileMissingError
            result = self._read_tile(name)
            with self._lock:
                self._arrays[name] = result
                self._arrays.move_to_end(name)
                if len(self._arrays) > self.ARRAY_CACHE_SIZE:
                    self._arrays.popitem(last=False)
            pending.set_result(result)
            return result
        except BaseException as exc:
            pending.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._loading[name]

    def _read_tile(self, name: str) -> tuple[np.ndarray, _TileGeoTransform]:
        path = self._tile_path(name)
        if not path.exists():
            self._download_tile(name, path)
        try:
            return self._decode_tile(path)
        except Exception as exc:  # noqa: BLE001 - any decode failure means a bad file
            # Deleted, so the next lookup downloads it again instead of failing forever.
            path.unlink(missing_ok=True)
            raise ElevationError(f"Copernicus DEM tile {name} is invalid and was deleted: {exc}") from exc

    @staticmethod
    def _decode_tile(path: Path) -> tuple[np.ndarray, _TileGeoTransform]:
        size = path.stat().st_size
        if size > MAX_TILE_BYTES:
            raise ValueError(f"{size} bytes")
        with tifffile.TiffFile(path) as tf:
            page = tf.pages[0]
            # tifffile types TiffPageSeries.__getitem__() as TiffPage | TiffFrame in
            # general (a TiffFrame is a lazy reference to a LATER page reusing an earlier
            # page's own tags), but the first page of any series is always a real,
            # fully-tagged TiffPage - verified against tifffile's own docs/source, not a
            # cpgen assumption.
            assert isinstance(page, tifffile.TiffPage)
            if len(page.shape) != 2 or not all(1 <= side <= MAX_TILE_SIDE for side in page.shape):
                raise ValueError(f"shape {page.shape}")
            if page.dtype != np.float32:
                raise ValueError(f"sample type {page.dtype}")
            geo = _read_geotransform(page)
            if not (all(math.isfinite(v) for v in (geo.origin_lon, geo.origin_lat, geo.pixel_width, geo.pixel_height))
                    and 0 < geo.pixel_width <= 1 and 0 < geo.pixel_height <= 1
                    and -180 <= geo.origin_lon <= 180 and -90 <= geo.origin_lat <= 90):
                raise ValueError(f"georeference {geo}")
            array = tf.asarray()
        return array, geo

    def _download_tile(self, name: str, path: Path) -> None:
        stale_after_s = max(DOWNLOAD_LOCK_MIN_STALE_AFTER_S, self.config.request_timeout * 2.0)
        try:
            with cross_process_file_lock(
                path,
                stale_after_s=stale_after_s,
                timeout_s=stale_after_s + DOWNLOAD_LOCK_GRACE_S,
            ):
                # Another instance/process may have populated either result while this
                # caller waited. Rechecking under the per-tile lock is what guarantees one
                # network request without serializing independent tiles.
                if path.exists():
                    return
                if self._is_known_missing(name):
                    raise _TileMissingError
                self._download_tile_locked(name, path)
        except TimeoutError as exc:
            raise ElevationError(f"Timed out waiting to fetch Copernicus DEM tile {name}") from exc

    def _download_tile_locked(self, name: str, path: Path) -> None:
        headers = {"User-Agent": self.config.user_agent()}
        request = urllib.request.Request(_tile_url(name), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                data = read_response(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self._missing_marker_path(name).touch()
                raise _TileMissingError from exc
            raise ElevationError(f"Failed to fetch Copernicus DEM tile {name}: HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ElevationError(f"Failed to fetch Copernicus DEM tile {name}: {exc}") from exc
        # Write to a temporary name and rename into place - a crash/kill mid-download
        # leaves only an orphaned ".part" file (ignored by cached_tile_names()/
        # cache_status(), cleaned up by invalidate_all()), never a truncated ".tif" that a
        # later run would treat as a valid, complete cache hit.
        partial_path = path.with_name(path.name + PARTIAL_DOWNLOAD_SUFFIX)
        partial_path.write_bytes(data)
        partial_path.replace(path)


def cached_tile_names(config: CopernicusDemConfig | None = None) -> list[str]:
    """Every tile with an actual downloaded .tif file in cache_dir - not counting
    ".missing" markers (confirmed-uncovered cells) or leftover ".part" files (an
    interrupted download - see CopernicusDem._download_tile())."""
    cfg = config or _default_config()
    if not cfg.cache_dir.exists():
        return []
    return sorted(path.stem for path in cfg.cache_dir.glob("*.tif"))


def cache_status(config: CopernicusDemConfig | None = None) -> dict[str, Any]:
    """{"tile_count", "missing_count", "total_bytes"} for cache_dir - no age/expiry fields
    (see the module docstring: this cache never goes stale on its own)."""
    cfg = config or _default_config()
    if not cfg.cache_dir.exists():
        return {"tile_count": 0, "missing_count": 0, "total_bytes": 0}
    tiles = list(cfg.cache_dir.glob("*.tif"))
    missing = list(cfg.cache_dir.glob(f"*{MISSING_MARKER_SUFFIX}"))
    return {
        "tile_count": len(tiles),
        "missing_count": len(missing),
        "total_bytes": sum(path.stat().st_size for path in tiles),
    }


def invalidate_all(config: CopernicusDemConfig | None = None) -> int:
    """Deletes every cached tile, ".missing" marker, and orphaned ".part" file - a marker
    is cheap to re-confirm (one 404) so there's no reason to keep stale ones around once
    the user's explicitly asked to clear this cache. Returns how many files were deleted."""
    cfg = config or _default_config()
    if not cfg.cache_dir.exists():
        return 0
    count = 0
    for pattern in ("*.tif", f"*{MISSING_MARKER_SUFFIX}", f"*{PARTIAL_DOWNLOAD_SUFFIX}"):
        for path in cfg.cache_dir.glob(pattern):
            path.unlink()
            count += 1
    return count
