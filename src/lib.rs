//! PyO3 bindings for logx-core.
//!
//! Exposed as the `_logx` extension module that the pure-Python `logx`
//! package re-exports.
//!
//! Hot path per Python call (`logx.info("msg", k=v)`):
//!   1. Python → Rust transition (~100-200 ns PyO3 overhead)
//!   2. kwargs → Vec<Field>: one alloc + N value extracts
//!   3. logx_core::Logger::log → lock-free push into the sharded queue
//!
//! Compared to Python's stdlib `logging` (~5-10 µs per call) this is a
//! 10-50x speedup. Compared to `structlog` (similar latency) likewise.

use std::borrow::Cow;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString, PyTuple};

use logx_core::{
    Backpressure, ClickHouseSink, ColorMode, Config, FileSink, HttpSink, Level, LevelFilter, Logger,
    OtelSink, PrettySink, SinkError, StdoutSink, Value,
};

// ---------------------------------------------------------------------------
// Sink specs (Python-side description that Rust turns into real sinks)
// ---------------------------------------------------------------------------

#[pyclass(name = "Sink", module = "logx._logx", frozen)]
#[derive(Clone)]
struct PySink(SinkSpec);

#[derive(Clone)]
enum SinkSpec {
    Stdout {
        level_filter: Option<String>,
    },
    Pretty {
        color: String,
        level_filter: Option<String>,
    },
    File {
        path: PathBuf,
        max_bytes: Option<u64>,
        keep: usize,
        gzip: bool,
        level_filter: Option<String>,
    },
    Http {
        url: String,
        gzip: bool,
        retries: u32,
        timeout_secs: u64,
        level_filter: Option<String>,
    },
    ClickHouse {
        server: String,
        table: String,
        user: Option<String>,
        password: Option<String>,
        gzip: bool,
        retries: u32,
        timeout_secs: u64,
        level_filter: Option<String>,
    },
    Otel {
        endpoint: String,
        service_name: String,
        headers: Vec<(String, String)>,
        gzip: bool,
        retries: u32,
        timeout_secs: u64,
        level_filter: Option<String>,
    },
}

#[pyfunction]
#[pyo3(signature = (*, level_filter = None))]
fn stdout(level_filter: Option<&str>) -> PySink {
    PySink(SinkSpec::Stdout {
        level_filter: level_filter.map(str::to_string),
    })
}

#[pyfunction]
#[pyo3(signature = (*, color = "auto", level_filter = None))]
fn pretty(color: &str, level_filter: Option<&str>) -> PyResult<PySink> {
    let color = match color {
        "auto" => "auto".to_string(),
        "always" => "always".to_string(),
        "never" => "never".to_string(),
        other => {
            return Err(PyValueError::new_err(format!(
                "unknown color mode \"{other}\" (expected \"auto\", \"always\", or \"never\")"
            )));
        }
    };
    Ok(PySink(SinkSpec::Pretty {
        color,
        level_filter: level_filter.map(str::to_string),
    }))
}

#[pyfunction]
#[pyo3(signature = (path, *, max_bytes = None, keep = 3, gzip = false, level_filter = None))]
fn file(
    path: &str,
    max_bytes: Option<u64>,
    keep: usize,
    gzip: bool,
    level_filter: Option<&str>,
) -> PySink {
    PySink(SinkSpec::File {
        path: PathBuf::from(path),
        max_bytes,
        keep,
        gzip,
        level_filter: level_filter.map(str::to_string),
    })
}

#[pyfunction]
#[pyo3(signature = (url, *, gzip = false, retries = 3, timeout_secs = 10, level_filter = None))]
fn http(
    url: &str,
    gzip: bool,
    retries: u32,
    timeout_secs: u64,
    level_filter: Option<&str>,
) -> PySink {
    PySink(SinkSpec::Http {
        url: url.to_string(),
        gzip,
        retries,
        timeout_secs,
        level_filter: level_filter.map(str::to_string),
    })
}

