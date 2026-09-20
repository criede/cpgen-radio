//! JSON handoff schema written by `python/radiohorizon_precompute.py`'s
//! `run_rust_jobs()` and read here. Python resolves
//! everything H3/Voronoi/config/repeater-data-related (it already has correct, tested code
//! for all of that); this binary only ever sees plain coordinates, H3 index strings, and
//! already-canonicalized numbers - no H3, geometry, or band-table logic lives in Rust.

use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize, Clone)]
pub struct Cell {
    pub cell_id: String,
    pub lat: f64,
    pub lon: f64,
}

#[derive(Deserialize, Clone)]
pub struct JobIn {
    /// Stable caller-owned identifier used by the streaming protocol. Old handoff files
    /// have none and continue to use the human label as their identity.
    #[serde(default)]
    pub job_id: Option<String>,
    /// For error/progress messages only - e.g. "DB0ABC 145.68750 MHz at 10 m".
    pub label: String,
    pub frequency_mhz: f64,
    pub repeater_h3_cell: String,
    pub repeater_snapped_lat: f64,
    pub repeater_snapped_lon: f64,
    pub repeater_raw_lat: f64,
    pub repeater_raw_lon: f64,
    /// Python's planner already sampled the exact site; reuse its canonical cache input.
    #[serde(default)]
    pub repeater_ground_height_mm: Option<i64>,
    pub repeater_height_m: f64,
    pub radio_height_m: f64,
    /// Present for repeater/country jobs (each has its own horizon-limited cell set);
    /// absent when the top-level `shared_cells` (a DOK zone's cells, shared by every job
    /// in the file) applies instead.
    #[serde(default)]
    pub cells: Option<Vec<Cell>>,
}

impl JobIn {
    pub fn identity(&self) -> &str {
        self.job_id.as_deref().unwrap_or(&self.label)
    }
}

/// Matches `radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S` (24h) - only used as a fallback
/// if an older `run_rust_jobs()` handoff (from before this field existed) is ever fed to a
/// newer binary; Python always sends its own value explicitly otherwise, so this default
/// never actually diverges from the real source of truth in practice.
fn default_failed_link_retry_after_s() -> f64 {
    24.0 * 3600.0
}

#[derive(Deserialize)]
pub struct HandoffFile {
    pub algorithm_version: i64,
    pub sample_spacing_m: f64,
    pub effective_earth_radius_factor: f64,
    /// How long a cell already recorded as failed (see cache.rs's own "failed" map
    /// docstring) is skipped before being attempted again - `radiohorizon_zones.
    /// FAILED_LINK_RETRY_AFTER_S` is the single source of truth Python always sends here.
    #[serde(default = "default_failed_link_retry_after_s")]
    pub failed_link_retry_after_s: f64,
    pub cache_dir: String,
    pub dem_cache_dir: String,
    pub user_agent: String,
    #[serde(default)]
    pub structured_progress: bool,
    #[serde(default)]
    pub shared_cells: Option<Vec<Cell>>,
    pub jobs: Vec<JobIn>,
}

impl JobIn {
    /// The cells this job actually targets - its own, or the file's shared DOK-zone set.
    pub fn cells<'a>(&'a self, shared_cells: &'a Option<Vec<Cell>>) -> &'a [Cell] {
        self.cells.as_deref().unwrap_or_else(|| {
            shared_cells
                .as_deref()
                .expect("job has neither its own cells nor a shared_cells fallback")
        })
    }
}
