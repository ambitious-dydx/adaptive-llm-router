"""FastAPI application."""

from __future__ import annotations

import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .canary import CanaryAnalyzer
from .config import CanaryConfig, load_config
from .errors import AllModelsFailed, NoEligibleModel
from .models import RouteRequest, RouteResponse, Strategy
from .providers import MockProvider, OpenAICompatibleProvider
from .ratelimit import SlidingWindowLimiter
from .router import Router
from .service import ServingService
from .telemetry import TelemetryStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def build_default_service() -> tuple[ServingService, TelemetryStore, CanaryAnalyzer]:
    config = load_config(os.getenv("ROUTER_MODELS_PATH", "config/models.json"))
    telemetry = TelemetryStore(
        os.getenv("ROUTER_DB_PATH", "data/telemetry.db"),
        max_rows=int(os.getenv("ROUTER_MAX_TELEMETRY_ROWS", "100000")),
    )
    strategy = Strategy(os.getenv("ROUTER_STRATEGY", Strategy.BALANCED.value))
    providers = {"mock": MockProvider()}
    if os.getenv("OPENAI_API_KEY"):
        providers["openai_compatible"] = OpenAICompatibleProvider.from_env()

    router = Router(
        config.models,
        telemetry,
        strategy,
        config.canary,
        max_cost_per_request=float(os.getenv("ROUTER_MAX_COST_PER_REQUEST", "1.0")),
    )
    service = ServingService(router, providers, telemetry)
    canary = CanaryAnalyzer(config.canary, telemetry)
    return service, telemetry, canary


def create_app(
    service: ServingService | None = None,
    telemetry: TelemetryStore | None = None,
    canary: CanaryAnalyzer | None = None,
    api_key: str | None = None,
    rate_limit_per_minute: int | None = None,
    max_body_bytes: int | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if service is None:
            built_service, built_telemetry, built_canary = build_default_service()
            app.state.service = built_service
            app.state.telemetry = built_telemetry
            app.state.canary = built_canary
        else:
            app.state.service = service
            app.state.telemetry = telemetry
            app.state.canary = canary
        yield

    app = FastAPI(
        title="Adaptive LLM Router",
        version=__version__,
        description="Adaptive multi-model serving and cost optimization.",
        lifespan=lifespan,
    )
    app.state.api_key = api_key if api_key is not None else os.getenv("ROUTER_API_KEY")
    rate_limit_per_minute = (
        int(os.getenv("ROUTER_RATE_LIMIT_PER_MINUTE", "120"))
        if rate_limit_per_minute is None
        else rate_limit_per_minute
    )
    max_body_bytes = (
        int(os.getenv("ROUTER_MAX_BODY_BYTES", "5000000"))
        if max_body_bytes is None
        else max_body_bytes
    )
    app.state.rate_limiter = (
        SlidingWindowLimiter(rate_limit_per_minute) if rate_limit_per_minute > 0 else None
    )
    app.state.max_body_bytes = max_body_bytes
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/v1/"):
            limiter: SlidingWindowLimiter | None = request.app.state.rate_limiter
            if limiter is not None:
                key = request.client.host if request.client else "unknown"
                allowed, retry_after = limiter.allow(key)
                if not allowed:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "rate limit exceeded"},
                        headers={"Retry-After": str(int(retry_after) + 1)},
                    )

        if request.method in {"POST", "PUT", "PATCH"}:
            raw_length = request.headers.get("content-length")
            if raw_length:
                try:
                    length = int(raw_length)
                except ValueError:
                    return JSONResponse(
                        status_code=400, content={"detail": "invalid Content-Length"}
                    )
                if length > request.app.state.max_body_bytes:
                    return JSONResponse(
                        status_code=413, content={"detail": "request body too large"}
                    )

        configured_key = request.app.state.api_key
        if path.startswith("/v1/") and configured_key:
            provided = request.headers.get("x-api-key")
            if not provided or not secrets.compare_digest(provided, configured_key):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "missing or invalid X-API-Key"},
                    headers={"WWW-Authenticate": "ApiKey"},
                )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if path in {"/", "/dashboard"} or path.startswith("/static/"):
            response.headers.setdefault(
                "Content-Security-Policy",
                (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
                    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
                ),
            )
        return response

    @app.get("/", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/healthz")
    async def healthz(request: Request) -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "auth_enabled": bool(request.app.state.api_key),
        }

    @app.get("/v1/models")
    async def models(request: Request) -> list[dict]:
        return [m.model_dump() for m in request.app.state.service.router.models]

    @app.post("/v1/route", response_model=RouteResponse)
    async def route(payload: RouteRequest, request: Request) -> RouteResponse:
        try:
            return await request.app.state.service.handle(payload)
        except NoEligibleModel as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except AllModelsFailed as exc:
            raise HTTPException(
                status_code=502,
                detail={
                    "message": str(exc),
                    "attempts": [attempt.model_dump() for attempt in exc.attempts],
                },
            ) from exc

    @app.get("/v1/metrics")
    async def metrics(
        request: Request,
        window_seconds: int = Query(default=86_400, ge=60, le=2_592_000),
    ) -> dict:
        return {
            model: stats.as_dict()
            for model, stats in request.app.state.telemetry.summary(
                window_seconds=window_seconds
            ).items()
        }

    @app.get("/v1/report")
    async def report(
        request: Request,
        window_seconds: int = Query(default=86_400, ge=60, le=2_592_000),
    ) -> dict:
        telemetry: TelemetryStore = request.app.state.telemetry
        return {
            "generated_at": time.time(),
            "window_seconds": window_seconds,
            "totals": telemetry.totals(window_seconds=window_seconds),
            "models": {
                m: s.as_dict()
                for m, s in telemetry.summary(window_seconds=window_seconds).items()
            },
        }

    @app.get("/v1/canary")
    async def canary_status(request: Request) -> dict:
        analyzer: CanaryAnalyzer | None = request.app.state.canary
        if analyzer is None:
            return CanaryAnalyzer(CanaryConfig(), request.app.state.telemetry).analyze().as_dict()
        return analyzer.analyze().as_dict()

    @app.get("/v1/requests")
    async def recent_requests(request: Request) -> list[dict]:
        return request.app.state.telemetry.recent()

    return app


app = create_app()
