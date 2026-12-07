"""Serving orchestration: route, call, validate, fall back, record."""

from __future__ import annotations

import time
import uuid

from .errors import AllModelsFailed, InvalidOutput, ModelCallError, ProviderError
from .models import AttemptRecord, RouteRequest, RouteResponse
from .output import validate_output
from .providers.base import Provider
from .router import Router
from .telemetry import TelemetryStore
from .utils import estimate_tokens


class ServingService:
    def __init__(
        self,
        router: Router,
        providers: dict[str, Provider],
        telemetry: TelemetryStore,
        max_attempts: int = 3,
    ) -> None:
        self.router = router
        self.providers = providers
        self.telemetry = telemetry
        self.max_attempts = max_attempts

    async def handle(self, request: RouteRequest) -> RouteResponse:
        request_id = uuid.uuid4().hex[:12]
        prompt_tokens = estimate_tokens(request.prompt)
        decision = self.router.select(request.task, prompt_tokens)

        candidate_names = [decision.model.name, *decision.fallbacks]
        seen: set[str] = set()
        candidates = []
        for name in candidate_names:
            if name in seen:
                continue
            seen.add(name)
            candidates.append(self.router.by_name[name])
        candidates = candidates[: self.max_attempts]

        attempts: list[AttemptRecord] = []
        for index, model in enumerate(candidates):
            provider = self.providers.get(model.provider)
            response = None
            start = time.perf_counter()
            if provider is None:
                error = ProviderError(f"no provider registered for {model.provider}")
                elapsed = (time.perf_counter() - start) * 1000
                self.telemetry.record(
                    model=model.name,
                    success=False,
                    latency_ms=elapsed,
                    cost_usd=0.0,
                    error=str(error),
                    error_type=error.error_type,
                    fallback_index=index,
                    canary=decision.canary,
                )
                attempts.append(
                    AttemptRecord(
                        model=model.name,
                        success=False,
                        latency_ms=elapsed,
                        cost_usd=0.0,
                        error=str(error),
                        error_type=error.error_type,
                    )
                )
                continue

            try:
                response = await provider.complete(
                    model=model,
                    prompt=request.prompt,
                    max_tokens=request.task.max_output_tokens,
                    require_json=request.task.require_json,
                )
                validate_output(response.text, request.task.require_json)
            except InvalidOutput as exc:
                latency = response.latency_ms if response else (time.perf_counter() - start) * 1000
                cost = response.cost_usd if response else 0.0
                self.telemetry.record(
                    model=model.name,
                    success=False,
                    latency_ms=latency,
                    cost_usd=cost,
                    error=str(exc),
                    error_type=exc.error_type,
                    fallback_index=index,
                    canary=decision.canary,
                )
                attempts.append(
                    AttemptRecord(
                        model=model.name,
                        success=False,
                        latency_ms=latency,
                        cost_usd=cost,
                        error=str(exc),
                        error_type=exc.error_type,
                    )
                )
                continue
            except ModelCallError as exc:
                elapsed = (time.perf_counter() - start) * 1000
                self.telemetry.record(
                    model=model.name,
                    success=False,
                    latency_ms=elapsed,
                    cost_usd=0.0,
                    error=str(exc),
                    error_type=exc.error_type,
                    fallback_index=index,
                    canary=decision.canary,
                )
                attempts.append(
                    AttemptRecord(
                        model=model.name,
                        success=False,
                        latency_ms=elapsed,
                        cost_usd=0.0,
                        error=str(exc),
                        error_type=exc.error_type,
                    )
                )
                continue

            self.telemetry.record(
                model=model.name,
                success=True,
                latency_ms=response.latency_ms,
                cost_usd=response.cost_usd,
                fallback_index=index,
                canary=decision.canary,
            )
            attempts.append(
                AttemptRecord(
                    model=model.name,
                    success=True,
                    latency_ms=response.latency_ms,
                    cost_usd=response.cost_usd,
                )
            )
            return RouteResponse(
                request_id=request_id,
                text=response.text,
                model=model.name,
                model_id=model.model_id,
                strategy=decision.strategy,
                latency_ms=response.latency_ms,
                cost_usd=response.cost_usd,
                usage=response.usage,
                attempts=attempts,
                canary=decision.canary,
            )

        raise AllModelsFailed(attempts)
