from typing import Literal
from unittest.mock import Mock

import pytest

from app.models import DeviceResponse, DeviceType
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DEFAULT_PAGE_SIZE,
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
    device_type: DeviceType = "router",
) -> DeviceResponse:
    return DeviceResponse(
        device_id=device_id,
        name=f"Device {device_id}",
        device_type=device_type,
        ip_address="192.0.2.10",
        status=status,
    )


def test_register_device(service_and_repository) -> None:
    service, _ = service_and_repository
    device = make_device("RTR-101")

    registered = service.register(device)

    assert registered == device
    assert service.get("RTR-101") == device


def test_registration_logs_event_and_safe_device_id(
    service_and_repository, monkeypatch
) -> None:
    service, _ = service_and_repository
    device = make_device("RTR-101")
    logger = Mock()
    monkeypatch.setattr("app.services.device_service.logger", logger)

    service.register(device)

    logger.info.assert_called_once_with("device_registered", device_id="RTR-101")


def test_missing_device_does_not_duplicate_handler_warning(
    service_and_repository, monkeypatch
) -> None:
    service, _ = service_and_repository
    logger = Mock()
    monkeypatch.setattr("app.services.device_service.logger", logger)

    with pytest.raises(DeviceNotFoundError):
        service.get_device("RTR-404\ninjected")

    logger.warning.assert_not_called()


def test_status_and_offline_alert_events_are_emitted_once(
    service_and_repository,
    monkeypatch,
) -> None:
    service, _ = service_and_repository
    service_logger = Mock()
    alert_logger = Mock()
    monkeypatch.setattr("app.services.device_service.logger", service_logger)
    monkeypatch.setattr("app.events.logger", alert_logger)
    service.register(make_device("RTR-101"))
    service_logger.info.reset_mock()

    service.update_status("RTR-101", "offline")
    service.update_status("RTR-101", "offline")

    service_logger.info.assert_called_once_with(
        "device_status_changed",
        device_id="RTR-101",
        status="offline",
    )
    alert_logger.info.assert_called_once_with(
        "offline_alert_created",
        device_id="RTR-101",
    )
    assert len(service.list_alerts()) == 1


def test_register_duplicate_raises_device_already_exists(
    service_and_repository,
) -> None:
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


def test_empty_device_summary(service_and_repository) -> None:
    service, _ = service_and_repository

    summary = service.get_device_summary()

    assert summary.total_devices == 0
    assert summary.online_count == 0
    assert summary.offline_count == 0
    assert summary.device_types == []


def test_populated_device_summary_counts_and_sorts_unique_types(
    service_and_repository,
) -> None:
    service, _ = service_and_repository
    service.register(make_device("SWT-201", status="offline", device_type="switch"))
    service.register(make_device("SRV-301", device_type="server"))
    service.register(make_device("RTR-101", device_type="router"))
    service.register(make_device("RTR-102", device_type="router"))

    summary = service.get_device_summary()

    assert summary.total_devices == 4
    assert summary.online_count == 3
    assert summary.offline_count == 1
    assert summary.device_types == ["router", "server", "switch"]


def test_offset_without_limit_uses_default_page_size(service_and_repository) -> None:
    service, _ = service_and_repository
    for index in range(DEFAULT_PAGE_SIZE + 3):
        service.register(make_device(f"DEV-{index:03d}"))

    devices = service.list(offset=DEFAULT_PAGE_SIZE)

    assert [device.device_id for device in devices] == [
        "DEV-020",
        "DEV-021",
        "DEV-022",
    ]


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
