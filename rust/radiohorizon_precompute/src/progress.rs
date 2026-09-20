//! Throttled console progress reports on a wall-clock cadence (at most once per second), never a fixed
//! link-count step, so a huge country-wide run does not spam the console.

use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Instant;

pub struct Progress {
    total: u64,
    structured: bool,
    request_id: Option<String>,
    done: AtomicU64,
    hits: AtomicU64,
    calculations: AtomicU64,
    failed: AtomicU64,
    started: Instant,
    last_report: Mutex<Instant>,
}

impl Progress {
    pub fn new(total: u64, structured: bool) -> Self {
        let now = Instant::now();
        Self {
            total,
            structured,
            request_id: None,
            done: AtomicU64::new(0),
            hits: AtomicU64::new(0),
            calculations: AtomicU64::new(0),
            failed: AtomicU64::new(0),
            started: now,
            last_report: Mutex::new(now),
        }
    }

    pub fn protocol(total: u64, request_id: String) -> Self {
        let mut progress = Self::new(total, false);
        progress.request_id = Some(request_id);
        progress
    }

    // Rate is always the cumulative average since `started`, never a short-window/EMA
    // rate - confirmed live: even a smoothed (EMA) last-second-ish rate still visibly
    // swung several-fold under real parallel load (worker scheduling jitter, a burst of
    // cheap cache hits vs. a burst of full DEM/diffraction work), especially right after
    // startup where the first interval's own noise dominates. A cumulative average can
    // only ever move smoothly toward the true rate as more links complete (its divisor -
    // total elapsed time - only grows), so it never swings back and forth the way a
    // windowed estimate can; it reacts slower to a genuine sustained rate change (e.g.
    // DEM tiles warming up), which is an acceptable trade for a readable ETA.
    pub fn link(&self, cache_hit: bool) {
        self.links(cache_hit, 1);
    }

    pub fn links(&self, cache_hit: bool, count: u64) {
        if count == 0 {
            return;
        }
        let done = self.done.fetch_add(count, Ordering::Relaxed) + count;
        if cache_hit {
            self.hits.fetch_add(count, Ordering::Relaxed);
        } else {
            self.calculations.fetch_add(count, Ordering::Relaxed);
        }
        let now = Instant::now();
        let mut last = self.last_report.lock().unwrap();
        if now.duration_since(*last).as_secs_f64() >= 1.0 {
            let elapsed = now.duration_since(self.started).as_secs_f64().max(0.001);
            self.print(done, done as f64 / elapsed, false);
            *last = now;
        }
    }

    pub fn skip_failed(&self, count: u64) {
        self.done.fetch_add(count, Ordering::Relaxed);
        self.failed.fetch_add(count, Ordering::Relaxed);
    }

    pub fn mark_failed(&self, count: u64) {
        self.failed.fetch_add(count, Ordering::Relaxed);
    }

    pub fn finish(&self) {
        let elapsed = self.started.elapsed().as_secs_f64().max(0.001);
        let done = self.done.load(Ordering::Relaxed);
        self.print(done, done as f64 / elapsed, true);
    }

    pub fn snapshot(&self) -> (u64, u64, u64, u64) {
        (
            self.done.load(Ordering::Relaxed),
            self.hits.load(Ordering::Relaxed),
            self.calculations.load(Ordering::Relaxed),
            self.failed.load(Ordering::Relaxed),
        )
    }

    fn print(&self, done: u64, rate: f64, final_line: bool) {
        let percent = if final_line {
            100.0
        } else if self.total > 0 {
            100.0 * done as f64 / self.total as f64
        } else {
            100.0
        };
        let remaining = self.total.saturating_sub(done);
        let hits = self.hits.load(Ordering::Relaxed);
        let calculations = self.calculations.load(Ordering::Relaxed);
        let failed = self.failed.load(Ordering::Relaxed);
        let eta_seconds = if rate > 0.0 {
            Some((remaining as f64 / rate).round() as u64)
        } else {
            None
        };
        if let Some(request_id) = &self.request_id {
            crate::output::json(&serde_json::json!({
                "event": "progress", "request_id": request_id, "done": done,
                "total": self.total, "percent": percent, "cache_hits": hits,
                "calculated": calculations, "failed": failed,
                "links_per_second": rate, "eta_seconds": eta_seconds,
                "status": if failed > 0 { "partial" } else if final_line { "done" } else { "running" }
            }));
            return;
        }
        let eta_text = if let Some(seconds) = eta_seconds {
            duration_text(seconds)
        } else {
            "unknown".to_string()
        };
        let ending = if final_line { "\n" } else { "\r" };
        let attempted = hits + calculations;
        print!(
            "{percent:6.2}%  {done}/{total} links  {rate:.1} links/s  ETA {eta_text}  cache hits {hits}/{attempted}  failed {failed}{ending}",
            total = self.total,
        );
        if self.structured {
            println!("{}", serde_json::json!({
                "event": "zone_progress", "done": done, "total": self.total,
                "status": if failed > 0 { "partial" } else if final_line { "done" } else { "running" }
            }));
        }
        let _ = std::io::stdout().flush();
    }
}

fn duration_text(total_seconds: u64) -> String {
    let hours = total_seconds / 3600;
    let minutes = (total_seconds % 3600) / 60;
    let seconds = total_seconds % 60;
    if hours > 0 {
        format!("{hours} h {minutes:02} min {seconds:02} s")
    } else if minutes > 0 {
        format!("{minutes} min {seconds:02} s")
    } else {
        format!("{seconds} s")
    }
}
