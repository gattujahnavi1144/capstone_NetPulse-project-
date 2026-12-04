from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.db.models import UserRow
from app.security import hash_password

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
DEMO_USERS = (("demo_admin", "admin"), ("demo_viewer", "viewer"))


# Read distinct, sufficiently long demo credentials from ignored local configuration without printing them.
def read_demo_passwords(path: Path = ENV_PATH) -> tuple[str, str]:
    values = dotenv_values(path)
    admin_password = values.get("DEMO_ADMIN_PASSWORD")
    viewer_password = values.get("DEMO_VIEWER_PASSWORD")
    for password in (admin_password, viewer_password):
        if (
            not isinstance(password, str)
            or not 12 <= len(password) <= 128
            or not password.strip()
            or password.startswith("replace-with-")
        ):
            raise ValueError(
                "Set both demo passwords in the ignored .env file; "
                "each must contain 12-128 characters and must not be a placeholder."
            )
    if admin_password == viewer_password:
        raise ValueError("Set different passwords for the admin and viewer accounts.")
    return admin_password, viewer_password


# Insert only missing demo accounts, hash passwords with Argon2, and never overwrite existing users.
def seed_users(session: Session, passwords: tuple[str, str]) -> tuple[int, int]:
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    existing = set(
        session.scalars(
            select(UserRow.username).where(
                UserRow.username.in_([username for username, _ in DEMO_USERS])
            )
        ).all()
    )
    inserted = 0
    for (username, role), password in zip(DEMO_USERS, passwords, strict=True):
        if username in existing:
            continue
        session.add(
            UserRow(
                username=username,
                hashed_password=hash_password(password),
                role=role,
                is_active=True,
            )
        )
        inserted += 1
    session.flush()
    return inserted, len(DEMO_USERS) - inserted


# Run the local seed in one transaction and print counts only, never secrets or hashes.
def main() -> int:
    try:
        passwords = read_demo_passwords()
    except ValueError as error:
        print(str(error))
        return 2

    with SessionLocal() as session:
        try:
            inserted, skipped = seed_users(session, passwords)
            session.commit()
        except BaseException:
            session.rollback()
            raise
    print(f"Demo users: inserted={inserted}, skipped={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())