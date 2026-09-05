//! Path-loss cache file format, ported from `python/radiohorizon_zones.py`'s
//! `_repeater_cache_key()` / `_read_cache_file()` / `_RepeaterPathLossCache.flush()`.
//!
//! The cache-key hash MUST reproduce Python's `json.dumps(payload, sort_keys=True,
//! separators=(",", ":"))` byte-for-byte, or a value written here would land at a
//! different filename than the one the actual cpgen app looks up at read time. The
//! `"values"` file body has no such constraint - any valid JSON with the right shape
//! round-trips fine through `float()`/`json.loads()`, so that part uses plain serde_json.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime};

use anyhow::{bail, Context, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

/// Serializes a finite f64 the way Python's `repr()`/`json.dumps()` would: shortest
/// round-trip decimal digits, but ALWAYS with a decimal point - unlike Rust's own `{}`
/// Display, which prints whole-number floats (e.g. `52.0_f64`) without one ("52", not
/// "52.0"). Every value this function ever sees (frequencies in the tens-to-low-thousands
/// MHz range, `100.0`, `4.0/3.0`) is far from the ranges where Python would switch to
/// scientific notation, so that case is deliberately not handled here.
fn python_float(value: f64) -> String {
    let text = format!("{value}");
    if text.contains('.') || text.contains('e') || text.contains('E') {
        text
    } else {
        format!("{text}.0")
    }
}

/// Entspricht Python's `_repeater_cache_key()` - liefert denselben sha256-Hexdigest fuer
/// dieselben Eingaben, damit Rust-geschriebene und Python-gelesene Cache-Dateien denselben
/// Dateinamen benutzen.
#[allow(clippy::too_many_arguments)]
pub fn repeater_cache_key(
    algorithm_version: i64,
    repeater_h3_cell: &str,
    repeater_ground_height_mm: i64,
    frequency_mhz: f64,
    repeater_height_mm: i64,
    radio_height_mm: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
) -> String {
    // Feldreihenfolge = alphabetisch (Python's sort_keys=True), compact separators (",", ":").
    let payload = format!(
        "{{\"algorithm\":{algorithm},\"effective_earth_radius_factor\":{eer},\"frequency_mhz\":{freq},\"radio_height_mm\":{radio_mm},\"repeater_ground_height_mm\":{ground_mm},\"repeater_h3_cell\":\"{cell}\",\"repeater_height_mm\":{rep_mm},\"sample_spacing_m\":{spacing}}}",
        algorithm = algorithm_version,
        eer = python_float(effective_earth_radius_factor),
        freq = python_float(frequency_mhz),
        radio_mm = radio_height_mm,
        ground_mm = repeater_ground_height_mm,
        cell = repeater_h3_cell,
        rep_mm = repeater_height_mm,
        spacing = python_float(sample_spacing_m),
    );
    let digest = Sha256::digest(payload.as_bytes());
    hex::encode(digest)
}

#[derive(Serialize, Deserialize)]
struct CacheFileBody {
    algorithm: i64,
    values: HashMap<String, f64>,
    /// cell_id -> unix timestamp (seconds) this cell's link was last recorded as
    /// impossible to compute - see main.rs's own process_job() docstring on why (and
    /// Python's radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S, the single source of truth
    /// for the retry threshold both languages apply to this). `#[serde(default)]` so a
    /// cache file written before this existed still parses (as an empty map).
    #[serde(default)]
    failed: HashMap<String, f64>,
}

/// Entspricht Python's `_read_cache_body()`: ein fehlendes, kaputtes, oder Algorithmus-
/// veraltetes File zaehlt einfach als leer (in beiden Haelften), nie als Fehler.
pub fn read_cache_body(path: &Path, algorithm_version: i64) -> (HashMap<String, f64>, HashMap<String, f64>) {
    let Ok(text) = fs::read_to_string(path) else {
        return (HashMap::new(), HashMap::new());
    };
    match serde_json::from_str::<CacheFileBody>(&text) {
        Ok(body) if body.algorithm == algorithm_version => (body.values, body.failed),
        _ => (HashMap::new(), HashMap::new()),
    }
}


// Grob genug: eine einzelne globale Sperre fuer JEDEN Cache-Datei-Flush, nicht pro Pfad
// wie Python's `_shared_repeater_caches`/`_PATH_CACHE_LOCKS`. Cache-Schreiben passiert nur
// einmal pro Job (am Ende), nie pro Zelle - der Durchsatzverlust einer groben Sperre ist
// hier vernachlaessigbar gegen die eigentliche DEM-/Terrain-Rechenlast pro Zelle.
static CACHE_WRITE_LOCK: Mutex<()> = Mutex::new(());

const CROSS_PROCESS_LOCK_STALE_AFTER: Duration = Duration::from_secs(60);
const CROSS_PROCESS_LOCK_POLL_INTERVAL: Duration = Duration::from_millis(50);
const CROSS_PROCESS_LOCK_TIMEOUT: Duration = Duration::from_secs(30);

/// Exclusive-create lockfile mutex around one cache file's own read-merge-write cycle,
/// released (lock file deleted) on drop. CACHE_WRITE_LOCK above only serializes writers
/// within THIS process; it says nothing about Python's own
/// `_RepeaterPathLossCache.flush()` - which a superseded codeplug build's worker thread
/// keeps calling even after its own Rust subprocess was killed (config_gui.py's
/// `_start_worker()` deliberately leaves that thread running rather than hard-killing it -
/// see its own docstring) - touching the identical file from a second, independent OS
/// process at the same time. Two unsynchronized read-merge-write cycles on one file lose
/// whichever one wrote first; this lock and Python's `_cross_process_file_lock()` use the
/// identical "<cache file path>.lock" naming scheme so either language's writer waits for
/// the other's - the one thing both implementations must keep byte-for-byte consistent
/// about. A lock file older than CROSS_PROCESS_LOCK_STALE_AFTER is treated as orphaned (its
/// owning process crashed or was killed mid-write) and stolen rather than waited on
/// forever; exceeding CROSS_PROCESS_LOCK_TIMEOUT fails this flush instead of deadlocking a
/// whole run on one wedged lock file.
struct CrossProcessFileLock {
    lock_path: PathBuf,
}

impl CrossProcessFileLock {
    fn acquire(target_path: &Path) -> Result<Self> {
        let lock_path = PathBuf::from(format!("{}.lock", target_path.to_string_lossy()));
        let deadline = Instant::now() + CROSS_PROCESS_LOCK_TIMEOUT;
        loop {
            match fs::OpenOptions::new().write(true).create_new(true).open(&lock_path) {
                Ok(_) => return Ok(Self { lock_path }),
                Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
                    if let Ok(metadata) = fs::metadata(&lock_path) {
                        if let Ok(modified) = metadata.modified() {
                            if SystemTime::now().duration_since(modified).unwrap_or_default()
                                > CROSS_PROCESS_LOCK_STALE_AFTER
                            {
                                let _ = fs::remove_file(&lock_path);
                                continue;
                            }
                        }
                    }
                    if Instant::now() >= deadline {
                        bail!("timed out waiting for cross-process cache lock {lock_path:?}");
                    }
                    std::thread::sleep(CROSS_PROCESS_LOCK_POLL_INTERVAL);
                }
                Err(err) => return Err(err).with_context(|| format!("cannot create lock file {lock_path:?}")),
            }
        }
    }
}

