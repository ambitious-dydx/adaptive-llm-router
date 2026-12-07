from __future__ import annotations

from adaptive_router.canary import CanaryAnalyzer
from adaptive_router.config import CanaryConfig
from adaptive_router.telemetry import TelemetryStore


def _config(**kwargs) -> CanaryConfig:
    defaults = {
        "enabled": True,
        "baseline_model": "base",
        "canary_model": "candidate",
        "min_samples": 5,
        "max_error_rate_delta": 0.05,
        "max_p95_latency_delta_percent": 25,
        "max_avg_cost_delta_percent": 20,
    }
    defaults.update(kwargs)
    return CanaryConfig(**defaults)


def _seed(
    store: TelemetryStore,
    model: str,
    count: int,
    latency: float,
    cost: float,
    failures: int = 0,
):
    for i in range(count):
        store.record(model, i >= failures, latency, cost, error=None if i >= failures else "x")


def test_disabled():
    store = TelemetryStore(":memory:")
    try:
        result = CanaryAnalyzer(CanaryConfig(), store).analyze()
        assert result.status == "disabled"
    finally:
        store.close()


def test_insufficient_samples_holds():
    store = TelemetryStore(":memory:")
    try:
        _seed(store, "base", 2, 100, 0.001)
        _seed(store, "candidate", 2, 100, 0.001)
        result = CanaryAnalyzer(_config(), store).analyze()
        assert result.status == "hold"
    finally:
        store.close()


def test_healthy_canary_promotes():
    store = TelemetryStore(":memory:")
    try:
        _seed(store, "base", 10, 100, 0.001)
        _seed(store, "candidate", 10, 100, 0.001)
        result = CanaryAnalyzer(_config(), store).analyze()
        assert result.status == "promote"
    finally:
        store.close()


def test_error_regression_rolls_back():
    store = TelemetryStore(":memory:")
    try:
        _seed(store, "base", 10, 100, 0.001)
        _seed(store, "candidate", 10, 100, 0.001, failures=5)
        result = CanaryAnalyzer(_config(), store).analyze()
        assert result.status == "rollback"
        assert any("error rate" in reason for reason in result.reasons)
    finally:
        store.close()


def test_latency_regression_rolls_back():
    store = TelemetryStore(":memory:")
    try:
        _seed(store, "base", 10, 100, 0.001)
        _seed(store, "candidate", 10, 200, 0.001)
        result = CanaryAnalyzer(_config(), store).analyze()
        assert result.status == "rollback"
        assert any("p95 latency" in reason for reason in result.reasons)
    finally:
        store.close()


def test_cost_regression_rolls_back():
    store = TelemetryStore(":memory:")
    try:
        _seed(store, "base", 10, 100, 0.001)
        _seed(store, "candidate", 10, 100, 0.01)
        result = CanaryAnalyzer(_config(), store).analyze()
        assert result.status == "rollback"
        assert any("avg cost" in reason for reason in result.reasons)
    finally:
        store.close()
