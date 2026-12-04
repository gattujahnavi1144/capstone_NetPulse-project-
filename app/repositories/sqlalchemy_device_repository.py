from datetime import UTC

from fastapi import Depends, Request
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.db.database import get_session
from app.db.models import AlertRow, DeviceRow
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
            timestamp = timestamp.replace(tzinfo=UTC)
        else:
            timestamp = timestamp.astimezone(UTC)

        row = AlertRow(
            device_id=alert.device_id,
            message=alert.message,
            timestamp=timestamp,
        )
        self._session.add(row)
        return self._to_alert_response(row)

    def list_alerts(self) -> list[AlertResponse]:
        rows = self._session.scalars(select(AlertRow).order_by(AlertRow.alert_id)).all()
        return [self._to_alert_response(row) for row in rows]

    # Read aggregate device and alert data without adding, updating, or deleting rows.
    # The returned model mirrors the API response, including empty groups and zero-alert devices.
    def get_device_analytics(self) -> DeviceAnalyticsResponse:
        # COUNT plus conditional SUMs calculate totals and online/offline counts in SQL.
        totals = self._session.execute(
            select(
                func.count(DeviceRow.device_id),
                func.coalesce(
                    func.sum(case((DeviceRow.status == "online", 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((DeviceRow.status == "offline", 1), else_=0)), 0
                ),
            )
        ).one()

        # Group type variants by the same trimmed, case-folded SQLite key as registration.
        type_key = func.netpulse_name_key(DeviceRow.device_type)
        type_rows = self._session.execute(
            select(
                func.min(func.trim(DeviceRow.device_type)),
                func.count(DeviceRow.device_id),
            )
            .group_by(type_key)
            .order_by(type_key)
        ).all()
        status_rows = self._session.execute(
            select(DeviceRow.status, func.count(DeviceRow.device_id))
            .group_by(DeviceRow.status)
            .order_by(DeviceRow.status)
        ).all()
        type_labels = (
            select(
                type_key.label("type_key"),
                func.min(func.trim(DeviceRow.device_type)).label("device_type"),
            )
            .group_by(type_key)
            .subquery()
        )
        # AND/OR retain valid nonblank type/status combinations for the stacked-bar breakdown.
        type_status_rows = self._session.execute(
            select(
                type_labels.c.device_type,
                DeviceRow.status,
                func.count(DeviceRow.device_id),
            )
            .join(type_labels, type_labels.c.type_key == type_key)
            .where(
                and_(
                    type_key != "",
                    or_(DeviceRow.status == "online", DeviceRow.status == "offline"),
                )
            )
            .group_by(type_labels.c.type_key, type_labels.c.device_type, DeviceRow.status)
            .order_by(type_labels.c.type_key, DeviceRow.status)
        ).all()

        # LEFT JOIN includes devices without alerts so their counts are zero, not omitted.
        alert_count = func.count(AlertRow.alert_id)
        per_device_rows = self._session.execute(
            select(
                DeviceRow.device_id,
                DeviceRow.name,
                DeviceRow.device_type,
                DeviceRow.status,
                alert_count,
            )
            .select_from(DeviceRow)
            .outerjoin(AlertRow, AlertRow.device_id == DeviceRow.device_id)
            .group_by(DeviceRow.device_id)
            .order_by(DeviceRow.device_id)
        ).all()
        # INNER JOIN excludes zero-alert devices; HAVING selects devices with repeated alerts.
        repeated_rows = self._session.execute(
            select(
                DeviceRow.device_id,
                DeviceRow.name,
                DeviceRow.device_type,
                DeviceRow.status,
                alert_count,
            )
            .select_from(DeviceRow)
            .join(AlertRow, AlertRow.device_id == DeviceRow.device_id)
            .group_by(DeviceRow.device_id)
            .having(alert_count >= 2)
            .order_by(alert_count.desc(), DeviceRow.device_id)
        ).all()

        # Limit the latest-alert subquery first, then attach an optional current device name.
        latest_alert_ids = (
            select(AlertRow.alert_id)
            .order_by(AlertRow.timestamp.desc(), AlertRow.alert_id.desc())
            .limit(10)
            .subquery()
        )
        latest_rows = self._session.execute(
            select(
                AlertRow.alert_id,
                AlertRow.device_id,
                DeviceRow.name,
                AlertRow.message,
                AlertRow.timestamp,
            )
            .join(latest_alert_ids, latest_alert_ids.c.alert_id == AlertRow.alert_id)
            .outerjoin(DeviceRow, DeviceRow.device_id == AlertRow.device_id)
            .order_by(AlertRow.timestamp.desc(), AlertRow.alert_id.desc())
        ).all()

        return DeviceAnalyticsResponse(
            total_devices=totals[0],
            online_devices=totals[1],
            offline_devices=totals[2],
            device_counts_by_type=[
                DeviceTypeCount(device_type=row[0], device_count=row[1])
                for row in type_rows
            ],
            device_counts_by_status=[
                DeviceStatusCount(status=row[0], device_count=row[1])
                for row in status_rows
            ],
            device_counts_by_type_and_status=[
                DeviceTypeStatusCount(
                    device_type=row[0], status=row[1], device_count=row[2]
                )
                for row in type_status_rows
            ],
            total_alerts=self._session.scalar(
                select(func.count(AlertRow.alert_id))
            )
            or 0,
            alerts_per_device=[
                DeviceAlertCount(
                    device_id=row[0],
                    name=row[1],
                    device_type=row[2],
                    status=row[3],
                    alert_count=row[4],
                )
                for row in per_device_rows
            ],
            repeated_alert_devices=[
                DeviceAlertCount(
                    device_id=row[0],
                    name=row[1],
                    device_type=row[2],
                    status=row[3],
                    alert_count=row[4],
                )
                for row in repeated_rows
            ],
            latest_alerts=[
                LatestDeviceAlert(
                    alert_id=row[0],
                    device_id=row[1],
                    device_name=row[2],
                    message=row[3],
                    timestamp=row[4],
                )
                for row in latest_rows
            ],
        )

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
            timestamp = timestamp.replace(tzinfo=UTC)
        else:
            timestamp = timestamp.astimezone(UTC)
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
