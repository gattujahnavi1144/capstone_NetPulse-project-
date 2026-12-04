from datetime import UTC

from app.models import (
    AlertResponse,
    DeviceAlertCount,
    DeviceAnalyticsResponse,
    DeviceResponse,
    DeviceStatus,
    DeviceStatusCount,
    DeviceTypeCount,
    DeviceTypeStatusCount,
    LatestDeviceAlert,
)


class InMemoryDeviceRepository:
    """Process-local device and alert storage, reset whenever the process restarts."""

    def __init__(self) -> None:
        self._devices: dict[str, DeviceResponse] = {}
        self._alerts: list[AlertResponse] = []

    def add_device(self, device: DeviceResponse) -> DeviceResponse:
        stored_device = device.model_copy(deep=True)
        self._devices[stored_device.device_id] = stored_device
        return stored_device.model_copy(deep=True)

    def list_devices(self) -> list[DeviceResponse]:
        return [device.model_copy(deep=True) for device in self._devices.values()]

    # Mirror SQL analytics in tests without a database; IDs are absent from this alert model.
    def get_device_analytics(self) -> DeviceAnalyticsResponse:
        devices = self.list_devices()
        alerts = self.list_alerts()
        type_counts: dict[str, tuple[str, int]] = {}
        status_counts: dict[str, int] = {}
        type_status_counts: dict[tuple[str, str], tuple[str, int]] = {}
        alerts_by_device: dict[str, list[AlertResponse]] = {}

        for device in devices:
            type_key = device.device_type.strip().casefold()
            display_type, count = type_counts.get(type_key, (device.device_type.strip(), 0))
            type_counts[type_key] = (display_type, count + 1)
            status_counts[device.status] = status_counts.get(device.status, 0) + 1
            if type_key and device.status in {"online", "offline"}:
                key = (type_key, device.status)
                display_type, count = type_status_counts.get(
                    key, (device.device_type.strip(), 0)
                )
                type_status_counts[key] = (display_type, count + 1)
        for alert in alerts:
            alerts_by_device.setdefault(alert.device_id, []).append(alert)

        per_device = [
            DeviceAlertCount(
                device_id=device.device_id,
                name=device.name,
                device_type=device.device_type,
                status=device.status,
                alert_count=len(alerts_by_device.get(device.device_id, [])),
            )
            for device in devices
        ]
        latest_alerts = sorted(
            alerts,
            key=lambda alert: (
                alert.timestamp.replace(tzinfo=UTC)
                if alert.timestamp.tzinfo is None
                else alert.timestamp.astimezone(UTC),
                alert.device_id,
            ),
            reverse=True,
        )[:10]
        return DeviceAnalyticsResponse(
            total_devices=len(devices),
            online_devices=sum(device.status == "online" for device in devices),
            offline_devices=sum(device.status == "offline" for device in devices),
            device_counts_by_type=[
                DeviceTypeCount(device_type=label, device_count=count)
                for label, count in (type_counts[key] for key in sorted(type_counts))
            ],
            device_counts_by_status=[
                DeviceStatusCount(status=status, device_count=status_counts[status])
                for status in sorted(status_counts)
            ],
            device_counts_by_type_and_status=[
                DeviceTypeStatusCount(device_type=label, status=status, device_count=count)
                for (type_key, status), (label, count) in sorted(type_status_counts.items())
            ],
            total_alerts=len(alerts),
            alerts_per_device=per_device,
            repeated_alert_devices=[item for item in per_device if item.alert_count >= 2],
            latest_alerts=[
                LatestDeviceAlert(
                    alert_id=None,
                    device_id=alert.device_id,
                    device_name=next(
                        (device.name for device in devices if device.device_id == alert.device_id),
                        None,
                    ),
                    message=alert.message,
                    timestamp=alert.timestamp,
                )
                for alert in latest_alerts
            ],
        )

    def get_device(self, device_id: str) -> DeviceResponse | None:
        device = self._devices.get(device_id)
        return device.model_copy(deep=True) if device is not None else None

    def update_status(
        self, device_id: str, status: DeviceStatus
    ) -> DeviceResponse | None:
        device = self._devices.get(device_id)
        if device is None:
            return None
        updated_device = device.model_copy(update={"status": status}, deep=True)
        self._devices[device_id] = updated_device
        return updated_device.model_copy(deep=True)

    def save_alert(self, alert: AlertResponse) -> AlertResponse:
        stored_alert = alert.model_copy(deep=True)
        self._alerts.append(stored_alert)
        return stored_alert.model_copy(deep=True)

    def list_alerts(self) -> list[AlertResponse]:
        return [alert.model_copy(deep=True) for alert in self._alerts]

    def delete_device(self, device_id: str) -> DeviceResponse | None:
        device = self._devices.pop(device_id, None)
        return device.model_copy(deep=True) if device is not None else None
