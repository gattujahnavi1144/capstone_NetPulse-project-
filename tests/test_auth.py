from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import JWT_ALGORITHM, JWT_SECRET_KEY
from app.db.database import Base, get_session
from app.db.models import DeviceRow, UserRow
from app.main import create_app
from app.routes.auth import DUMMY_PASSWORD_HASH
from app.security import create_access_token, hash_password
from scripts.seed_users import seed_users


@pytest.fixture
def auth_client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'auth-tests.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.main.engine", engine)
    app = create_app()

    def override_get_session():
        session = session_factory()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session
    app.state.test_session_factory = session_factory
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def add_user(
    client: TestClient,
    username: str,
    password: str = "correct-horse-battery-42",
    role: str = "viewer",
    is_active: bool = True,
    stored_hash: str | None = None,
) -> int:
    with client.app.state.test_session_factory() as session:
        user = UserRow(
            username=username,
            hashed_password=stored_hash or hash_password(password),
            role=role,
            is_active=is_active,
        )
        session.add(user)
        session.commit()
        return user.user_id


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_seeded_demo_users_can_login_without_exposing_credentials(auth_client: TestClient) -> None:
    passwords = ("test-only-admin-password", "test-only-viewer-password")
    with auth_client.app.state.test_session_factory() as session:
        assert seed_users(session, passwords) == (2, 0)
        session.commit()
        assert seed_users(session, passwords) == (0, 2)
        session.commit()

    for username, password, role in (
        ("demo_admin", passwords[0], "admin"),
        ("demo_viewer", passwords[1], "viewer"),
    ):
        login = auth_client.post("/auth/login", json={"username": username, "password": password})
        assert login.status_code == 200
        profile = auth_client.get("/auth/me", headers=bearer(login.json()["access_token"]))
        assert profile.status_code == 200
        assert profile.json()["role"] == role
        assert profile.json()["username"] == username
        assert "hashed_password" not in profile.json()
        assert password not in profile.text
        if role == "viewer":
            denied = auth_client.post(
                "/devices",
                headers=bearer(login.json()["access_token"]),
                json={"name": "Denied", "device_type": "router", "ip_address": "192.0.2.1"},
            )
            assert denied.status_code == 403


def test_public_routes_login_and_safe_profile(auth_client: TestClient) -> None:
    user_id = add_user(auth_client, "viewer-one")
    assert auth_client.get("/health").status_code == 200
    assert auth_client.get("/docs").status_code == 200
    assert auth_client.get("/openapi.json").status_code == 200

    login = auth_client.post(
        "/auth/login",
        json={"username": " viewer-one ", "password": "correct-horse-battery-42"},
    )
    assert login.status_code == 200
    assert set(login.json()) == {"access_token", "token_type"}
    assert login.json()["token_type"] == "bearer"

    profile = auth_client.get("/auth/me", headers=bearer(login.json()["access_token"]))
    assert profile.status_code == 200
    assert profile.json()["user_id"] == user_id
    assert profile.json()["username"] == "viewer-one"
    assert profile.json()["role"] == "viewer"
    assert "hashed_password" not in profile.json()
    assert "correct-horse-battery-42" not in profile.text


def test_unknown_wrong_and_malformed_hash_credentials_are_generic(
    auth_client: TestClient, capsys
) -> None:
    add_user(auth_client, "known-user", stored_hash="not-a-valid-argon2-hash")
    responses = [
        auth_client.post(
            "/auth/login", json={"username": "unknown-user", "password": "incorrect-password"}
        ),
        auth_client.post(
            "/auth/login", json={"username": "known-user", "password": "incorrect-password"}
        ),
        auth_client.post(
            "/auth/login", json={"username": "known-user", "password": "correct-password"}
        ),
    ]
    assert [response.status_code for response in responses] == [401, 401, 401]
    assert {response.json()["detail"] for response in responses} == {
        "Invalid username or password"
    }
    assert all(response.headers["WWW-Authenticate"] == "Bearer" for response in responses)
    assert "incorrect-password" not in capsys.readouterr().err


