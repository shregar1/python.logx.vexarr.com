"""caller_info option: attaches caller.file, caller.line, caller.function, caller.class."""
from __future__ import annotations

import json
import os


def test_caller_info_attaches_file_line_function(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", caller_info=True)

        def user_function():
            logx.info("from_user_fn")

        user_function()
        logx.shutdown()

        rec = json.loads(open(path).readline())
        f = rec["fields"]
        # When run via `python -c`, the snippet's filename is "<string>".
        ok = (
            f.get("caller.file") == "<string>"
            and isinstance(f.get("caller.line"), int)
            and f["caller.function"] == "user_function"
        )
        print(json.dumps({"ok": ok, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_caller_info_attaches_class_for_method(run, tmpdir_path):
    """When caller has `self`, caller.class is added with the class name."""
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info", caller_info=True)

        class Handler:
            def handle(self):
                logx.info("from_method")

        Handler().handle()
        logx.shutdown()

        rec = json.loads(open(path).readline())
        f = rec["fields"]
        ok = (
            f.get("caller.function") == "handle"
            and f.get("caller.class") == "Handler"
        )
        print(json.dumps({"ok": ok, "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r


def test_caller_info_disabled_by_default(run, tmpdir_path):
    def scenario(wd):
        path = os.path.join(wd, "out.jsonl")
        logx.init(sinks=[logx.file(path)], level="info")  # caller_info=False default
        logx.info("evt")
        logx.shutdown()
        f = json.loads(open(path).readline())["fields"]
        print(json.dumps({"ok":
            "caller.file" not in f
            and "caller.line" not in f
            and "caller.function" not in f,
            "f": f}))
    r = run(scenario, tmpdir_path)
    assert r["ok"], r