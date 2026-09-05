//! Rust half of cpgen's terrain path-loss precompute pipeline (see AGENTS.md/ARCHITECTURE.md
//! for the split): `python/radiohorizon_zones.py` resolves repeater data and
//! H3/Voronoi zone geometry. `python/radiohorizon_precompute.py` serializes its resolved
//! jobs to a JSON handoff file and invokes this binary on it. This binary does only the
//! CPU-heavy inner loop: DEM sampling + terrain-propagation path-loss per (repeater, target
//! H3 cell, antenna-height) link, writing results into the same
//! `radiohorizon-path-loss/<sha256>.json` cache files the Python app already reads.
//!
//! Usage: radiohorizon_precompute <path to handoff JSON>

mod cache;
mod handoff;
mod progress;
mod radiohorizon;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{bail, Context, Result};
use copernicus_dem::{CopernicusDem, CopernicusDemConfig};
use rayon::prelude::*;

use handoff::{Cell, HandoffFile, JobIn};
use progress::Progress;

/// Unix timestamp (seconds, fractional) - matches Python's `time.time()`, which is what
/// `cached_path_loss_db()` stamps its own "failed" entries with (see cache.rs's own
/// CacheFileBody::failed docstring).
fn unix_timestamp() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs_f64()
}

#[allow(clippy::too_many_arguments)]
fn process_job(
    dem: &CopernicusDem,
    job: &JobIn,
    cells: &[Cell],
    cache_root: &Path,
    algorithm_version: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
    failed_link_retry_after_s: f64,
    progress: &Progress,
) -> Result<()> {
    let repeater_ground_mm = match job.repeater_ground_height_mm {
        Some(height) => height,
        None => {
            let elevation = dem.elevation(job.repeater_raw_lat, job.repeater_raw_lon)
                .with_context(|| format!("job {}", job.label))
                .and_then(|value| {
                    value.with_context(|| {
                        format!("No terrain elevation is available at the repeater ({})", job.label)
                    })
                });
            match elevation {
                Ok(height) => radiohorizon::meters_to_mm(height),
                Err(err) => {
                    // Job-fatal: without the repeater's own ground height we cannot even
                    // compute the cache digest, so nothing here can be salvaged per-cell
                    // the way a per-target-cell failure below can be.
                    progress.skip_failed(cells.len() as u64);
                    return Err(err);
                }
            }
        }
    };
    let repeater_height_mm = radiohorizon::meters_to_mm(job.repeater_height_m);
    let radio_height_mm = radiohorizon::meters_to_mm(job.radio_height_m);

    let digest = cache::repeater_cache_key(
        algorithm_version,
        &job.repeater_h3_cell,
        repeater_ground_mm,
        job.frequency_mhz,
        repeater_height_mm,
        radio_height_mm,
        sample_spacing_m,
        effective_earth_radius_factor,
    );
    let cache_path = cache_root.join("radiohorizon-path-loss").join(format!("{digest}.json"));
    let (existing, existing_failed) = cache::read_cache_body(&cache_path, algorithm_version);
    let now = unix_timestamp();

    // A cell already has a value, or a recent-enough recorded failure (see
    // radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S, the single source of truth for
    // `failed_link_retry_after_s`) - either way, nothing to attempt again right now.
    let mut to_compute: Vec<&Cell> = Vec::new();
    let mut already_known: u64 = 0;
    for cell in cells {
        if existing.contains_key(&cell.cell_id) {
            already_known += 1;
            continue;
        }
        if let Some(failed_at) = existing_failed.get(&cell.cell_id) {
            if now - failed_at < failed_link_retry_after_s {
                already_known += 1;
                continue;
            }
        }
        to_compute.push(cell);
    }
    progress.links(true, already_known);

    let point_a = (job.repeater_snapped_lat, job.repeater_snapped_lon, radiohorizon::mm_to_meters(repeater_height_mm));
    let mut new_values: HashMap<String, f64> = HashMap::new();
    let mut new_failed: HashMap<String, f64> = HashMap::new();
    for cell in to_compute {
        let outcome = if cell.cell_id == job.repeater_h3_cell {
            Ok(0.0)
        } else {
            let point_b = (cell.lat, cell.lon, radiohorizon::mm_to_meters(radio_height_mm));
            radiohorizon::path_loss_db(
                point_a,
                point_b,
                job.frequency_mhz,
                dem,
                radiohorizon::mm_to_meters(repeater_ground_mm),
            )
        };
        match outcome {
            Ok(path_loss_db) => {
                new_values.insert(cell.cell_id.clone(), path_loss_db);
            }
            Err(err) => {
                // Per-cell, not job-fatal: typically "no terrain elevation available near
                // ..." for a target genuinely outside DEM coverage (e.g. far offshore).
                // Recorded (not just dropped) so Python's own cached_path_loss_db() can
                // recognize this as an already-settled result rather than an unexpected
                // cache miss - see radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S's own
                // docstring. Logged here per the same policy - explicitly requested so
                // these events are visible, not silent.
                eprintln!(
                    "Job {}: Zelle {} kann nicht berechnet werden ({err:#}) - als \
                     fehlgeschlagen vermerkt, naechster Versuch nach {failed_link_retry_after_s:.0} s.",
                    job.label, cell.cell_id,
                );
                new_failed.insert(cell.cell_id.clone(), now);
            }
        }
        progress.link(false);
    }

    if !new_values.is_empty() || !new_failed.is_empty() {
        cache::flush_cache_merge(&cache_path, algorithm_version, &new_values, &new_failed)?;
    }
    Ok(())
}

fn run(handoff_path: &Path) -> Result<()> {
    let text = std::fs::read_to_string(handoff_path)
        .with_context(|| format!("cannot read handoff file {handoff_path:?}"))?;
    let handoff: HandoffFile = serde_json::from_str(&text).context("invalid handoff JSON")?;

    let dem = CopernicusDem::new(CopernicusDemConfig {
        cache_dir: PathBuf::from(&handoff.dem_cache_dir),
        request_timeout: Duration::from_secs(120),
        user_agent: handoff.user_agent.clone(),
    })?;
    let cache_root = PathBuf::from(&handoff.cache_dir);

    let total_links: u64 = handoff
        .jobs
        .iter()
        .map(|job| job.cells(&handoff.shared_cells).len() as u64)
        .sum();
    println!(
        "Precomputing {total_links} links in {} repeater/height jobs (Rust core).",
        handoff.jobs.len()
    );
    let progress = Progress::new(total_links, handoff.structured_progress);

    let errors: Mutex<Vec<String>> = Mutex::new(Vec::new());
    handoff.jobs.par_iter().for_each(|job| {
        let cells = job.cells(&handoff.shared_cells);
        if let Err(err) = process_job(
            &dem,
            job,
            cells,
            &cache_root,
            handoff.algorithm_version,
            handoff.sample_spacing_m,
            handoff.effective_earth_radius_factor,
            handoff.failed_link_retry_after_s,
            &progress,
        ) {
            errors.lock().unwrap().push(format!("{}: {err:#}", job.label));
        }
    });
    progress.finish();

    let errors = errors.into_inner().unwrap();
    if !errors.is_empty() {
        eprintln!("{} job(s) failed:", errors.len());
        for message in &errors {
            eprintln!("  {message}");
        }
        bail!("Precomputation completed with errors");
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let [_, handoff_path] = args.as_slice() else {
        bail!("usage: radiohorizon_precompute <handoff.json>");
    };
    run(Path::new(handoff_path))
}
