"""Shared fixtures for the logx-py test suite.

Why subprocess isolation:
    `logx.init()` installs a process-global logger and the README contract is
    "first call wins — subsequent calls are silently ignored." That makes
    in-process state-sharing between tests impossible (every test after the
    first would silently get the wrong sinks/level/etc.). The `run_logx`
    helper below runs each scenario in a fresh interpreter so each test sees
    a clean slate.
"""
from __future__ import annotations

import inspect
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Callable

import pytest

SDK_PYTHON_DIR = str((Path(__file__).resolve().parent.parent / "python").resolve())


def _extract_body(fn: Callable) -> str:
    """Return the body of `fn`, dedented, ready to splice into a script."""
    src = textwrap.dedent(inspect.getsource(fn))
    head = src.index(":", src.index("def ")) + 1
    return textwrap.dedent(src[head:])


def run_logx(fn: Callable, workdir: str | None = None, timeout: int = 60) -> dict:
    """Run `fn(WORKDIR)` in a fresh subprocess and parse its JSON result.

    `fn` is expected to call `print(json.dumps({...}))` as its last line.
    """
    body = _extract_body(fn)
    setup = (
        "import sys\n"
        f"sys.path.insert(0, {SDK_PYTHON_DIR!r})\n"
        "import logx\n"
        "import json, os, tempfile, time\n"
        f"WORKDIR = {workdir!r}\n"
        "wd = WORKDIR  # alias for scenario(wd) signatures\n"
        "\n"
    )
    script = setup + body
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "msg": f"exit {proc.returncode}",
            "stdout": proc.stdout[-1000:],
            "stderr": proc.stderr[-1000:],
        }
    try:
        lines = proc.stdout.strip().splitlines()
        last = lines[-1]
        data = json.loads(last)
        # Anything printed before the JSON line is exposed as `_stdout` —
        # useful for tests that need to inspect raw subprocess output
        # (e.g. sinks that write directly to fd 1, like pretty()).
        if len(lines) > 1:
            data["_stdout"] = "\n".join(lines[:-1])
        return data
    except Exception as e:
        return {
            "ok": False,
            "msg": f"parse: {e}",
            "stdout": proc.stdout[-1000:],
            "stderr": proc.stderr[-1000:],
        }


@pytest.fixture
def run():
    return run_logx


@pytest.fixture
def tmpdir_path():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        yield d