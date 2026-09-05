//! Throttled console progress, ported from `python/radiohorizon_precompute.py`'s
//! `_Progress` - reports on a wall-clock cadence (at most once per second), never a fixed
//! link-count step, so a huge country-wide run does not spam the console.

use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Instant;

// Smoothing factor for the exponential moving average below - lower means smoother/
// slower to react, higher means noisier/faster to react. 0.25 damps the swings a raw
// last-second rate shows under real parallel load (worker scheduling jitter, a burst of
// cheap cache hits vs. a burst of full DEM/diffraction work) down to something an ETA is
// actually readable from, while still catching a real sustained rate change within a
// handful of seconds.
const RATE_SMOOTHING: f64 = 0.25;

pub struct Progress {
    total: u64,
    done: AtomicU64,
    hits: AtomicU64,
    calculations: AtomicU64,
    failed: AtomicU64,
    started: Instant,
    // (timestamp, done-count, smoothed rate in links/s) as of the last printed report -
    // the smoothed rate is itself an EMA, not just this interval's instantaneous rate.
    last_report: Mutex<(Instant, u64, f64)>,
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
            last_report: Mutex::new((now, 0, 0.0)),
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
            let interval = now.duration_since(last.0).as_secs_f64().max(0.001);
            let instantaneous_rate = (done.saturating_sub(last.1)) as f64 / interval;
            let smoothed_rate = if last.2 <= 0.0 {
                instantaneous_rate
            } else {
                RATE_SMOOTHING * instantaneous_rate + (1.0 - RATE_SMOOTHING) * last.2
            };
            self.print(done, smoothed_rate, false);
            *last = (now, done, smoothed_rate);
        }
    }

    pub fn skip_failed(&self, count: u64) {
        self.done.fetch_add(count, Ordering::Relaxed);
        self.failed.fetch_add(count, Ordering::Relaxed);
    }

    pub fn finish(&self) {
        let elapsed = self.started.elapsed().as_secs_f64().max(0.001);
        let done = self.done.load(Ordering::Relaxed);
        self.print(done, done as f64 / elapsed, true);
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
