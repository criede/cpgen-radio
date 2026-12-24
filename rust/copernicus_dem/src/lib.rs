//! Ground elevation lookup via Copernicus DEM GLO-30, ported from `python/copernicus_dem.py`.
//! See that module's own docstring for the AWS Open Data source, tile-naming scheme,
//! caching policy (downloaded tiles never go stale, so cached forever), and vertical
//! datum (EGM2008) - all unchanged here, only the implementation language differs.
//!
//! Decoded tiles (~50 MB each) are kept in a bounded LRU (`max_cached_tiles()`). The worker
//! once was a short-lived batch CLI and kept every tile until exit; it is now a persistent
//! process (`--protocol jsonl`), and twelve parallel DOK-list shards grew to ~1-1.3 GB each
//! and filled a 32 GB machine. A tile still in use by a profile stays alive through its
//! `Arc` after eviction.

use std::collections::HashMap;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use anyhow::{bail, Context, Result};
use cache_lock::CrossProcessFileLock;
use tiff::decoder::{Decoder, DecodingResult};
use tiff::tags::Tag;

const TILE_HOST: &str = "https://copernicus-dem-30m.s3.amazonaws.com";
const MISSING_MARKER_SUFFIX: &str = ".missing";
const DOWNLOAD_LOCK_MIN_STALE_AFTER: Duration = Duration::from_secs(300);
const DOWNLOAD_LOCK_GRACE: Duration = Duration::from_secs(30);
/// Same check as Python's `MAX_TILE_BYTES`/`MAX_TILE_SIDE` (`_decode_tile()`): a broken or
/// hostile tile must neither fill memory nor yield nonsense heights; it is deleted and
/// downloaded again next time.
const MAX_TILE_BYTES: u64 = 100 * 1024 * 1024;
const MAX_TILE_SIDE: u32 = 4096;

pub struct CopernicusDemConfig {
    pub cache_dir: PathBuf,
    pub request_timeout: Duration,
    pub user_agent: String,
}

impl Default for CopernicusDemConfig {
    fn default() -> Self {
        Self {
            cache_dir: PathBuf::from("cache/copernicus_dem"),
            request_timeout: Duration::from_secs(120),
            user_agent: "cpgen-rust-precompute/0.1".to_string(),
        }
    }
}

struct Tile {
    samples: Vec<f32>,
    width: usize,
    geo: GeoTransform,
}

struct GeoTransform {
    origin_lon: f64,
    origin_lat: f64,
    pixel_width: f64,
    pixel_height: f64,
    nodata: Option<f64>,
}

/// One tile's load outcome, shared by every thread asking for it: the first one loads (download,
/// decode), the others wait on the `OnceLock` instead of each decoding the same ~50 MB tile again
/// (which used to multiply CPU and memory use by the thread count on the first touch).
type TileSlot = Arc<OnceLock<std::result::Result<Option<Arc<Tile>>, String>>>;

struct TileCache {
    slots: HashMap<String, (TileSlot, u64)>,
    tick: u64,
}

/// Decoded tiles kept in memory. Default 32 (~1.6 GB at most); `CPGEN_DEM_MAX_TILES` lowers
/// it for many parallel workers (DOK-list shards) - fewer tiles cost re-decoding, not results.
fn max_cached_tiles() -> usize {
    std::env::var("CPGEN_DEM_MAX_TILES")
        .ok()
        .and_then(|value| value.trim().parse::<usize>().ok())
        .filter(|&count| count > 0)
        .unwrap_or(32)
}

pub struct CopernicusDem {
    config: CopernicusDemConfig,
    client: reqwest::blocking::Client,
    tiles: Mutex<TileCache>,
    max_tiles: usize,
}

/// Entspricht Python's `_tile_name()`.
fn tile_name(lat_deg: i32, lon_deg: i32) -> String {
    let ns = if lat_deg >= 0 { 'N' } else { 'S' };
    let ew = if lon_deg >= 0 { 'E' } else { 'W' };
    format!(
        "Copernicus_DSM_COG_10_{ns}{:02}_00_{ew}{:03}_00_DEM",
        lat_deg.abs(),
        lon_deg.abs()
    )
}

fn tile_url(name: &str) -> String {
    format!("{TILE_HOST}/{name}/{name}.tif")
}

/// Entspricht Python's `_tile_cell()`.
fn tile_cell(lat: f64, lon: f64) -> (i32, i32) {
    (lat.floor() as i32, lon.floor() as i32)
}

fn read_geotransform(decoder: &mut Decoder<fs::File>) -> Result<GeoTransform> {
    let scale = decoder
        .get_tag_f64_vec(Tag::ModelPixelScaleTag)
        .context("ModelPixelScaleTag fehlt - kein GeoTIFF?")?;
    let tiepoint = decoder
        .get_tag_f64_vec(Tag::ModelTiepointTag)
        .context("ModelTiepointTag fehlt - kein GeoTIFF?")?;
    if scale.len() < 2 || tiepoint.len() < 5 {
        bail!("GeoTIFF tags too short");
    }
    let origin_lon = tiepoint[3] - tiepoint[0] * scale[0];
    let origin_lat = tiepoint[4] + tiepoint[1] * scale[1];
    let nodata = decoder
        .get_tag_ascii_string(Tag::GdalNodata)
        .ok()
        .and_then(|text| text.trim().parse::<f64>().ok());
    Ok(GeoTransform {
        origin_lon,
        origin_lat,
        pixel_width: scale[0],
        pixel_height: scale[1],
        nodata,
    })
}

