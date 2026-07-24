"""Sink construction + fanout + per-sink level_filter + file rotation + gzip."""
from __future__ import annotations

import json
import os
import time


def test_stdout_sink_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.stdout()
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_stdout_with_level_filter_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.stdout(level_filter="warn")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_pretty_auto_color_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.pretty(color="auto")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_pretty_always_color_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.pretty(color="always", level_filter="debug")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_pretty_never_color_emit(run, tmpdir_path):
    """pretty(color='never') writes ANSI-free, human-readable lines to fd 1."""
    def scenario(wd):
        logx.init(sinks=[logx.pretty(color="never")], level="info")
        logx.info("hello", k=1)
        logx.shutdown()
        print(json.dumps({"ok": True}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r
    # Pretty writes to fd 1 (bypasses sys.stdout redirect) — visible via _stdout.
    out = r.get("_stdout", "")
    assert "hello" in out, f"expected 'hello' in pretty output: {out!r}"
    assert "k=1" in out, f"expected 'k=1' in pretty output: {out!r}"
    assert "\x1b[" not in out, f"pretty(color='never') must not emit ANSI: {out!r}"


def test_file_sink_writes_ndjson(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        logx.info("a", x=1); logx.info("b", y=2)
        logx.shutdown()
        recs = [json.loads(l) for l in open(path)]
        ok = (len(recs) == 2
              and recs[0]["message"] == "a" and recs[0]["fields"]["x"] == 1
              and recs[1]["message"] == "b" and recs[1]["fields"]["y"] == 2)
        print(json.dumps({"ok": ok, "recs": recs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_file_sink_with_rotation_creates_rotated_files(run, tmpdir_path):
    """Rotation kicks in when the active file exceeds max_bytes."""
    def scenario(wd):
        # Each record is ~80 bytes; 200 records at max_bytes=2000 forces multiple rotations.
        logx.init(sinks=[logx.file(WORKDIR + "/rot.jsonl", max_bytes=2000, keep=3)],
                  level="info", flush_ms=20)
        for i in range(200):
            logx.info("rotated_event", idx=i, padding="x" * 40)
        logx.shutdown()
        print(json.dumps({"ok": True}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r
    siblings = [p for p in os.listdir(tmpdir_path) if p.startswith("rot.jsonl")]
    assert len(siblings) > 1, f"expected rotation, found only: {siblings}"


def test_file_sink_with_gzip_compresses_rotated_segments(run, tmpdir_path):
    """Rotated segments are .gz when gzip=True."""
    def scenario(wd):
        logx.init(sinks=[logx.file(WORKDIR + "/g.jsonl", max_bytes=1500, keep=2, gzip=True)],
                  level="info", flush_ms=20)
        for i in range(150):
            logx.info("evt", i=i, payload="x" * 60)
        logx.shutdown()
        print(json.dumps({"ok": True}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r
    files = os.listdir(tmpdir_path)
    gz_files = [f for f in files if f.endswith(".gz")]
    assert gz_files, f"expected at least one .gz rotated file, got: {files}"


def test_http_sink_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.http("https://logs.example.com/ingest",
                      gzip=True, retries=5, timeout_secs=12, level_filter="debug")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_clickhouse_sink_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.clickhouse("https://ch.example.com:8123", "logs.events",
                            user="u", password="p", gzip=True,
                            retries=4, timeout_secs=9, level_filter="info")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_otel_sink_builds(run, tmpdir_path):
    def scenario(wd):
        s = logx.otel("https://collector.example.com:4318",
                      service_name="svc",
                      headers={"authorization": "Bearer x"},
                      gzip=True, retries=2, timeout_secs=7,
                      level_filter="warn")
        print(json.dumps({"ok": isinstance(s, logx.Sink)}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_multiple_sinks_fan_out(run, tmpdir_path):
    def scenario(wd):
        p1 = os.path.join(wd, "a.jsonl")
        p2 = os.path.join(wd, "b.jsonl")
        logx.init(sinks=[logx.file(p1), logx.file(p2)], level="info")
        logx.info("fanout", k=1)
        logx.shutdown()
        ok = True
        detail = {}
        for label, p in (("a", p1), ("b", p2)):
            lines = open(p).read().splitlines()
            detail[label] = lines
            if len(lines) != 1:
                ok = False
            else:
                r = json.loads(lines[0])
                if not (r["message"] == "fanout" and r["fields"]["k"] == 1):
                    ok = False
        print(json.dumps({"ok": ok, "detail": detail}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_per_sink_level_filter_independent(run, tmpdir_path):
    def scenario(wd):
        p_all = os.path.join(wd, "all.jsonl")
        p_warn = os.path.join(wd, "warn.jsonl")
        logx.init(
            sinks=[logx.file(p_all), logx.file(p_warn, level_filter="warn")],
            level="info",
        )
        logx.info("i"); logx.warn("w"); logx.error("e")
        logx.shutdown()
        msgs_all = [json.loads(l)["message"] for l in open(p_all)]
        msgs_warn = [json.loads(l)["message"] for l in open(p_warn)]
        print(json.dumps({"ok": msgs_all == ["i", "w", "e"] and msgs_warn == ["w", "e"],
                          "all": msgs_all, "warn": msgs_warn}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r