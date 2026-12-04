from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models import DeviceResponse
from app.repositories.sqlalchemy_device_repository import SqlAlchemyDeviceRepository
from scripts.seed_devices import SEED_DEVICES, seed_devices


@pytest.fixture
def session(tmp_path) -> Iterator[Session]:
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'seed-tests.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    test_session = Session(test_engine, autoflush=False)
    try:
        yield test_session
    finally:
        test_session.close()
        test_engine.dispose()


def test_seed_inserts_exact_dataset_and_is_idempotent(session: Session) -> None:
    inserted, skipped = seed_devices(session)
    assert (inserted, skipped) == (15, 0)
    session.commit()

    repository = SqlAlchemyDeviceRepository(session)
    seeded_devices = repository.list_devices()
    actual_rows = {
        (device.name, device.device_type, str(device.ip_address), device.status)
        for device in seeded_devices
    }
    assert actual_rows == set(SEED_DEVICES)
    assert len({device.device_id for device in seeded_devices}) == 15

    inserted_again, skipped_again = seed_devices(session)
    assert (inserted_again, skipped_again) == (0, 15)


def test_seed_skips_matching_name_and_preserves_existing_devices(
    session: Session,
) -> None:
    repository = SqlAlchemyDeviceRepository(session)
    preexisting_match = DeviceResponse(
        device_id="ORIGINAL-DEVICE-ID",
        name="Cisco-Core-Router-01",
        device_type="router",
        ip_address="192.0.2.99",
        status="offline",
    )
    unrelated_device = DeviceResponse(
        device_id="UNRELATED-DEVICE",
        name="Existing Lab Device",
        device_type="server",
        ip_address="192.0.2.100",
        status="online",
    )
    repository.add_device(preexisting_match)
    repository.add_device(unrelated_device)
    session.commit()

    inserted, skipped = seed_devices(session)
    session.commit()

    assert (inserted, skipped) == (14, 1)
    assert repository.get_device("ORIGINAL-DEVICE-ID") == preexisting_match
    assert repository.get_device("UNRELATED-DEVICE") == unrelated_device
