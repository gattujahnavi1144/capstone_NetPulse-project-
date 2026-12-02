from typing import Literal

import pytest

from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def service_and_repository() -> tuple[DeviceService, InMemoryDeviceRepository]:
    repository = InMemoryDeviceRepository()
    return DeviceService(repository), repository


def make_device(
    device_id: str,
    status: Literal["online", "offline"] = "online",
) -> DeviceResponse:
    return DeviceResponse(
        device_id=device_id,
        name=f"Device {device_id}",
        device_type="router",
        ip_address="192.0.2.10",
        status=status,
    )


def test_register_device(service_and_repository) -> None:
    service, _ = service_and_repository
    device = make_device("RTR-101")

    registered = service.register(device)

    assert registered == device
    assert service.get("RTR-101") == device


def test_register_duplicate_raises_device_already_exists(service_and_repository) -> None:
    service, _ = service_and_repository
    device = make_device("RTR-101")
    service.register(device)

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_missing_device_raises_device_not_found(service_and_repository) -> None:
    service, _ = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.get("RTR-404")

    with pytest.raises(DeviceNotFoundError):
        service.update_status("RTR-404", "offline")


def test_initial_offline_registration_creates_no_alert(service_and_repository) -> None:
    service, _ = service_and_repository

    service.register(make_device("RTR-101", status="offline"))

    assert service.list_alerts() == []


def test_online_to_offline_creates_one_alert(service_and_repository) -> None:
    service, _ = service_and_repository
    service.register(make_device("RTR-101"))

    updated = service.update_status("RTR-101", "offline")
    alerts = service.list_alerts()

    assert updated.status == "offline"
    assert len(alerts) == 1
    assert alerts[0].device_id == "RTR-101"


def test_repeated_offline_update_keeps_one_alert(service_and_repository) -> None:
    service, _ = service_and_repository
    service.register(make_device("RTR-101"))

    service.update_status("RTR-101", "offline")
    service.update_status("RTR-101", "offline")

    assert len(service.list_alerts()) == 1
