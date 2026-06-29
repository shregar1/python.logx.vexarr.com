"""logx — ultra-fast structured logging powered by a Rust core."""

from ._logx import (
    init,
    stdout,
    pretty,
    file,
    http,
    clickhouse,
    otel,
    trace,
    debug,
    info,
    warn,
    error,
    trace_v,
    debug_v,
    info_v,
    warn_v,
    error_v,
    child,
    ChildLogger,
    set_min_level,
    min_level,
    shutdown,
    shutdown_timeout,
    install_sighup,
    dropped,
    pending,
    sink_drops,
    sampled_total,
    set_sample_one_in,
    Sink,
)

__all__ = [
    # Init & sinks
    "init",
    "stdout",
    "pretty",
    "file",
    "http",
    "clickhouse",
    "otel",
    # Logging (kwargs)
    "trace",
    "debug",
    "info",
    "warn",
    "error",
    # Logging (positional)
    "trace_v",
    "debug_v",
    "info_v",
    "warn_v",
    "error_v",
    # Child loggers
    "child",
    "ChildLogger",
    # Dynamic level
    "set_min_level",
    "min_level",
    # Shutdown
    "shutdown",
    "shutdown_timeout",
    # SIGHUP
    "install_sighup",
    # Telemetry
    "dropped",
    "pending",
    "sink_drops",
    "sampled_total",
    "set_sample_one_in",
    # Types
    "Sink",
]

__version__ = "0.1.0"
