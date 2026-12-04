from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import DeviceRow


def main() -> None:
    with TemporaryDirectory(prefix="netpulse-crud-") as temporary_directory:
        database_path = Path(temporary_directory) / "crud-demo.db"
        engine = create_engine(
            f"sqlite:///{database_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=engine)

        try:
            with Session(engine) as session:
                device = DeviceRow(
                    device_id="CRUD-DEMO-1",
                    name="Temporary Demo Router",
                    device_type="router",
                    ip_address="192.0.2.200",
                    status="online",
                )

                session.add(device)
                session.commit()
                print(f"Create: inserted {device.device_id} with session.add().")

                saved_device = session.get(DeviceRow, device.device_id)
                print(f"Read: loaded {saved_device.device_id}: {saved_device.name}.")

                saved_device.status = "offline"
                session.commit()
                print(
                    f"Update: changed {saved_device.device_id} status to {saved_device.status}."
                )

                session.delete(saved_device)
                session.commit()
                print(
                    f"Delete: removed {saved_device.device_id} with session.delete()."
                )
                print(
                    "Delete verified: "
                    f"{session.get(DeviceRow, saved_device.device_id) is None}."
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