impl CopernicusDem {
    pub fn new(config: CopernicusDemConfig) -> Result<Self> {
        fs::create_dir_all(&config.cache_dir)?;
        Ok(Self {
            config,
            client: reqwest::blocking::Client::new(),
            tiles: Mutex::new(TileCache { slots: HashMap::new(), tick: 0 }),
            max_tiles: max_cached_tiles(),
        })
    }

    /// Elevation in Metern (EGM2008) bei (lat, lon), oder `None` ohne Copernicus-DEM-
    /// Abdeckung - siehe `python/copernicus_dem.py`'s `elevation()` fuer die volle
    /// Semantik (nodata-Pixel innerhalb einer sonst abgedeckten Kachel zaehlen ebenfalls
    /// als `None`).
    pub fn elevation(&self, lat: f64, lon: f64) -> Result<Option<f64>> {
        let (lat_deg, lon_deg) = tile_cell(lat, lon);
        let name = tile_name(lat_deg, lon_deg);
        let Some(tile) = self.load_tile(&name)? else {
            return Ok(None);
        };
        Ok(Self::sample_tile(&tile, lat, lon))
    }

    /// The elevation of `(lat, lon)` in an already loaded tile (nodata counts as `None`).
    fn sample_tile(tile: &Tile, lat: f64, lon: f64) -> Option<f64> {
        let row = ((tile.geo.origin_lat - lat) / tile.geo.pixel_height) as i64;
        let col = ((lon - tile.geo.origin_lon) / tile.geo.pixel_width) as i64;
        let height = tile.samples.len() / tile.width;
        let row = row.clamp(0, height as i64 - 1) as usize;
        let col = col.clamp(0, tile.width as i64 - 1) as usize;
        let value = tile.samples[row * tile.width + col] as f64;
        if let Some(nodata) = tile.geo.nodata {
            if value == nodata {
                return None;
            }
        }
        Some(value)
    }

    /// Batched Aequivalent zu wiederholtem `elevation()` - da bereits geladene Kacheln in
    /// `self.tiles` gecacht sind, ist ein einfacher Pro-Punkt-Loop hier (anders als in
    /// Python, wo `elevation_profile()` extra nach Kachel gruppiert, um numpy-Vektorisierung
    /// zu nutzen) genauso schnell: jeder Lookup nach dem ersten pro Kachel ist ein simpler
    /// HashMap-Treffer plus Array-Index, kein erneuter Tile-Load.
    pub fn elevation_profile(&self, points: &[(f64, f64)]) -> Result<Vec<Option<f64>>> {
        // Consecutive points of a profile almost always lie in the same tile: keep the current
        // tile instead of going through the shared tile map (a mutex) for every single point -
        // with many threads computing links at once that lock was the bottleneck.
        let mut result = Vec::with_capacity(points.len());
        let mut current: Option<((i32, i32), Option<Arc<Tile>>)> = None;
        for &(lat, lon) in points {
            let cell = tile_cell(lat, lon);
            if current.as_ref().map_or(true, |(known, _)| *known != cell) {
                current = Some((cell, self.load_tile(&tile_name(cell.0, cell.1))?));
            }
            let tile = current.as_ref().and_then(|(_, tile)| tile.as_deref());
            result.push(tile.and_then(|tile| Self::sample_tile(tile, lat, lon)));
        }
        Ok(result)
    }

    fn tile_path(&self, name: &str) -> PathBuf {
        self.config.cache_dir.join(format!("{name}.tif"))
    }

    fn missing_marker_path(&self, name: &str) -> PathBuf {
        self.config
            .cache_dir
            .join(format!("{name}{MISSING_MARKER_SUFFIX}"))
    }

    fn load_tile(&self, name: &str) -> Result<Option<Arc<Tile>>> {
        let slot: TileSlot = {
            let mut cache = self.tiles.lock().unwrap();
            cache.tick += 1;
            let tick = cache.tick;
            let slot = {
                let entry = cache.slots.entry(name.to_string()).or_default();
                entry.1 = tick;
                entry.0.clone()
            };
            if cache.slots.len() > self.max_tiles {
                // Least recently used first; a profile still holding a tile keeps its Arc.
                let mut by_age: Vec<(u64, String)> =
                    cache.slots.iter().map(|(key, (_, used))| (*used, key.clone())).collect();
                by_age.sort_unstable();
                let excess = cache.slots.len() - self.max_tiles;
                for (_, key) in by_age.into_iter().take(excess) {
                    cache.slots.remove(&key);
                }
            }
            slot
        };
        // Single flight: concurrent callers for the same tile block here until the one that
        // got to initialise the slot is done, then all share its result.
        let outcome = slot.get_or_init(|| self.load_tile_uncached(name).map_err(|err| format!("{err:#}")));
        match outcome {
            Ok(tile) => Ok(tile.clone()),
            Err(message) => {
                // A failed load (network hiccup, ...) must stay retryable later: drop the slot.
                self.tiles.lock().unwrap().slots.remove(name);
                bail!("{message}")
            }
        }
    }

