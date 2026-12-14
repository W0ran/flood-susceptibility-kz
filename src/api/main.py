"""Run: uvicorn src.api.main:app --host 127.0.0.1 --port 8000."""

from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from .config import Settings
from .database import Database
from .errors import APIError, error_response
from .rasters import RasterStore
from .routers import health, router
from .schemas import ErrorResponse


def create_app(settings=None, database=None):
    settings = settings or Settings()
    database = database or Database(settings)

    @asynccontextmanager
    async def lifespan(instance):
        database.open()
        try:
            yield
        finally:
            database.close()

    app = FastAPI(
        title="Flood Susceptibility KZ",
        version="1.0.0",
        lifespan=lifespan,
        description="Versioned susceptibility results. RF scores are uncalibrated sampling "
        "scores, not probabilities of a future flood. Real results only by default.",
        responses={s: {"model": ErrorResponse} for s in (403, 404, 409, 422, 500, 501, 503)},
    )
    app.state.settings, app.state.database = settings, database
    app.state.rasters = RasterStore(settings)

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = uuid4().hex
        try:
            response = await call_next(request)
        except APIError as exc:
            response = error_response(request, exc.status, exc.code, exc.message)
        except (psycopg.Error, PoolTimeout, TooManyRequests):
            response = error_response(
                request, 503, "database_unavailable", "Database is unavailable"
            )
        except Exception:
            response = error_response(request, 500, "internal_error", "Internal server error")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(APIError)
    async def domain_error(request, exc):
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return error_response(request, 422, "invalid_parameters", "Invalid request parameters")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(request, exc.status_code, "http_error", "Request cannot be served")

    app.include_router(health)
    app.include_router(router)
    if settings.cors_origins:
        # Outer layer also supplies CORS headers on safe error responses.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET"],
            allow_headers=["Accept", "Content-Type"],
            allow_credentials=False,
            expose_headers=[
                "X-Request-ID",
                "ETag",
                "Content-Disposition",
                "X-Data-Kind",
                "X-Run-ID",
                "X-Model-ID",
                "X-Classification-ID",
            ],
        )
    return app


app = create_app()
