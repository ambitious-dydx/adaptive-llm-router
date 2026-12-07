from __future__ import annotations

import time

from adaptive_router.telemetry import TelemetryStore


def test_summary_and_totals():
    store = TelemetryStore(":memory:")
    try:
        for latency in [100, 200, 300, 400]:
            store.record("m1", True, latency, 0.01)
        store.record("m1", False, 500, 0.02, error="x", error_type="provider_error")
        store.record("m2", True, 50, 0.001)

        summary = store.summary()
        assert summary["m1"].requests == 5
        assert summary["m1"].successes == 4
        assert summary["m1"].failures == 1
        assert summary["m1"].error_rate == 0.2
        assert summary["m1"].p95_latency_ms > 300
        assert summary["m2"].requests == 1

        totals = store.totals()
        assert totals["requests"] == 6
        assert totals["successes"] == 5
        assert totals["total_cost_usd"] == 0.061
    finally:
        store.close()


def test_window_filter():
    store = TelemetryStore(":memory:")
    try:
        store.record("old", True, 100, 0.01, ts=time.time() - 7200)
        store.record("new", True, 100, 0.01)
        summary = store.summary(window_seconds=3600)
        assert "old" not in summary
        assert "new" in summary
    finally:
        store.close()


def test_row_retention_caps_database_growth():
    store = TelemetryStore(":memory:", max_rows=3, prune_batch=0)
    try:
        for i in range(5):
            store.record(f"m{i}", True, 100, 0.01)
        assert len(store.recent(limit=10)) == 3
        assert store.totals()["requests"] == 3
    finally:
        store.close()
