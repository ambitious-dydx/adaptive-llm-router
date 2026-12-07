from __future__ import annotations

import pytest

from adaptive_router.providers import OpenAICompatibleProvider


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "not-a-url",
        "https://user:password@example.com/v1",
    ],
)
def test_provider_base_url_must_be_http_without_credentials(url: str) -> None:
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(url, "test-key")
