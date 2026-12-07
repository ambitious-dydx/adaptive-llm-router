"""Canary comparison for a candidate model against a baseline."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .config import CanaryConfig
from .telemetry import ModelStats, TelemetryStore


@dataclass(frozen=True)
class CanaryResult:
    status: str
    reasons: list[str]
    canary: dict
    baseline: dict

    def as_dict(self) -> dict:
        return asdict(self)


def _delta_percent(candidate: float, baseline: float) -> float:
    if baseline <= 0:
        return 0.0 if candidate <= 0 else float("inf")
    return (candidate - baseline) / baseline * 100


class CanaryAnalyzer:
    def __init__(self, config: CanaryConfig, telemetry: TelemetryStore) -> None:
        self.config = config
        self.telemetry = telemetry

    def analyze(self, window_seconds: float = 3600) -> CanaryResult:
        stats = self.telemetry.summary(window_seconds=window_seconds)
        canary: ModelStats | None = stats.get(self.config.canary_model)
        baseline: ModelStats | None = stats.get(self.config.baseline_model)

        if not self.config.enabled:
            return CanaryResult("disabled", ["canary is disabled"], {}, {})
        if not canary or not baseline:
            return CanaryResult("hold", ["missing canary or baseline telemetry"], {}, {})
        if canary.requests < self.config.min_samples or baseline.requests < self.config.min_samples:
            return CanaryResult(
                "hold",
                [
                    (
                        f"insufficient samples: canary={canary.requests}, "
                        f"baseline={baseline.requests}, min={self.config.min_samples}"
                    )
                ],
                canary.as_dict(),
                baseline.as_dict(),
            )

        reasons: list[str] = []
        error_delta = canary.error_rate - baseline.error_rate
        if error_delta > self.config.max_error_rate_delta:
            reasons.append(
                f"error rate delta {error_delta:.3f} > {self.config.max_error_rate_delta:.3f}"
            )

        latency_delta = _delta_percent(canary.p95_latency_ms, baseline.p95_latency_ms)
        if latency_delta > self.config.max_p95_latency_delta_percent:
            reasons.append(
                f"p95 latency delta {latency_delta:.1f}% > "
                f"{self.config.max_p95_latency_delta_percent:.1f}%"
            )

        cost_delta = _delta_percent(canary.avg_cost_usd, baseline.avg_cost_usd)
        if cost_delta > self.config.max_avg_cost_delta_percent:
            reasons.append(
                f"avg cost delta {cost_delta:.1f}% > "
                f"{self.config.max_avg_cost_delta_percent:.1f}%"
            )

        status = "rollback" if reasons else "promote"
        if not reasons:
            reasons.append("canary is within error, latency, and cost thresholds")
        return CanaryResult(status, reasons, canary.as_dict(), baseline.as_dict())
