import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db import models as _models
from app.db.database import Base, SessionLocal, engine
from app.models import DeviceResponse
from app.repositories.sqlalchemy_device_repository import SqlAlchemyDeviceRepository


SEED_DEVICES: tuple[tuple[str, str, str, str], ...] = (
    ("Cisco-Core-Router-01", "router", "192.168.60.11", "online"),
    ("Branch-Router-02", "router", "192.168.60.12", "offline"),
    ("Office-Router-03", "router", "192.168.60.13", "online"),
    ("Edge-Router-04", "router", "192.168.60.14", "online"),
    ("Lab-Router-05", "router", "192.168.60.15", "offline"),
    ("Cisco-Edge-Switch-01", "switch", "10.20.60.21", "online"),
    ("Floor-Switch-02", "switch", "10.20.60.22", "online"),
    ("Branch-Switch-03", "switch", "10.20.60.23", "offline"),
    ("Lab-Switch-04", "switch", "10.20.60.24", "online"),
    ("Access-Switch-05", "switch", "10.20.60.25", "online"),
    ("App-Server-01", "server", "172.16.60.31", "online"),
    ("Database-Server-02", "server", "172.16.60.32", "online"),
    ("Backup-Server-03", "server", "172.16.60.33", "offline"),
    ("File-Server-04", "server", "172.16.60.34", "online"),
    ("Monitoring-Server-05", "server", "172.16.60.35", "online"),
)


def seed_devices(session: Session) -> tuple[int, int]:
    repository = SqlAlchemyDeviceRepository(session)
    existing_devices = repository.list_devices()
    existing_names = {device.name.casefold() for device in existing_devices}
    existing_ips = {str(device.ip_address) for device in existing_devices}
    inserted = 0
    skipped = 0

    for name, device_type, ip_address, status in SEED_DEVICES:
        normalized_name = name.casefold()
        if normalized_name in existing_names or ip_address in existing_ips:
            skipped += 1
            continue

        repository.add_device(
            DeviceResponse(
                device_id=str(uuid4()),
                name=name,
                device_type=device_type,
                ip_address=ip_address,
                status=status,
            )
        )
        existing_names.add(normalized_name)
        existing_ips.add(ip_address)
        inserted += 1

    return inserted, skipped


def main() -> None:
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        inserted, skipped = seed_devices(session)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()

    print(f"Device seed complete: inserted={inserted}, skipped={skipped}")


if __name__ == "__main__":
    main()