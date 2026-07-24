# logx (Python)

Ultra-fast structured logging for Python, powered by a Rust core. `logx` is a
direct [PyO3](https://pyo3.rs) binding to
[`logx-core`](https://github.com/shregar1/logx-ru): your log calls
cross into native code, push a record onto a lock-free queue, and return — the
formatting and I/O happen on a background flusher thread that never blocks your
hot path.

The published wheels are **self-contained**. The Rust core is compiled straight
into the extension module, so a plain `pip install` gives you a fully working
logger with **no Rust toolchain, no system libraries, and nothing to fetch at
runtime**. Wheels are built for Linux (glibc + musl, x86_64 + aarch64), macOS
(x86_64 + arm64), and Windows (x64). A single `abi3` wheel works across every
CPython ≥ 3.8.

## Features

- **Rust-core throughput** — the hot path is native; a `logx.info(...)` call is
  roughly 10–50× faster than the stdlib `logging` module and on par with or
  faster than `structlog`.
- **Lock-free, non-blocking queue** — log calls push onto a sharded, lock-free
  ring buffer. A dedicated flusher thread drains it asynchronously, so emitting
  a log never blocks on I/O.
- **Structured JSON** — every record carries a message plus typed key/value
  fields (strings, ints, floats, bools, null, nested objects, and arrays).
- **Multiple sinks** — stdout, pretty (colorized) console, rotating files, HTTP,
  OpenTelemetry (OTLP), and ClickHouse — any combination at once.
- **Child loggers** — bind context fields once (`request_id`, `service`, …) and
  have them attached to every record from that logger.
- **Dynamic level** — raise or lower the minimum level at runtime without
  restarting.
- **Sampling** — emit one in every N records, globally or per level, adjustable
  at runtime.
- **Backpressure strategies** — choose what happens when the queue is full:
  drop newest, drop oldest, block, or spill to disk.
- **Field redaction** — name sensitive fields once and have their values
  replaced with `[REDACTED]` before they ever reach a sink.
- **Rate limiting** — cap emissions per second per unique message key to tame
  noisy log lines.
- **Runtime telemetry** — query dropped records, queue depth, downstream sink
  drops, and sampler counts at any time.
- **Graceful shutdown** — drain the queue on exit, with or without a timeout.
- **SIGHUP support** — reopen file sinks on `SIGHUP` so external rotators like
  `logrotate` work cleanly (Unix).
- **Self-contained wheels** — the Rust core ships inside the wheel; nothing
  external to install.

## Installation

```bash
pip install logx-py     # published as `logx-py` on PyPI (the name `logx` is taken)
```

The import name is just `logx`:

```python
import logx
```

A single `abi3` wheel covers all of CPython ≥ 3.8 on the supported platforms, so
installation pulls a prebuilt binary — no compiler required.

## Quick start

```python
import logx

# Install the global logger once, near program startup.
logx.init(sinks=[logx.stdout()], level="info")

logx.info("server_started", port=8080, env="prod")
logx.warn("slow_query", duration_ms=1532, query="SELECT * FROM users")
logx.error("upstream_failed", status=502, retry=True)

# Nested objects and arrays are preserved as structured JSON.
logx.info("request_handled", user={"id": 123, "plan": "pro"}, tags=["v2", 200])

# Flush the async queue before the process exits.
logx.shutdown()
```

Calls made before `init()` are silently dropped (matching stdlib `logging`
behavior), so it's safe to log from import-time code paths.

## Configuration

### Log levels

Five levels, from most to least verbose:

```
trace · debug · info · warn · error
```

Levels are passed as lowercase strings throughout the API (`"warning"` is
accepted as an alias for `"warn"`). The configured minimum level filters out
anything below it before any work is done.

### Sinks

A sink is a destination for log records. You build sinks with the factory
functions below and pass them to `init(sinks=[...])`. Pass as many as you like —
each record fans out to every sink. Every sink builder accepts an optional
`level_filter=` keyword that restricts that one sink to records at or above a
given level (independent of the global `level`).

#### `logx.stdout(*, level_filter=None)`

Newline-delimited JSON to stdout. The default workhorse for production.

```python
logx.init(sinks=[logx.stdout()])
```

#### `logx.pretty(*, color="auto", level_filter=None)`

Human-readable, colorized console output for local development. `color` is one
of `"auto"` (color when the terminal supports it), `"always"`, or `"never"`.

```python
logx.init(sinks=[logx.pretty(color="auto")])
```

#### `logx.file(path, *, max_bytes=None, keep=3, gzip=False, level_filter=None)`

Append JSON lines to a file. With `max_bytes` set, the file rotates when it
exceeds that size, keeping `keep` rotated files (default 3). Set `gzip=True` to
compress rotated segments.

```python
# Plain append.
logx.file("/var/log/app.jsonl")

# Rotate at 50 MB, keep 5 gzipped backups.
logx.file("/var/log/app.jsonl", max_bytes=50 * 1024 * 1024, keep=5, gzip=True)
```

#### `logx.http(url, *, gzip=False, retries=3, timeout_secs=10, level_filter=None)`

POST batches of records to an HTTP endpoint. `retries` is the max retry count
per batch, `timeout_secs` the per-request timeout, and `gzip=True` compresses
the request body.

```python
logx.http("https://logs.example.com/ingest", gzip=True, retries=5, timeout_secs=15)
```

#### `logx.otel(endpoint, *, service_name="logx", headers=None, gzip=False, retries=3, timeout_secs=10, level_filter=None)`

Export records to an OpenTelemetry (OTLP) collector. `service_name` tags the
stream, `headers` is a dict of extra HTTP headers (handy for auth tokens).

```python
logx.otel(
    "https://otel-collector.example.com:4318",
    service_name="checkout-api",
    headers={"authorization": "Bearer TOKEN"},
    gzip=True,
)
```

#### `logx.clickhouse(server, table, *, user=None, password=None, gzip=False, retries=3, timeout_secs=10, level_filter=None)`

Insert records into a ClickHouse table. Supply `user` and `password` together to
enable authentication.

```python
logx.clickhouse(
    "https://clickhouse.example.com:8123",
    "logs.events",
    user="ingest",
    password="secret",
    gzip=True,
)
```

#### Combining sinks and per-sink level filters

```python
logx.init(
    sinks=[
        logx.pretty(color="auto"),                       # everything, for the console
        logx.file("/var/log/app.jsonl", max_bytes=10_000_000),
        logx.http("https://logs.example.com/ingest",
                  level_filter="warn"),                  # only warn+ over the network
    ],
    level="debug",
)
```

### `init()` options

`init(sinks, *, ...)` installs the process-global logger. The **first** call
wins; later calls are silently ignored.

| Keyword | Default | Description |
| --- | --- | --- |
| `sinks` | *(required)* | List of sink objects from the builders above. |
| `level` | `"info"` | Global minimum level (`trace`/`debug`/`info`/`warn`/`error`). |
| `capacity` | `65536` | Capacity of the in-process queue (number of records). |
| `batch_size` | `1024` | How many records the flusher groups per write. |
| `flush_ms` | `100` | Max time (ms) before a partial batch is flushed. |
| `backpressure` | `"drop"` | What to do when the queue is full (see below). |
| `spill_path` | `None` | Directory for `backpressure="spill"` (required for spill). |
| `sample_one_in` | `1` | Keep one in every N records globally (`1` = keep all). |
| `sample_one_in_levels` | `None` | Per-level sampling overrides, e.g. `{"debug": 100}`. |
| `redact` | `None` | List of field names whose values become `[REDACTED]`. |
| `rate_limit` | `None` | Max emissions per second per unique message key. |
| `caller_info` | `False` | Attach `caller.file` / `caller.line` / `caller.function` (and `caller.class` when available) to each record. |
| `on_flush` | `None` | Callback `fn(count)` invoked after each flush. |
| `on_drop` | `None` | Callback `fn(total)` invoked when records are dropped. |
| `on_sink_error` | `None` | Callback `fn(message)` invoked on a sink error. |

#### Backpressure strategies

`backpressure` accepts one of these string values, controlling behavior when the
queue is full:

- `"drop"` *(default)* — drop the newest record. Producers never block.
- `"drop_early"` — drop the oldest queued record to make room for the new one.
  (Accepts `"drop-early"` / `"dropearly"` too.)
- `"block"` — block the calling thread until space frees up. Lossless, but
  applies backpressure to your application.
- `"spill"` — overflow records to disk under `spill_path`. Requires
  `spill_path=...` to be set.

```python
logx.init(
    sinks=[logx.stdout()],
    backpressure="spill",
    spill_path="/var/spool/logx",
)
```

#### Sampling, redaction, and rate limiting at init

```python
logx.init(
    sinks=[logx.stdout()],
    level="debug",
    sample_one_in=10,                       # keep 1 of every 10 records overall
    sample_one_in_levels={"debug": 100},    # but only 1 of every 100 debug records
    redact=["password", "token", "ssn"],    # scrub these field values
    rate_limit=50,                          # at most 50 emits/sec per message key
)
```

#### Lifecycle callbacks

```python
def on_drop(total):
    print(f"logx dropped {total} records total")

logx.init(sinks=[logx.stdout()], backpressure="drop", on_drop=on_drop)
```

Callbacks run on the flusher thread, so keep them quick and non-blocking.

## Logging

### Structured fields via `**kwargs`

Each level has a function taking a message plus arbitrary keyword fields:

```python
logx.trace("cache_lookup", key="user:42")
logx.debug("query_plan", rows_scanned=10432, used_index=True)
logx.info("payment_captured", amount=49.99, currency="USD", customer_id=8821)
logx.warn("retrying", attempt=2, backoff_ms=250)
logx.error("db_unreachable", host="db-1", err="connection refused")
```

Field values map to JSON types automatically: `str`, `int`, `float`, `bool`,
`None` → null, and nested `dict` / `list` / `tuple` become JSON objects and
arrays. Anything else is stringified.

```python
logx.info(
    "order_created",
    order={"id": 9001, "items": [{"sku": "A1", "qty": 2}], "paid": True},
    coupons=["WELCOME10", "FREESHIP"],
)
```

### The variadic `*_v` forms

Every level also has a `*_v` ("values") variant — `trace_v`, `debug_v`,
`info_v`, `warn_v`, `error_v` — that takes the message followed by alternating
positional `key, value, key, value, …` arguments instead of `**kwargs`:

```python
logx.info_v("payment_captured", "amount", 49.99, "currency", "USD", "customer_id", 8821)
```

This is functionally identical to the keyword form but skips building a kwargs
dict on every call, shaving a little overhead off the hottest log lines. The
positional arguments must come in `(key, value)` pairs — an odd number raises a
`ValueError`.

### Child loggers

`logx.child(**fields)` returns a `ChildLogger` that carries pre-bound fields and
attaches them to every record it emits. Ideal for per-request or per-component
context.

```python
log = logx.child(service="api", region="us-east-1")
log.info("request_started", path="/checkout")
# → fields include service, region, path

# Children nest — bound fields merge from parent to child.
req_log = log.child(request_id="abc123", user_id=42)
req_log.info("handled", status=200)
# → fields include service, region, request_id, user_id, status
```

`ChildLogger` exposes the same five level methods (`trace`, `debug`, `info`,
`warn`, `error`), each taking a message plus `**kwargs`, and a `.child(**fields)`
method for further nesting. Per-call kwargs are merged on top of the bound
fields.

## Dynamic control

### Adjusting the level at runtime

```python
logx.set_min_level("debug")   # start capturing debug logs
print(logx.min_level())       # -> "debug"
logx.set_min_level("warn")    # quiet things back down
```

`min_level()` returns the current minimum level as a string (or `None` if
`init()` hasn't run yet). Changes take effect immediately for subsequent calls.

### Adjusting sampling at runtime

```python
logx.set_sample_one_in(100)   # keep 1 of every 100 records
logx.set_sample_one_in(1)     # back to logging everything
```

`n <= 1` means "log everything". Note that `set_sample_one_in()` resets the
global rate and drops any per-level overrides set via
`init(sample_one_in_levels=...)`; re-apply those separately if you need them.

## Observability

These functions report the logger's internal counters. Each returns `0` before
`init()` is called.

- **`logx.dropped()` → int** — total records lost at the in-process queue
  (under `drop` / `drop_early` backpressure, or `spill` write failures). The
  primary signal that you're producing faster than the flusher can drain.
- **`logx.pending()` → int** — records currently sitting in the queue waiting to
  be flushed. A consistently high value indicates the flusher or a sink is
  falling behind.
- **`logx.sink_drops()` → int** — count of *batches* dropped downstream by sinks
  (e.g. an HTTP sink that exhausted its retries or got a 4xx). One drop here is
  one batch, not one record — distinct from `dropped()`.
- **`logx.sampled_total()` → int** — total records the sampler considered (those
  that passed the level filter). With `sample_one_in=1` (the default) this stays
  `0` because the fast path skips the counter; otherwise the number actually
  emitted is approximately `sampled_total() / sample_one_in`.

```python
import logx

logx.init(sinks=[logx.stdout()], backpressure="drop")
# ... run for a while ...
print(f"pending={logx.pending()} dropped={logx.dropped()} "
      f"sink_drops={logx.sink_drops()} sampled_total={logx.sampled_total()}")
```

## Shutdown

The flusher runs on a background thread, so always drain it before the process
exits or recently emitted records may be lost.

```python
logx.shutdown()                       # block until the queue fully drains
```

To bound how long you wait, use the timeout variant — it returns `True` if the
queue drained in time, `False` if it timed out:

```python
if not logx.shutdown_timeout(5.0):    # wait up to 5 seconds
    print("warning: logx did not flush in time")
```

`shutdown_timeout()` returns `True` immediately if `init()` was never called.

### SIGHUP (Unix)

Install a `SIGHUP` handler so external rotation tools (e.g. `logrotate`) can
signal the process to reopen its file sinks:

```python
logx.install_sighup()   # Unix only; raises RuntimeError elsewhere
```

After a rotator renames the log file and sends `SIGHUP`, the file sink reopens
at the original path.

## Development

The SDK path-depends on the Rust core, so check both repos out as siblings:

```
some-dir/
├── logx-py/     # this repo
└── logx-ru/     # the Rust core
```

Then build the extension and install it into a virtualenv with
[maturin](https://github.com/PyO3/maturin):

```bash
python -m venv .venv && . .venv/bin/activate
pip install maturin pytest
maturin develop --release     # compiles the Rust ext + installs into the venv

# Smoke check (single end-to-end record flow)
python tests/smoke.py

# Full test suite — each scenario runs in its own subprocess because
# `logx.init()` is process-global ("first call wins").
pytest
```

## Troubleshooting

- **`ImportError` on install or import** — the most likely cause is that no
  prebuilt wheel matched your platform, so `pip` fell back to a source build (or
  installed nothing usable). Confirm you're on a supported platform (Linux
  glibc/musl x86_64/aarch64, macOS x86_64/arm64, Windows x64) and CPython ≥ 3.8,
  and that your `pip` is new enough to understand `abi3` wheel tags
  (`pip install --upgrade pip`).
- **Building from sdist fails** — a source build needs the Rust core checked out
  as a sibling repo (see *Development*) plus a Rust toolchain. The published
  binary wheels avoid this entirely; prefer them whenever a wheel exists for your
  platform.
- **abi3 note** — `logx` ships a single `abi3` wheel per platform that targets
  the stable Python ABI, so one wheel works across all CPython ≥ 3.8 releases.
  You do not need a separate wheel per minor Python version.

## License

MIT OR Apache-2.0