#[pyfunction]
#[pyo3(signature = (
    server,
    table,
    *,
    user = None,
    password = None,
    gzip = false,
    retries = 3,
    timeout_secs = 10,
    level_filter = None,
))]
#[allow(clippy::too_many_arguments)]
fn clickhouse(
    server: &str,
    table: &str,
    user: Option<&str>,
    password: Option<&str>,
    gzip: bool,
    retries: u32,
    timeout_secs: u64,
    level_filter: Option<&str>,
) -> PySink {
    PySink(SinkSpec::ClickHouse {
        server: server.to_string(),
        table: table.to_string(),
        user: user.map(str::to_string),
        password: password.map(str::to_string),
        gzip,
        retries,
        timeout_secs,
        level_filter: level_filter.map(str::to_string),
    })
}

#[pyfunction]
#[pyo3(signature = (
    endpoint,
    *,
    service_name = "logx",
    headers = None,
    gzip = false,
    retries = 3,
    timeout_secs = 10,
    level_filter = None,
))]
fn otel(
    endpoint: &str,
    service_name: &str,
    headers: Option<&Bound<'_, PyDict>>,
    gzip: bool,
    retries: u32,
    timeout_secs: u64,
    level_filter: Option<&str>,
) -> PyResult<PySink> {
    let mut h = Vec::new();
    if let Some(d) = headers {
        for (k, v) in d.iter() {
            h.push((k.extract::<String>()?, v.extract::<String>()?));
        }
    }
    Ok(PySink(SinkSpec::Otel {
        endpoint: endpoint.to_string(),
        service_name: service_name.to_string(),
        headers: h,
        gzip,
        retries,
        timeout_secs,
        level_filter: level_filter.map(str::to_string),
    }))
}

// ---------------------------------------------------------------------------
// Global logger plumbing
// ---------------------------------------------------------------------------

use std::sync::OnceLock;

static PY_LOGGER: OnceLock<Arc<Logger>> = OnceLock::new();

fn parse_level(s: &str) -> PyResult<Level> {
    match s.to_ascii_lowercase().as_str() {
        "trace" => Ok(Level::Trace),
        "debug" => Ok(Level::Debug),
        "info" => Ok(Level::Info),
        "warn" | "warning" => Ok(Level::Warn),
        "error" => Ok(Level::Error),
        other => Err(PyValueError::new_err(format!(
            "unknown level: {other:?} (expected trace/debug/info/warn/error)"
        ))),
    }
}

fn level_to_str(level: Level) -> &'static str {
    match level {
        Level::Trace => "trace",
        Level::Debug => "debug",
        Level::Info => "info",
        Level::Warn => "warn",
        Level::Error => "error",
    }
}

fn parse_backpressure(s: &str, spill_path: Option<&str>) -> PyResult<Backpressure> {
    match s.to_ascii_lowercase().as_str() {
        "drop" => Ok(Backpressure::Drop),
        "drop_early" | "drop-early" | "dropearly" => Ok(Backpressure::DropEarly),
        "block" => Ok(Backpressure::Block),
        "spill" => {
            let p = spill_path.ok_or_else(|| {
                PyValueError::new_err("backpressure='spill' requires `spill_path=...`")
            })?;
            Ok(Backpressure::SpillToDisk(PathBuf::from(p)))
        }
        other => Err(PyValueError::new_err(format!(
            "unknown backpressure: {other:?} (expected drop/drop_early/block/spill)"
        ))),
    }
}

/// Helper: wraps a concrete sink with a LevelFilter if `level_filter` is set.
macro_rules! maybe_filter {
    ($cfg:expr, $sink:expr, $level_filter:expr) => {
        if let Some(ref lf) = $level_filter {
            let lvl = parse_level(lf)?;
            $cfg.sink(LevelFilter::new(lvl, $sink))
        } else {
            $cfg.sink($sink)
        }
    };
}

