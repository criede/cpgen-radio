//! Rust half of cpgen's terrain path-loss precompute pipeline (see AGENTS.md/ARCHITECTURE.md
//! for the split): `python/radiohorizon_zones.py` resolves repeater data and
//! H3/Voronoi zone geometry. `python/radiohorizon_precompute.py` serializes its resolved
//! jobs to a JSON handoff file and invokes this binary on it. This binary does only the
//! CPU-heavy inner loop: DEM sampling + terrain-propagation path-loss per (repeater, target
//! H3 cell, antenna-height) link, writing results into the same
//! `radiohorizon-path-loss/<sha256>.json` cache files the Python app already reads.
//!
//! Usage: radiohorizon_precompute <path to handoff JSON>
//!        radiohorizon_precompute --protocol jsonl

mod cache;
mod handoff;
mod output;
mod progress;
mod radiohorizon;

use std::collections::HashMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{bail, Context, Result};
use copernicus_dem::{CopernicusDem, CopernicusDemConfig};
use rayon::prelude::*;
use serde::Deserialize;
use serde_json::json;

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
    request_id: Option<&str>,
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
        if let Some(path_loss_db) = existing.get(&cell.cell_id) {
            already_known += 1;
            if let Some(request_id) = request_id {
                output::json(&json!({
                    "event": "result", "request_id": request_id,
                    "job_id": job.identity(), "cell_id": cell.cell_id,
                    "path_loss_db": path_loss_db, "source": "cache"
                }));
            }
            continue;
        }
        if let Some(failed_at) = existing_failed.get(&cell.cell_id) {
            if now - failed_at < failed_link_retry_after_s {
                already_known += 1;
                progress.mark_failed(1);
                if let Some(request_id) = request_id {
                    output::json(&json!({
                        "event": "failed_cell", "request_id": request_id,
                        "job_id": job.identity(), "cell_id": cell.cell_id,
                        "source": "cache", "failed_at": failed_at,
                        "retry_at": failed_at + failed_link_retry_after_s
                    }));
                }
                continue;
            }
        }
        to_compute.push(cell);
    }
    progress.links(true, already_known);

    let point_a = (job.repeater_snapped_lat, job.repeater_snapped_lon, radiohorizon::mm_to_meters(repeater_height_mm));
    let mut new_values: HashMap<String, f64> = HashMap::new();
    let mut new_failed: HashMap<String, f64> = HashMap::new();
    let mut failure_messages: HashMap<String, String> = HashMap::new();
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
                failure_messages.insert(cell.cell_id.clone(), format!("{err:#}"));
                progress.mark_failed(1);
            }
        }
        progress.link(false);
    }

    if !new_values.is_empty() || !new_failed.is_empty() {
        cache::flush_cache_merge(&cache_path, algorithm_version, &new_values, &new_failed)?;
    }
    // Results are published only after the cache merge succeeded. A caller can therefore
    // treat each event as durable even if this worker dies before request_finished.
    if let Some(request_id) = request_id {
        for (cell_id, path_loss_db) in &new_values {
            output::json(&json!({
                "event": "result", "request_id": request_id,
                "job_id": job.identity(), "cell_id": cell_id,
                "path_loss_db": path_loss_db, "source": "calculated"
            }));
        }
        for (cell_id, failed_at) in &new_failed {
            output::json(&json!({
                "event": "failed_cell", "request_id": request_id,
                "job_id": job.identity(), "cell_id": cell_id,
                "source": "calculated", "failed_at": failed_at,
                "retry_at": failed_at + failed_link_retry_after_s,
                "error": failure_messages.get(cell_id)
            }));
        }
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn execute_jobs(
    dem: &CopernicusDem,
    jobs: &[JobIn],
    shared_cells: &Option<Vec<Cell>>,
    cache_root: &Path,
    algorithm_version: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
    failed_link_retry_after_s: f64,
    progress: &Progress,
    request_id: Option<&str>,
) -> Vec<String> {
    let errors: Mutex<Vec<String>> = Mutex::new(Vec::new());
    jobs.par_iter().for_each(|job| {
        let cells = job.cells(shared_cells);
        if let Err(err) = process_job(
            dem, job, cells, cache_root, algorithm_version, sample_spacing_m,
            effective_earth_radius_factor, failed_link_retry_after_s, progress, request_id,
        ) {
            let message = format!("{}: {err:#}", job.label);
            if let Some(request_id) = request_id {
                output::json(&json!({
                    "event": "job_error", "request_id": request_id,
                    "job_id": job.identity(), "error": format!("{err:#}")
                }));
            }
            errors.lock().unwrap().push(message);
        }
    });
    progress.finish();
    errors.into_inner().unwrap()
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

    let errors = execute_jobs(
        &dem, &handoff.jobs, &handoff.shared_cells, &cache_root,
        handoff.algorithm_version, handoff.sample_spacing_m,
        handoff.effective_earth_radius_factor, handoff.failed_link_retry_after_s,
        &progress, None,
    );
    if !errors.is_empty() {
        eprintln!("{} job(s) failed:", errors.len());
        for message in &errors {
            eprintln!("  {message}");
        }
        bail!("Precomputation completed with errors");
    }
    Ok(())
}

#[derive(Deserialize)]
struct ProtocolConfig {
    protocol_version: u32,
    algorithm_version: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
    failed_link_retry_after_s: f64,
    cache_dir: String,
    dem_cache_dir: String,
    user_agent: String,
}

struct RuntimeConfig {
    input: ProtocolConfig,
    dem: CopernicusDem,
}

struct PendingRequest {
    jobs: Vec<JobIn>,
    shared_cells: Option<Vec<Cell>>,
}

#[derive(Deserialize)]
#[serde(tag = "command", rename_all = "snake_case")]
enum ProtocolCommand {
    Configure(ProtocolConfig),
    BeginRequest {
        request_id: String,
        #[serde(default)]
        shared_cells: Option<Vec<Cell>>,
        #[serde(default)]
        total_jobs: Option<u64>,
        #[serde(default)]
        total_links: Option<u64>,
        #[serde(default)]
        priority: Option<String>,
    },
    Jobs { request_id: String, jobs: Vec<JobIn> },
    EndRequest { request_id: String },
    Shutdown,
}

fn protocol_error(request_id: Option<&str>, message: impl std::fmt::Display) {
    output::json(&json!({
        "event": "request_error", "request_id": request_id, "error": message.to_string()
    }));
}

fn run_protocol() -> Result<()> {
    output::json(&json!({
        "event": "hello", "protocol_version": 1,
        "capabilities": ["requests", "chunked_jobs", "streamed_results", "durable_cache"]
    }));
    let stdin = std::io::stdin();
    let mut runtime: Option<RuntimeConfig> = None;
    let mut requests: HashMap<String, PendingRequest> = HashMap::new();
    for line in BufReader::new(stdin.lock()).lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let command: ProtocolCommand = match serde_json::from_str(&line) {
            Ok(command) => command,
            Err(err) => {
                protocol_error(None, format!("invalid command JSON: {err}"));
                continue;
            }
        };
        match command {
            ProtocolCommand::Configure(config) => {
                if config.protocol_version != 1 {
                    protocol_error(None, format!("unsupported protocol_version {}", config.protocol_version));
                    continue;
                }
                match CopernicusDem::new(CopernicusDemConfig {
                    cache_dir: PathBuf::from(&config.dem_cache_dir),
                    request_timeout: Duration::from_secs(120),
                    user_agent: config.user_agent.clone(),
                }) {
                    Ok(dem) => {
                        runtime = Some(RuntimeConfig { input: config, dem });
                        output::json(&json!({"event": "configured", "protocol_version": 1}));
                    }
                    Err(err) => protocol_error(None, format!("configuration failed: {err:#}")),
                }
            }
            ProtocolCommand::BeginRequest {
                request_id, shared_cells, total_jobs, total_links, priority,
            } => {
                if runtime.is_none() {
                    protocol_error(Some(&request_id), "worker is not configured");
                    continue;
                }
                if requests.contains_key(&request_id) {
                    protocol_error(Some(&request_id), "request_id already exists");
                    continue;
                }
                requests.insert(request_id.clone(), PendingRequest { jobs: Vec::new(), shared_cells });
                output::json(&json!({
                    "event": "accepted", "request_id": request_id,
                    "priority": priority.unwrap_or_else(|| "foreground".to_string()),
                    "declared_jobs": total_jobs, "declared_links": total_links
                }));
            }
            ProtocolCommand::Jobs { request_id, jobs } => {
                let Some(request) = requests.get_mut(&request_id) else {
                    protocol_error(Some(&request_id), "unknown request_id");
                    continue;
                };
                let count = jobs.len();
                request.jobs.extend(jobs);
                output::json(&json!({
                    "event": "jobs_received", "request_id": request_id,
                    "count": count, "total_jobs": request.jobs.len()
                }));
            }
            ProtocolCommand::EndRequest { request_id } => {
                let Some(request) = requests.remove(&request_id) else {
                    protocol_error(Some(&request_id), "unknown request_id");
                    continue;
                };
                let Some(runtime) = runtime.as_ref() else {
                    protocol_error(Some(&request_id), "worker is not configured");
                    continue;
                };
                if request.shared_cells.is_none()
                    && request.jobs.iter().any(|job| job.cells.is_none())
                {
                    protocol_error(
                        Some(&request_id),
                        "every job needs cells when begin_request has no shared_cells",
                    );
                    continue;
                }
                let total_links = request.jobs.iter()
                    .map(|job| job.cells(&request.shared_cells).len() as u64).sum();
                let progress = Progress::protocol(total_links, request_id.clone());
                let config = &runtime.input;
                let errors = execute_jobs(
                    &runtime.dem, &request.jobs, &request.shared_cells,
                    Path::new(&config.cache_dir), config.algorithm_version,
                    config.sample_spacing_m, config.effective_earth_radius_factor,
                    config.failed_link_retry_after_s, &progress, Some(&request_id),
                );
                let (done, cache_hits, calculated, failed) = progress.snapshot();
                output::json(&json!({
                    "event": "request_finished", "request_id": request_id,
                    "status": if errors.is_empty() && failed == 0 { "done" } else { "partial" },
                    "done": done, "total": total_links, "cache_hits": cache_hits,
                    "calculated": calculated, "failed": failed, "job_errors": errors
                }));
            }
            ProtocolCommand::Shutdown => {
                output::json(&json!({"event": "shutdown"}));
                return Ok(());
            }
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    if args.as_slice() == [args[0].as_str(), "--protocol", "jsonl"] {
        return run_protocol();
    }
    let [_, handoff_path] = args.as_slice() else {
        bail!("usage: radiohorizon_precompute <handoff.json> | --protocol jsonl");
    };
    run(Path::new(handoff_path))
}
