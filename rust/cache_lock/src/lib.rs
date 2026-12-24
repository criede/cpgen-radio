//! Cross-process filesystem lock shared by cpgen's Rust cache writers.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

use anyhow::{bail, Context, Result};

const POLL_INTERVAL: Duration = Duration::from_millis(50);

/// Filesystem mutex matching Python's `cache_lock.cross_process_file_lock()`.
///
/// The target-derived `<target>.lock` name and exclusive-create behavior must remain
/// identical in both languages. Callers choose their stale and timeout windows because a
/// multi-megabyte network download needs much longer than a small JSON cache-file merge.
pub struct CrossProcessFileLock {
    lock_path: PathBuf,
}

impl CrossProcessFileLock {
    pub fn acquire(
        target_path: &Path,
        stale_after: Duration,
        timeout: Duration,
    ) -> Result<Self> {
        if stale_after.is_zero() || timeout.is_zero() {
            bail!("cache lock intervals must be positive");
        }
        let lock_path = PathBuf::from(format!("{}.lock", target_path.to_string_lossy()));
        // Same as the Python side: the directory may not exist before the first cache write.
        if let Some(parent) = lock_path.parent() {
            fs::create_dir_all(parent)
                .with_context(|| format!("cannot create lock directory {parent:?}"))?;
        }
        let deadline = Instant::now() + timeout;
        loop {
            match fs::OpenOptions::new().write(true).create_new(true).open(&lock_path) {
                Ok(_) => return Ok(Self { lock_path }),
                Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
                    if let Ok(metadata) = fs::metadata(&lock_path) {
                        if let Ok(modified) = metadata.modified() {
                            if SystemTime::now().duration_since(modified).unwrap_or_default()
                                > stale_after
                            {
                                let _ = fs::remove_file(&lock_path);
                                continue;
                            }
                        }
                    }
                    if Instant::now() >= deadline {
                        bail!("timed out waiting for cross-process cache lock {lock_path:?}");
                    }
                    std::thread::sleep(POLL_INTERVAL);
                }
                Err(err) => {
                    return Err(err)
                        .with_context(|| format!("cannot create lock file {lock_path:?}"));
                }
            }
        }
    }
}

impl Drop for CrossProcessFileLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.lock_path);
    }
}
