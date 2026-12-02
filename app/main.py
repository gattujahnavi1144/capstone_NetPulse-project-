from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import router as devices_router
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


def create_app() -> FastAPI:
    app = FastAPI(title="NetPulse API", version="0.1.0")
    repository = InMemoryDeviceRepository()
    app.state.device_repository = repository
    app.state.device_service = DeviceService(repository)

    @app.exception_handler(DeviceAlreadyExistsError)
    async def device_already_exists_handler(
        request: Request,
        error: DeviceAlreadyExistsError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": "Device already exists"},
        )

    @app.exception_handler(DeviceNotFoundError)
    async def device_not_found_handler(
        request: Request,
        error: DeviceNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": "Device not found"},
        )

    app.include_router(devices_router)
    return app


app = create_app()
