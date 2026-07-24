"""logx — ultra-fast structured logging powered by a Rust core."""

try:
    # Single source of truth lives in pyproject.toml's [project] version.
    # Read it from installed package metadata so `pip install`-ed wheels
    # and editable installs agree without duplicating the string.
    from importlib.metadata import version as _pkg_version
    __version__ = _pkg_version("logx-py")
except Exception:
    # Fallback when running from a bare source checkout with no installed
    # metadata (e.g. tests driven by PYTHONPATH=python).
    __version__ = "0.1.0"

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
    # Meta
    "__version__",
]
