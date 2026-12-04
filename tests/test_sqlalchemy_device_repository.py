import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import Base, get_session
from app.db.migrate_name_uniqueness import NameConflictsError, migrate_name_uniqueness
from app.db.migrate_name_uniqueness import main as migration_main
from app.db.models import AlertRow, DeviceRow
from app.models import AlertResponse, DeviceResponse
from app.repositories.sqlalchemy_device_repository import SqlAlchemyDeviceRepository
from app.services.device_service import DeviceService


@pytest.fixture
def repository(tmp_path) -> Iterator[SqlAlchemyDeviceRepository]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'repository-tests.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield SqlAlchemyDeviceRepository(session)
    engine.dispose()


def make_device(device_id: str = "RTR-101") -> DeviceResponse:
    return DeviceResponse(
        device_id=device_id,
        name="Branch Router",
        device_type="router",
        ip_address="192.168.10.1",
        status="online",
    )


def test_device_repository_methods(repository: SqlAlchemyDeviceRepository) -> None:
    device = make_device()

    assert repository.add_device(device) == device
    assert repository.get_device(device.device_id) == device
    assert repository.list_devices() == [device]

    updated = repository.update_status(device.device_id, "offline")
    assert updated is not None
    assert updated.status == "offline"

    deleted = repository.delete_device(device.device_id)
    assert deleted is not None
    assert deleted.status == "offline"
    assert repository.get_device(device.device_id) is None
    assert repository.list_devices() == []


@pytest.mark.parametrize(
    "name", ["Branch Router", "branch router", "  Branch Router  ", "\tBRANCH ROUTER\n"]
)
def test_database_rejects_normalized_duplicate_names(tmp_path, name: str) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'unique-names.db'}")
    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                ("original", "Branch Router", "Firewall", "192.0.2.1", "online"),
            )
        with (
            pytest.raises(IntegrityError, match="uq_devices_normalized_name"),
            engine.begin() as connection,
        ):
            connection.exec_driver_sql(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                ("duplicate", name, "Firewall", "192.0.2.2", "online"),
            )
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT device_id, name FROM devices"
            ).all() == [
                ("original", "Branch Router"),
            ]
    finally:
        engine.dispose()


def test_external_sqlite_writes_cannot_bypass_name_index(tmp_path) -> None:
    database = tmp_path / "external-writes.db"
    engine = create_engine(f"sqlite:///{database}")
    try:
        Base.metadata.create_all(bind=engine)
    finally:
        engine.dispose()
    with sqlite3.connect(database) as connection:
        statement = "INSERT INTO devices VALUES (?, ?, ?, ?, ?)"
        original = ("first", "Branch Router", "Firewall", "192.0.2.1", "online")
        with pytest.raises(sqlite3.OperationalError, match="function"):
            connection.execute(statement, original)
        connection.create_function(
            "netpulse_name_key",
            1,
            lambda name: name.strip().casefold(),
            deterministic=True,
        )
        connection.execute(statement, original)
        with pytest.raises(sqlite3.IntegrityError, match="uq_devices_normalized_name"):
            connection.execute(
                statement,
                ("second", " branch router ", "Firewall", "192.0.2.2", "online"),
            )
        assert connection.execute("SELECT device_id FROM devices").fetchall() == [
            ("first",)
        ]


def test_database_guards_updates_and_ids_but_allows_shared_types(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'unique-updates.db'}")
    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                [
                    ("first", "Stra\u00dfe", "Firewall", "192.0.2.1", "online"),
                    ("second", "Other Device", "Firewall", "192.0.2.2", "online"),
                ],
            )
        with (
            pytest.raises(IntegrityError, match="uq_devices_normalized_name"),
            engine.begin() as connection,
        ):
            connection.exec_driver_sql(
                "UPDATE devices SET name = ' STRASSE ' WHERE device_id = 'second'"
            )
        with (
            pytest.raises(IntegrityError, match="devices.device_id"),
            engine.begin() as connection,
        ):
            connection.exec_driver_sql(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                ("first", "Unique Name", "Firewall", "192.0.2.3", "online"),
            )
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT name FROM devices ORDER BY device_id"
            ).scalars().all() == [
                "Stra\u00dfe",
                "Other Device",
            ]
    finally:
        engine.dispose()


