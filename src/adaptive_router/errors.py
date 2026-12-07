"""Typed errors used across routing, providers, and the service layer."""

from __future__ import annotations


class RouterError(Exception):
    """Base class for router errors."""


class NoEligibleModel(RouterError):
    """No model satisfies the task requirements."""


class ModelCallError(RouterError):
    """A provider call failed and the router may try a fallback."""

    error_type = "model_call_error"


class ModelTimeout(ModelCallError):
    error_type = "timeout"


class RateLimitError(ModelCallError):
    error_type = "rate_limit"


class InvalidOutput(ModelCallError):
    error_type = "invalid_output"


class ProviderError(ModelCallError):
    error_type = "provider_error"


class AllModelsFailed(RouterError):
    """Every candidate model failed."""

    def __init__(self, attempts: list) -> None:
        self.attempts = attempts
        super().__init__(f"all {len(attempts)} model attempt(s) failed")
