from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import structlog

from app.logging_config import safe_device_id
from app.models import AlertResponse
from app.repositories.contracts import DeviceRepository

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class DeviceEvent:
    event_type: Literal["device.created", "device.updated", "device.deleted"]
    device_id: str
    occurred_at: datetime


class EventBus:
    def __init__(self) -> None:
        self._subscribers: list[Callable[[DeviceEvent], None]] = []

    def subscribe(self, handler: Callable[[DeviceEvent], None]) -> None:
        self._subscribers.append(handler)

    def publish(self, event: DeviceEvent) -> None:
        for handler in self._subscribers:
            handler(event)


def device_event(
    event_type: Literal["device.created", "device.updated", "device.deleted"],
    device_id: str,
) -> DeviceEvent:
    return DeviceEvent(
        event_type=event_type,
        device_id=device_id,
        occurred_at=datetime.now(UTC),
    )


def create_offline_alert(repository: DeviceRepository, device_id: str) -> None:
    alert = AlertResponse(
        device_id=device_id,
        message=f"Device {device_id} went offline.",
        timestamp=datetime.now(UTC),
    )
    repository.save_alert(alert)
    logger.info("offline_alert_created", device_id=safe_device_id(device_id))
