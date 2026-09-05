//! Throttled console progress, ported from `python/radiohorizon_precompute.py`'s
//! `_Progress` - reports on a wall-clock cadence (at most once per second), never a fixed
//! link-count step, so a huge country-wide run does not spam the console.

use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Instant;

pub struct Progress {
    total: u64,
    done: AtomicU64,
    hits: AtomicU64,
    calculations: AtomicU64,
    failed: AtomicU64,
    started: Instant,
    last_report: Mutex<(Instant, u64)>,
}

impl Progress {
    pub fn new(total: u64) -> Self {
        let now = Instant::now();
        Self {
            total,
            done: AtomicU64::new(0),
            hits: AtomicU64::new(0),
            calculations: AtomicU64::new(0),
            failed: AtomicU64::new(0),
            started: now,
            last_report: Mutex::new((now, 0)),
        }
    }

    pub fn link(&self, cache_hit: bool) {
        let done = self.done.fetch_add(1, Ordering::Relaxed) + 1;
        if cache_hit {
            self.hits.fetch_add(1, Ordering::Relaxed);
        } else {
            self.calculations.fetch_add(1, Ordering::Relaxed);
        }
        let now = Instant::now();
        let mut last = self.last_report.lock().unwrap();
        if now.duration_since(last.0).as_secs_f64() >= 1.0 {
            self.print(now, done, *last, false);
            *last = (now, done);
        }
    }

    pub fn skip_failed(&self, count: u64) {
        self.done.fetch_add(count, Ordering::Relaxed);
        self.failed.fetch_add(count, Ordering::Relaxed);
    }

    pub fn finish(&self) {
        let now = Instant::now();
        let last = *self.last_report.lock().unwrap();
        self.print(now, self.done.load(Ordering::Relaxed), last, true);
    }

    fn print(&self, now: Instant, done: u64, last_report: (Instant, u64), final_line: bool) {
        let elapsed = self.started.elapsed().as_secs_f64().max(0.001);
        let rate = if final_line {
            done as f64 / elapsed
        } else {
            let interval = now.duration_since(last_report.0).as_secs_f64().max(0.001);
            (done.saturating_sub(last_report.1)) as f64 / interval
        };
        let percent = if final_line {
            100.0
        } else if self.total > 0 {
            100.0 * done as f64 / self.total as f64
        } else {
            100.0
        };
        let remaining = self.total.saturating_sub(done);
        let eta_text = if rate > 0.0 {
            duration_text((remaining as f64 / rate).round() as u64)
        } else {
            "unknown".to_string()
        };
        let ending = if final_line { "\n" } else { "\r" };
        let hits = self.hits.load(Ordering::Relaxed);
        let calculations = self.calculations.load(Ordering::Relaxed);
        let failed = self.failed.load(Ordering::Relaxed);
        let attempted = hits + calculations;
        print!(
            "{percent:6.2}%  {done}/{total} links  {rate:.1} links/s  ETA {eta_text}  cache hits {hits}/{attempted}  failed {failed}{ending}",
            total = self.total,
        );
        let _ = std::io::stdout().flush();
    }
}

fn duration_text(total_seconds: u64) -> String {
    let hours = total_seconds / 3600;
    let minutes = (total_seconds % 3600) / 60;
    let seconds = total_seconds % 60;
    format!("{hours}:{minutes:02}:{seconds:02}")
}