/// Install the global logger. Subsequent calls are no-ops (the first config wins).
#[pyfunction]
#[pyo3(signature = (
    sinks,
    *,
    level = "info",
    capacity = 65_536,
    batch_size = 1024,
    flush_ms = 100,
    backpressure = "drop",
    spill_path = None,
    sample_one_in = 1,
    sample_one_in_levels = None,
    redact = None,
    rate_limit = None,
    caller_info = false,
    on_flush = None,
    on_drop = None,
    on_sink_error = None,
))]
#[allow(clippy::too_many_arguments)]
fn init(
    _py: Python<'_>,
    sinks: Vec<PySink>,
    level: &str,
    capacity: usize,
    batch_size: usize,
    flush_ms: u64,
    backpressure: &str,
    spill_path: Option<&str>,
    sample_one_in: u32,
    sample_one_in_levels: Option<&Bound<'_, PyDict>>,
    redact: Option<Vec<String>>,
    rate_limit: Option<u32>,
    caller_info: bool,
    on_flush: Option<PyObject>,
    on_drop: Option<PyObject>,
    on_sink_error: Option<PyObject>,
) -> PyResult<()> {
    let lvl = parse_level(level)?;
    let bp = parse_backpressure(backpressure, spill_path)?;

    let mut cfg = Config::new()
        .min_level(lvl)
        .capacity(capacity)
        .batch_size(batch_size)
        .flush_interval(Duration::from_millis(flush_ms))
        .backpressure(bp)
        .sample_one_in(sample_one_in)
        .caller_info(caller_info);

    if let Some(per_level) = sample_one_in_levels {
        for (k, v) in per_level.iter() {
            let level_name = k.extract::<String>()?;
            let n = v.extract::<u32>()?;
            cfg = cfg.sample_one_in_for(parse_level(&level_name)?, n);
        }
    }

    // Redaction: list of field names to replace with "[REDACTED]".
    if let Some(fields) = redact {
        cfg = cfg.redact(fields);
    }

    // Rate limiting: max emissions per second per unique message key.
    if let Some(max_per_sec) = rate_limit {
        cfg = cfg.rate_limit(max_per_sec);
    }

    // Hooks: wrap Python callables so they're safe to call from the flusher thread.
    if let Some(cb) = on_flush {
        let cb = Arc::new(cb);
        cfg = cfg.on_flush(move |count| {
            Python::with_gil(|py| {
                let _ = cb.call1(py, (count,));
            });
        });
    }

    if let Some(cb) = on_drop {
        let cb = Arc::new(cb);
        cfg = cfg.on_drop(move |total| {
            Python::with_gil(|py| {
                let _ = cb.call1(py, (total,));
            });
        });
    }

    if let Some(cb) = on_sink_error {
        let cb = Arc::new(cb);
        cfg = cfg.on_sink_error(move |err: &SinkError| {
            Python::with_gil(|py| {
                let msg = err.to_string();
                let _ = cb.call1(py, (msg,));
            });
        });
    }

    for s in sinks {
        cfg = match s.0 {
            SinkSpec::Stdout { level_filter } => {
                let sink = StdoutSink::new();
                maybe_filter!(cfg, sink, level_filter)
            }
            SinkSpec::Pretty { color, level_filter } => {
                let mode = match color.as_str() {
                    "auto" => ColorMode::Auto,
                    "always" => ColorMode::Always,
                    "never" => ColorMode::Never,
                    other => {
                        return Err(PyValueError::new_err(format!(
                            "unknown color mode \"{other}\" (expected \"auto\", \"always\", or \"never\")"
                        )));
                    }
                };
                let sink = PrettySink::with_color(mode);
                maybe_filter!(cfg, sink, level_filter)
            }
            SinkSpec::File {
                path,
                max_bytes,
                keep,
                gzip,
                level_filter,
            } => {
                let base = match max_bytes {
                    Some(mb) => FileSink::with_rotation(&path, mb, keep),
                    None => FileSink::new(&path),
                }
                .map_err(|e| PyRuntimeError::new_err(format!("open {path:?}: {e}")))?;
                // `gzip=True` matches the README contract: rotated backups get
                // gzipped in place (`base.1` → `base.1.gz`), the active file
                // stays plain NDJSON so live tailing during incidents stays fast.
                // `with_async_compression` is a no-op when no rotation is
                // configured, so it's safe to call unconditionally.
                let sink = if gzip {
                    base.with_async_compression()
                } else {
                    base
                };
                maybe_filter!(cfg, sink, level_filter)
            }
            SinkSpec::Http {
                url,
                gzip,
                retries,
                timeout_secs,
                level_filter,
            } => {
                let mut h = HttpSink::new(url)
                    .max_retries(retries)
                    .timeout(Duration::from_secs(timeout_secs));
                if gzip {
                    h = h.gzip();
                }
                maybe_filter!(cfg, h, level_filter)
            }
            SinkSpec::ClickHouse {
                server,
                table,
                user,
                password,
                gzip,
                retries,
                timeout_secs,
                level_filter,
            } => {
                let mut ch = ClickHouseSink::new(server, table)
                    .max_retries(retries)
                    .timeout(Duration::from_secs(timeout_secs));
                if let (Some(u), Some(p)) = (user.as_deref(), password.as_deref()) {
                    ch = ch.auth(u, p);
                }
                if gzip {
                    ch = ch.gzip();
                }
                maybe_filter!(cfg, ch, level_filter)
            }
            SinkSpec::Otel {
                endpoint,
                service_name,
                headers,
                gzip,
                retries,
                timeout_secs,
                level_filter,
            } => {
                let mut o = OtelSink::new(endpoint)
                    .service_name(service_name)
                    .max_retries(retries)
                    .timeout(Duration::from_secs(timeout_secs));
                for (k, v) in headers {
                    o = o.header(k, v);
                }
                if gzip {
                    o = o.gzip();
                }
                maybe_filter!(cfg, o, level_filter)
            }
        };
    }

    let logger = Arc::new(Logger::new(cfg));
    // First init wins. Silently ignored on subsequent calls.
    let _ = PY_LOGGER.set(logger);
    Ok(())
}

