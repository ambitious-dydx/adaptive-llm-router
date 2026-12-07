"""Provider interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import ModelResponse, ModelSpec


class Provider(ABC):
    """A model provider that can execute one completion."""

    name: str = "provider"

    @abstractmethod
    async def complete(
        self,
        model: ModelSpec,
        prompt: str,
        max_tokens: int,
        require_json: bool = False,
    ) -> ModelResponse:
        raise NotImplementedError
