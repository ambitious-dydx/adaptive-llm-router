"""FastAPI application."""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .canary import CanaryAnalyzer
from .config import CanaryConfig, load_config
from .errors import AllModelsFailed, NoEligibleModel
from .models import RouteRequest, RouteResponse, Strategy
from .providers import MockProvider, OpenAICompatibleProvider
from .router import Router
from .service import ServingService
from .telemetry import TelemetryStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def build_default_service() -> tuple[ServingService, TelemetryStore, CanaryAnalyzer]:
    config = load_config(os.getenv("ROUTER_MODELS_PATH", "config/models.json"))
    telemetry = TelemetryStore(os.getenv("ROUTER_DB_PATH", "data/telemetry.db"))
    strategy = Strategy(os.getenv("ROUTER_STRATEGY", Strategy.BALANCED.value))
    providers = {"mock": MockProvider()}
    if os.getenv("OPENAI_API_KEY"):
        providers["openai_compatible"] = OpenAICompatibleProvider.from_env()

    router = Router(config.models, telemetry, strategy, config.canary)
    service = ServingService(router, providers, telemetry)
    canary = CanaryAnalyzer(config.canary, telemetry)
    return service, telemetry, canary


def create_app(
    service: ServingService | None = None,
    telemetry: TelemetryStore | None = None,
    canary: CanaryAnalyzer | None = None,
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
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "version": __version__}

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
    async def metrics(request: Request) -> dict:
        return {
            model: stats.as_dict()
            for model, stats in request.app.state.telemetry.summary().items()
        }

    @app.get("/v1/report")
    async def report(request: Request) -> dict:
        telemetry: TelemetryStore = request.app.state.telemetry
        return {
            "generated_at": time.time(),
            "totals": telemetry.totals(),
            "models": {m: s.as_dict() for m, s in telemetry.summary().items()},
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