#[inline]
fn logger_ref() -> Option<&'static Arc<Logger>> {
    PY_LOGGER.get()
}

/// Convert a Python value into a logx-core `Value`. Recurses into dicts/lists
/// for nested JSON objects + arrays. Falls back to `str()` for unknown types.
fn py_to_value(obj: &Bound<'_, PyAny>) -> PyResult<Value> {
    if obj.is_none() {
        return Ok(Value::Null);
    }
    // bool before int — in Python bool is a subclass of int, but we want true/false.
    if let Ok(b) = obj.extract::<bool>() {
        return Ok(Value::Bool(b));
    }
    if let Ok(i) = obj.extract::<i64>() {
        return Ok(Value::Int(i));
    }
    if let Ok(f) = obj.extract::<f64>() {
        return Ok(Value::Float(f));
    }
    if let Ok(s) = obj.downcast::<PyString>() {
        // `to_string_lossy` works under abi3; `to_str` does not.
        return Ok(Value::String(s.to_string_lossy().into_owned().into_boxed_str()));
    }
    // Nested: dict → Object (insertion-order preserved).
    if let Ok(d) = obj.downcast::<PyDict>() {
        let mut entries: Vec<(Box<str>, Value)> = Vec::with_capacity(d.len());
        for (k, v) in d.iter() {
            let key = k.extract::<String>()?.into_boxed_str();
            entries.push((key, py_to_value(&v)?));
        }
        return Ok(Value::Object(Box::new(entries)));
    }
    // Nested: list / tuple → Array.
    if let Ok(l) = obj.downcast::<PyList>() {
        let mut elems = Vec::with_capacity(l.len());
        for item in l.iter() {
            elems.push(py_to_value(&item)?);
        }
        return Ok(Value::Array(Box::new(elems)));
    }
    if let Ok(t) = obj.downcast::<PyTuple>() {
        let mut elems = Vec::with_capacity(t.len());
        for i in 0..t.len() {
            elems.push(py_to_value(&t.get_item(i)?)?);
        }
        return Ok(Value::Array(Box::new(elems)));
    }
    // Fallback: stringify.
    let s = obj.str()?.to_string_lossy().into_owned();
    Ok(Value::String(s.into_boxed_str()))
}

