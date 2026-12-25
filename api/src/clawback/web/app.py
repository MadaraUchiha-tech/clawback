"""Puts the API together: errors, logs, and the rules that hold for every request."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError
from psycopg.errors import DataError, DeadlockDetected
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..db import Pool, check_role, open_pool
from ..errors import Problematic
from . import account_routes, claim_routes, invoice_routes, supplier_routes
from . import schemas as s
from .context import App, AppState

log = logging.getLogger("clawback.web")
API = "/api"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


def create_app(settings: Settings, pool: Pool | None = None, static: Path | None = None) -> FastAPI:
    own_pool = pool or open_pool(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(check_role, own_pool)
        yield
        if pool is None:
            await run_in_threadpool(own_pool.close)

    app = FastAPI(
        title="Clawback",
        description="Finds what suppliers overcharge and gets it back.",
        lifespan=lifespan,
        docs_url=f"{API}/docs",
        openapi_url=f"{API}/openapi.json",
        redoc_url=None,
        generate_unique_id_function=lambda route: route.name,
        responses={"4XX": {"model": s.Failure}},
    )
    app.state.clawback = App(own_pool, settings)
    for router in (
        account_routes.router,
        invoice_routes.router,
        claim_routes.router,
        claim_routes.shared,
        supplier_routes.router,
    ):
        app.include_router(router, prefix=API)

    @app.get(f"{API}/health", tags=["operations"])
    def health(state: AppState) -> s.Health:
        """503 if the database can't be reached. Watch ``oldest_seconds``: it grows when the workers can't keep up."""
        with state.pool.connection(timeout=3) as db:
            row = db.execute(
                """SELECT count(*) FILTER (WHERE status = 'waiting') AS waiting,
                          coalesce(extract(epoch FROM now() - min(run_after) FILTER (WHERE status = 'waiting')), 0)
                            AS oldest,
                          count(*) FILTER (WHERE status = 'failed' AND run_after > now() - interval '1 day') AS failed
                   FROM jobs"""
            ).fetchone()
        if row is None:
            raise LookupError("no answer")
        oldest = max(float(row["oldest"]), 0)
        return s.Health(ok=True, waiting=row["waiting"], oldest_seconds=oldest, failed_today=row["failed"])

    _add_error_handlers(app)
    app.middleware("http")(_guard(settings))
    if static:
        _serve_website(app, static)
    return app


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(Problematic)
    async def explained(_: Request, error: Problematic) -> JSONResponse:
        return JSONResponse({"message": error.message}, error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        field = " ".join(str(part).replace("_", " ") for part in first["loc"][1:])
        return JSONResponse({"message": f"{field}: {first['msg']}" if field else first["msg"]}, 422)

    @app.exception_handler(DeadlockDetected)
    async def deadlock(_: Request, __: DeadlockDetected) -> JSONResponse:
        return JSONResponse({"message": "Two changes got in each other's way. Please try again."}, 409)

    @app.exception_handler(DataError)
    async def unusable(_: Request, __: DataError) -> JSONResponse:
        return JSONResponse({"message": "This contains something we can't save, such as an invisible character."}, 422)

    async def database_away(_: Request, error: Exception) -> JSONResponse:
        log.error("database unavailable", extra={"error": type(error).__name__})
        message = "The database can't be reached at the moment. Nothing was changed. Please try again."
        return JSONResponse({"message": message}, 503, {"Retry-After": "5"})

    app.add_exception_handler(OperationalError, database_away)
    app.add_exception_handler(PoolTimeout, database_away)


Next = Callable[[Request], Awaitable[Response]]


def _guard(settings: Settings) -> Callable[[Request, Next], Awaitable[Response]]:
    async def guard(request: Request, call_next: Next) -> Response:
        started = time.monotonic()
        identity = uuid.uuid4().hex[:16]
        response: Response
        if refusal := _refuse(request, settings):
            response = refusal
        else:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("request failed", extra={"request": identity, "route": _route(request)})
                response = JSONResponse({"message": f"Something went wrong on our side. Reference: {identity}"}, 500)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith(API):
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Request-Id"] = identity
        log.info("request", extra={
            "request": identity, "method": request.method, "status": response.status_code,
            "route": _route(request),
            "ms": round((time.monotonic() - started) * 1000),
        })  # fmt: skip
        return response

    return guard


def _route(request: Request) -> str | None:
    """The pattern of the address and not the address, so that links and ids stay out of the logs."""
    return getattr(request.scope.get("route"), "path", None)


def _refuse(request: Request, settings: Settings) -> JSONResponse | None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    # Browsers always send Origin with these methods, so another website can't act for someone who is signed in.
    origin = request.headers.get("origin")
    if origin is not None and origin != settings.origin:
        return JSONResponse({"message": "This request came from another website."}, 403)
    if origin is None and request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
        return JSONResponse({"message": "This request came from another website."}, 403)
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        if request.headers.get("transfer-encoding"):
            return JSONResponse({"message": "Please send the length of the request."}, 411)
    elif int(length) > settings.max_upload + 10_000:
        return JSONResponse({"message": f"This is larger than {settings.max_upload // 1_000_000} MB."}, 413)
    return None


def _serve_website(app: FastAPI, folder: Path) -> None:
    """For running everything in one container. On other hosts, a CDN does this."""
    app.mount("/assets", StaticFiles(directory=folder / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"message": "This address doesn't exist."}, 404)
        file = (folder / path).resolve()
        inside = file.is_relative_to(folder.resolve()) and file.is_file()
        headers = {"Content-Security-Policy": CONTENT_SECURITY_POLICY, "Cache-Control": "no-cache"}
        return FileResponse(file if inside else folder / "index.html", headers=headers)


class JsonLogs(logging.Formatter):
    _known = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "at": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
            **{key: value for key, value in record.__dict__.items() if key not in self._known},
        }
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def set_up_logs() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogs())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.getLogger("uvicorn.access").disabled = True  # we write our own
