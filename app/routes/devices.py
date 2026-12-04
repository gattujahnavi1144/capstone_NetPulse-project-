from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, Query, status

from app.auth import get_current_user, require_admin
from app.logging_config import safe_device_id
from app.models import (
    AlertResponse,
    DeviceAnalyticsResponse,
    DeviceCreate,
    DeviceProbeResponse,
    DeviceResponse,
    DeviceStatus,
    DeviceSummaryResponse,
    DeviceType,
    HealthResponse,
    StatusUpdate,
)
from app.repositories.contracts import DeviceRepository
from app.repositories.sqlalchemy_device_repository import (
    get_sqlalchemy_device_repository,
)
from app.services.device_service import DeviceService
from app.services.probe import simulate_device_probe

logger = structlog.get_logger(__name__)

router = APIRouter()


def get_device_service(
    repository: DeviceRepository = Depends(get_sqlalchemy_device_repository),
) -> DeviceService:
    return DeviceService(repository)


@router.get(
    "/analytics/devices",
    response_model=DeviceAnalyticsResponse,
    tags=["analytics"],
    dependencies=[Depends(get_current_user)],
)
def get_device_analytics(
    service: DeviceService = Depends(get_device_service),
) -> DeviceAnalyticsResponse:
    """Return database-derived device and alert analytics without modifying data."""
    return service.get_analytics()


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["devices"],
    dependencies=[Depends(require_admin)],
    responses={
        status.HTTP_409_CONFLICT: {
            "description": "A device with this ID already exists."
        },
    },
)
def create_device(
    device_input: DeviceCreate,
    service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    device_id = device_input.device_id or str(uuid4())
    device = DeviceResponse(
        device_id=device_id,
        **device_input.model_dump(exclude={"device_id"}),
    )
    logger.info(
        "device_registration_requested",
        device_id=safe_device_id(device.device_id),
    )
    return service.register(device)


@router.get(
    "/devices",
    response_model=list[DeviceResponse],
    tags=["devices"],
    dependencies=[Depends(get_current_user)],
)
def list_devices(
    status_filter: DeviceStatus | None = Query(default=None, alias="status"),
    device_type: DeviceType | None = None,
    search: str | None = None,
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int | None = Query(default=None, ge=0),
    service: DeviceService = Depends(get_device_service),
) -> list[DeviceResponse]:
    return service.list(
        status=status_filter,
        device_type=device_type,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/devices/summary",
    response_model=DeviceSummaryResponse,
    tags=["devices"],
    dependencies=[Depends(get_current_user)],
)
def get_device_summary(
    service: DeviceService = Depends(get_device_service),
) -> DeviceSummaryResponse:
    return service.get_device_summary()


@router.get(
    "/devices/{device_id}/probe",
    response_model=DeviceProbeResponse,
    tags=["devices"],
    dependencies=[Depends(get_current_user)],
    responses={status.HTTP_404_NOT_FOUND: {"description": "Device not found."}},
)
async def probe_device(
    device_id: str,
    service: DeviceService = Depends(get_device_service),
) -> DeviceProbeResponse:
    service.get_device(device_id)
    return await simulate_device_probe(device_id)


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    tags=["devices"],
    dependencies=[Depends(get_current_user)],
    responses={status.HTTP_404_NOT_FOUND: {"description": "Device not found."}},
)
def get_device(
    device_id: str,
    service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    return service.get(device_id)


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    tags=["devices"],
    dependencies=[Depends(require_admin)],
    responses={status.HTTP_404_NOT_FOUND: {"description": "Device not found."}},
)
def update_device_status(
    device_id: str,
    status_update: StatusUpdate,
    service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    return service.update_status(device_id, status_update.status)


@router.get(
    "/alerts",
    response_model=list[AlertResponse],
    tags=["alerts"],
    dependencies=[Depends(get_current_user)],
)
def list_alerts(
    service: DeviceService = Depends(get_device_service),
) -> list[AlertResponse]:
    return service.list_alerts()


@router.get("/health", response_model=HealthResponse, tags=["health"])
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")