impl Drop for CrossProcessFileLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.lock_path);
    }
}

/// Entspricht Python's `_RepeaterPathLossCache.flush()`: read-merge-write, atomar per
/// temp-file-plus-rename, damit ein gleichzeitiger Schreiber (oder ein spaeterer Python-
/// Prozess) nie eine halbgeschriebene Datei sieht. `new_failed` merges the same way as
/// `new_values` into the file's own "failed" map - a cell in both is treated as resolved
/// (the real value wins, its stale failure record is dropped), which should not normally
/// happen but is handled defensively.
pub fn flush_cache_merge(
    path: &Path,
    algorithm_version: i64,
    new_values: &HashMap<String, f64>,
    new_failed: &HashMap<String, f64>,
) -> Result<()> {
    let _guard = CACHE_WRITE_LOCK.lock().unwrap();
    let _cross_process_guard = CrossProcessFileLock::acquire(path)?;
    let (mut merged_values, mut merged_failed) = read_cache_body(path, algorithm_version);
    for (key, value) in new_values {
        merged_values.insert(key.clone(), *value);
        merged_failed.remove(key);
    }
    for (key, value) in new_failed {
        if !merged_values.contains_key(key) {
            merged_failed.insert(key.clone(), *value);
        }
    }
    let body = serde_json::to_string(&CacheFileBody {
        algorithm: algorithm_version, values: merged_values, failed: merged_failed,
    })?;
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp_path: PathBuf = path.with_extension(format!("{}.tmp", std::process::id()));
    fs::write(&tmp_path, body).with_context(|| format!("cannot write {tmp_path:?}"))?;
    fs::rename(&tmp_path, path).with_context(|| format!("cannot rename {tmp_path:?} to {path:?}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Cross-checked against Python: `radiohorizon_zones._repeater_cache_key(
    /// "8828308281fffff", 41688, 146.0, 20000, 10000)` ==
    /// "8a8bdda85df59e72a566da01d19286455eef8fa3eea24d60e333727895b5195c" - the exact JSON
    /// payload bytes were confirmed identical (`json.dumps(..., sort_keys=True,
    /// separators=(",", ":"))`) before hashing, not just the final digest.
    #[test]
    fn matches_python_reference_digest() {
        let digest = repeater_cache_key(
            7,
            "8828308281fffff",
            41688,
            146.0,
            20000,
            10000,
            100.0,
            4.0 / 3.0,
        );
        assert_eq!(digest, "8a8bdda85df59e72a566da01d19286455eef8fa3eea24d60e333727895b5195c");
    }

    #[test]
    fn python_float_always_has_a_decimal_point() {
        assert_eq!(python_float(100.0), "100.0");
        assert_eq!(python_float(52.0), "52.0");
        assert_eq!(python_float(146.0), "146.0");
        assert_eq!(python_float(4.0 / 3.0), "1.3333333333333333");
        assert_eq!(python_float(18.118), "18.118");
    }

    /// flush_cache_merge() must round-trip both halves - a value AND a failed-link record
    /// for two different cells in the same file - and a cell present in both `new_values`
    /// and `new_failed` (shouldn't normally happen, but process_job() never guarantees a
    /// cell appears in at most one) must end up in `values` only, its stale failure
    /// dropped (see flush_cache_merge()'s own docstring).
    #[test]
    fn flush_cache_merge_round_trips_values_and_failed() {
        let dir = std::env::temp_dir().join(format!("cpgen-cache-test-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("test.json");
        let _ = fs::remove_file(&path);

        let mut values = HashMap::new();
        values.insert("cellA".to_string(), 123.4);
        values.insert("cellBoth".to_string(), 55.5);
        let mut failed = HashMap::new();
        failed.insert("cellB".to_string(), 1_700_000_000.0);
        failed.insert("cellBoth".to_string(), 1_700_000_000.0);
        flush_cache_merge(&path, 7, &values, &failed).unwrap();

        let (read_values, read_failed) = read_cache_body(&path, 7);
        assert_eq!(read_values.get("cellA"), Some(&123.4));
        assert_eq!(read_values.get("cellBoth"), Some(&55.5));
        assert_eq!(read_failed.get("cellB"), Some(&1_700_000_000.0));
        assert_eq!(
            read_failed.get("cellBoth"), None,
            "a cell with a real value must not also keep a stale failure record",
        );

        // A second flush with a NEW value for the previously-failed cell must clear it
        // from `failed` too, merging into what's already on disk (not just this call's
        // own two maps).
        let mut more_values = HashMap::new();
        more_values.insert("cellB".to_string(), 77.7);
        flush_cache_merge(&path, 7, &more_values, &HashMap::new()).unwrap();
        let (read_values, read_failed) = read_cache_body(&path, 7);
        assert_eq!(read_values.get("cellB"), Some(&77.7));
        assert_eq!(read_failed.get("cellB"), None);
        assert_eq!(read_values.get("cellA"), Some(&123.4), "earlier values must survive the merge");

        let _ = fs::remove_file(&path);
        let _ = fs::remove_dir(&dir);
    }
}