fn should_skip_caller_frame(filename: &str, function: &str) -> bool {
    if function == "<module>" {
        return false;
    }
    filename.contains("/logx/")
        || filename.contains("\\logx\\")
        || filename.ends_with("/utilities/logger.py")
        || filename.ends_with("\\utilities\\logger.py")
        || filename.ends_with("/abstractions/logger.py")
        || filename.ends_with("\\abstractions\\logger.py")
        || filename.contains("/logx-py/")
        || filename.contains("\\logx-py\\")
}

fn append_python_caller_info(
    py: Python<'_>,
    logger: &Logger,
    fields: &mut Vec<(Cow<'static, str>, Value)>,
) -> PyResult<()> {
    if !logger.caller_info() {
        return Ok(());
    }

    let inspect = py.import_bound("inspect")?;
    let stack = inspect.call_method0("stack")?;
    let stack_len = stack.len()?;

    for i in 0..stack_len {
        let frame_info = stack.get_item(i)?;
        let filename: String = frame_info.getattr("filename")?.extract()?;
        let function: String = frame_info.getattr("function")?.extract()?;
        if should_skip_caller_frame(&filename, &function) {
            continue;
        }

        let lineno: i64 = frame_info.getattr("lineno")?.extract()?;
        fields.push((
            Cow::Borrowed("caller.file"),
            Value::String(filename.into_boxed_str()),
        ));
        fields.push((Cow::Borrowed("caller.line"), Value::Int(lineno)));
        fields.push((
            Cow::Borrowed("caller.function"),
            Value::String(function.into_boxed_str()),
        ));

        let frame = frame_info.getattr("frame")?;
        let locals = frame.getattr("f_locals")?;
        if let Ok(self_obj) = locals.get_item("self") {
            if !self_obj.is_none() {
                let class_name: String = self_obj.getattr("__class__")?.getattr("__name__")?.extract()?;
                fields.push((
                    Cow::Borrowed("caller.class"),
                    Value::String(class_name.into_boxed_str()),
                ));
            }
        }
        break;
    }

    Ok(())
}

fn extract_fields(kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<Vec<(Cow<'static, str>, Value)>> {
    let mut fields = Vec::with_capacity(kwargs.map(|d| d.len()).unwrap_or(0));
    if let Some(d) = kwargs {
        for (k, v) in d.iter() {
            let key = k.extract::<String>()?;
            let value = py_to_value(&v)?;
            fields.push((Cow::Owned(key), value));
        }
    }
    Ok(fields)
}

fn emit(py: Python<'_>, level: Level, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    let Some(logger) = logger_ref() else {
        // Quietly drop until `init()` is called. Matches stdlib `logging` behavior.
        return Ok(());
    };
    if !logger.enabled(level) {
        return Ok(());
    }
    // DropEarly: skip the expensive Python→Rust field conversion when the
    // shard is already full. This is the SDK equivalent of the Rust
    // macro's `!__logger.should_skip()` pre-check.
    if logger.should_skip() {
        return Ok(());
    }
    let mut fields = extract_fields(kwargs)?;
    append_python_caller_info(py, logger, &mut fields)?;
    // `message` is borrowed from Python — copy into an owned string so the
    // Record can outlive the GIL release.
    logger.log(level, message.to_string(), fields.into());
    Ok(())
}

// ---------------------------------------------------------------------------
// Per-level entry points
// ---------------------------------------------------------------------------

#[pyfunction]
#[pyo3(signature = (message, **kwargs))]
fn trace(py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    emit(py, Level::Trace, message, kwargs)
}

#[pyfunction]
#[pyo3(signature = (message, **kwargs))]
fn debug(py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    emit(py, Level::Debug, message, kwargs)
}

#[pyfunction]
#[pyo3(signature = (message, **kwargs))]
fn info(py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    emit(py, Level::Info, message, kwargs)
}

#[pyfunction]
#[pyo3(signature = (message, **kwargs))]
fn warn(py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    emit(py, Level::Warn, message, kwargs)
}

#[pyfunction]
#[pyo3(signature = (message, **kwargs))]
fn error(py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
    emit(py, Level::Error, message, kwargs)
}

// ---------------------------------------------------------------------------
// V5: positional *args variants (mirror Node's `infoV` etc.).
//
// `logx.info_v("msg", "k1", v1, "k2", v2)` skips the **kwargs PyDict
// construction that the standard form pays for every call.
// ---------------------------------------------------------------------------

fn emit_v<'py>(
    py: Python<'py>,
    level: Level,
    message: &str,
    args: &Bound<'py, pyo3::types::PyTuple>,
) -> PyResult<()> {
    let Some(logger) = logger_ref() else {
        return Ok(());
    };
    if !logger.enabled(level) {
        return Ok(());
    }
    if logger.should_skip() {
        return Ok(());
    }
    let len = args.len();
    if len % 2 != 0 {
        return Err(PyValueError::new_err(
            "args must come in (key, value) pairs after the message",
        ));
    }
    let mut fields = Vec::with_capacity(len / 2);
    let mut i = 0;
    while i < len {
        let key_obj = args.get_item(i)?;
        let val_obj = args.get_item(i + 1)?;
        let key = key_obj.extract::<String>()?;
        let value = py_to_value(&val_obj)?;
        fields.push((Cow::Owned(key), value));
        i += 2;
    }
    append_python_caller_info(py, logger, &mut fields)?;
    logger.log(level, message.to_string(), fields.into());
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (message, *args))]
fn trace_v(py: Python<'_>, message: &str, args: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
    emit_v(py, Level::Trace, message, args)
}

