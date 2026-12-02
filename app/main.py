from fastapi import FastAPI

from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import router as devices_router
from app.services.device_service import DeviceService


def create_app() -> FastAPI:
    app = FastAPI(title="NetPulse API", version="0.1.0")
    repository = InMemoryDeviceRepository()
    app.state.device_repository = repository
    app.state.device_service = DeviceService(repository)
    app.include_router(devices_router)
    return app


app = create_app()
