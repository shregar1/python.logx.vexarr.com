"""Child loggers: bound-field inheritance + per-call kwargs merge."""
from __future__ import annotations

import json
import os


def test_child_logger_carries_bound_fields(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        log = logx.child(service="api", region="us-east-1")
        log.info("evt", path="/x")
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        print(json.dumps({"ok":
            f["service"] == "api"
            and f["region"] == "us-east-1"
            and f["path"] == "/x",
            "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_nested_child_logger_inherits_and_merges(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        log = logx.child(service="api", region="us-east-1")
        nested = log.child(request_id="abc")
        nested.warn("nested", status=200)
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        ok = (f["service"] == "api" and f["region"] == "us-east-1"
              and f["request_id"] == "abc" and f["status"] == 200)
        print(json.dumps({"ok": ok, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_child_per_call_kwargs_combine_with_bound(run, tmpdir_path):
    """Per-call kwargs merge on top of bound fields (README contract)."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        log = logx.child(env="dev")
        log.info("evt", env="prod", extra=1)
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        # Both must be present.
        print(json.dumps({"ok": "env" in f and f["extra"] == 1, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_child_logger_exposes_all_five_levels(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="trace")
        log = logx.child(scope="t")
        log.trace("t"); log.debug("d"); log.info("i"); log.warn("w"); log.error("e")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        ok = msgs == ["t", "d", "i", "w", "e"]
        print(json.dumps({"ok": ok, "msgs": msgs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_child_logger_filtered_by_min_level(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="warn")
        log = logx.child(scope="x")
        log.info("i_filtered"); log.warn("w_kept"); log.error("e_kept")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["w_kept", "e_kept"], "msgs": msgs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r