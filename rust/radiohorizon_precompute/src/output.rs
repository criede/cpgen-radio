use std::io::Write;
use std::sync::Mutex;

use serde::Serialize;

// Rayon jobs report concurrently. One lock keeps every stdout record one complete JSONL
// line, which is part of the protocol rather than merely cosmetic console output.
static STDOUT_LOCK: Mutex<()> = Mutex::new(());

pub fn json<T: Serialize>(value: &T) {
    let _guard = STDOUT_LOCK.lock().unwrap();
    println!("{}", serde_json::to_string(value).expect("protocol event must serialize"));
    let _ = std::io::stdout().flush();
}
