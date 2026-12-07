"""Configuration loading for the router."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .models import ModelSpec


class CanaryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    baseline_model: str = ""
    canary_model: str = ""
    traffic_percent: float = Field(default=10.0, ge=0, le=100)
    min_samples: int = Field(default=20, ge=1)
    max_error_rate_delta: float = Field(default=0.05, ge=0)
    max_p95_latency_delta_percent: float = Field(default=25.0, ge=0)
    max_avg_cost_delta_percent: float = Field(default=20.0, ge=0)


class RouterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: list[ModelSpec]
    canary: CanaryConfig = Field(default_factory=CanaryConfig)

    @classmethod
    def from_file(cls, path: str | Path) -> "RouterConfig":
        data = json.loads(Path(path).read_text())
        return cls.model_validate(data)


def load_config(path: str | Path) -> RouterConfig:
    return RouterConfig.from_file(path)
