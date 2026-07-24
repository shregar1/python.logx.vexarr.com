"""Basic init / level / emit / shutdown behavior."""
from __future__ import annotations

import json
import os


def test_module_resolves_to_local_source(run, tmpdir_path):
    def scenario(wd):
        import logx
        print(json.dumps({"ok": "/logx-py/python/logx/" in logx.__file__, "file": logx.__file__}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_pre_init_emits_are_silently_dropped(run, tmpdir_path):
    def scenario(wd):
        logx.info("before_init", x=1)  # must not raise
        logx.shutdown()                # safe to call even with no init
        print(json.dumps({"ok": logx.shutdown_timeout(0.0) is True}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_min_level_filter(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="warn")
        logx.debug("d"); logx.info("i"); logx.warn("w"); logx.error("e")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["w", "e"], "msgs": msgs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_set_min_level_runtime_change(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="error")
        logx.info("i_filtered")
        logx.set_min_level("info")
        logx.info("i_kept")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["i_kept"], "msgs": msgs}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_min_level_roundtrip(run, tmpdir_path):
    def scenario(wd):
        logx.init(sinks=[logx.stdout()], level="info")
        a = logx.min_level()
        logx.set_min_level("debug")
        b = logx.min_level()
        logx.set_min_level("warn")
        c = logx.min_level()
        print(json.dumps({"ok": a == "info" and b == "debug" and c == "warn",
                          "vals": [a, b, c]}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_all_five_levels_emit(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="trace")
        logx.trace("t"); logx.debug("d"); logx.info("i"); logx.warn("w"); logx.error("e")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        levels = [json.loads(l)["level"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["t", "d", "i", "w", "e"],
                          "msgs": msgs, "levels": levels}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_warning_alias_accepted(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="warning")
        logx.warn("w"); logx.error("e")
        logx.shutdown()
        msgs = [json.loads(l)["message"] for l in open(path)]
        print(json.dumps({"ok": msgs == ["w", "e"]}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_second_init_is_ignored(run, tmpdir_path):
    def scenario(wd):
        p1 = os.path.join(wd, "first.jsonl")
        p2 = os.path.join(wd, "second.jsonl")
        logx.init(sinks=[logx.file(p1)], level="info")
        # Second call with different sinks + level — must be ignored.
        logx.init(sinks=[logx.file(p2)], level="error")
        logx.info("only_info")  # below error; must NOT go to p2
        logx.shutdown()
        first = open(p1).read()
        second = open(p2).read() if os.path.exists(p2) else ""
        print(json.dumps({"ok": "only_info" in first and "only_info" not in second,
                          "first": first, "second": second}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_invalid_level_raises(run, tmpdir_path):
    def scenario(wd):
        raised = False
        try:
            logx.init(sinks=[logx.stdout()], level="bogus")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_invalid_backpressure_raises(run, tmpdir_path):
    def scenario(wd):
        raised = False
        try:
            logx.init(sinks=[logx.stdout()], backpressure="bogus")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_spill_without_path_raises(run, tmpdir_path):
    def scenario(wd):
        raised = False
        try:
            logx.init(sinks=[logx.stdout()], backpressure="spill")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_invalid_pretty_color_raises(run, tmpdir_path):
    def scenario(wd):
        raised = False
        try:
            logx.pretty(color="bogus")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_set_min_level_bad_value_raises(run, tmpdir_path):
    def scenario(wd):
        logx.init(sinks=[logx.stdout()], level="info")
        raised = False
        try:
            logx.set_min_level("nope")
        except ValueError:
            raised = True
        print(json.dumps({"ok": raised}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r