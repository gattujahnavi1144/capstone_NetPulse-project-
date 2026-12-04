import re
import sqlite3
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.config import CORS_ORIGINS
from app.db.database import Base, engine
from app.logging_config import configure_logging, safe_device_id
from app.routes.auth import router as auth_router
from app.routes.devices import router as devices_router
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNameAlreadyExistsError,
    DeviceNotFoundError,
)

_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    Base.metadata.create_all(bind=engine)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="NetPulse API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(CORS_ORIGINS),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error_handler(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        safe_errors = []
        for error_item in error.errors():
            safe_item = dict(error_item)
            if "password" in safe_item.get("loc", ()):
                safe_item["input"] = "***"
            safe_errors.append(safe_item)
        return JSONResponse(
            status_code=422,
            content={"detail": jsonable_encoder(safe_errors)},
        )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        structlog.contextvars.clear_contextvars()
        started_at = time.perf_counter()
        supplied_request_id = request.headers.get("X-Request-ID", "")
        request_id = (
            supplied_request_id
            if _REQUEST_ID_PATTERN.fullmatch(supplied_request_id)
            else uuid.uuid4().hex
        )
        structlog.contextvars.bind_contextvars(request_id=request_id)
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            return response
        except Exception as error:
            logger.exception(
                "request_failed",
                error_type=type(error).__name__,
            )
            raise
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", request.url.path)
            duration_ms = (time.perf_counter() - started_at) * 1000
            try:
                logger.info(
                    "request_completed",
                    method=request.method,
                    path=path,
                    status_code=status_code,
                    duration_ms=round(duration_ms, 3),
                )
            finally:
                structlog.contextvars.clear_contextvars()

    # Convert backend duplicate errors to the project's existing HTTP 409 responses.
    # DeviceNameAlreadyExistsError is a subclass, so distinguish it from ID conflicts.
    # Return a clear detail message and log safe identifiers, not the submitted body.
    @app.exception_handler(DeviceAlreadyExistsError)
    async def device_already_exists_handler(
        request: Request,
        error: DeviceAlreadyExistsError,
    ) -> JSONResponse:
        logger.warning(
            "domain_error",
            error_type=type(error).__name__,
            device_id=safe_device_id(error.args[0]) if error.args else "unknown",
        )
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Device name already exists"
                if isinstance(error, DeviceNameAlreadyExistsError)
                else "Device already exists"
            },
        )

    # Database constraints are the final duplicate guard if a write bypasses the
    # service's precheck. Recognize only the known SQLite name-index and ID failures,
    # then reuse the existing conflict handler so response bodies remain consistent.
    # Re-raise unrelated integrity errors instead of misreporting them as duplicates
    # or exposing raw database error text to the client.
    @app.exception_handler(IntegrityError)
    async def device_integrity_error_handler(
        request: Request, error: IntegrityError
    ) -> JSONResponse:
        if isinstance(error.orig, sqlite3.IntegrityError):
            message = str(error.orig)
            if (
                message
                == "UNIQUE constraint failed: index 'uq_devices_normalized_name'"
            ):
                return await device_already_exists_handler(
                    request, DeviceNameAlreadyExistsError()
                )
            if message == "UNIQUE constraint failed: devices.device_id":
                return await device_already_exists_handler(
                    request, DeviceAlreadyExistsError()
                )
        raise error

    # Translate DeviceNotFoundError from service lookups into HTTP 404 with the
    # existing "Device not found" detail. Log the safe ID for request tracing;
    # do not expose SQL statements or other database internals in the response.
    @app.exception_handler(DeviceNotFoundError)
    async def device_not_found_handler(
        request: Request,
        error: DeviceNotFoundError,
    ) -> JSONResponse:
        logger.warning(
            "domain_error",
            error_type=type(error).__name__,
            device_id=safe_device_id(error.args[0]) if error.args else "unknown",
        )
        return JSONResponse(
            status_code=404,
            content={"detail": "Device not found"},
        )

    app.include_router(auth_router)
    app.include_router(devices_router)
    return app


app = create_app()