def test_unknown_user_uses_dummy_hash_verification(auth_client: TestClient, monkeypatch) -> None:
    from app.routes import auth as auth_routes

    observed_hashes: list[str] = []

    def verify(password: str, stored_hash: str) -> bool:
        observed_hashes.append(stored_hash)
        return False

    monkeypatch.setattr(auth_routes, "verify_password", verify)
    response = auth_client.post(
        "/auth/login", json={"username": "absent-user", "password": "incorrect-password"}
    )
    assert response.status_code == 401
    assert observed_hashes == [DUMMY_PASSWORD_HASH]


@pytest.mark.parametrize("token_kind", ["expired", "tampered", "missing-subject"])
def test_invalid_tokens_are_rejected_with_bearer_challenge(
    auth_client: TestClient, token_kind: str
) -> None:
    user_id = add_user(auth_client, "token-user")
    if token_kind == "expired":
        token = create_access_token(user_id, expires_delta=timedelta(seconds=-1))
    elif token_kind == "tampered":
        valid = create_access_token(user_id)
        token = valid[:-1] + ("A" if valid[-1] != "A" else "B")
    else:
        now = datetime.now(UTC)
        token = jwt.encode(
            {"iat": now, "exp": now + timedelta(minutes=5)},
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )

    response = auth_client.get("/auth/me", headers=bearer(token))
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing credentials"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_missing_inactive_and_deleted_users_are_rejected(auth_client: TestClient) -> None:
    missing = auth_client.get("/devices")
    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"] == "Bearer"

    inactive_id = add_user(auth_client, "inactive-user", is_active=False)
    inactive_token = create_access_token(inactive_id)
    inactive_response = auth_client.get("/auth/me", headers=bearer(inactive_token))
    assert inactive_response.status_code == 401
    assert inactive_response.json() == {"detail": "Invalid or missing credentials"}

    deleted_id = add_user(auth_client, "deleted-user")
    deleted_token = create_access_token(deleted_id)
    with auth_client.app.state.test_session_factory() as session:
        session.delete(session.get(UserRow, deleted_id))
        session.commit()
    deleted_response = auth_client.get("/auth/me", headers=bearer(deleted_token))
    assert deleted_response.status_code == 401
    assert deleted_response.json() == {"detail": "Invalid or missing credentials"}


def test_admin_and_viewer_route_permissions(auth_client: TestClient) -> None:
    with auth_client.app.state.test_session_factory() as session:
        session.add(
            DeviceRow(
                device_id="EXISTING-DEVICE",
                name="Existing Test Device",
                device_type="router",
                ip_address="192.0.2.14",
                status="online",
            )
        )
        session.commit()

    viewer_id = add_user(auth_client, "viewer-user", role="viewer")
    admin_id = add_user(auth_client, "admin-user", role="admin")
    viewer_token = create_access_token(viewer_id)
    admin_token = create_access_token(admin_id)

    assert auth_client.get("/devices", headers=bearer(viewer_token)).status_code == 200
    assert auth_client.get("/devices/summary", headers=bearer(viewer_token)).status_code == 200
    assert auth_client.get("/analytics/devices", headers=bearer(viewer_token)).status_code == 200
    assert auth_client.get("/alerts", headers=bearer(viewer_token)).status_code == 200
    assert auth_client.post(
        "/devices",
        headers=bearer(viewer_token),
        json={"name": "Viewer Device", "device_type": "router", "ip_address": "192.0.2.15"},
    ).status_code == 403
    assert auth_client.patch(
        "/devices/EXISTING-DEVICE/status",
        headers=bearer(viewer_token),
        json={"status": "offline"},
    ).status_code == 403

    assert auth_client.post(
        "/devices",
        headers=bearer(admin_token),
        json={"name": "Admin Device", "device_type": "router", "ip_address": "192.0.2.16"},
    ).status_code == 201
    assert auth_client.patch(
        "/devices/EXISTING-DEVICE/status",
        headers=bearer(admin_token),
        json={"status": "offline"},
    ).status_code == 200


def test_login_validation_cors_and_security_headers(auth_client: TestClient) -> None:
    invalid = auth_client.post(
        "/auth/login",
        json={"username": " ", "password": "short", "unexpected": "value"},
    )
    assert invalid.status_code == 422
    assert '"input":"short"' not in invalid.text
    assert '"input":"***"' in invalid.text

    health = auth_client.get("/health")
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    preflight = auth_client.options(
        "/devices",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"

    rejected_origin = auth_client.options(
        "/devices",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "Access-Control-Allow-Origin" not in rejected_origin.headers