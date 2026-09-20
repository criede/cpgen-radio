//! JSONL protocol job schema written by `python/radiohorizon_precompute.py`. Python resolves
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
    /// Stable caller-owned identifier used by the streaming protocol.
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

impl JobIn {
    /// The cells this job actually targets - its own, or the file's shared DOK-zone set.
    pub fn cells<'a>(&'a self, shared_cells: &'a Option<Vec<Cell>>) -> &'a [Cell] {
        self.cells.as_deref().unwrap_or_else(|| {
            shared_cells
                .as_deref()
                .expect("job has neither its own cells nor request shared_cells")
        })
    }
}
