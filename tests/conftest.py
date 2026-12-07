from __future__ import annotations

import pytest

from adaptive_router.models import ModelSpec
from adaptive_router.providers import MockProvider
from adaptive_router.telemetry import TelemetryStore


@pytest.fixture
def model_specs() -> list[ModelSpec]:
    return [
        ModelSpec(
            name="cheap",
            model_id="mock/cheap",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
            avg_latency_ms=200,
            p95_latency_ms=400,
            quality_score=0.60,
            capabilities=["general", "json"],
            max_context=8192,
        ),
        ModelSpec(
            name="fast",
            model_id="mock/fast",
            input_cost_per_1k=0.005,
            output_cost_per_1k=0.010,
            avg_latency_ms=100,
            p95_latency_ms=180,
            quality_score=0.70,
            capabilities=["general", "json"],
            max_context=32768,
        ),
        ModelSpec(
            name="strong",
            model_id="mock/strong",
            input_cost_per_1k=0.020,
            output_cost_per_1k=0.050,
            avg_latency_ms=700,
            p95_latency_ms=1200,
            quality_score=0.95,
            capabilities=["general", "json", "reasoning", "long_context"],
            max_context=128000,
        ),
    ]


@pytest.fixture
def telemetry() -> TelemetryStore:
    store = TelemetryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def provider() -> MockProvider:
    return MockProvider()
