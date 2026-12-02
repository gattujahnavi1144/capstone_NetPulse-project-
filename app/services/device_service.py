from __future__ import annotations

import structlog

from app.events import create_offline_alert
from app.logging_config import safe_device_id
from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceSummaryResponse,
)
from app.repositories.contracts import DeviceRepository

logger = structlog.get_logger(__name__)


class DeviceAlreadyExistsError(Exception):
    """Raised when a device with the requested ID is already registered."""


class DeviceNotFoundError(Exception):
    """Raised when a requested device does not exist."""


class DeviceService:
    def __init__(self, repository: DeviceRepository) -> None:
        self._repository = repository

    def register(self, device: DeviceResponse) -> DeviceResponse:
        if self._repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError(device.device_id)
        registered = self._repository.add_device(device)
        logger.info("device_registered", device_id=safe_device_id(device.device_id))
        return registered

    def list(self) -> list[DeviceResponse]:
        return self._repository.list_devices()

    def get_device_summary(self) -> DeviceSummaryResponse:
        devices = self._repository.list_devices()
        status_counts = {"online": 0, "offline": 0}
        device_types: set[str] = set()

        for device in devices:
            status_counts[device.status] += 1
            device_types.add(device.device_type)

        return DeviceSummaryResponse(
            total_devices=len(devices),
            online_count=status_counts["online"],
            offline_count=status_counts["offline"],
            device_types=sorted(device_types),
        )

    def list_alerts(self) -> list[AlertResponse]:
        return self._repository.list_alerts()

    def get_device(self, device_id: str) -> DeviceResponse:
        device = self._repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError(device_id)
        return device

    def get(self, device_id: str) -> DeviceResponse:
        return self.get_device(device_id)

    def update(self, device_id: str, device_input: DeviceCreate) -> DeviceResponse:
        current = self.get_device(device_id)
        updated = DeviceResponse(
            device_id=current.device_id,
            **device_input.model_dump(exclude={"device_id"}),
        )
        return self._repository.add_device(updated)

    def update_status(self, device_id: str, new_status: DeviceStatus) -> DeviceResponse:
        current = self.get_device(device_id)
        updated = self._repository.update_status(device_id, new_status)
        if updated is None:
            raise DeviceNotFoundError(device_id)
        if current.status == "online" and new_status == "offline":
            create_offline_alert(self._repository, device_id)
        if current.status != new_status:
            logger.info(
                "device_status_changed",
                device_id=safe_device_id(device_id),
                status=new_status,
            )
        return updated

    def delete(self, device_id: str) -> None:
        if self._repository.delete_device(device_id) is None:
            raise DeviceNotFoundError(device_id)
