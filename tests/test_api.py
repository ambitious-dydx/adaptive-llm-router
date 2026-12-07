from __future__ import annotations

from fastapi.testclient import TestClient

from adaptive_router.api import create_app
from adaptive_router.canary import CanaryAnalyzer
from adaptive_router.config import CanaryConfig
from adaptive_router.models import Strategy
from adaptive_router.providers import MockBehavior, MockProvider
from adaptive_router.router import Router
from adaptive_router.service import ServingService


def _client(model_specs, telemetry, provider=None):
    provider = provider or MockProvider()
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    service = ServingService(router, {"mock": provider}, telemetry)
    canary = CanaryAnalyzer(CanaryConfig(), telemetry)
    return TestClient(create_app(service, telemetry, canary))


def test_dashboard_and_static_assets(model_specs, telemetry):
    with _client(model_specs, telemetry) as client:
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert "text/html" in dashboard.headers["content-type"]
        assert "Adaptive LLM Router" in dashboard.text
        assert "api-key" in dashboard.text
        assert dashboard.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" in dashboard.headers
        assert client.get("/dashboard").status_code == 200

        script = client.get("/static/app.js")
        assert script.status_code == 200
        assert "routeRequest" in script.text

        styles = client.get("/static/styles.css")
        assert styles.status_code == 200
        assert "--accent" in styles.text


def test_v1_requires_api_key_when_configured(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    service = ServingService(router, {"mock": MockProvider()}, telemetry)
    app = create_app(
        service,
        telemetry,
        CanaryAnalyzer(CanaryConfig(), telemetry),
        api_key="test-secret",
    )
    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 401
        assert (
            client.get("/v1/models", headers={"X-API-Key": "wrong"}).status_code == 401
        )
        assert (
            client.get("/v1/models", headers={"X-API-Key": "test-secret"}).status_code
            == 200
        )
        assert client.get("/healthz").json()["auth_enabled"] is True
        assert client.get("/dashboard").status_code == 200


def test_route_input_is_bounded(model_specs, telemetry):
    with _client(model_specs, telemetry) as client:
        too_long = client.post("/v1/route", json={"prompt": "x" * 1_000_001})
        assert too_long.status_code == 422
        too_many_tokens = client.post(
            "/v1/route",
            json={"prompt": "hello", "task": {"max_output_tokens": 32_769}},
        )
        assert too_many_tokens.status_code == 422


def test_rate_limit_returns_429(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    service = ServingService(router, {"mock": MockProvider()}, telemetry)
    app = create_app(
        service,
        telemetry,
        CanaryAnalyzer(CanaryConfig(), telemetry),
        rate_limit_per_minute=2,
    )
    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 200
        assert client.get("/v1/models").status_code == 200
        limited = client.get("/v1/models")
        assert limited.status_code == 429
        assert "retry-after" in limited.headers


def test_body_limit_returns_413(model_specs, telemetry):
    router = Router(model_specs, telemetry, Strategy.COST_FIRST)
    service = ServingService(router, {"mock": MockProvider()}, telemetry)
    app = create_app(
        service,
        telemetry,
        CanaryAnalyzer(CanaryConfig(), telemetry),
        max_body_bytes=10,
    )
    with TestClient(app) as client:
        response = client.post("/v1/route", json={"prompt": "hello"})
        assert response.status_code == 413


def test_health_models_and_route(model_specs, telemetry):
    with _client(model_specs, telemetry) as client:
        assert client.get("/healthz").json()["status"] == "ok"
        assert len(client.get("/v1/models").json()) == 3
        response = client.post("/v1/route", json={"prompt": "hello"})
        assert response.status_code == 200
        body = response.json()
        assert body["model"] == "cheap"
        assert body["attempts"][0]["success"] is True

        metrics = client.get("/v1/metrics").json()
        assert metrics["cheap"]["requests"] == 1
        report = client.get("/v1/report").json()
        assert report["totals"]["requests"] == 1
        assert client.get("/v1/canary").json()["status"] == "disabled"


def test_no_eligible_model_returns_422(model_specs, telemetry):
    with _client(model_specs, telemetry) as client:
        response = client.post(
            "/v1/route",
            json={"prompt": "hello", "task": {"max_cost_usd": 0}},
        )
        assert response.status_code == 422


def test_all_failed_returns_502(model_specs, telemetry):
    provider = MockProvider(
        {
            "cheap": MockBehavior(error="timeout"),
            "fast": MockBehavior(error="timeout"),
            "strong": MockBehavior(error="timeout"),
        }
    )
    with _client(model_specs, telemetry, provider) as client:
        response = client.post("/v1/route", json={"prompt": "hello"})
        assert response.status_code == 502
        detail = response.json()["detail"]
        assert len(detail["attempts"]) == 3
