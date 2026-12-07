"""Output validation shared by providers and the service layer."""

from __future__ import annotations

import json

from .errors import InvalidOutput


def validate_output(text: str, require_json: bool = False) -> str:
    """Reject empty output and, when requested, non-JSON output."""

    if not text or not text.strip():
        raise InvalidOutput("model returned empty output")

    if require_json:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InvalidOutput(f"model returned invalid JSON: {exc.msg}") from exc
        if not isinstance(parsed, (dict, list)):
            raise InvalidOutput("JSON output must be an object or array")

    return text
