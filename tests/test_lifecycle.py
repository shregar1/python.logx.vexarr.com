"""Lifecycle: shutdown, shutdown_timeout, callbacks (on_flush, on_drop, on_sink_error)."""
from __future__ import annotations

import json
import os


def test_shutdown_drains_queue(run, tmpdir_path):
    """README: shutdown() blocks until the queue fully drains."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        for i in range(1000):
            logx.info("evt", i=i)
        logx.shutdown()
        n = sum(1 for _ in open(path))
        pending = logx.pending()
        print(json.dumps({"ok": n == 1000 and pending == 0,
                          "n": n, "pending": pending}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_shutdown_timeout_returns_true_when_drained(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "st.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        for i in range(100):
            logx.info("evt", i=i)
        ok = logx.shutdown_timeout(5.0)
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": ok is True and n == 100,
                          "ok_ret": ok, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_shutdown_timeout_returns_true_when_never_inited(run, tmpdir_path):
    """README: 'returns True immediately if init() was never called.'"""
    def scenario(wd):
        out = logx.shutdown_timeout(0.0)
        print(json.dumps({"ok": out is True, "out": out}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_on_flush_callback_fires(run, tmpdir_path):
    def scenario(wd):
        seen = []
        def cb(count):
            seen.append(count)
        logx.init(sinks=[logx.stdout()], level="info",
                  flush_ms=10, batch_size=10, on_flush=cb)
        for i in range(50):
            logx.info("evt", i=i)
        logx.shutdown()
        print(json.dumps({"ok": len(seen) > 0 and all(isinstance(c, int) for c in seen),
                          "seen": seen}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_on_drop_callback_fires_on_drop(run, tmpdir_path):
    def scenario(wd):
        seen = []
        def cb(total):
            seen.append(total)
        logx.init(sinks=[logx.stdout()], level="info",
                  capacity=16, batch_size=4, flush_ms=10,
                  backpressure="drop", on_drop=cb)
        for i in range(1000):
            logx.info("evt", i=i, payload="x" * 32)
        logx.shutdown()
        print(json.dumps({"ok": len(seen) > 0, "seen": seen}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_on_sink_error_callback_fires_on_bad_http(run, tmpdir_path):
    """HTTP sink pointing at a dead address should trigger on_sink_error."""
    def scenario(wd):
        seen = []
        def cb(msg):
            seen.append(msg)
        logx.init(
            sinks=[logx.http("http://127.0.0.1:1/ingest",
                             retries=1, timeout_secs=1)],
            level="info",
            flush_ms=20,
            on_sink_error=cb,
        )
        for i in range(5):
            logx.info("evt", i=i)
        logx.shutdown()
        # Give the flusher a moment for the HTTP failure to be observed.
        time.sleep(0.3)
        print(json.dumps({"ok": len(seen) > 0, "seen": seen}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r