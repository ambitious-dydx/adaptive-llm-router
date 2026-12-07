"""Deterministic mock provider for tests, demos, and benchmarks."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

from ..errors import ModelTimeout, ProviderError, RateLimitError
from ..models import ModelResponse, ModelSpec, ModelUsage
from .base import Provider


@dataclass
class MockBehavior:
    """How a model should behave.

    ``error`` with ``fail_every=0`` fails every call. With ``fail_every>0`` it
    fails every Nth call, which makes degradation scenarios reproducible.
    """

    latency_ms: float | None = None
    error: str | None = None
    text: str | None = None
    fail_every: int = 0


class MockProvider(Provider):
    name = "mock"

    def __init__(
        self,
        behaviors: dict[str, MockBehavior] | None = None,
        simulate_latency: bool = False,
    ) -> None:
        self.behaviors = behaviors or {}
        self.simulate_latency = simulate_latency
        self.calls: dict[str, int] = {}

    async def complete(
        self,
        model: ModelSpec,
        prompt: str,
        max_tokens: int,
        require_json: bool = False,
    ) -> ModelResponse:
        count = self.calls.get(model.name, 0) + 1
        self.calls[model.name] = count
        behavior = self.behaviors.get(model.name, MockBehavior())
        latency = behavior.latency_ms if behavior.latency_ms is not None else model.avg_latency_ms

        if self.simulate_latency and latency:
            await asyncio.sleep(latency / 1000)

        should_fail = behavior.error and (
            behavior.fail_every == 0 or count % behavior.fail_every == 0
        )
        if behavior.error == "invalid_json":
            text = "this is not json"
        elif should_fail:
            if behavior.error == "timeout":
                raise ModelTimeout(f"{model.name} timed out")
            if behavior.error == "rate_limit":
                raise RateLimitError(f"{model.name} rate limited")
            raise ProviderError(f"{model.name} failed: {behavior.error}")
        elif behavior.text is not None:
            text = behavior.text
        elif require_json:
            text = json.dumps({"result": "ok", "model": model.name})
        else:
            text = f"[{model.name}] {prompt[:120]}"

        input_tokens = max(1, len(prompt) // 4)
        output_tokens = min(max_tokens, max(1, len(text) // 4))
        usage = ModelUsage(input_tokens=input_tokens, output_tokens=output_tokens)
        return ModelResponse(
            text=text,
            model=model.name,
            model_id=model.model_id,
            latency_ms=latency,
            cost_usd=model.estimated_cost(input_tokens, output_tokens),
            usage=usage,
        )
