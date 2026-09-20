//! Reachability decision ("Erreichbarkeitsprüfung"), ported from
//! `python/radiohorizon_zones.py`'s `_evaluate_candidate_inner()`: per candidate, read the
//! already-computed path losses (the `radiohorizon-path-loss` cache the prewarm just filled),
//! turn them into link quality in both directions and decide whether at least one support cell
//! reaches the minimum quality - coarse cells first (in chunks, stopping at the first chunk
//! with a hit), only if none does the fine cells. Nothing is computed here, only read.
//!
//! Python ships everything as plain numbers (candidate plans as cell ids/indices, link-budget
//! constants) and gets one verdict line per candidate back. A path loss that is missing from the
//! cache is reported as `missing` (Python then raises its usual MissingPathLossCacheError for
//! that candidate), exactly like the Python code path.
//!
//! Usage: radiohorizon_precompute --evaluate   (one request on stdin, JSONL results on stdout)

use std::collections::HashMap;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result};
use rayon::prelude::*;
use serde::Deserialize;
use serde_json::json;

use crate::cache;
use crate::output;

#[derive(Deserialize)]
struct EvalCandidate {
    id: u64,
    /// The repeater's own H3 cell (cache key input).
    h3_cell: String,
    ground_mm: i64,
    /// Propagation (band-centre) frequency, as used for the cache key.
    frequency_mhz: f64,
    /// "nearest", "none" or "full".
    kind: String,
    /// Index into `support_cell_ids` (kind "nearest").
    #[serde(default)]
    nearest: Option<usize>,
    /// The plan's fine cells as indices into `support_cell_ids`, nearest first (kind "full").
    /// The coarse cells and the refinement order follow from `support_parents`, see
    /// `coarse_and_refine_cells()`.
    #[serde(default)]
    fine: Vec<usize>,
}

#[derive(Deserialize)]
struct EvalRequest {
    cache_dir: String,
    #[serde(default)]
    preload_dir: Option<String>,
    #[serde(default)]
    threads: Option<usize>,
    algorithm_version: i64,
    sample_spacing_m: f64,
    effective_earth_radius_factor: f64,
    failed_link_retry_after_s: f64,
    failed_link_path_loss_db: f64,
    repeater_height_mm: i64,
    radio_height_mm: i64,
    minimum_quality_percent: f64,
    batch_size: usize,
    repeater_tx_eirp_dbm: f64,
    radio_rx_gain_db: f64,
    radio_rx_sensitivity_dbm: f64,
    radio_tx_eirp_dbm: f64,
    repeater_rx_gain_db: f64,
    repeater_rx_sensitivity_dbm: f64,
    /// Every support cell id once - candidates refer to them by index (keeps the request small).
    support_cell_ids: Vec<String>,
    /// Coarse (H3-7) parent id of each support cell, parallel to `support_cell_ids`.
    support_parents: Vec<String>,
    candidates: Vec<EvalCandidate>,
}

/// Quality (0-100 %) of one direction: 5 %/dB of margin above the receiver's sensitivity, 0 for a
/// link at or beyond the 200 dB "impossible" sentinel. Same operation order as the numpy
/// original (`_direction_quality_percent_batch`).
fn direction_quality_percent(path_loss_db: f64, tx_eirp_dbm: f64, rx_gain_db: f64, rx_sensitivity_dbm: f64) -> f64 {
    if path_loss_db >= 200.0 {
        return 0.0;
    }
    let received = tx_eirp_dbm - path_loss_db + rx_gain_db;
    let margin = received - rx_sensitivity_dbm;
    (margin * 5.0).clamp(0.0, 100.0)
}

struct PathLosses {
    values: HashMap<String, f64>,
    preload: HashMap<String, f64>,
    failed: HashMap<String, f64>,
}

enum Lookup {
    Loss(f64),
    Missing,
}

impl PathLosses {
    /// User cache first, then the read-only preload cache, then a still-fresh recorded failure
    /// (counts as the 200 dB sentinel) - the same order as `cached_path_loss_db()`.
    fn get(&self, cell_id: &str, now: f64, request: &EvalRequest) -> Lookup {
        if let Some(value) = self.values.get(cell_id).or_else(|| self.preload.get(cell_id)) {
            return Lookup::Loss(*value);
        }
        if let Some(failed_at) = self.failed.get(cell_id) {
            if now - failed_at < request.failed_link_retry_after_s {
                return Lookup::Loss(request.failed_link_path_loss_db);
            }
        }
        Lookup::Missing
    }
}

enum CellsOutcome {
    Checked { evaluated: usize, reachable: bool },
    Missing(String),
}

fn evaluate_cells<'a>(
    request: &EvalRequest, losses: &PathLosses, cells: &[&'a str], now: f64,
) -> CellsOutcome {
    let mut evaluated = 0;
    for chunk in cells.chunks(request.batch_size.max(1)) {
        let mut reached = false;
        for cell_id in chunk {
            let Lookup::Loss(loss) = losses.get(cell_id, now, request) else {
                return CellsOutcome::Missing((*cell_id).to_string());
            };
            let quality_ab = direction_quality_percent(
                loss, request.repeater_tx_eirp_dbm, request.radio_rx_gain_db,
                request.radio_rx_sensitivity_dbm,
            );
            let quality_ba = direction_quality_percent(
                loss, request.radio_tx_eirp_dbm, request.repeater_rx_gain_db,
                request.repeater_rx_sensitivity_dbm,
            );
            if quality_ab.min(quality_ba) >= request.minimum_quality_percent {
                reached = true;
            }
        }
        evaluated += chunk.len();
        if reached {
            return CellsOutcome::Checked { evaluated, reachable: true };
        }
    }
    CellsOutcome::Checked { evaluated, reachable: false }
}

