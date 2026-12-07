"""OpenAI-compatible HTTP provider."""

from __future__ import annotations

import os
import time
from urllib.parse import urlparse

import httpx

from ..errors import ModelTimeout, ProviderError, RateLimitError
from ..models import ModelResponse, ModelSpec, ModelUsage
from .base import Provider

MAX_PROVIDER_RESPONSE_BYTES = 2_000_000


class OpenAICompatibleProvider(Provider):
    name = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("OPENAI_BASE_URL must be an absolute http(s) URL")
        if parsed.username or parsed.password:
            raise ValueError("OPENAI_BASE_URL must not contain credentials")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=False
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def complete(
        self,
        model: ModelSpec,
        prompt: str,
        max_tokens: int,
        require_json: bool = False,
    ) -> ModelResponse:
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not set")

        payload = {
            "model": model.model_id,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        start = time.perf_counter()
        try:
            response = await self.client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise ModelTimeout(f"{model.name} timed out") from exc
        except httpx.RequestError as exc:
            raise ProviderError(f"{model.name} request failed: {exc}") from exc

        latency_ms = (time.perf_counter() - start) * 1000
        if response.status_code == 429:
            raise RateLimitError(f"{model.name} rate limited")
        if response.status_code >= 400:
            raise ProviderError(f"{model.name} returned HTTP {response.status_code}")
        if len(response.content) > MAX_PROVIDER_RESPONSE_BYTES:
            raise ProviderError(f"{model.name} response exceeded the size limit")

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"{model.name} returned invalid JSON") from exc
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{model.name} returned an unexpected response shape") from exc

        usage_data = data.get("usage") or {}
        usage = ModelUsage(
            input_tokens=int(usage_data.get("prompt_tokens") or max(1, len(prompt) // 4)),
            output_tokens=int(usage_data.get("completion_tokens") or max(1, len(text) // 4)),
        )
        return ModelResponse(
            text=text,
            model=model.name,
            model_id=model.model_id,
            latency_ms=latency_ms,
            cost_usd=model.estimated_cost(usage.input_tokens, usage.output_tokens),
            usage=usage,
            raw=data,
        )

    @classmethod
    def from_env(cls, prefix: str = "") -> OpenAICompatibleProvider:
        p = prefix.rstrip("_") + "_" if prefix else ""
        return cls(
            base_url=os.getenv(f"{p}OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key=os.getenv(f"{p}OPENAI_API_KEY", ""),
        )
