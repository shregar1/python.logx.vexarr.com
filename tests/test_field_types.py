"""Field types and the *_v positional form."""
from __future__ import annotations

import json
import os


def test_all_documented_field_types_preserved(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        logx.info("typed",
                  s="hi", i=42, f=3.14, b=True, none=None,
                  lst=[1, 2, "three"], tup=("a", "b"),
                  obj={"k": 1, "nested": {"x": [True, None]}})
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        ok = (
            f["s"] == "hi" and isinstance(f["s"], str)
            and f["i"] == 42 and isinstance(f["i"], int)
            and f["f"] == 3.14 and isinstance(f["f"], float)
            and f["b"] is True
            and f["none"] is None
            and f["lst"] == [1, 2, "three"]
            and f["tup"] == ["a", "b"]
            and f["obj"] == {"k": 1, "nested": {"x": [True, None]}}
        )
        print(json.dumps({"ok": ok, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_unknown_field_types_stringified(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        logx.info("odd", obj=object())
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        print(json.dumps({"ok": isinstance(f["obj"], str), "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_positional_v_form_emits_with_fields(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        logx.info_v("evt", "k1", "v1", "k2", 42)
        logx.shutdown()
        rec = json.loads(open(path).readline())
        print(json.dumps({"ok": rec["message"] == "evt"
                                       and rec["fields"]["k1"] == "v1"
                                       and rec["fields"]["k2"] == 42,
                          "rec": rec}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_positional_v_form_odd_args_raises(run, tmpdir_path):
    def scenario(wd):
        logx.init(sinks=[logx.stdout()], level="info")
        raised = False
        try:
            logx.info_v("evt", "k1")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_all_five_levels_positional(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="trace")
        logx.trace_v("t", "k", 1)
        logx.debug_v("d", "k", 2)
        logx.info_v("i", "k", 3)
        logx.warn_v("w", "k", 4)
        logx.error_v("e", "k", 5)
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["t", "d", "i", "w", "e"], "msgs": msgs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_timestamp_and_level_in_record(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")
        logx.info("evt", k=1)
        logx.shutdown()
        rec = json.loads(open(path).readline())
        ok = (
            "timestamp_ns" in rec
            and isinstance(rec["timestamp_ns"], int) and rec["timestamp_ns"] > 0
            and rec["level"] == "info"
            and rec["message"] == "evt"
            and rec["fields"] == {"k": 1}
        )
        print(json.dumps({"ok": ok, "rec": rec}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r