from __future__ import annotations

import pytest

from adaptive_router.errors import AllModelsFailed
from adaptive_router.models import RouteRequest, Strategy, TaskRequirements
from adaptive_router.providers import MockBehavior, MockProvider
from adaptive_router.router import Router
from adaptive_router.service import ServingService


def _service(model_specs, telemetry, provider, strategy=Strategy.COST_FIRST):
    router = Router(model_specs, telemetry, strategy)
    return ServingService(router, {"mock": provider}, telemetry)


@pytest.mark.asyncio
async def test_timeout_falls_back(model_specs, telemetry):
    provider = MockProvider({"cheap": MockBehavior(error="timeout")})
    service = _service(model_specs, telemetry, provider)
    response = await service.handle(RouteRequest(prompt="hello"))
    assert response.model == "fast"
    assert len(response.attempts) == 2
    assert response.attempts[0].error_type == "timeout"
    assert response.attempts[1].success is True


@pytest.mark.asyncio
async def test_rate_limit_falls_back(model_specs, telemetry):
    provider = MockProvider({"cheap": MockBehavior(error="rate_limit")})
    service = _service(model_specs, telemetry, provider)
    response = await service.handle(RouteRequest(prompt="hello"))
    assert response.model == "fast"
    assert response.attempts[0].error_type == "rate_limit"


@pytest.mark.asyncio
async def test_invalid_json_falls_back(model_specs, telemetry):
    provider = MockProvider({"cheap": MockBehavior(error="invalid_json")})
    service = _service(model_specs, telemetry, provider)
    response = await service.handle(
        RouteRequest(prompt="hello", task=TaskRequirements(require_json=True))
    )
    assert response.model == "fast"
    assert response.attempts[0].error_type == "invalid_output"


@pytest.mark.asyncio
async def test_all_models_failed(model_specs, telemetry):
    provider = MockProvider(
        {
            "cheap": MockBehavior(error="timeout"),
            "fast": MockBehavior(error="timeout"),
            "strong": MockBehavior(error="timeout"),
        }
    )
    service = _service(model_specs, telemetry, provider)
    with pytest.raises(AllModelsFailed) as exc:
        await service.handle(RouteRequest(prompt="hello"))
    assert len(exc.value.attempts) == 3


@pytest.mark.asyncio
async def test_success_records_telemetry(model_specs, telemetry):
    service = _service(model_specs, telemetry, MockProvider())
    await service.handle(RouteRequest(prompt="hello"))
    summary = telemetry.summary()
    assert summary["cheap"].requests == 1
    assert summary["cheap"].successes == 1
