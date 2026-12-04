from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow, UserRow
from app.security import verify_password
from scripts.seed_users import read_demo_passwords, seed_users


def test_seed_users_is_idempotent_and_preserves_existing_rows(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'users.db'}")
    try:
        Base.metadata.create_all(bind=engine)
        with Session(engine) as session:
            session.add(DeviceRow(device_id="existing", name="Existing Device", device_type="router", ip_address="192.0.2.1", status="online"))
            session.add(AlertRow(device_id="existing", message="Existing alert", timestamp=datetime(2026, 1, 1, tzinfo=UTC)))
            session.commit()
            passwords = ("testing-admin-password", "testing-viewer-password")
            assert seed_users(session, passwords) == (2, 0)
            session.commit()
            users = session.scalars(select(UserRow).order_by(UserRow.username)).all()
            assert [(user.username, user.role, user.is_active) for user in users] == [
                ("demo_admin", "admin", True), ("demo_viewer", "viewer", True),
            ]
            assert verify_password(passwords[0], users[0].hashed_password)
            assert verify_password(passwords[1], users[1].hashed_password)
            original_hashes = [user.hashed_password for user in users]
            session.commit()
            assert seed_users(session, ("changed-admin-password", "changed-viewer-password")) == (0, 2)
            session.commit()
            assert [user.hashed_password for user in session.scalars(select(UserRow).order_by(UserRow.username))] == original_hashes
            assert session.get(DeviceRow, "existing").name == "Existing Device"
            assert session.scalars(select(AlertRow.message)).all() == ["Existing alert"]
    finally:
        engine.dispose()


def test_seed_skips_existing_user_without_changing_role_or_password(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'existing-user.db'}")
    try:
        Base.metadata.create_all(bind=engine)
        with Session(engine) as session:
            session.add(UserRow(username="demo_admin", hashed_password="original-hash", role="viewer", is_active=False))
            session.commit()
            assert seed_users(session, ("testing-admin-password", "testing-viewer-password")) == (1, 1)
            session.commit()
            existing = session.scalar(select(UserRow).where(UserRow.username == "demo_admin"))
            assert existing.hashed_password == "original-hash"
            assert existing.role == "viewer"
            assert existing.is_active is False
    finally:
        engine.dispose()


@pytest.mark.parametrize("content", ["", "DEMO_ADMIN_PASSWORD=short\nDEMO_VIEWER_PASSWORD=short\n", "DEMO_ADMIN_PASSWORD=replace-with-a-long-password\nDEMO_VIEWER_PASSWORD=other-long-password\n", "DEMO_ADMIN_PASSWORD=same-password-long\nDEMO_VIEWER_PASSWORD=same-password-long\n"])
def test_seed_password_config_rejects_missing_weak_or_identical_values(tmp_path, content: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError) as error:
        read_demo_passwords(env_file)
    assert content.strip() not in str(error.value) if content.strip() else True