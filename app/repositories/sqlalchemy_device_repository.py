from datetime import timezone

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_session
from app.db.models import AlertRow, DeviceRow
from app.models import AlertResponse, DeviceResponse, DeviceStatus
from app.repositories.contracts import DeviceRepository


class SqlAlchemyDeviceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_device(self, device: DeviceResponse) -> DeviceResponse:
        row = DeviceRow(
            device_id=device.device_id,
            name=device.name,
            device_type=device.device_type,
            ip_address=str(device.ip_address),
            status=device.status,
        )
        self._session.add(row)
        return self._to_device_response(row)

    def list_devices(self) -> list[DeviceResponse]:
        rows = self._session.scalars(select(DeviceRow)).all()
        return [self._to_device_response(row) for row in rows]

    def get_device(self, device_id: str) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        return self._to_device_response(row) if row is not None else None

    def update_status(
        self,
        device_id: str,
        status: DeviceStatus,
    ) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            return None
        row.status = status
        return self._to_device_response(row)

    def save_alert(self, alert: AlertResponse) -> AlertResponse:
        timestamp = alert.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)

        row = AlertRow(
            device_id=alert.device_id,
            message=alert.message,
            timestamp=timestamp,
        )
        self._session.add(row)
        return self._to_alert_response(row)

    def list_alerts(self) -> list[AlertResponse]:
        rows = self._session.scalars(
            select(AlertRow).order_by(AlertRow.alert_id)
        ).all()
        return [self._to_alert_response(row) for row in rows]

    def delete_device(self, device_id: str) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            return None
        device = self._to_device_response(row)
        self._session.delete(row)
        return device

    @staticmethod
    def _to_device_response(row: DeviceRow) -> DeviceResponse:
        return DeviceResponse(
            device_id=row.device_id,
            name=row.name,
            device_type=row.device_type,
            ip_address=row.ip_address,
            status=row.status,
        )

    @staticmethod
    def _to_alert_response(row: AlertRow) -> AlertResponse:
        timestamp = row.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)
        return AlertResponse(
            device_id=row.device_id,
            message=row.message,
            timestamp=timestamp,
        )


# For API registrations and status updates, reserve SQLite's write lock before reads.
# This keeps two requests from both passing the same name/status precheck and then
# creating duplicate devices or alerts. Other write requests wait until the transaction
# ends; get_session() owns commit/rollback, so this dependency must not commit early.
# Read-only inventory requests do not acquire this explicit write reservation.
def get_sqlalchemy_device_repository(
    request: Request,
    session: Session = Depends(get_session, scope="function"),
) -> DeviceRepository:
    is_registration = request.method == "POST" and request.url.path == "/devices"
    is_status_update = (
        request.method == "PATCH"
        and request.scope["route"].path == "/devices/{device_id}/status"
    )
    if is_registration or is_status_update:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    return SqlAlchemyDeviceRepository(session)