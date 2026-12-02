from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import re
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import structlog

from app.db import models
from app.db.database import Base, engine
from app.logging_config import configure_logging
from app.routes.devices import router as devices_router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError
from app.logging_config import safe_device_id

_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    Base.metadata.create_all(bind=engine)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="NetPulse API", version="0.1.0", lifespan=lifespan)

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
            content={"detail": "Device already exists"},
        )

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

    app.include_router(devices_router)
    return app


app = create_app()
