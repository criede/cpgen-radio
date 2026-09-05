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

use anyhow::{Context, Result};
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
}

/// Entspricht Python's `_read_cache_file()`: ein fehlendes, kaputtes, oder Algorithmus-
/// veraltetes File zaehlt einfach als leer, nie als Fehler.
pub fn read_cache_values(path: &Path, algorithm_version: i64) -> HashMap<String, f64> {
    let Ok(text) = fs::read_to_string(path) else {
        return HashMap::new();
    };
    match serde_json::from_str::<CacheFileBody>(&text) {
        Ok(body) if body.algorithm == algorithm_version => body.values,
        _ => HashMap::new(),
    }
}

// Grob genug: eine einzelne globale Sperre fuer JEDEN Cache-Datei-Flush, nicht pro Pfad
// wie Python's `_shared_repeater_caches`/`_PATH_CACHE_LOCKS`. Cache-Schreiben passiert nur
// einmal pro Job (am Ende), nie pro Zelle - der Durchsatzverlust einer groben Sperre ist
// hier vernachlaessigbar gegen die eigentliche DEM-/Terrain-Rechenlast pro Zelle.
static CACHE_WRITE_LOCK: Mutex<()> = Mutex::new(());

/// Entspricht Python's `_RepeaterPathLossCache.flush()`: read-merge-write, atomar per
/// temp-file-plus-rename, damit ein gleichzeitiger Schreiber (oder ein spaeterer Python-
/// Prozess) nie eine halbgeschriebene Datei sieht.
pub fn flush_cache_merge(
    path: &Path,
    algorithm_version: i64,
    new_values: &HashMap<String, f64>,
) -> Result<()> {
    let _guard = CACHE_WRITE_LOCK.lock().unwrap();
    let mut merged = read_cache_values(path, algorithm_version);
    for (key, value) in new_values {
        merged.insert(key.clone(), *value);
    }
    let body = serde_json::to_string(&CacheFileBody { algorithm: algorithm_version, values: merged })?;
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
}
