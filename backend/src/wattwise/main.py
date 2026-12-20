import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import finance, dashboard, accounts, household_settings, ingestion, ingestion_registry, reading_queries, simulation_routes
from .api_errors import ApiError, error_body
from .config import Settings
from .db import build_engine, database_ready
from .demo_assistant import VERSION as ASSISTANT_VERSION
from .local_assistant_chat import PREFIX as ASSISTANT_PREFIX, local_chat_router
from .transport import OffsetTimestamp

Scenario = Literal["normal", "empty", "partial-data", "device-disconnected", "error"]
DEMO_WEEK_START = datetime.fromisoformat("2026-10-21T00:00:00+03:00")
DEMO_DAY_START = datetime.fromisoformat("2026-10-27T00:00:00+03:00")
DEMO_PERIOD_END = datetime.fromisoformat("2026-10-28T00:00:00+03:00")
ACCOUNT_PATHS = {"accounts", "session", "sessions", "households"}
API_PREFIX = "/api/v1/"


def is_account_path(path: str) -> bool:
    return path.startswith(API_PREFIX) and path.removeprefix(API_PREFIX).split("/", 1)[0] in ACCOUNT_PATHS


class WattWiseCORS:
    def __init__(self, app, settings: Settings):
        self.public = CORSMiddleware(app, allow_origins=settings.cors_origins,
                                     allow_methods=["GET"], allow_headers=["Content-Type"])
        self.private = CORSMiddleware(app, allow_origins=settings.account_origins(),
                                      allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                                      allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"],
                                      expose_headers=["X-Request-ID", "Retry-After"])

    async def __call__(self, scope, receive, send):
        cors = self.private if is_account_path(scope.get("path", "")) else self.public
        await cors(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = build_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(title="WattWise API", version="0.1.0", lifespan=lifespan,
                  description="Persistent accounts and household settings, health, and opt-in synthetic fixtures.")
    app.state.engine = engine
    app.state.settings = settings
    app.state.account_origins = set(settings.account_origins())
    app.state.sign_in_throttle = accounts.SignInThrottle()

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = str(uuid4())
        request.state.contract_version = (
            ASSISTANT_VERSION if request.url.path.startswith(f"{ASSISTANT_PREFIX}/") else "0.1-draft"
        )
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse(error_body(request, "internal_error", "The service could not complete the request.", True), status_code=500)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        account_path = is_account_path(request.url.path)
        if account_path and any(error["type"] == "json_invalid" for error in exc.errors()):
            return JSONResponse(error_body(request, "invalid_json", "Send a valid JSON request body."), status_code=400)
        fields = []
        for error in exc.errors():
            location = error["loc"]
            if account_path and location[:1] == ("body",):
                location = location[1:]
            fields.append({"path": ".".join(map(str, location)), "code": error["type"], "message": error["msg"]})
        return JSONResponse(error_body(request, "validation_error", "Check the request fields.", field_errors=fields), status_code=422)

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
        body = error_body(request, exc.code, exc.message, exc.retry_after is not None or exc.status == 503,
                          exc.field_errors, exc.retry_after)
        return JSONResponse(body, status_code=exc.status, headers=headers)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(error_body(request, "not_found" if exc.status_code == 404 else "request_error", str(exc.detail)), status_code=exc.status_code, headers=exc.headers)

    @app.get("/api/v1/health/live", tags=["foundation"])
    def live():
        return {"status": "ok", "service": "wattwise", "version": "0.1.0", "mode": "foundation", "demoApiEnabled": settings.enable_demo_api}

    @app.get("/api/v1/health/ready", tags=["foundation"])
    def ready(request: Request):
        if not database_ready(engine):
            return JSONResponse(error_body(request, "database_not_ready", "Database unavailable or migrations not at the expected revision.", True), status_code=503)
        return {"status": "ready", "database": "ok", "schema": "current"}

    app.include_router(accounts.router)
    app.include_router(household_settings.router)
    app.include_router(ingestion_registry.router)
    app.include_router(ingestion.router)
    app.include_router(reading_queries.router)
    app.include_router(dashboard.router)
    app.include_router(finance.router)
    app.include_router(simulation_routes.owner_router)
    app.include_router(simulation_routes.writer_router)
    app.add_middleware(WattWiseCORS, settings=settings)

    if settings.enable_local_assistant:
        from .household_demo import router as household_demo_router

        app.include_router(local_chat_router(settings))
        app.include_router(household_demo_router)

    if settings.enable_demo_api:
        async def fixture(request: Request, scenario: Scenario, delay_ms: int, last_complete_day: bool = False):
            if delay_ms:
                await asyncio.sleep(delay_ms / 1000)
            try:
                data = json.loads((settings.fixture_directory / f"{scenario}.json").read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not isinstance(data.get("meta"), dict):
                    raise ValueError("Invalid fixture envelope")
                if last_complete_day and scenario != "error":
                    path = settings.fixture_directory / "periods" / "last-complete-day-contributions.json"
                    contributions = json.loads(path.read_text(encoding="utf-8"))[scenario]
                    period = contributions["period"]
                    buckets = [
                        bucket for bucket in data["trend"]["buckets"]
                        if bucket["start"] == period["start"] and bucket["endExclusive"] == period["endExclusive"]
                    ]
                    if len(buckets) != (0 if scenario == "empty" else 1):
                        raise ValueError("Fixture does not contain the selected trend bucket")
                    data["trend"].update(period=period, buckets=buckets)
                    data["contributions"] = contributions
                    data["selectedPeriodEnergy"] = {**contributions["household"], "period": period}
            except (OSError, ValueError, TypeError, KeyError):
                return JSONResponse(error_body(request, "fixture_unavailable", "The requested development fixture is unavailable."), status_code=503)
            data["meta"]["requestId"] = request.state.request_id
            if scenario == "error":
                return JSONResponse(data, status_code=503, headers={"X-WattWise-Source": "synthetic-fixture"})
            return data

        @app.get("/api/v1/demo/overview", tags=["synthetic fixtures"])
        async def demo_overview(
            request: Request,
            scenario: Scenario = "normal",
            delay_ms: int = Query(0, ge=0, le=2000),
            start: OffsetTimestamp | None = None,
            end_exclusive: Annotated[OffsetTimestamp | None, Query(alias="endExclusive")] = None,
            resolution: Literal["day"] = "day",
        ):
            if start is None and end_exclusive is None:
                return await fixture(request, scenario, delay_ms)
            if start not in (DEMO_WEEK_START, DEMO_DAY_START) or end_exclusive != DEMO_PERIOD_END:
                message = "Choose the sample week or its last complete day."
                fields = [{"path": "query", "code": "unsupported_period", "message": message}]
                return JSONResponse(
                    error_body(request, "validation_error", message, field_errors=fields),
                    status_code=422,
                )
            return await fixture(request, scenario, delay_ms, last_complete_day=start == DEMO_DAY_START)

        @app.get("/api/v1/demo/devices", tags=["synthetic fixtures"])
        async def demo_devices(request: Request, scenario: Scenario = "normal", delay_ms: int = Query(0, ge=0, le=2000)):
            result = await fixture(request, scenario, delay_ms)
            if isinstance(result, JSONResponse):
                return result
            return {key: result[key] for key in ("meta", "devices", "collector") if key in result}

    return app
