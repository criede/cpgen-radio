//! Candidate planning ("Relais im Umkreis bestimmen"), ported from
//! `python/radiohorizon_zones.py`'s `plan_one()` + `_plan_candidate_cells()`: per candidate the
//! ground height at the repeater (DEM), then which of the zone's support cells would ever need a
//! path-loss evaluation. Pure geometry/link-budget thresholds, no path loss.
//!
//! Python resolves everything H3-related up front (snapped repeater position, the support-cell
//! list with terrain heights) and only ships plain numbers, so no H3 crate is needed here. The
//! result cells are indices into the request's `support_*` arrays, nearest first, exactly the
//! order the Python planner produces. One request is read from stdin as one JSON object;
//! results stream out as JSONL, one line per candidate, computed in parallel with rayon.
//!
//! Usage: radiohorizon_precompute --plan

use std::io::Read;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use copernicus_dem::{CopernicusDem, CopernicusDemConfig};
use rayon::prelude::*;
use serde::Deserialize;
use serde_json::json;

use crate::output;
use crate::radiohorizon::{
    distance_m, geometric_radio_horizon_distance_m, meters_to_mm, mm_to_meters, EARTH_RADIUS_M,
    EFFECTIVE_EARTH_RADIUS_FACTOR,
};

#[derive(Deserialize)]
struct PlanCandidate {
    id: u64,
    raw_lat: f64,
    raw_lon: f64,
    snapped_lat: f64,
    snapped_lon: f64,
    frequency_mhz: f64,
}

#[derive(Deserialize)]
struct PlanRequest {
    dem_cache_dir: String,
    user_agent: String,
    #[serde(default)]
    threads: Option<usize>,
    repeater_height_mm: i64,
    radio_height_mm: i64,
    maximum_path_loss_db: f64,
    lowest_support_elevation_m: f64,
    highest_support_elevation_m: f64,
    support_lats: Vec<f64>,
    support_lons: Vec<f64>,
    /// `null` where the DEM has no value (NaN on the Python side).
    support_elevations: Vec<Option<f64>>,
    candidates: Vec<PlanCandidate>,
}

enum Plan {
    /// Only the nearest support cell is ever looked at (gate 1 rejected the candidate).
    Nearest(usize),
    /// Nothing at all (gate 2 rejected the candidate).
    None,
    /// Every potentially reachable support cell, nearest first.
    Full(Vec<usize>),
}

fn plan_candidate(request: &PlanRequest, candidate: &PlanCandidate, ground_m: f64) -> Result<Plan> {
    let count = request.support_lats.len();
    let distances: Vec<f64> = (0..count)
        .map(|i| {
            distance_m(
                candidate.snapped_lat, candidate.snapped_lon,
                request.support_lats[i], request.support_lons[i],
            )
        })
        .collect();
    let nearest = (0..count)
        .min_by(|&a, &b| distances[a].total_cmp(&distances[b]))
        .context("zone has no support cells")?;
    let nearest_distance_m = distances[nearest];

    // Gate 1: one conservative worst-case elevation reference for all support cells.
    let support_reference_elevation_m = if ground_m < request.lowest_support_elevation_m {
        request.highest_support_elevation_m
    } else {
        request.lowest_support_elevation_m
    };
    let repeater_absolute_height_m = ground_m + mm_to_meters(request.repeater_height_mm);
    let radio_reference_height_m = mm_to_meters(meters_to_mm(support_reference_elevation_m))
        + mm_to_meters(request.radio_height_mm);
    anyhow::ensure!(
        repeater_absolute_height_m >= 0.0 && radio_reference_height_m >= 0.0,
        "Antenna heights must not be negative"
    );
    let geometric_horizon_m =
        geometric_radio_horizon_distance_m(repeater_absolute_height_m, radio_reference_height_m);
    if nearest_distance_m > geometric_horizon_m {
        return Ok(Plan::Nearest(nearest));
    }

    // Gate 2: per cell, free-space loss vs. link budget with a generous horizon bound.
    let effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR;
    let repeater_horizon = (2.0 * effective_radius * repeater_absolute_height_m.max(0.0)).sqrt();
    let radio_height_m = mm_to_meters(request.radio_height_mm);
    let frequency_term = 20.0 * candidate.frequency_mhz.log10();
    let mut reachable: Vec<usize> = (0..count)
        .filter(|&i| {
            let Some(elevation) = request.support_elevations[i] else { return false };
            let cell_absolute_height_m = elevation + radio_height_m;
            if !cell_absolute_height_m.is_finite() {
                return false;
            }
            let cell_horizon_m = repeater_horizon
                + (2.0 * effective_radius * cell_absolute_height_m.max(0.0)).sqrt();
            let distance_km = (distances[i] / 1000.0).max(0.001);
            let free_space_loss_db = 32.44 + 20.0 * distance_km.log10() + frequency_term;
            distances[i] <= cell_horizon_m && free_space_loss_db <= request.maximum_path_loss_db
        })
        .collect();
    if reachable.is_empty() {
        return Ok(Plan::None);
    }
    reachable.sort_by(|&a, &b| distances[a].total_cmp(&distances[b]).then(a.cmp(&b)));
    Ok(Plan::Full(reachable))
}

pub fn run_plan() -> Result<()> {
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input)?;
    let request: PlanRequest = serde_json::from_str(&input).context("invalid plan request JSON")?;
    anyhow::ensure!(
        request.support_lats.len() == request.support_lons.len()
            && request.support_lats.len() == request.support_elevations.len(),
        "support arrays differ in length"
    );
    let dem = CopernicusDem::new(CopernicusDemConfig {
        cache_dir: PathBuf::from(&request.dem_cache_dir),
        request_timeout: Duration::from_secs(120),
        user_agent: request.user_agent.clone(),
    })?;
    let total = request.candidates.len() as u64;
    let done = AtomicU64::new(0);
    let last_progress = Mutex::new(Instant::now());
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(request.threads.unwrap_or(0))
        .build()?;
    output::json(&json!({"event": "started", "total": total}));

    pool.install(|| {
        request.candidates.par_iter().for_each(|candidate| {
            let outcome = dem
                .elevation(candidate.raw_lat, candidate.raw_lon)
                .and_then(|ground| match ground {
                    None => Ok(None),
                    Some(ground_m) => plan_candidate(&request, candidate, ground_m)
                        .map(|plan| Some((ground_m, plan))),
                });
            match outcome {
                Ok(Some((ground_m, plan))) => {
                    let (kind, nearest, fine) = match plan {
                        Plan::Nearest(index) => ("nearest", Some(index), Vec::new()),
                        Plan::None => ("none", None, Vec::new()),
                        Plan::Full(indices) => ("full", None, indices),
                    };
                    output::json(&json!({
                        "event": "plan", "id": candidate.id, "status": "ok",
                        "ground_m": ground_m, "kind": kind, "nearest": nearest, "fine": fine
                    }));
                }
                Ok(None) => output::json(&json!({
                    "event": "plan", "id": candidate.id, "status": "no_elevation"
                })),
                Err(err) => output::json(&json!({
                    "event": "plan", "id": candidate.id, "status": "error",
                    "error": format!("{err:#}")
                })),
            }
            let finished = done.fetch_add(1, Ordering::Relaxed) + 1;
            let mut last = last_progress.lock().unwrap();
            if finished == total || last.elapsed() >= Duration::from_millis(500) {
                *last = Instant::now();
                output::json(&json!({"event": "progress", "done": finished, "total": total}));
            }
        });
    });
    output::json(&json!({"event": "finished", "done": done.load(Ordering::Relaxed), "total": total}));
    Ok(())
}