/// The coarse cells of a plan (its fine cells' parents, in order of first appearance while
/// walking the fine cells nearest-first) and the refinement order (each coarse cell's children,
/// coarse cell by coarse cell, nearest first inside) - exactly what `_plan_candidate_cells()`
/// builds as `coarse_cells` / `parent_children`.
fn coarse_and_refine_cells<'a>(
    request: &'a EvalRequest, fine: &[usize],
) -> (Vec<&'a str>, Vec<&'a str>) {
    let mut slot_by_parent: HashMap<&str, usize> = HashMap::new();
    let mut coarse: Vec<&str> = Vec::new();
    let mut children: Vec<Vec<&str>> = Vec::new();
    for &index in fine {
        let parent = request.support_parents[index].as_str();
        let slot = *slot_by_parent.entry(parent).or_insert_with(|| {
            coarse.push(parent);
            children.push(Vec::new());
            coarse.len() - 1
        });
        children[slot].push(request.support_cell_ids[index].as_str());
    }
    (coarse, children.into_iter().flatten().collect())
}

fn now_seconds() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

fn evaluate_candidate(request: &EvalRequest, candidate: &EvalCandidate, now: f64) -> serde_json::Value {
    let digest = cache::repeater_cache_key(
        request.algorithm_version, &candidate.h3_cell, candidate.ground_mm,
        candidate.frequency_mhz, request.repeater_height_mm, request.radio_height_mm,
        request.sample_spacing_m, request.effective_earth_radius_factor,
    );
    let file_name = format!("{digest}.json");
    let (values, failed) = cache::read_cache_body(
        &Path::new(&request.cache_dir).join("radiohorizon-path-loss").join(&file_name),
        request.algorithm_version,
    );
    let preload = request
        .preload_dir
        .as_ref()
        .map(|dir| {
            cache::read_cache_body(
                &PathBuf::from(dir).join("radiohorizon-path-loss").join(&file_name),
                request.algorithm_version,
            )
            .0
        })
        .unwrap_or_default();
    let losses = PathLosses { values, preload, failed };
    let missing = |cell: String| json!({
        "event": "eval", "id": candidate.id, "status": "missing",
        "missing_cell": cell, "digest": digest
    });
    match candidate.kind.as_str() {
        "none" => json!({
            "event": "eval", "id": candidate.id, "status": "ok", "reachable": false,
            "cached": 0, "coarse_evaluated": 0, "coarse_total": 0,
            "refinement_count": 0, "refine_total": 0
        }),
        "nearest" => {
            let cell = candidate
                .nearest
                .and_then(|index| request.support_cell_ids.get(index))
                .cloned()
                .unwrap_or_default();
            match losses.get(&cell, now, request) {
                Lookup::Loss(_) => json!({
                    "event": "eval", "id": candidate.id, "status": "ok", "reachable": false,
                    "cached": 1, "coarse_evaluated": 0, "coarse_total": 0,
                    "refinement_count": 0, "refine_total": 0
                }),
                Lookup::Missing => missing(cell),
            }
        }
        _ => {
            let (coarse_cells, fine_cells) = coarse_and_refine_cells(request, &candidate.fine);
            let coarse = match evaluate_cells(request, &losses, &coarse_cells, now) {
                CellsOutcome::Missing(cell) => return missing(cell),
                CellsOutcome::Checked { evaluated, reachable } => (evaluated, reachable),
            };
            let mut evaluated_total = coarse.0;
            let mut refinement_count = 0;
            let mut refine_total = 0;
            let mut reachable = coarse.1;
            if !reachable {
                refine_total = fine_cells.len();
                match evaluate_cells(request, &losses, &fine_cells, now) {
                    CellsOutcome::Missing(cell) => return missing(cell),
                    CellsOutcome::Checked { evaluated, reachable: fine_reachable } => {
                        refinement_count = evaluated;
                        reachable = fine_reachable;
                        evaluated_total += evaluated;
                    }
                }
            }
            json!({
                "event": "eval", "id": candidate.id, "status": "ok", "reachable": reachable,
                "cached": evaluated_total, "coarse_evaluated": coarse.0,
                "coarse_total": coarse_cells.len(),
                "refinement_count": refinement_count, "refine_total": refine_total
            })
        }
    }
}

pub fn run_evaluate() -> Result<()> {
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input)?;
    let request: EvalRequest = serde_json::from_str(&input).context("invalid evaluate request JSON")?;
    let total = request.candidates.len() as u64;
    let done = AtomicU64::new(0);
    let last_progress = Mutex::new(Instant::now());
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(request.threads.unwrap_or(0))
        .build()?;
    let now = now_seconds();
    output::json(&json!({"event": "started", "total": total}));
    pool.install(|| {
        request.candidates.par_iter().for_each(|candidate| {
            output::json(&evaluate_candidate(&request, candidate, now));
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
