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

    name: str
    provider: str = "mock"
    model_id: str
    input_cost_per_1k: float = Field(default=0.0, ge=0)
    output_cost_per_1k: float = Field(default=0.0, ge=0)
    avg_latency_ms: float = Field(gt=0)
    p95_latency_ms: float = Field(gt=0)
    quality_score: float = Field(ge=0, le=1)
    capabilities: list[str] = Field(default_factory=list)
    max_context: int = Field(default=8192, gt=0)
    enabled: bool = True

    def estimated_cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens / 1000 * self.input_cost_per_1k
            + output_tokens / 1000 * self.output_cost_per_1k
        )


class TaskRequirements(BaseModel):
    """What the caller needs from a model."""

    model_config = ConfigDict(extra="forbid")

    task: str = "general"
    quality: QualityTier = QualityTier.MEDIUM
    max_cost_usd: float | None = Field(default=None, ge=0)
    latency_slo_ms: float | None = Field(default=None, gt=0)
    max_output_tokens: int = Field(default=512, gt=0)
    required_capabilities: list[str] = Field(default_factory=list)
    require_json: bool = False


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1)
    task: TaskRequirements = Field(default_factory=TaskRequirements)


class ModelUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class ModelResponse(BaseModel):
    text: str
    model: str
    model_id: str
    latency_ms: float
    cost_usd: float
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
    model: str
    success: bool
    latency_ms: float
    cost_usd: float
    error: str | None = None
    error_type: str | None = None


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
