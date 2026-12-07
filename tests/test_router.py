from __future__ import annotations

import random

import pytest

from adaptive_router.config import CanaryConfig
from adaptive_router.errors import NoEligibleModel
from adaptive_router.models import Strategy, TaskRequirements
from adaptive_router.router import Router


def test_cost_first_prefers_cheapest(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    decision = router.select(TaskRequirements(), prompt_tokens=100)
    assert decision.model.name == "cheap"


def test_latency_first_prefers_fastest(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.LATENCY_FIRST)
    decision = router.select(TaskRequirements(), prompt_tokens=100)
    assert decision.model.name == "fast"


def test_quality_first_prefers_best(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.QUALITY_FIRST)
    decision = router.select(TaskRequirements(), prompt_tokens=100)
    assert decision.model.name == "strong"


def test_required_capability_filters(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    decision = router.select(
        TaskRequirements(required_capabilities=["reasoning"]), prompt_tokens=100
    )
    assert decision.model.name == "strong"


def test_json_requirement_filters(model_specs, telemetry):
    specs = [m for m in model_specs if m.name != "cheap"]
    router = Router(specs, telemetry, Strategy.COST_FIRST)
    decision = router.select(TaskRequirements(require_json=True), prompt_tokens=100)
    assert decision.model.name == "fast"


def test_latency_slo_filters(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    decision = router.select(TaskRequirements(latency_slo_ms=300), prompt_tokens=100)
    assert decision.model.name == "fast"


def test_max_cost_filters(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    decision = router.select(TaskRequirements(max_cost_usd=0.002), prompt_tokens=100)
    assert decision.model.name == "cheap"


def test_no_eligible_model(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    with pytest.raises(NoEligibleModel):
        router.select(TaskRequirements(max_cost_usd=0), prompt_tokens=100)


def test_server_side_cost_cap_cannot_be_overridden_by_caller(model_specs, telemetry):
    router = Router(
        model_specs,
        telemetry,
        Strategy.QUALITY_FIRST,
        max_cost_per_request=0.0005,
    )
    decision = router.select(
        TaskRequirements(max_cost_usd=1_000, max_output_tokens=100),
        prompt_tokens=10,
    )
    assert decision.model.name == "cheap"


def test_live_error_rate_penalizes_balanced(model_specs, telemetry):
    for _ in range(10):
        telemetry.record("cheap", False, 200, 0.001, error="boom", error_type="provider_error")
        telemetry.record("fast", True, 200, 0.001)
    router = Router(model_specs, telemetry, Strategy.BALANCED)
    decision = router.select(TaskRequirements(), prompt_tokens=100)
    assert decision.model.name != "cheap"


def test_canary_reorders_candidates(model_specs, telemetry):
    canary = CanaryConfig(
        enabled=True,
        baseline_model="fast",
        canary_model="strong",
        traffic_percent=100,
    )
    router = Router(
        model_specs,
        telemetry,
        Strategy.COST_FIRST,
        canary=canary,
        rng=random.Random(0),
    )
    decision = router.select(TaskRequirements(), prompt_tokens=100)
    assert decision.canary is True
    assert decision.model.name == "strong"
    assert decision.fallbacks[0] == "fast"
