//! Rust half of cpgen's terrain path-loss precompute pipeline (see AGENTS.md/ARCHITECTURE.md
//! for the split): `python/radiohorizon_precompute.py` resolves config, repeater data, and
//! H3/Voronoi zone geometry (unchanged, still pure Python), serializes the fully-resolved
//! jobs to a JSON handoff file, and invokes this binary on it. This binary does only the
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
use std::time::Duration;

use anyhow::{bail, Context, Result};
use copernicus_dem::{CopernicusDem, CopernicusDemConfig};
use rayon::prelude::*;

use handoff::{Cell, HandoffFile, JobIn};
use progress::Progress;

fn process_job(
    dem: &CopernicusDem,
    job: &JobIn,
    cells: &[Cell],
    cache_root: &Path,
    algorithm_version: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
    progress: &Progress,
) -> Result<()> {
    let repeater_ground_mm = match job.repeater_ground_height_mm {
        Some(height) => height,
        None => {
            let height = dem.elevation(job.repeater_raw_lat, job.repeater_raw_lon)?
                .with_context(|| format!("No terrain elevation is available at the repeater ({})", job.label))?;
            radiohorizon::meters_to_mm(height)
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
    let existing = cache::read_cache_values(&cache_path, algorithm_version);
    let missing: Vec<&Cell> = cells.iter()
        .filter(|cell| !existing.contains_key(&cell.cell_id)).collect();
    let cached_count = (cells.len() - missing.len()) as u64;
    progress.links(true, cached_count);

    let point_a = (job.repeater_snapped_lat, job.repeater_snapped_lon, radiohorizon::mm_to_meters(repeater_height_mm));
    let mut new_values: HashMap<String, f64> = HashMap::new();
    let mut local_done = cached_count;
    let result: Result<()> = (|| {
        for cell in missing {
            let path_loss_db = if cell.cell_id == job.repeater_h3_cell {
                0.0
            } else {
                let point_b = (cell.lat, cell.lon, radiohorizon::mm_to_meters(radio_height_mm));
                radiohorizon::path_loss_db(
                    point_a,
                    point_b,
                    job.frequency_mhz,
                    dem,
                    radiohorizon::mm_to_meters(repeater_ground_mm),
                )?
            };
            new_values.insert(cell.cell_id.clone(), path_loss_db);
            progress.link(false);
            local_done += 1;
        }
        Ok(())
    })();

    if !new_values.is_empty() {
        cache::flush_cache_merge(&cache_path, algorithm_version, &new_values)?;
    }
    if let Err(err) = result {
        progress.skip_failed(cells.len() as u64 - local_done);
        return Err(err.context(format!("job {}", job.label)));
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
