from typing import Protocol

from app.models import (
    AlertResponse,
    DeviceAnalyticsResponse,
    DeviceResponse,
    DeviceStatus,
)


class DeviceRepository(Protocol):
    # Return read-only aggregates and alert/device joins for the analytics endpoint.
    def get_device_analytics(self) -> DeviceAnalyticsResponse: ...

    def add_device(self, device: DeviceResponse) -> DeviceResponse: ...

    def list_devices(self) -> list[DeviceResponse]: ...

    def get_device(self, device_id: str) -> DeviceResponse | None: ...

    def update_status(
        self,
        device_id: str,
        status: DeviceStatus,
    ) -> DeviceResponse | None: ...

    def save_alert(self, alert: AlertResponse) -> AlertResponse: ...

    def list_alerts(self) -> list[AlertResponse]: ...

    def delete_device(self, device_id: str) -> DeviceResponse | None: ...
