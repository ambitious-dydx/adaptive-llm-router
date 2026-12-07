"""Shared domain models for routing, providers, and API responses."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Strategy(str, Enum):
    COST_FIRST = "cost_first"
    LATENCY_FIRST = "latency_first"
    QUALITY_FIRST = "quality_first"
    BALANCED = "balanced"


class QualityTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ModelSpec(BaseModel):
    """A model in the serving registry."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(default="mock", min_length=1, max_length=64)
    model_id: str = Field(min_length=1, max_length=256)
    input_cost_per_1k: float = Field(default=0.0, ge=0, le=10_000, allow_inf_nan=False)
    output_cost_per_1k: float = Field(default=0.0, ge=0, le=10_000, allow_inf_nan=False)
    avg_latency_ms: float = Field(gt=0, le=3_600_000, allow_inf_nan=False)
    p95_latency_ms: float = Field(gt=0, le=3_600_000, allow_inf_nan=False)
    quality_score: float = Field(ge=0, le=1, allow_inf_nan=False)
    capabilities: list[str] = Field(default_factory=list, max_length=32)
    max_context: int = Field(default=8192, gt=0, le=10_000_000)
    enabled: bool = True

    def estimated_cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens / 1000 * self.input_cost_per_1k
            + output_tokens / 1000 * self.output_cost_per_1k
        )


class TaskRequirements(BaseModel):
    """What the caller needs from a model."""

    model_config = ConfigDict(extra="forbid")

    task: str = Field(default="general", min_length=1, max_length=64)
    quality: QualityTier = QualityTier.MEDIUM
    max_cost_usd: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)
    latency_slo_ms: float | None = Field(
        default=None, gt=0, le=3_600_000, allow_inf_nan=False
    )
    max_output_tokens: int = Field(default=512, gt=0, le=32_768)
    required_capabilities: list[str] = Field(default_factory=list, max_length=32)
    require_json: bool = False


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=1_000_000)
    task: TaskRequirements = Field(default_factory=TaskRequirements)


class ModelUsage(BaseModel):
    input_tokens: int = Field(default=0, ge=0, le=10_000_000)
    output_tokens: int = Field(default=0, ge=0, le=10_000_000)


class ModelResponse(BaseModel):
    text: str = Field(max_length=2_000_000)
    model: str = Field(max_length=128)
    model_id: str = Field(max_length=256)
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    cost_usd: float = Field(ge=0, allow_inf_nan=False)
    usage: ModelUsage = Field(default_factory=ModelUsage)
    raw: dict | None = None


class RouteDecision(BaseModel):
    model: ModelSpec
    strategy: Strategy
    estimated_cost_usd: float
    estimated_latency_ms: float
    score: float
    reason: str
    candidates: list[str] = Field(default_factory=list)
    fallbacks: list[str] = Field(default_factory=list)
    canary: bool = False


class AttemptRecord(BaseModel):
    model: str = Field(max_length=128)
    success: bool
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    cost_usd: float = Field(ge=0, allow_inf_nan=False)
    error: str | None = Field(default=None, max_length=2000)
    error_type: str | None = Field(default=None, max_length=64)


class RouteResponse(BaseModel):
    request_id: str
    text: str
    model: str
    model_id: str
    strategy: Strategy
    latency_ms: float
    cost_usd: float
    usage: ModelUsage
    attempts: list[AttemptRecord]
    canary: bool = False
