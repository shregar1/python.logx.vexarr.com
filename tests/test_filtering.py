"""Redaction, sampling, per-level sampling, rate limiting."""
from __future__ import annotations

import json
import os


def test_redact_replaces_listed_field_values(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  redact=["password", "token"])
        logx.info("login", user="alice", password="hunter2", token="abc.def")
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        ok = (f["password"] == "[REDACTED]"
              and f["token"] == "[REDACTED]"
              and f["user"] == "alice")
        print(json.dumps({"ok": ok, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_redact_does_not_affect_unlisted_fields(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", redact=["password"])
        logx.info("evt", user="alice", ssn="123")
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        print(json.dumps({"ok": f["user"] == "alice" and f["ssn"] == "123"}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_sample_one_in_keeps_roughly_one_in_n(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", sample_one_in=10)
        for i in range(100):
            logx.info("evt", i=i)
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": 2 <= n <= 20, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_per_level_sample_overrides_global(run, tmpdir_path):
    """`sample_one_in_levels={'debug': 100}` keeps debug logs ~1/100."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(
            sinks=[logx.file(path)],
            level="trace",
            sample_one_in=1,            # global: keep all
            sample_one_in_levels={"debug": 100},
        )
        for i in range(500):
            logx.debug("d", i=i)
            logx.info("i", i=i)
        logx.shutdown()
        n_total = sum(1 for _ in open(path))
        n_debug = sum(1 for l in open(path) if json.loads(l)["level"] == "debug")
        n_info = sum(1 for l in open(path) if json.loads(l)["level"] == "info")
        # debug should be heavily sampled (allow wide range for randomness); info kept all.
        print(json.dumps({"ok":
            n_info == 500
            and 0 <= n_debug <= 50
            and n_total == n_info + n_debug,
            "n_debug": n_debug, "n_info": n_info}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_set_sample_one_in_resets_to_keep_all(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", sample_one_in=1000)
        logx.set_sample_one_in(1)
        for i in range(50):
            logx.info("evt", i=i)
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": n == 50, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_rate_limit_caps_per_key(run, tmpdir_path):
    """`rate_limit=10/s` for the same message should produce a bounded number of records."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", rate_limit=10)
        # 100 emits of the same message within ~50ms — most should be rate-limited.
        for _ in range(100):
            logx.info("noisy")
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": n <= 50, "n": n}))  # generous upper bound
    r = run(scenario, tmpdir_path)
    assert r["ok"], r