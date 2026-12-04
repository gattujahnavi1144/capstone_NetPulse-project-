from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow
from app.repositories.sqlalchemy_device_repository import SqlAlchemyDeviceRepository
from scripts.seed_demo_alerts import cleanup_demo_alerts, seed_demo_alerts


@pytest.fixture
def session(tmp_path) -> Iterator[Session]:
    engine = create_engine(f"sqlite:///{tmp_path / 'demo-alerts.db'}")
    Base.metadata.create_all(bind=engine)
    with Session(engine) as test_session:
        test_session.add_all(
            [
                DeviceRow(
                    device_id="DEVICE-A",
                    name="Demo Test Router",
                    device_type="router",
                    ip_address="192.0.2.10",
                    status="online",
                ),
                DeviceRow(
                    device_id="DEVICE-B",
                    name="Demo Test Switch",
                    device_type="switch",
                    ip_address="192.0.2.11",
                    status="offline",
                ),
                DeviceRow(
                    device_id="DEVICE-C",
                    name="Unrelated Device",
                    device_type="server",
                    ip_address="192.0.2.12",
                    status="online",
                ),
            ]
        )
        test_session.add(
            AlertRow(
                device_id="DEVICE-C",
                message="Existing non-demo alert",
                timestamp=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        test_session.commit()
        yield test_session
    engine.dispose()


def test_demo_alert_seed_is_idempotent_supports_analytics_and_cleans_only_demo(
    session: Session,
) -> None:
    """Seed twice, verify joined analytics, and prove cleanup preserves existing rows."""
    original_devices = session.query(DeviceRow).order_by(DeviceRow.device_id).all()
    original_device_values = [
        (row.device_id, row.name, row.device_type, row.ip_address, row.status)
        for row in original_devices
    ]

    inserted = seed_demo_alerts(session)
    session.commit()
    first_ids = [alert.alert_id for alert in inserted]
    assert len(first_ids) == 3
    assert all(alert.message.startswith("[DEMO H7 ALERT ANALYTICS]") for alert in inserted)

    assert seed_demo_alerts(session) == []
    session.commit()

    analytics = SqlAlchemyDeviceRepository(session).get_device_analytics()
    assert analytics.total_alerts == 4
    assert {item.device_id: item.alert_count for item in analytics.alerts_per_device} == {
        "DEVICE-A": 2,
        "DEVICE-B": 1,
        "DEVICE-C": 1,
    }
    assert [item.device_id for item in analytics.repeated_alert_devices] == ["DEVICE-A"]
    assert [item.alert_id for item in analytics.latest_alerts[:3]] == list(
        reversed(first_ids)
    )
    assert analytics.latest_alerts[-1].message == "Existing non-demo alert"

    current_devices = session.query(DeviceRow).order_by(DeviceRow.device_id).all()
    assert [
        (row.device_id, row.name, row.device_type, row.ip_address, row.status)
        for row in current_devices
    ] == original_device_values

    assert cleanup_demo_alerts(session) == 3
    session.commit()
    assert cleanup_demo_alerts(session) == 0
    session.commit()
    remaining = session.query(AlertRow).all()
    assert len(remaining) == 1
    assert remaining[0].message == "Existing non-demo alert"