"""Small shared helpers."""

from __future__ import annotations


def estimate_tokens(text: str) -> int:
    """Cheap token estimate used before a provider reports exact usage."""

    return max(1, len(text) // 4)
