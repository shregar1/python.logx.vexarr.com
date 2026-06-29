"""Quick smoke test: init, emit a few records, flush, check the output file."""

import json
import os
import tempfile

import logx


def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "logs.ndjson")
        logx.init(
            sinks=[logx.file(path)],
            level="info",
        )

        logx.info("server_started", port=8080, env="dev")
        logx.info("user_login", user_id=123, email="x@test.com")
        logx.warn("slow_query", duration_ms=1532, query="SELECT * FROM users")
        logx.error("payment_failed", order_id="ord_123", reason="card_declined", amount_cents=1999)
        logx.debug("filtered_out", reason="below_min_level")  # min level is info
        # Nested dict + list — verify V5+ value conversion.
        logx.info(
            "request_handled",
            user={"name": "alice", "age": 30, "prefs": {"theme": "dark"}},
            tags=["api", "v2", 200],
        )

        logx.shutdown()

        with open(path) as f:
            lines = f.read().splitlines()

        assert len(lines) == 5, f"expected 5 lines, got {len(lines)}: {lines}"
        for line in lines:
            rec = json.loads(line)
            assert "timestamp_ns" in rec
            assert rec["level"] in ("info", "warn", "error")
            assert isinstance(rec["fields"], dict)

        events = [json.loads(line)["message"] for line in lines]
        assert events == [
            "server_started",
            "user_login",
            "slow_query",
            "payment_failed",
            "request_handled",
        ], events
        assert "filtered_out" not in events

        # Verify nested shape on the last record.
        last = json.loads(lines[-1])
        assert last["fields"]["user"]["name"] == "alice"
        assert last["fields"]["user"]["age"] == 30
        assert last["fields"]["user"]["prefs"]["theme"] == "dark"
        assert last["fields"]["tags"] == ["api", "v2", 200]

        print("smoke test ok ({} records, nested values verified)".format(len(lines)))


if __name__ == "__main__":
    main()
