"""Telemetry counters: dropped, pending, sink_drops, sampled_total."""
from __future__ import annotations

import json
import os


def test_telemetry_returns_zero_before_init(run, tmpdir_path):
    def scenario(wd):
        print(json.dumps({"ok":
            logx.min_level() is None
            and logx.dropped() == 0
            and logx.pending() == 0
            and logx.sink_drops() == 0
            and logx.sampled_total() == 0}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_dropped_counter_increases_under_pressure(run, tmpdir_path):
    def scenario(wd):
        logx.init(sinks=[logx.stdout()], level="info",
                  capacity=64, batch_size=8, flush_ms=10,
                  backpressure="drop")
        for i in range(2000):
            logx.info("evt", i=i, payload="x" * 32)
        logx.shutdown()
        d = logx.dropped()
        print(json.dumps({"ok": d > 0, "dropped": d}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_pending_drains_to_zero(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        for i in range(500):
            logx.info("evt", i=i)
        logx.shutdown()
        p = logx.pending()
        print(json.dumps({"ok": p == 0, "pending": p}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_sampled_total_increases_under_sampling(run, tmpdir_path):
    """With sample_one_in=N>1, sampled_total() should reflect considered records."""
    def scenario(wd):
        logx.init(sinks=[logx.stdout()], level="info", sample_one_in=5)
        for i in range(50):
            logx.info("evt", i=i)
        logx.shutdown()
        s = logx.sampled_total()
        # Each emit that passes the level filter is "considered". Expect 50.
        print(json.dumps({"ok": s == 50, "sampled_total": s}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_sink_drops_increases_on_failed_http(run, tmpdir_path):
    """HTTP sink pointing at a dead address should bump sink_drops after exhausting retries."""
    def scenario(wd):
        logx.init(
            sinks=[logx.http("http://127.0.0.1:1/ingest", retries=1, timeout_secs=1)],
            level="info",
            flush_ms=20,
        )
        for i in range(5):
            logx.info("evt", i=i)
        logx.shutdown()
        time.sleep(0.3)
        d = logx.sink_drops()
        print(json.dumps({"ok": d > 0, "sink_drops": d}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r