#[pyfunction]
#[pyo3(signature = (message, *args))]
fn debug_v(py: Python<'_>, message: &str, args: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
    emit_v(py, Level::Debug, message, args)
}

#[pyfunction]
#[pyo3(signature = (message, *args))]
fn info_v(py: Python<'_>, message: &str, args: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
    emit_v(py, Level::Info, message, args)
}

#[pyfunction]
#[pyo3(signature = (message, *args))]
fn warn_v(py: Python<'_>, message: &str, args: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
    emit_v(py, Level::Warn, message, args)
}

#[pyfunction]
#[pyo3(signature = (message, *args))]
fn error_v(py: Python<'_>, message: &str, args: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
    emit_v(py, Level::Error, message, args)
}

// ---------------------------------------------------------------------------
// Child loggers — pre-bound fields carried across log calls
// ---------------------------------------------------------------------------

#[pyclass(name = "ChildLogger", module = "logx._logx", frozen)]
struct PyChildLogger {
    /// We store the bound fields and re-create the Rust ChildLogger on each
    /// log call. This avoids lifetime issues (ChildLogger borrows Logger).
    bound_fields: Vec<(Cow<'static, str>, Value)>,
}

#[pymethods]
impl PyChildLogger {
    /// Create a further-nested child, merging parent and new bound fields.
    #[pyo3(signature = (**kwargs))]
    fn child(&self, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<PyChildLogger> {
        let mut merged = self.bound_fields.clone();
        if let Some(d) = kwargs {
            for (k, v) in d.iter() {
                let key = k.extract::<String>()?;
                let value = py_to_value(&v)?;
                merged.push((Cow::Owned(key), value));
            }
        }
        Ok(PyChildLogger {
            bound_fields: merged,
        })
    }

    #[pyo3(signature = (message, **kwargs))]
    fn trace(&self, py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        self.emit(py, Level::Trace, message, kwargs)
    }

    #[pyo3(signature = (message, **kwargs))]
    fn debug(&self, py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        self.emit(py, Level::Debug, message, kwargs)
    }

    #[pyo3(signature = (message, **kwargs))]
    fn info(&self, py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        self.emit(py, Level::Info, message, kwargs)
    }

    #[pyo3(signature = (message, **kwargs))]
    fn warn(&self, py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        self.emit(py, Level::Warn, message, kwargs)
    }

    #[pyo3(signature = (message, **kwargs))]
    fn error(&self, py: Python<'_>, message: &str, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        self.emit(py, Level::Error, message, kwargs)
    }
}

impl PyChildLogger {
    fn emit(
        &self,
        py: Python<'_>,
        level: Level,
        message: &str,
        kwargs: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<()> {
        let Some(logger) = logger_ref() else {
            return Ok(());
        };
        if !logger.enabled(level) {
            return Ok(());
        }
        if logger.should_skip() {
            return Ok(());
        }
        // Build the child on the fly — cheap since it's just an Arc clone.
        let child = logger.child(self.bound_fields.clone().into());
        let mut fields = extract_fields(kwargs)?;
        append_python_caller_info(py, logger, &mut fields)?;
        child.log(level, message.to_string(), fields.into());
        Ok(())
    }
}

/// Create a child logger with pre-bound fields.
///
/// Usage:
///     child = logx.child(request_id="abc", user_id=42)
///     child.info("handled", status=200)
///     # → {"msg":"handled","request_id":"abc","user_id":42,"status":200,...}
#[pyfunction]
#[pyo3(signature = (**kwargs))]
fn child(kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<PyChildLogger> {
    let mut bound_fields = Vec::new();
    if let Some(d) = kwargs {
        for (k, v) in d.iter() {
            let key = k.extract::<String>()?;
            let value = py_to_value(&v)?;
            bound_fields.push((Cow::Owned(key), value));
        }
    }
    Ok(PyChildLogger { bound_fields })
}

// ---------------------------------------------------------------------------
// Dynamic level control
// ---------------------------------------------------------------------------

/// Change the global logger's minimum level at runtime.
/// Takes effect immediately for subsequent log calls.
#[pyfunction]
fn set_min_level(level: &str) -> PyResult<()> {
    let lvl = parse_level(level)?;
    if let Some(l) = logger_ref() {
        l.set_min_level(lvl);
    }
    Ok(())
}

/// Return the current minimum log level as a string.
#[pyfunction]
fn min_level() -> Option<&'static str> {
    logger_ref().map(|l| level_to_str(l.min_level()))
}

// ---------------------------------------------------------------------------
// Shutdown
// ---------------------------------------------------------------------------

/// Block until the flusher has drained the queue.
///
/// Wraps `Logger::shutdown_timeout(30s)` so callers don't have to think
/// about timing: a healthy logger drains well within the 30s ceiling. If
/// the queue genuinely won't drain in time (sinks stuck on I/O, etc.) we
/// silently give up rather than hang the interpreter forever — the records
/// that were still pending are exactly the ones `pending()` reports.
#[pyfunction]
fn shutdown() {
    if let Some(l) = logger_ref() {
        let _ = l.shutdown_timeout(Duration::from_secs(30));
    }
}

/// Shut down the logger with a timeout (in seconds). Returns True if the
/// flusher drained in time, False if it timed out.
#[pyfunction]
fn shutdown_timeout(timeout_secs: f64) -> PyResult<bool> {
    let Some(l) = logger_ref() else {
        return Ok(true);
    };
    let timeout = Duration::from_secs_f64(timeout_secs);
    match l.shutdown_timeout(timeout) {
        Ok(()) => Ok(true),
        Err(_) => Ok(false),
    }
}

// ---------------------------------------------------------------------------
// SIGHUP (Unix only)
// ---------------------------------------------------------------------------

/// Install a SIGHUP handler so external log rotation tools (logrotate, etc.)
/// can signal the process to reopen file sinks. Unix only.
#[pyfunction]
fn install_sighup() -> PyResult<()> {
    #[cfg(unix)]
    {
        logx_core::sighup::install();
        Ok(())
    }
    #[cfg(not(unix))]
    Err(PyRuntimeError::new_err(
        "install_sighup() is only available on Unix systems",
    ))
}

// ---------------------------------------------------------------------------
// Telemetry
// ---------------------------------------------------------------------------

#[pyfunction]
fn dropped() -> u64 {
    logger_ref().map(|l| l.dropped()).unwrap_or(0)
}

#[pyfunction]
fn pending() -> usize {
    logger_ref().map(|l| l.pending()).unwrap_or(0)
}

/// Aggregate count of *batches* dropped by sinks downstream (HTTP sinks
/// that exhausted retries or got a 4xx). One drop = one batch, not one
/// record. Distinct from `dropped()` which counts records lost at the
/// in-process queue.
#[pyfunction]
fn sink_drops() -> u64 {
    logger_ref().map(|l| l.sink_drops()).unwrap_or(0)
}

/// Total records the sampler has considered (those that passed the level
/// filter). With `sample_one_in=1` (default) this stays 0 because the
/// `Always` fast path skips the counter. Otherwise the number actually
/// emitted is ~`sampled_total / sample_one_in`.
#[pyfunction]
fn sampled_total() -> u64 {
    logger_ref().map(|l| l.sampled_total()).unwrap_or(0)
}

/// Reconfigure the global sampling rate at runtime. `n <= 1` means
/// "log everything". Drops any per-level overrides that were set via
/// `init(sample_one_in_levels=...)`; re-apply with separate calls if needed.
#[pyfunction]
fn set_sample_one_in(n: u32) {
    if let Some(l) = logger_ref() {
        l.set_sample_one_in(n);
    }
}

// ---------------------------------------------------------------------------
// Module
// ---------------------------------------------------------------------------

#[pymodule]
fn _logx(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // Sink factories
    m.add_function(wrap_pyfunction!(stdout, m)?)?;
    m.add_function(wrap_pyfunction!(pretty, m)?)?;
    m.add_function(wrap_pyfunction!(file, m)?)?;
    m.add_function(wrap_pyfunction!(http, m)?)?;
    m.add_function(wrap_pyfunction!(clickhouse, m)?)?;
    m.add_function(wrap_pyfunction!(otel, m)?)?;

    // Init
    m.add_function(wrap_pyfunction!(init, m)?)?;

    // Per-level logging (kwargs)
    m.add_function(wrap_pyfunction!(trace, m)?)?;
    m.add_function(wrap_pyfunction!(debug, m)?)?;
    m.add_function(wrap_pyfunction!(info, m)?)?;
    m.add_function(wrap_pyfunction!(warn, m)?)?;
    m.add_function(wrap_pyfunction!(error, m)?)?;

    // Per-level logging (positional)
    m.add_function(wrap_pyfunction!(trace_v, m)?)?;
    m.add_function(wrap_pyfunction!(debug_v, m)?)?;
    m.add_function(wrap_pyfunction!(info_v, m)?)?;
    m.add_function(wrap_pyfunction!(warn_v, m)?)?;
    m.add_function(wrap_pyfunction!(error_v, m)?)?;

    // Child loggers
    m.add_function(wrap_pyfunction!(child, m)?)?;
    m.add_class::<PyChildLogger>()?;

    // Dynamic level
    m.add_function(wrap_pyfunction!(set_min_level, m)?)?;
    m.add_function(wrap_pyfunction!(min_level, m)?)?;

    // Shutdown
    m.add_function(wrap_pyfunction!(shutdown, m)?)?;
    m.add_function(wrap_pyfunction!(shutdown_timeout, m)?)?;

    // SIGHUP
    m.add_function(wrap_pyfunction!(install_sighup, m)?)?;

    // Telemetry
    m.add_function(wrap_pyfunction!(dropped, m)?)?;
    m.add_function(wrap_pyfunction!(pending, m)?)?;
    m.add_function(wrap_pyfunction!(sink_drops, m)?)?;
    m.add_function(wrap_pyfunction!(sampled_total, m)?)?;
    m.add_function(wrap_pyfunction!(set_sample_one_in, m)?)?;

    // Classes
    m.add_class::<PySink>()?;

    Ok(())
}
