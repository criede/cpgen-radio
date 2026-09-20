# Radio Horizon worker

## Goal

`radiohorizon_precompute` is one long-lived worker shared by interactive codeplug
generation and idle background precomputation. Python remains responsible for configuration,
repeater selection, H3 cells, zone geometry, priorities, and deciding which work is useful.
Rust remains responsible for DEM sampling, path-loss calculation, and the durable shared
path-loss cache.

Its only interface is:

```text
radiohorizon_precompute --protocol jsonl
```

## JSON Lines protocol, version 1

stdin contains one JSON object per line. stdout contains only protocol JSON objects, one per
line. Human diagnostics go to stderr. Commands and events carry a `request_id` when they
belong to a request. Callers must ignore unknown event fields so compatible fields can be
added later.

The worker immediately writes:

```json
{"event":"hello","protocol_version":1,"capabilities":["requests","chunked_jobs","streamed_results","durable_cache"]}
```

The caller then configures the process once:

```json
{"command":"configure","protocol_version":1,"algorithm_version":7,"sample_spacing_m":100.0,"effective_earth_radius_factor":1.3333333333333333,"failed_link_retry_after_s":86400.0,"cache_dir":"...","dem_cache_dir":"...","user_agent":"..."}
```

Successful configuration produces `configured`. An unsupported protocol or invalid runtime
configuration produces `request_error`; the process remains available for another command.

A request consists of `begin_request`, one or more `jobs` blocks, and `end_request`:

```json
{"command":"begin_request","request_id":"generation-42","priority":"foreground","total_jobs":20,"total_links":35000,"shared_cells":[{"cell_id":"...","lat":50.0,"lon":11.0}]}
{"command":"jobs","request_id":"generation-42","jobs":[{"job_id":"DB0ABC-2m-10m","label":"DB0ABC 145.600 MHz at 10 m","frequency_mhz":145.6,"repeater_h3_cell":"...","repeater_snapped_lat":50.0,"repeater_snapped_lon":11.0,"repeater_raw_lat":50.0,"repeater_raw_lon":11.0,"repeater_ground_height_mm":400000,"repeater_height_m":20.0,"radio_height_m":10.0}]}
{"command":"end_request","request_id":"generation-42"}
```

`shared_cells` is optional. A job can instead contain its own `cells`. `total_jobs`,
`total_links`, and `priority` are declarations; the worker calculates the authoritative total from the
received jobs when `end_request` arrives.

`begin_request` may carry `"threads": N`: the request's jobs then run on a dedicated pool of
exactly N threads (the GUI's background-worker setting), so a changed setting applies from the next
request on; without it the global pool (all cores) is used. The parallelism is across jobs, which is
why the scheduler sends N jobs per background request.

`begin_request` may also carry `"stream_results": false`: the worker then emits no per-link `result`/
`failed_cell` events (progress and job errors still come; the results are in the durable cache files
either way), for callers that re-read the cache afterwards instead of parsing one event per link.
The cells of one job are computed in parallel as well (nested rayon).

The worker emits:

- `accepted` after `begin_request`;
- `jobs_received` after each block;
- `result` for every path-loss value, with `source` set to `cache` or `calculated`;
- `failed_cell` for a cached or newly calculated per-cell failure, including retry times;
- wall-clock-throttled `progress` plus one final progress event;
- `job_error` when a complete job cannot be processed;
- `request_finished`, with final counters, status, and collected job errors.

Newly calculated `result` and `failed_cell` events are emitted only after the matching
read-merge-write cache operation succeeds. Receiving such an event therefore means the
result is durable. Cache hits can be emitted immediately. Jobs run in parallel, so event
order between jobs is deliberately unspecified. `job_id` is caller-owned; when omitted,
the worker uses the label.

Clean termination uses:

```json
{"command":"shutdown"}
```

The worker emits `shutdown` and exits. EOF also ends the process cleanly.

## State and failure rules

Only one configuration is active. Several request IDs may be assembled at once, but Phase 1
executes one request synchronously when its `end_request` arrives. Duplicate and unknown
request IDs produce `request_error`. Malformed lines do not terminate the worker. Process
failure before an event is safe because the cache writer uses cross-process locking and
atomic replacement; Python may submit missing work again.

The cache remains the source of truth shared with existing Python readers. stdout results
avoid reopening cache files merely to consume the work that this process just completed;
they do not create a second persistence format.

## Delivery phases

1. **Implemented:** versioned JSONL transport, handshake/configuration, chunked request
   submission, streamed results/errors/progress, durable cache writes, and clean shutdown.
2. **Implemented:** a Python process manager starts one worker, validates the handshake,
   correlates events, restarts after failure, and shuts down cleanly.
3. **Implemented:** foreground codeplug and map prewarm use that manager. Durable result and
   failed-cell events update matching retained Python cache objects directly without reading
   the cache files back. Legacy custom jobs without a canonical repeater ground height retain
   the disk-refresh compatibility path.
4. **Implemented:** a bounded scheduler deduplicates identical requests, supports independent
   subscriber cancellation, and always runs foreground work before queued background work.
   Background requests run one job at a time and return to the priority queue between jobs,
   so newly arrived foreground work preempts them at a safe cache-durable boundary.
5. **Implemented:** saving or loading a configuration supersedes the old plan and starts a
   low-priority pass over every configured codeplug. Progress/fingerprint state is persisted
   in the cache, work stays bounded by phase 4's one-job background scheduling, and Cache
   Management shows live status with pause and resume/replan controls.
6. **Implemented:** Cache Management provides a persistent enable/disable switch, separate
   pause/resume controls, and live codeplug/zone progress. Cache invalidation triggers a new
   plan, and a failed plan shows one actionable error dialog with the original exception.
7. **Implemented:** the one-shot file handoff and fallback are removed. GUI/CLI use the same
   persistent path; cancellation, restart, and Python/Rust cache compatibility are covered
   by live protocol checks. Portable and installed packages build the native worker on each
   target platform and smoke-test its protocol during release CI.

Phase 5 must never precompute from stale configuration snapshots. Python regenerates desired
work after a configuration change and cancels or supersedes older background requests.

## One-shot modes: `--plan` and `--evaluate`

Besides the persistent `--protocol jsonl` worker, the binary has two stateless modes for the
zone-reachability pipeline (`python/radiohorizon_precompute.py` `_run_rust_oneshot()`): one JSON
request on stdin, JSONL events out (`started`, one `plan`/`eval` per candidate, `progress`,
`finished`), computed in parallel on `threads` rayon threads.

- `--plan` (`plan.rs`): per candidate the DEM ground height and which support cells need a path
  loss (the two gates of `_plan_candidate_cells()`); Python passes the H3-snapped position and the
  support cells with their heights, so Rust needs no H3.
- `--evaluate` (`evaluate.rs`): per candidate the reachability verdict from the path losses already
  in the `radiohorizon-path-loss` cache (plus the read-only preload cache and fresh failure records):
  coarse cells chunk by chunk, then the fine cells, same rule and counts as
  `_evaluate_candidate_inner()`. A missing path loss is reported as `missing`.

Both fall back to the Python implementation when the binary is missing/too old or fails.