@pytest.mark.parametrize("conflicting", [False, True])
def test_name_migration_preserves_legacy_records(
    tmp_path, monkeypatch, capsys, conflicting: bool
) -> None:
    database = tmp_path / "legacy inventory.db"
    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE devices (device_id VARCHAR(64) PRIMARY KEY, name VARCHAR(100) NOT NULL, "
                "device_type VARCHAR(16) NOT NULL, ip_address VARCHAR(15) NOT NULL, status VARCHAR(16) NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                [
                    ("first", "Branch Router", "Firewall", "192.0.2.1", "online"),
                    (
                        "second",
                        " branch router " if conflicting else "Other Router",
                        "Firewall",
                        "192.0.2.2",
                        "offline",
                    ),
                ],
            )
        Base.metadata.create_all(bind=engine)
        with engine.connect() as connection:
            before = connection.exec_driver_sql(
                "SELECT * FROM devices ORDER BY device_id"
            ).all()
            assert "uq_devices_normalized_name" not in {
                row[1]
                for row in connection.exec_driver_sql("PRAGMA index_list(devices)")
            }
        before_bytes = database.read_bytes()
        command = ["migrate_name_uniqueness", "--database", str(database)]
        monkeypatch.setattr("sys.argv", command)
        assert migration_main() == (2 if conflicting else 0)
        assert database.read_bytes() == before_bytes
        assert "conflicts" in capsys.readouterr().out
        if conflicting:
            with pytest.raises(NameConflictsError) as error:
                migrate_name_uniqueness(engine)
            assert error.value.conflicts == {"branch router": ["first", "second"]}
            assert database.read_bytes() == before_bytes
        else:
            migrate_name_uniqueness(engine)
            migrate_name_uniqueness(engine)
            with (
                pytest.raises(IntegrityError, match="uq_devices_normalized_name"),
                engine.begin() as connection,
            ):
                connection.exec_driver_sql(
                    "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                    ("third", " BRANCH ROUTER ", "Firewall", "192.0.2.3", "online"),
                )
        monkeypatch.setattr("sys.argv", [*command, "--apply"])
        assert migration_main() == (2 if conflicting else 0)
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql(
                    "SELECT * FROM devices ORDER BY device_id"
                ).all()
                == before
            )
    finally:
        engine.dispose()


def test_alert_repository_methods_preserve_response_fields_and_utc(
    repository: SqlAlchemyDeviceRepository,
) -> None:
    alert = AlertResponse(
        device_id="RTR-101",
        message="Device RTR-101 went offline.",
        timestamp=datetime.now(UTC),
    )

    assert repository.save_alert(alert) == alert
    saved_alerts = repository.list_alerts()

    assert len(saved_alerts) == 1
    assert saved_alerts[0].device_id == alert.device_id
    assert saved_alerts[0].message == alert.message
    assert saved_alerts[0].timestamp.utcoffset().total_seconds() == 0


def test_orm_rows_match_device_and_alert_schema_fields() -> None:
    assert set(DeviceRow.__table__.columns.keys()) == {
        "device_id",
        "name",
        "device_type",
        "ip_address",
        "status",
    }
    assert set(AlertResponse.model_fields) == {"device_id", "message", "timestamp"}
    assert set(AlertRow.__table__.columns.keys()) == {
        "alert_id",
        "device_id",
        "message",
        "timestamp",
    }


def test_offline_status_and_alert_roll_back_together(tmp_path, monkeypatch) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'rollback.db'}",
        connect_args={"check_same_thread": False},
    )
    try:
        Base.metadata.create_all(bind=engine)
        with Session(engine) as seed_session:
            SqlAlchemyDeviceRepository(seed_session).add_device(make_device())
            seed_session.commit()

        monkeypatch.setattr(
            "app.db.database.SessionLocal",
            lambda: Session(engine),
        )
        unit_of_work = get_session()
        request_session = next(unit_of_work)
        repository = SqlAlchemyDeviceRepository(request_session)
        service = DeviceService(repository)

        updated = service.update_status("RTR-101", "offline")
        assert updated.status == "offline"
        request_session.flush()

        with pytest.raises(RuntimeError, match="simulated request failure"):
            unit_of_work.throw(RuntimeError("simulated request failure"))

        with Session(engine) as verification_session:
            verification_repository = SqlAlchemyDeviceRepository(verification_session)
            persisted_device = verification_repository.get_device("RTR-101")
            assert persisted_device is not None
            assert persisted_device.status == "online"
            assert verification_repository.list_alerts() == []
    finally:
        engine.dispose()


def test_device_and_alert_persist_across_separate_sessions(tmp_path) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'separate-sessions.db'}",
        connect_args={"check_same_thread": False},
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        Base.metadata.create_all(bind=engine)
        with session_factory() as first_session:
            repository = SqlAlchemyDeviceRepository(first_session)
            DeviceService(repository).register(make_device())
            first_session.commit()

        with session_factory() as second_session:
            service = DeviceService(SqlAlchemyDeviceRepository(second_session))
            service.update_status("RTR-101", "offline")
            second_session.commit()

        with session_factory() as verification_session:
            repository = SqlAlchemyDeviceRepository(verification_session)
            device = repository.get_device("RTR-101")
            alerts = repository.list_alerts()

            assert device is not None
            assert device.status == "offline"
            assert len(alerts) == 1
            assert alerts[0].device_id == "RTR-101"
    finally:
        engine.dispose()
