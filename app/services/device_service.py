from __future__ import annotations

from app.events import create_offline_alert
from app.models import AlertResponse, DeviceCreate, DeviceResponse, DeviceStatus
from app.repositories.device_repository import InMemoryDeviceRepository


class DeviceAlreadyExistsError(Exception):
    """Raised when a device with the requested ID is already registered."""


class DeviceNotFoundError(Exception):
    """Raised when a requested device does not exist."""


class DeviceService:
    def __init__(self, repository: InMemoryDeviceRepository) -> None:
        self._repository = repository

    def register(self, device: DeviceResponse) -> DeviceResponse:
        if self._repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError(device.device_id)
        return self._repository.add_device(device)

    def list(self) -> list[DeviceResponse]:
        return self._repository.list_devices()

    def list_alerts(self) -> list[AlertResponse]:
        return self._repository.list_alerts()

    def get(self, device_id: str) -> DeviceResponse:
        device = self._repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError(device_id)
        return device

    def update(self, device_id: str, device_input: DeviceCreate) -> DeviceResponse:
        current = self.get(device_id)
        updated = DeviceResponse(
            device_id=current.device_id,
            **device_input.model_dump(exclude={"device_id"}),
        )
        return self._repository.add_device(updated)

    def update_status(self, device_id: str, new_status: DeviceStatus) -> DeviceResponse:
        current = self.get(device_id)
        updated = self._repository.update_status(device_id, new_status)
        if updated is None:
            raise DeviceNotFoundError(device_id)
        if current.status == "online" and new_status == "offline":
            create_offline_alert(self._repository, device_id)
        return updated

    def delete(self, device_id: str) -> None:
        if self._repository.delete_device(device_id) is None:
            raise DeviceNotFoundError(device_id)
