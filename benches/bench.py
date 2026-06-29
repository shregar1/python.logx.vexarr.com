"""Bench logx vs stdlib logging (and structlog if available).

All loggers write to a sink that drops the line so we measure caller-thread
cost only. logx writes to /dev/null via its file sink; stdlib/structlog use
NullHandler.

Run:
    python crates/logx-py/benches/bench.py
"""

from __future__ import annotations

import gc
import io
import logging
import statistics
import time
from typing import Callable

import logx


N = 200_000
WARMUP = 20_000


def bench(name: str, fn: Callable[[], None]) -> float:
    """Run `fn` N times in a tight loop, return ns/call median over several runs."""
    # Warmup
    for _ in range(WARMUP):
        fn()
    gc.collect()
    gc.disable()
    try:
        runs = []
        for _ in range(5):
            t0 = time.perf_counter_ns()
            for _ in range(N):
                fn()
            elapsed = time.perf_counter_ns() - t0
            runs.append(elapsed / N)
        median = statistics.median(runs)
        print(
            f"  {name:30s}  {median:>8.0f} ns/call   "
            f"{1e9 / median:>10,.0f} ops/sec"
        )
        return median
    finally:
        gc.enable()


def main() -> None:
    print(f"Each bench: {N:,} iterations × 5 runs, median reported.\n")

    # ----- logx -----
    logx.init(
        sinks=[logx.file("/dev/null")],
        level="info",
        capacity=1 << 20,
        batch_size=4096,
    )

    def logx_call() -> None:
        logx.info("bench_event", user_id=42, ok=True, amt=3.14, k="v", i=7)

    logx_ns = bench("logx kwargs form", logx_call)

    # V5: positional *args — skips the **kwargs PyDict construction.
    def logx_v_call() -> None:
        logx.info_v(
            "bench_event",
            "user_id", 42,
            "ok", True,
            "amt", 3.14,
            "k", "v",
            "i", 7,
        )

    logx_v_ns = bench("logx *args form", logx_v_call)

    # ----- stdlib logging (JSON-ish format) -----
    stdlib_log = logging.getLogger("bench_stdlib")
    stdlib_log.setLevel(logging.INFO)
    stdlib_log.handlers.clear()
    stdlib_log.addHandler(logging.NullHandler())  # zero-cost sink

    def stdlib_call() -> None:
        # Structured-ish: pass extra dict
        stdlib_log.info(
            "bench_event",
            extra={"user_id": 42, "ok": True, "amt": 3.14, "k": "v", "i": 7},
        )

    stdlib_ns = bench("stdlib logging", stdlib_call)

    # ----- stdlib logging w/ %-style formatting -----
    def stdlib_fmt_call() -> None:
        stdlib_log.info(
            "bench_event user_id=%d ok=%s amt=%f k=%s i=%d",
            42, True, 3.14, "v", 7,
        )

    stdlib_fmt_ns = bench("stdlib logging (fmt)", stdlib_fmt_call)

    # ----- structlog if available -----
    try:
        import structlog
        # Configure structlog to use JSON renderer + a no-op processor for sink
        structlog.configure(
            processors=[
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
            logger_factory=structlog.PrintLoggerFactory(file=io.StringIO()),
        )
        sl = structlog.get_logger()

        def structlog_call() -> None:
            sl.info("bench_event", user_id=42, ok=True, amt=3.14, k="v", i=7)

        structlog_ns = bench("structlog (JSON)", structlog_call)
    except ImportError:
        structlog_ns = None
        print(f"  {'structlog':30s}  (not installed; pip install structlog)")

    print()
    print("Caller-side cost ratio vs logx kwargs form (lower = faster):")
    print(f"  logx *args form:       {logx_v_ns / logx_ns:>5.2f}x")
    print(f"  stdlib logging (fmt):  {stdlib_fmt_ns / logx_ns:>5.2f}x")
    print(f"  stdlib logging:        {stdlib_ns / logx_ns:>5.2f}x")
    if structlog_ns:
        print(f"  structlog (JSON):      {structlog_ns / logx_ns:>5.2f}x")

    fastest = min(logx_ns, logx_v_ns)
    print()
    print(f"Speedup of logx (fastest) vs:")
    print(f"  stdlib logging (fmt):  {stdlib_fmt_ns / fastest:>5.1f}x")
    print(f"  stdlib logging:        {stdlib_ns / fastest:>5.1f}x")
    if structlog_ns:
        print(f"  structlog (JSON):      {structlog_ns / fastest:>5.1f}x")

    logx.shutdown()


if __name__ == "__main__":
    main()