    fn load_tile_uncached(&self, name: &str) -> Result<Option<Arc<Tile>>> {
        if self.missing_marker_path(name).exists() {
            return Ok(None);
        }
        let path = self.tile_path(name);
        if !path.exists() && !self.download_tile(name, &path)? {
            return Ok(None);
        }
        match Self::read_tile(&path) {
            Ok(tile) => Ok(Some(Arc::new(tile))),
            Err(err) => {
                // Deleted, so the next run downloads it again instead of failing forever.
                let _ = fs::remove_file(&path);
                Err(err.context(format!("Copernicus DEM tile {name} is invalid and was deleted")))
            }
        }
    }

    fn read_tile(path: &Path) -> Result<Tile> {
        let file = fs::File::open(path).with_context(|| format!("cannot open {path:?}"))?;
        let size = file.metadata()?.len();
        if size > MAX_TILE_BYTES {
            bail!("{size} bytes");
        }
        let mut decoder = Decoder::new(file).context("not a valid TIFF")?;
        let (width, height) = decoder.dimensions().context("no dimensions")?;
        if !(1..=MAX_TILE_SIDE).contains(&width) || !(1..=MAX_TILE_SIDE).contains(&height) {
            bail!("dimensions {width}x{height}");
        }
        let geo = read_geotransform(&mut decoder)?;
        let values = [geo.origin_lon, geo.origin_lat, geo.pixel_width, geo.pixel_height];
        if !(values.iter().all(|v| v.is_finite())
            && geo.pixel_width > 0.0
            && geo.pixel_width <= 1.0
            && geo.pixel_height > 0.0
            && geo.pixel_height <= 1.0
            && (-180.0..=180.0).contains(&geo.origin_lon)
            && (-90.0..=90.0).contains(&geo.origin_lat))
        {
            bail!("invalid georeference");
        }
        let image = decoder
            .read_image()
            .context("decode_image failed (predictor 3?)")?;
        let samples = match image {
            DecodingResult::F32(data) => data,
            _ => bail!("unexpected sample type (not float32)"),
        };
        if samples.len() != width as usize * height as usize {
            bail!("{} samples for {width}x{height}", samples.len());
        }
        Ok(Tile {
            samples,
            width: width as usize,
            geo,
        })
    }

    /// Returns `Ok(true)` on success, `Ok(false)` on a confirmed 404 (writes the
    /// ".missing" marker, matching Python's `_download_tile()`).
    fn download_tile(&self, name: &str, path: &Path) -> Result<bool> {
        let stale_after = DOWNLOAD_LOCK_MIN_STALE_AFTER.max(
            self.config
                .request_timeout
                .checked_mul(2)
                .unwrap_or(DOWNLOAD_LOCK_MIN_STALE_AFTER),
        );
        let _lock = CrossProcessFileLock::acquire(
            path,
            stale_after,
            stale_after + DOWNLOAD_LOCK_GRACE,
        )?;
        // Python or another Rust worker may have completed the same tile while this one
        // waited. Recheck both persistent outcomes under the shared per-tile lock.
        if path.exists() {
            return Ok(true);
        }
        if self.missing_marker_path(name).exists() {
            return Ok(false);
        }
        let url = tile_url(name);
        let response = self
            .client
            .get(&url)
            .header("User-Agent", &self.config.user_agent)
            .timeout(self.config.request_timeout)
            .send()
            .with_context(|| format!("HTTP request to {url} failed"))?;
        if response.status() == reqwest::StatusCode::NOT_FOUND {
            fs::write(self.missing_marker_path(name), b"")?;
            return Ok(false);
        }
        if !response.status().is_success() {
            bail!("HTTP {} for {url}", response.status());
        }
        if response.content_length().is_some_and(|length| length > MAX_TILE_BYTES) {
            bail!("{url}: response larger than {MAX_TILE_BYTES} bytes");
        }
        // The request timeout covers the whole body; the size is capped while reading.
        let mut bytes = Vec::new();
        response
            .take(MAX_TILE_BYTES + 1)
            .read_to_end(&mut bytes)
            .context("failed to read response body")?;
        if bytes.len() as u64 > MAX_TILE_BYTES {
            bail!("{url}: response larger than {MAX_TILE_BYTES} bytes");
        }
        // Auf einen temporaeren Namen schreiben und erst dann umbenennen - ein Abbruch
        // mitten im Download hinterlaesst nur eine verwaiste ".part"-Datei, nie eine
        // abgeschnittene ".tif", die ein spaeterer Lauf faelschlich als vollstaendig werten
        // wuerde (siehe Python's `_download_tile()`-Docstring).
        let partial = path.with_extension("tif.part");
        fs::write(&partial, &bytes)?;
        fs::rename(&partial, path)?;
        Ok(true)
    }
}
