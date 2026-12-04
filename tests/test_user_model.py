from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow, UserRow
from app.schemas import LoginRequest, TokenResponse, UserResponse


@pytest.fixture
def engine(tmp_path) -> Iterator:
    test_engine = create_engine(f"sqlite:///{tmp_path / 'user-model.db'}")
    try:
        yield test_engine
    finally:
        test_engine.dispose()


def test_create_all_adds_users_without_replacing_existing_tables(engine) -> None:
    Base.metadata.create_all(bind=engine, tables=[DeviceRow.__table__, AlertRow.__table__])
    with Session(engine) as session:
        session.add(
            DeviceRow(
                device_id="EXISTING-DEVICE",
                name="Existing Device",
                device_type="router",
                ip_address="192.0.2.1",
                status="online",
            )
        )
        session.add(
            AlertRow(
                device_id="EXISTING-DEVICE",
                message="Existing alert",
                timestamp=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        session.commit()

    Base.metadata.create_all(bind=engine)

    with Session(engine) as session:
        assert session.get(DeviceRow, "EXISTING-DEVICE").name == "Existing Device"
        assert session.query(AlertRow).one().message == "Existing alert"
        assert session.query(UserRow).count() == 0
    assert {"devices", "alerts", "users"}.issubset(set(inspect(engine).get_table_names()))
    username_indexes = inspect(engine).get_indexes("users")
    assert any(index["column_names"] == ["username"] and index["unique"] for index in username_indexes)


def test_usernames_are_unique_and_roles_are_constrained(engine) -> None:
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        session.add(
            UserRow(
                username="netpulse-admin",
                hashed_password="$argon2id$test-only-placeholder",
                role="admin",
            )
        )
        session.commit()

        session.add(
            UserRow(
                username="netpulse-admin",
                hashed_password="$argon2id$another-placeholder",
                role="viewer",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        session.add(
            UserRow(
                username="invalid-role",
                hashed_password="$argon2id$test-only-placeholder",
                role="operator",
            )
        )
        with pytest.raises(IntegrityError, match="ck_users_role"):
            session.commit()
        session.rollback()

        assert [user.username for user in session.query(UserRow).all()] == [
            "netpulse-admin"
        ]


def test_user_created_at_defaults_to_utc(engine) -> None:
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        user = UserRow(
            username="utc-user",
            hashed_password="$argon2id$test-only-placeholder",
        )
        session.add(user)
        session.flush()
        assert user.created_at.tzinfo is UTC


def test_user_schemas_mask_password_and_never_serialize_hash(engine) -> None:
    login = LoginRequest(username="  viewer  ", password="correct-horse-42")
    assert login.username == "viewer"
    assert "correct-horse-42" not in repr(login)
    with pytest.raises(ValidationError):
        LoginRequest(username="viewer", password="short")
    with pytest.raises(ValidationError):
        LoginRequest(username="viewer", password="long-enough-password", extra="no")

    user = UserRow(
        user_id=7,
        username="viewer",
        hashed_password="$argon2id$never-return-this",
        role="viewer",
        is_active=True,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    response = UserResponse.model_validate(user)
    serialized = response.model_dump_json()
    assert response.username == "viewer"
    assert "hashed_password" not in UserResponse.model_fields
    assert "$argon2id$never-return-this" not in serialized
    assert TokenResponse(access_token="placeholder").token_type == "bearer"