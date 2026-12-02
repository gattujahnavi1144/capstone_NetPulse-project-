from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal

from app.repositories.device_repository import InMemoryDeviceRepository
from app.models import AlertResponse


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
        occurred_at=datetime.now(timezone.utc),
    )


def create_offline_alert(repository: InMemoryDeviceRepository, device_id: str) -> None:
    alert = AlertResponse(
        device_id=device_id,
        message=f"Device {device_id} went offline.",
        timestamp=datetime.now(timezone.utc),
    )
    repository.save_alert(alert)
