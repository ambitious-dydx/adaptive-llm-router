"""Compare adaptive routing policies against single-model baselines.

Run with: .venv/bin/python benchmarks/evaluate.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from adaptive_router.config import CanaryConfig, load_config
from adaptive_router.errors import AllModelsFailed, ModelCallError
from adaptive_router.models import RouteRequest, Strategy, TaskRequirements
from adaptive_router.output import validate_output
from adaptive_router.providers import MockBehavior, MockProvider
from adaptive_router.router import Router
from adaptive_router.service import ServingService
from adaptive_router.telemetry import TelemetryStore


BEHAVIORS = {
    "local-small": MockBehavior(fail_every=7, error="timeout"),
    "hosted-fast": MockBehavior(fail_every=5, error="rate_limit"),
    "hosted-strong": MockBehavior(),
    "canary-fast": MockBehavior(fail_every=11, error="provider_error"),
}

WORKLOAD = [
    RouteRequest(prompt=f"general task {i}", task=TaskRequirements(max_output_tokens=128))
    for i in range(40)
] + [
    RouteRequest(
        prompt=f"json task {i}",
        task=TaskRequirements(require_json=True, max_output_tokens=128),
    )
    for i in range(20)
] + [
    RouteRequest(
        prompt=f"latency task {i}",
        task=TaskRequirements(latency_slo_ms=500, max_output_tokens=128),
    )
    for i in range(10)
] + [
    RouteRequest(
        prompt=f"cost task {i}",
        task=TaskRequirements(max_cost_usd=0.002, max_output_tokens=64),
    )
    for i in range(10)
]


def _provider() -> MockProvider:
    return MockProvider(BEHAVIORS)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] * (1 - (pos - lo)) + ordered[hi] * (pos - lo)


def _result(policy: str, successes: int, failures: int, cost: float, latencies: list[float]) -> dict:
    total = successes + failures
    return {
        "policy": policy,
        "requests": total,
        "successes": successes,
        "failures": failures,
        "success_rate": successes / total if total else 0.0,
        "total_cost_usd": cost,
        "avg_latency_ms": sum(latencies) / len(latencies) if latencies else 0.0,
        "p95_latency_ms": _percentile(latencies, 0.95),
    }


def run_adaptive(models, strategy: Strategy) -> dict:
    telemetry = TelemetryStore(":memory:")
    provider = _provider()
    router = Router(models, telemetry, strategy, CanaryConfig())
    service = ServingService(router, {"mock": provider}, telemetry, max_attempts=len(models))

    async def _run():
        successes = failures = 0
        cost = 0.0
        latencies: list[float] = []
        for request in WORKLOAD:
            try:
                response = await service.handle(request)
                successes += 1
                cost += sum(a.cost_usd for a in response.attempts)
                latencies.append(sum(a.latency_ms for a in response.attempts))
            except AllModelsFailed as exc:
                failures += 1
                cost += sum(a.cost_usd for a in exc.attempts)
        return _result(strategy.value, successes, failures, cost, latencies)

    try:
        return asyncio.run(_run())
    finally:
        telemetry.close()


def run_baseline(models, model_name: str) -> dict:
    provider = _provider()
    model = next(m for m in models if m.name == model_name)

    async def _run():
        successes = failures = 0
        cost = 0.0
        latencies: list[float] = []
        for request in WORKLOAD:
            try:
                response = await provider.complete(
                    model,
                    request.prompt,
                    request.task.max_output_tokens,
                    request.task.require_json,
                )
                validate_output(response.text, request.task.require_json)
                successes += 1
                cost += response.cost_usd
                latencies.append(response.latency_ms)
            except ModelCallError:
                failures += 1
        return _result(f"baseline:{model_name}", successes, failures, cost, latencies)

    return asyncio.run(_run())


def _row(result: dict) -> str:
    return (
        f"| {result['policy']:<22} | {result['success_rate']:>7.2%} | "
        f"${result['total_cost_usd']:>7.4f} | {result['avg_latency_ms']:>8.1f} | "
        f"{result['p95_latency_ms']:>8.1f} |"
    )


def main() -> None:
    config = load_config("config/models.json")
    results = [run_baseline(config.models, m.name) for m in config.models]
    results += [run_adaptive(config.models, strategy) for strategy in Strategy]

    print("| Policy                 | Success |    Cost | Avg ms   | P95 ms   |")
    print("|------------------------|---------|---------|----------|----------|")
    for result in results:
        print(_row(result))

    report_dir = Path("reports")
    report_dir.mkdir(exist_ok=True)
    (report_dir / "benchmark.json").write_text(json.dumps(results, indent=2))
    print(f"\nWrote {report_dir / 'benchmark.json'}")


if __name__ == "__main__":
    main()
