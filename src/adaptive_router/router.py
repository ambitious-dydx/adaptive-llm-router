"""Model selection policies."""

from __future__ import annotations

import random

from .config import CanaryConfig
from .errors import NoEligibleModel
from .models import ModelSpec, RouteDecision, Strategy, TaskRequirements
from .telemetry import ModelStats, TelemetryStore

_QUALITY_FLOOR = {"low": 0.0, "medium": 0.55, "high": 0.8}

_WEIGHTS: dict[Strategy, dict[str, float]] = {
    Strategy.COST_FIRST: {"quality": 0.20, "cost": 0.65, "latency": 0.10, "reliability": 0.05},
    Strategy.LATENCY_FIRST: {"quality": 0.20, "cost": 0.10, "latency": 0.65, "reliability": 0.05},
    Strategy.QUALITY_FIRST: {"quality": 0.80, "cost": 0.07, "latency": 0.08, "reliability": 0.05},
    Strategy.BALANCED: {"quality": 0.35, "cost": 0.30, "latency": 0.25, "reliability": 0.10},
}


def _normalize_best_high(values: dict[str, float]) -> dict[str, float]:
    if not values:
        return {}
    low = min(values.values())
    high = max(values.values())
    if high == low:
        return {key: 1.0 for key in values}
    return {key: 1 - (value - low) / (high - low) for key, value in values.items()}


class Router:
    def __init__(
        self,
        models: list[ModelSpec],
        telemetry: TelemetryStore | None = None,
        strategy: Strategy = Strategy.BALANCED,
        canary: CanaryConfig | None = None,
        rng: random.Random | None = None,
        max_cost_per_request: float | None = None,
    ) -> None:
        self.models = [m for m in models if m.enabled]
        self.by_name = {m.name: m for m in self.models}
        self.telemetry = telemetry
        self.strategy = strategy
        self.canary = canary
        self.rng = rng or random.SystemRandom()
        self.max_cost_per_request = max_cost_per_request

    def eligible(
        self, requirements: TaskRequirements, prompt_tokens: int
    ) -> list[tuple[ModelSpec, float]]:
        needed = prompt_tokens + requirements.max_output_tokens
        required = set(requirements.required_capabilities)
        if requirements.require_json:
            required.add("json")

        eligible: list[tuple[ModelSpec, float]] = []
        for model in self.models:
            if model.max_context < needed:
                continue
            if not required.issubset(set(model.capabilities)):
                continue
            estimated = model.estimated_cost(prompt_tokens, requirements.max_output_tokens)
            caller_cap = requirements.max_cost_usd
            if caller_cap is not None and estimated > caller_cap:
                continue
            if self.max_cost_per_request is not None and estimated > self.max_cost_per_request:
                continue
            if (
                requirements.latency_slo_ms is not None
                and model.p95_latency_ms > requirements.latency_slo_ms
            ):
                continue
            eligible.append((model, estimated))

        if not eligible:
            raise NoEligibleModel(
                "no model satisfies context, capability, cost, and latency requirements"
            )
        return eligible

    def select(self, requirements: TaskRequirements, prompt_tokens: int) -> RouteDecision:
        eligible = self.eligible(requirements, prompt_tokens)
        stats: dict[str, ModelStats] = (
            self.telemetry.summary(window_seconds=3600) if self.telemetry else {}
        )

        estimated_costs = {m.name: cost for m, cost in eligible}
        effective_latency = {}
        reliability = {}
        for model, _ in eligible:
            live = stats.get(model.name)
            effective_latency[model.name] = max(
                model.p95_latency_ms,
                live.p95_latency_ms if live and live.requests >= 3 else 0.0,
            )
            reliability[model.name] = 1 - min(1.0, live.error_rate if live else 0.0)

        cost_scores = _normalize_best_high(estimated_costs)
        latency_scores = _normalize_best_high(effective_latency)
        weights = _WEIGHTS[self.strategy]
        floor = _QUALITY_FLOOR[requirements.quality.value]

        scores: dict[str, float] = {}
        for model, _ in eligible:
            quality_penalty = max(0.0, floor - model.quality_score) * 2.0
            scores[model.name] = (
                weights["quality"] * model.quality_score
                + weights["cost"] * cost_scores[model.name]
                + weights["latency"] * latency_scores[model.name]
                + weights["reliability"] * reliability[model.name]
                - quality_penalty
            )

        ordered = sorted(eligible, key=lambda item: scores[item[0].name], reverse=True)
        candidate_names = [m.name for m, _ in ordered]
        canary_used = False

        if (
            self.canary
            and self.canary.enabled
            and self.canary.canary_model in candidate_names
            and self.canary.baseline_model in candidate_names
            and self.rng.random() * 100 < self.canary.traffic_percent
        ):
            canary_used = True
            preferred = [self.canary.canary_model, self.canary.baseline_model]
            candidate_names = preferred + [n for n in candidate_names if n not in preferred]

        chosen = self.by_name[candidate_names[0]]
        estimated = estimated_costs[chosen.name]
        return RouteDecision(
            model=chosen,
            strategy=self.strategy,
            estimated_cost_usd=estimated,
            estimated_latency_ms=chosen.p95_latency_ms,
            score=scores[chosen.name],
            reason=(
                f"{self.strategy.value}: selected {chosen.name} from "
                f"{len(eligible)} eligible model(s)"
            ),
            candidates=[m.name for m, _ in ordered],
            fallbacks=candidate_names[1:],
            canary=canary_used,
        )
