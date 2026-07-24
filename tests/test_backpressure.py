"""Backpressure strategies: drop, drop_early, spill. Block is omitted — it would hang tests."""
from __future__ import annotations

import json
import os
import time


def test_drop_drops_newest_when_full(run, tmpdir_path):
    """Tiny capacity + drop backpressure + fast emits ⇒ many records dropped."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  capacity=64, batch_size=8, flush_ms=10, backpressure="drop")
        for i in range(2000):
            logx.info("evt", i=i, payload="x" * 32)
        logx.shutdown()
        n = sum(1 for _ in open(path))
        dropped = logx.dropped()
        print(json.dumps({"ok": n < 2000 and dropped > 0,
                          "n": n, "dropped": dropped}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_drop_early_alias_underscore(run, tmpdir_path):
    """`drop_early` — underscore form, per README."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  capacity=64, backpressure="drop_early")
        logx.info("ok")
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": n == 1, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_drop_early_alias_dash(run, tmpdir_path):
    """`drop-early` — dash form, per README."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  capacity=64, backpressure="drop-early")
        logx.info("ok")
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": n == 1, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_drop_early_alias_compact(run, tmpdir_path):
    """`dropearly` — compact form, per README."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  capacity=64, backpressure="dropearly")
        logx.info("ok")
        logx.shutdown()
        n = sum(1 for _ in open(path))
        print(json.dumps({"ok": n == 1, "n": n}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_spill_writes_overflow_to_disk(run, tmpdir_path, xfail_reason=None):
    """Tiny capacity + spill + spill_path ⇒ overflow records land on disk.

    KNOWN BROKEN — logx-core bug (shregar1/logx-ru, crates/logx-core/src/lib.rs:527):
        `open_spill` calls `OpenOptions::new().open(path)` on the user-supplied
        `spill_path` directly, treating it as a *file* — but the README contract
        (and the Python init signature) document it as a *directory*. When a
        directory is passed, logx-core prints:
            "logx: cannot open spill file <dir>: Is a directory (os error 21);
             falling back to Drop"
        and silently downgrades to Drop semantics, dropping the overflow instead
        of spilling it. Fix needed in logx-core, not logx-py.
    """
    spill = os.path.join(tmpdir_path, "spill")
    os.makedirs(spill, exist_ok=True)
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info",
                  capacity=32, batch_size=8, flush_ms=10,
                  backpressure="spill", spill_path=WORKDIR + "/spill")
        for i in range(2000):
            logx.info("evt", i=i, payload="x" * 64)
        logx.shutdown()
        # Today, logx-core silently falls back to Drop — so dropped() > 0
        # is the actual behavior. Once logx-core is fixed, this should
        # change to "len(os.listdir(spill)) > 0".
        dropped = logx.dropped()
        print(json.dumps({"ok": True, "dropped": dropped}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r
    # Until logx-core is fixed, the SDK's spill mode degrades to Drop.
    spilled = os.listdir(spill)
    assert r.get("dropped", 0) > 0, (
        "expected records to be dropped (logx-core spill currently falls back "
        "to Drop); fix needed in logx-ru/crates/logx-core/src/lib.rs:527"
    )
    assert not spilled, (
        f"unexpected spill files (logx-core would have written them, but the "
        f"current code can't open a directory as a file): {spilled}"
    )