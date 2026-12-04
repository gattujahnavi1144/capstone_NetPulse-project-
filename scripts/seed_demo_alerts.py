import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, delete, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.db.models import AlertRow, DeviceRow

DEMO_ALERT_PREFIX = "[DEMO H7 ALERT ANALYTICS]"


def seed_demo_alerts(session: Session) -> list[AlertRow]:
    """Add missing marked demo alerts for existing devices; leave devices untouched."""
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    device_ids = session.scalars(
        select(DeviceRow.device_id).order_by(DeviceRow.device_id).limit(2)
    ).all()
    if not device_ids:
        raise RuntimeError("Cannot seed demo alerts: no existing devices were found")

    repeated_device_id = device_ids[0]
    single_alert_device_id = device_ids[1] if len(device_ids) > 1 else repeated_device_id
    specifications = [
        (repeated_device_id, f"{DEMO_ALERT_PREFIX} repeated event 1"),
        (repeated_device_id, f"{DEMO_ALERT_PREFIX} repeated event 2"),
        (single_alert_device_id, f"{DEMO_ALERT_PREFIX} single event"),
    ]
    existing_messages = set(
        session.scalars(
            select(AlertRow.message).where(
                AlertRow.message.like(f"{DEMO_ALERT_PREFIX}%")
            )
        ).all()
    )
    now = datetime.now(UTC)
    inserted: list[AlertRow] = []
    for index, (device_id, message) in enumerate(specifications):
        if message in existing_messages:
            continue
        alert = AlertRow(
            device_id=device_id,
            message=message,
            timestamp=now - timedelta(seconds=len(specifications) - index),
        )
        session.add(alert)
        inserted.append(alert)

    session.flush()
    return inserted


def cleanup_demo_alerts(session: Session) -> int:
    """Delete only alerts with this script's explicit demo marker."""
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    result = session.execute(
        delete(AlertRow).where(AlertRow.message.like(f"{DEMO_ALERT_PREFIX}%"))
    )
    return result.rowcount or 0


def main() -> int:
    """Run the reversible seed or its narrowly scoped cleanup for one existing DB."""
    parser = argparse.ArgumentParser(
        description="Seed or remove only the marked Hands-on 7 demo alerts"
    )
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--cleanup-demo",
        action="store_true",
        help="Remove only alerts whose message starts with the demo marker",
    )
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("The database must be an existing SQLite file")

    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(args.database.resolve()))
    )
    try:
        with Session(engine) as session:
            try:
                if args.cleanup_demo:
                    result = {"deleted_demo_alerts": cleanup_demo_alerts(session)}
                else:
                    alerts = seed_demo_alerts(session)
                    result = {
                        "inserted_demo_alerts": len(alerts),
                        "alerts": [
                            {
                                "alert_id": alert.alert_id,
                                "device_id": alert.device_id,
                                "message": alert.message,
                            }
                            for alert in alerts
                        ],
                    }
                session.commit()
            except BaseException:
                session.rollback()
                raise
    finally:
        engine.dispose()

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())