import asyncio
import io
import json
import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

import pytest
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth import get_current_user
from app.db.database import Base, get_session
from app.db.models import UserRow
from app.main import create_app
from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import get_device_service
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)
from app.services.probe import simulate_device_probe


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'api-tests.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    test_session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )
    monkeypatch.setattr("app.main.engine", test_engine)
    app = create_app()

    def override_get_session():
        session = test_session_factory()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_current_user] = lambda: UserRow(
        user_id=1,
        username="isolated-test-admin",
        hashed_password="$argon2id$test-only-placeholder",
        role="admin",
        is_active=True,
        created_at=datetime.now(UTC),
    )

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def test_device_crud_flow(client: TestClient) -> None:
    payload = {
        "device_id": "RTR-101",
        "name": "switch-01",
        "device_type": "switch",
        "ip_address": "192.0.2.10",
    }

    created_response = client.post("/devices", json=payload)
    assert created_response.status_code == 201
    created = created_response.json()
    device_id = created["device_id"]
    assert device_id == "RTR-101"
    assert created["name"] == payload["name"]
    assert created["status"] == "online"

    assert client.get(f"/devices/{device_id}").json()["ip_address"] == "192.0.2.10"
    assert len(client.get("/devices").json()) == 1

    status_response = client.patch(
        f"/devices/{device_id}/status",
        json={"status": "offline"},
    )
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "offline"


def test_device_rejects_non_ipv4_address(client: TestClient) -> None:
    response = client.post(
        "/devices",
        json={
            "name": "router-01",
            "device_type": "router",
            "ip_address": "2001:db8::1",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("field", ["name", "device_type", "ip_address", "status"])
@pytest.mark.parametrize("value", ["", " \t\n ", None, 123, True, [], {}])
def test_invalid_registration_fields_do_not_write(
    client: TestClient, field: str, value: object
) -> None:
    payload = {
        "device_id": "VALID-1",
        "name": "Existing Device",
        "device_type": "Firewall",
        "ip_address": "192.0.2.1",
        "status": "online",
    }
    assert client.post("/devices", json=payload).status_code == 201
    before = client.get("/devices").json()
    invalid = {**payload, "device_id": "INVALID-2", "name": "New Device", field: value}
    response = client.post("/devices", json=invalid)
    assert response.status_code == 422
    assert any(error["loc"] == ["body", field] for error in response.json()["detail"])
    assert client.get("/devices").json() == before
    assert client.get("/alerts").json() == []


@pytest.mark.parametrize("field", ["name", "device_type", "ip_address"])
def test_missing_registration_fields_do_not_write(
    client: TestClient, field: str
) -> None:
    payload = {"name": "Device", "device_type": "Firewall", "ip_address": "192.0.2.1"}
    del payload[field]
    assert client.post("/devices", json=payload).status_code == 422
    assert client.get("/devices").json() == []
    assert client.get("/alerts").json() == []


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "x" * 101},
        {"device_type": "x" * 17},
        {"device_id": ""},
        {"device_id": 123},
        {"device_id": "x" * 65},
        {"ip_address": "999.1.1.1"},
        {"ip_address": "2001:db8::1"},
        {"status": "unknown"},
        {"status": "ONLINE"},
        {"unexpected": "value"},
    ],
)
def test_invalid_registration_values_do_not_write(
    client: TestClient, changes: dict
) -> None:
    payload = {"name": "Device", "device_type": "Firewall", "ip_address": "192.0.2.1"}
    assert client.post("/devices", json={**payload, **changes}).status_code == 422
    assert client.get("/devices").json() == []
    assert client.get("/alerts").json() == []


def test_registration_trims_values_and_preserves_id_contract(
    client: TestClient,
) -> None:
    payload = {
        "device_id": "CUSTOM-RTR-1",
        "name": "  Branch Device  ",
        "device_type": "  Firewall  ",
        "ip_address": "  192.0.2.1  ",
        "status": "  online  ",
    }
    response = client.post("/devices", json=payload)
    assert response.status_code == 201
    assert response.json() == {key: value.strip() for key, value in payload.items()}
    generated = client.post(
        "/devices",
        json={
            "name": "Another Device",
            "device_type": "firewall",
            "ip_address": "192.0.2.2",
        },
    )
    assert generated.status_code == 201
    assert re.fullmatch(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", generated.json()["device_id"]
    )
    assert generated.json()["status"] == "online"
    assert client.get("/devices/summary").json()["device_types"] == ["Firewall"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": ""},
        {"status": " \t "},
        {"status": None},
        {"status": 1},
        {"status": True},
        {"status": []},
        {"status": {}},
        {"status": "unknown"},
        {"status": "OFFLINE"},
        {"status": "offline", "name": "Changed"},
    ],
)
def test_invalid_status_updates_do_not_write(client: TestClient, body: dict) -> None:
    created = client.post(
        "/devices",
        json={
            "device_id": "RTR-1",
            "name": "Device",
            "device_type": "Firewall",
            "ip_address": "192.0.2.1",
        },
    )
    assert created.status_code == 201
    response = client.patch("/devices/RTR-1/status", json=body)
    assert response.status_code == 422
    assert client.get("/devices/RTR-1").json() == created.json()
    assert client.get("/alerts").json() == []


@pytest.mark.parametrize(
    "duplicate_name",
    [
        "Branch Firewall",
        "branch firewall",
        "  Branch Firewall  ",
        "\tBRANCH FIREWALL\n",
    ],
)
def test_custom_types_and_duplicate_names(
    client: TestClient, duplicate_name: str
) -> None:
    first = {
        "device_id": "custom-1",
        "name": "Branch Firewall",
        "device_type": " Firewall ",
        "ip_address": "192.0.2.41",
    }
    created = client.post("/devices", json=first)
    assert created.status_code == 201
    assert created.json()["device_type"] == "Firewall"
    assert client.get("/devices/custom-1").json()["device_type"] == "Firewall"

    second = {
        **first,
        "device_id": "custom-2",
        "name": "Other Firewall",
        "device_type": "firewall",
    }
    assert client.post("/devices", json=second).status_code == 201
    before_duplicate = client.get("/devices").json()
    duplicate = client.post(
        "/devices", json={**first, "device_id": "custom-3", "name": duplicate_name}
    )
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Device name already exists"}
    assert client.get("/devices").json() == before_duplicate
    assert client.get("/alerts").json() == []
    assert len(client.get("/devices", params={"device_type": " FIREWALL "}).json()) == 2
    assert client.get("/devices/summary").json()["device_types"] == ["Firewall"]


@pytest.mark.parametrize("duplicate_id", [False, True])
def test_database_conflicts_use_existing_response(
    client: TestClient, monkeypatch, duplicate_id: bool
) -> None:
    payload = {
        "device_id": "original-id",
        "name": "Branch Router",
        "device_type": "Firewall",
        "ip_address": "192.0.2.44",
    }
    created = client.post("/devices", json=payload)
    assert created.status_code == 201
    monkeypatch.setattr(
        DeviceService,
        "register",
        lambda self, device: self._repository.add_device(device),
    )
    response = client.post(
        "/devices",
        headers={"X-Request-ID": "database-conflict"},
        json={
            **payload,
            "device_id": "original-id" if duplicate_id else "other-id",
            "name": "Different name" if duplicate_id else " branch router ",
        },
    )
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Device already exists"
        if duplicate_id
        else "Device name already exists"
    }
    assert response.headers["X-Request-ID"] == "database-conflict"
    assert client.get("/devices").json() == [created.json()]
    assert client.get("/alerts").json() == []


def test_concurrent_duplicate_names_do_not_create_two_devices(
    client: TestClient,
) -> None:
    barrier = Barrier(2, timeout=5)

    def register_device(device_id: str, name: str) -> int:
        barrier.wait()
        return client.post(
            "/devices",
            json={
                "device_id": device_id,
                "name": name,
                "device_type": "firewall",
                "ip_address": "192.0.2.45",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(register_device, "concurrent-1", "Branch Firewall")
        second = executor.submit(register_device, "concurrent-2", "  BRANCH FIREWALL  ")
        assert sorted([first.result(), second.result()]) == [201, 409]

    assert len(client.get("/devices").json()) == 1


@pytest.mark.parametrize("device_type", ["", "   ", "x" * 17])
def test_invalid_custom_type_is_rejected(client: TestClient, device_type: str) -> None:
    response = client.post(
        "/devices",
        json={
            "name": "Example",
            "device_type": device_type,
            "ip_address": "192.0.2.42",
        },
    )
    assert response.status_code == 422


def test_domain_errors_are_mapped_by_app_exception_handlers(client: TestClient) -> None:
    payload = {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
    }

    assert client.post("/devices", json=payload).status_code == 201
    before_rejections = client.get("/devices").json()

    duplicate_response = client.post(
        "/devices", json={**payload, "name": "Different name"}
    )
    assert duplicate_response.status_code == 409
    assert duplicate_response.json() == {"detail": "Device already exists"}

    missing_response = client.get("/devices/UNKNOWN")
    assert missing_response.status_code == 404
    assert missing_response.json() == {"detail": "Device not found"}

    missing_status_response = client.patch(
        "/devices/UNKNOWN/status",
        json={"status": "offline"},
    )
    assert missing_status_response.status_code == 404
    assert missing_status_response.json() == {"detail": "Device not found"}
    assert client.get("/devices").json() == before_rejections
    assert client.get("/alerts").json() == []


def test_request_id_middleware_validates_and_echoes_request_ids(
    client: TestClient,
) -> None:
    valid_response = client.get(
        "/health",
        headers={"X-Request-ID": "lab-trace-201"},
    )
    assert valid_response.status_code == 200
    assert valid_response.headers["X-Request-ID"] == "lab-trace-201"

    invalid_response = client.get(
        "/devices/UNKNOWN",
        headers={"X-Request-ID": "lab trace 201"},
    )
    generated_request_id = invalid_response.headers["X-Request-ID"]
    assert invalid_response.status_code == 404
    assert invalid_response.json() == {"detail": "Device not found"}
    assert re.fullmatch(r"[0-9a-f]{32}", generated_request_id)
    assert generated_request_id != "lab trace 201"


def test_request_ids_are_reflected_in_rendered_json_logs(
    client: TestClient,
) -> None:
    handler = next(
        handler
        for handler in logging.getLogger("app").handlers
        if getattr(handler, "_netpulse_structlog_handler", False)
    )
    previous_stream = handler.stream
    output_stream = io.StringIO()
    handler.setStream(output_stream)

    def read_events() -> tuple[str, list[dict[str, object]]]:
        output = output_stream.getvalue()
        output_stream.seek(0)
        output_stream.truncate(0)
        return output, [
            json.loads(line) for line in output.splitlines() if line.strip()
        ]

    try:
        generated_response = client.get("/health")
        generated_request_id = generated_response.headers["X-Request-ID"]
        assert re.fullmatch(r"[0-9a-f]{32}", generated_request_id)
        generated_output, generated_events = read_events()
        assert len(generated_events) == 1
        assert generated_events[0]["event"] == "request_completed"
        assert generated_events[0]["level"] == "info"
        assert generated_events[0]["request_id"] == generated_request_id
        datetime.fromisoformat(str(generated_events[0]["timestamp"]))

        supplied_response = client.get(
            "/devices/UNKNOWN?token=DO-NOT-LOG",
            headers={"X-Request-ID": "lab-trace-201"},
        )
        assert supplied_response.status_code == 404
        assert supplied_response.headers["X-Request-ID"] == "lab-trace-201"
        supplied_output, supplied_events = read_events()
        assert {event["event"] for event in supplied_events} == {
            "domain_error",
            "request_completed",
        }
        for event in supplied_events:
            assert event["request_id"] == "lab-trace-201"
            expected_level = "warning" if event["event"] == "domain_error" else "info"
            assert event["level"] == expected_level
            datetime.fromisoformat(str(event["timestamp"]))
        completion = next(
            event for event in supplied_events if event["event"] == "request_completed"
        )
        assert completion["path"] == "/devices/{device_id}"
        assert "DO-NOT-LOG" not in supplied_output

        invalid_response = client.get(
            "/health",
            headers={"X-Request-ID": "bad request id"},
        )
        invalid_request_id = invalid_response.headers["X-Request-ID"]
        assert re.fullmatch(r"[0-9a-f]{32}", invalid_request_id)
        assert invalid_request_id != "bad request id"
        _, invalid_events = read_events()
        assert len(invalid_events) == 1
        assert invalid_events[0]["event"] == "request_completed"
        assert invalid_events[0]["request_id"] == invalid_request_id
        assert invalid_events[0]["level"] == "info"
        datetime.fromisoformat(str(invalid_events[0]["timestamp"]))
        assert "DO-NOT-LOG" not in generated_output
    finally:
        handler.setStream(previous_stream)


def test_handled_domain_error_logs_warning_and_one_completed_event(
    client: TestClient,
    monkeypatch,
) -> None:
    logger = Mock()
    observed_request_ids = []

    def observe_request_context(event: str, **fields: object) -> None:
        if event == "request_completed":
            observed_request_ids.append(
                structlog.contextvars.get_contextvars().get("request_id")
            )

    logger.info.side_effect = observe_request_context
    monkeypatch.setattr("app.main.logger", logger)

    response = client.get(
        "/devices/UNKNOWN?token=not-for-logs",
        headers={"X-Request-ID": "lab-trace-404"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Device not found"}
    assert response.headers["X-Request-ID"] == "lab-trace-404"
    logger.warning.assert_called_once_with(
        "domain_error",
        error_type="DeviceNotFoundError",
        device_id="UNKNOWN",
    )
    logger.exception.assert_not_called()
    logger.info.assert_called_once()
    completed_event, completed_fields = (
        logger.info.call_args.args[0],
        logger.info.call_args.kwargs,
    )
    assert completed_event == "request_completed"
    assert completed_fields == {
        "method": "GET",
        "path": "/devices/{device_id}",
        "status_code": 404,
        "duration_ms": completed_fields["duration_ms"],
    }
    assert isinstance(completed_fields["duration_ms"], float)
    assert "request_id" not in completed_fields
    assert observed_request_ids == ["lab-trace-404"]
    assert "token=not-for-logs" not in repr(logger.mock_calls)


def test_conflict_handler_logs_single_safe_domain_warning(
    client: TestClient,
    monkeypatch,
) -> None:
    logger = Mock()
    monkeypatch.setattr("app.main.logger", logger)
    payload = {
        "device_id": "RTR-DUP-1",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.0.2.44",
    }
    assert client.post("/devices", json=payload).status_code == 201

    response = client.post("/devices", json=payload)

    assert response.status_code == 409
    assert response.json() == {"detail": "Device already exists"}
    logger.warning.assert_called_once_with(
        "domain_error",
        error_type="DeviceAlreadyExistsError",
        device_id="RTR-DUP-1",
    )


def test_unexpected_error_is_logged_and_reraised_with_one_completion_event(
    client: TestClient,
    monkeypatch,
) -> None:
    logger = Mock()
    observed_request_ids = []

    def observe_request_context(event: str, **fields: object) -> None:
        if event == "request_completed":
            observed_request_ids.append(
                structlog.contextvars.get_contextvars().get("request_id")
            )

    logger.info.side_effect = observe_request_context
    monkeypatch.setattr("app.main.logger", logger)

    class UnexpectedService:
        def get(self, device_id: str) -> DeviceResponse:
            raise RuntimeError("credentials=must-not-be-an-explicit-field")

    client.app.dependency_overrides[get_device_service] = lambda: UnexpectedService()

    with pytest.raises(RuntimeError):
        client.get(
            "/devices/RTR-101?token=must-not-be-logged",
            headers={"X-Request-ID": "lab-trace-500"},
        )

    logger.exception.assert_called_once()
    exception_event = logger.exception.call_args.args[0]
    exception_fields = logger.exception.call_args.kwargs
    assert exception_event == "request_failed"
    assert set(exception_fields) == {"error_type"}
    assert "must-not-be" not in repr(logger.exception.call_args)
    logger.info.assert_called_once()
    completed_fields = logger.info.call_args.kwargs
    assert logger.info.call_args.args[0] == "request_completed"
    assert completed_fields["path"] == "/devices/{device_id}"
    assert completed_fields["status_code"] == 500
    assert observed_request_ids == ["lab-trace-500"]


def test_registration_route_event_uses_middleware_request_id(
    client: TestClient,
    monkeypatch,
) -> None:
    logger = Mock()
    observed_context = {}

    def capture_event_context(event: str, **fields: str) -> None:
        observed_context.update(fields)
        observed_context["event"] = event
        observed_context["request_id"] = structlog.contextvars.get_contextvars().get(
            "request_id"
        )

    logger.info.side_effect = capture_event_context
    monkeypatch.setattr("app.routes.devices.logger", logger)

    response = client.post(
        "/devices",
        headers={"X-Request-ID": "lab-trace-201"},
        json={
            "device_id": "RTR-TRACE-201",
            "name": "Traced Router",
            "device_type": "router",
            "ip_address": "192.0.2.21",
        },
    )

    assert response.status_code == 201
    logger.info.assert_called_once_with(
        "device_registration_requested",
        device_id="RTR-TRACE-201",
    )
    assert observed_context == {
        "device_id": "RTR-TRACE-201",
        "event": "device_registration_requested",
        "request_id": "lab-trace-201",
    }


def test_health_endpoint(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_device_analytics_handles_empty_database(client: TestClient) -> None:
    """The endpoint returns valid zero totals and empty groups for an empty DB."""
    response = client.get("/analytics/devices")

    assert response.status_code == 200
    assert response.json() == {
        "total_devices": 0,
        "online_devices": 0,
        "offline_devices": 0,
        "device_counts_by_type": [],
        "device_counts_by_status": [],
        "device_counts_by_type_and_status": [],
        "total_alerts": 0,
        "alerts_per_device": [],
        "repeated_alert_devices": [],
        "latest_alerts": [],
    }


def test_device_analytics_groups_joins_and_does_not_write(client: TestClient) -> None:
    """Cover type/status groups, alert joins, repeated/latest alerts, and read-only GET."""
    devices = [
        ("RTR-AN-1", "Analytics Router", "Firewall"),
        ("RTR-AN-2", "Standby Router", "firewall"),
        ("SWT-AN-1", "Analytics Switch", "switch"),
    ]
    for device_id, name, device_type in devices:
        response = client.post(
            "/devices",
            json={
                "device_id": device_id,
                "name": name,
                "device_type": device_type,
                "ip_address": "192.0.2.80",
            },
        )
        assert response.status_code == 201

    for status_value in ("offline", "online", "offline"):
        assert client.patch(
            "/devices/RTR-AN-1/status", json={"status": status_value}
        ).status_code == 200
    assert client.patch(
        "/devices/SWT-AN-1/status", json={"status": "offline"}
    ).status_code == 200

    before_devices = client.get("/devices").json()
    before_alerts = client.get("/alerts").json()
    response = client.get("/analytics/devices")

    assert response.status_code == 200
    analytics = response.json()
    assert analytics["total_devices"] == 3
    assert analytics["online_devices"] == 1
    assert analytics["offline_devices"] == 2
    assert analytics["device_counts_by_type"] == [
        {"device_type": "Firewall", "device_count": 2},
        {"device_type": "switch", "device_count": 1},
    ]
    assert analytics["device_counts_by_status"] == [
        {"status": "offline", "device_count": 2},
        {"status": "online", "device_count": 1},
    ]
    assert analytics["device_counts_by_type_and_status"] == [
        {"device_type": "Firewall", "status": "offline", "device_count": 1},
        {"device_type": "Firewall", "status": "online", "device_count": 1},
        {"device_type": "switch", "status": "offline", "device_count": 1},
    ]
    assert analytics["total_alerts"] == 3
    assert {
        item["device_id"]: item["alert_count"]
        for item in analytics["alerts_per_device"]
    } == {"RTR-AN-1": 2, "RTR-AN-2": 0, "SWT-AN-1": 1}
    assert [item["device_id"] for item in analytics["repeated_alert_devices"]] == [
        "RTR-AN-1"
    ]
    assert [item["alert_id"] for item in analytics["latest_alerts"]] == [3, 2, 1]
    assert [item["device_id"] for item in analytics["latest_alerts"]] == [
        "SWT-AN-1",
        "RTR-AN-1",
        "RTR-AN-1",
    ]
    assert client.get("/devices").json() == before_devices
    assert client.get("/alerts").json() == before_alerts


def test_device_summary_counts_statuses_and_sorts_unique_types(
    client: TestClient,
) -> None:
    devices = [
        {
            "device_id": "RTR-101",
            "name": "router-a",
            "device_type": "router",
            "ip_address": "192.0.2.1",
        },
        {
            "device_id": "SWT-101",
            "name": "switch-a",
            "device_type": "switch",
            "ip_address": "192.0.2.2",
            "status": "offline",
        },
        {
            "device_id": "RTR-102",
            "name": "router-b",
            "device_type": "router",
            "ip_address": "192.0.2.3",
        },
    ]
    for device in devices:
        response = client.post("/devices", json=device)
        assert response.status_code == 201

    response = client.get("/devices/summary")

    assert response.status_code == 200
    assert response.json() == {
        "total_devices": 3,
        "online_count": 2,
        "offline_count": 1,
        "device_types": ["router", "switch"],
    }


def test_device_list_filters_search_sort_and_pagination(client: TestClient) -> None:
    devices = [
        {
            "device_id": "RTR-102",
            "name": "North Router",
            "device_type": "router",
            "ip_address": "192.0.2.2",
        },
        {
            "device_id": "SW-103",
            "name": "Floor Switch",
            "device_type": "switch",
            "ip_address": "192.0.2.3",
            "status": "offline",
        },
        {
            "device_id": "RTR-101",
            "name": "Branch Router",
            "device_type": "router",
            "ip_address": "192.0.2.1",
        },
    ]
    for device in devices:
        assert client.post("/devices", json=device).status_code == 201

    all_devices = client.get("/devices")
    assert all_devices.status_code == 200
    assert [device["device_id"] for device in all_devices.json()] == [
        "RTR-101",
        "RTR-102",
        "SW-103",
    ]
    assert [
        device["device_id"] for device in client.get("/devices?status=offline").json()
    ] == ["SW-103"]
    assert [
        device["device_id"]
        for device in client.get("/devices?device_type=router").json()
    ] == ["RTR-101", "RTR-102"]
    assert [
        device["device_id"] for device in client.get("/devices?search=BRANCH").json()
    ] == ["RTR-101"]
    assert [
        device["device_id"] for device in client.get("/devices?limit=1&offset=1").json()
    ] == ["RTR-102"]
    assert [
        device["device_id"] for device in client.get("/devices?offset=1").json()
    ] == ["RTR-102", "SW-103"]


def test_device_list_rejects_invalid_pagination(client: TestClient) -> None:
    for query in ("limit=0", "limit=101", "offset=-1"):
        response = client.get(f"/devices?{query}")
        assert response.status_code == 422


def test_simulated_probe_is_deterministic_and_has_no_side_effects(
    client: TestClient,
) -> None:
    response = client.post(
        "/devices",
        json={
            "device_id": "RTR-101",
            "name": "Branch Router",
            "device_type": "router",
            "ip_address": "192.168.10.1",
        },
    )
    assert response.status_code == 201

    expected_probe = {"device_id": "RTR-101", "reachable": True, "simulated": True}
    assert client.get("/devices/RTR-101/probe").json() == expected_probe
    assert client.get("/devices/RTR-101/probe").json() == expected_probe
    assert client.get("/devices/RTR-101").json()["status"] == "online"
    assert client.get("/alerts").json() == []


def test_hands_on_2_async_probe_with_asyncio_run() -> None:
    result = asyncio.run(simulate_device_probe("RTR-ASYNC-1"))

    assert result == {
        "device_id": "RTR-ASYNC-1",
        "reachable": True,
        "simulated": True,
    }


def test_probe_missing_device_returns_not_found(client: TestClient) -> None:
    response = client.get("/devices/UNKNOWN/probe")

    assert response.status_code == 404
    assert response.json() == {"detail": "Device not found"}


def test_openapi_includes_model_examples_and_error_responses(
    client: TestClient,
) -> None:
    openapi = client.get("/openapi.json").json()

    device_example = openapi["components"]["schemas"]["DeviceCreate"]["examples"][0]
    assert device_example["device_id"] == "RTR-101"
    assert device_example["ip_address"] == "192.168.10.1"
    status_example = openapi["components"]["schemas"]["StatusUpdate"]["examples"][0]
    assert status_example == {"status": "offline"}

    paths = openapi["paths"]
    assert "201" in paths["/devices"]["post"]["responses"]
    assert "409" in paths["/devices"]["post"]["responses"]
    assert "404" in paths["/devices/{device_id}"]["get"]["responses"]
    assert "200" in paths["/devices/{device_id}/status"]["patch"]["responses"]
    assert "404" in paths["/devices/{device_id}/status"]["patch"]["responses"]


def test_in_memory_repository_isolates_instances_and_returns_device_copies() -> None:
    repository = InMemoryDeviceRepository()
    separate_repository = InMemoryDeviceRepository()
    device = DeviceResponse(
        device_id=str(uuid4()),
        name="router-01",
        device_type="router",
        ip_address="192.0.2.1",
    )
    added_device = repository.add_device(device)
    device.name = "mutated-input"
    added_device.name = "mutated-return"

    stored_device = repository.get_device(device.device_id)
    assert stored_device is not None
    assert stored_device.name == "router-01"
    assert separate_repository.list_devices() == []


def test_service_register_errors_and_missing_device() -> None:
    service = DeviceService(InMemoryDeviceRepository())
    device = DeviceResponse(
        device_id=str(uuid4()),
        name="router-01",
        device_type="router",
        ip_address="192.0.2.1",
    )

    service.register(device)
    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)
    with pytest.raises(DeviceNotFoundError):
        service.get(uuid4())


def test_offline_alert_is_created_only_on_online_to_offline_transition(
    client: TestClient,
) -> None:
    created_response = client.post(
        "/devices",
        json={
            "name": "router-online",
            "device_type": "router",
            "ip_address": "192.0.2.10",
        },
    )
    assert created_response.status_code == 201
    device_id = created_response.json()["device_id"]

    for _ in range(2):
        response = client.patch(
            f"/devices/{device_id}/status", json={"status": "offline"}
        )
        assert response.status_code == 200

    initial_offline_response = client.post(
        "/devices",
        json={
            "name": "router-initially-offline",
            "device_type": "router",
            "ip_address": "192.0.2.11",
            "status": "offline",
        },
    )
    assert initial_offline_response.status_code == 201
    initial_offline_id = initial_offline_response.json()["device_id"]
    client.patch(f"/devices/{initial_offline_id}/status", json={"status": "offline"})

    alerts_response = client.get("/alerts")
    assert alerts_response.status_code == 200
    alerts = alerts_response.json()
    assert len(alerts) == 1
    assert alerts[0]["device_id"] == device_id
    assert alerts[0]["message"] == f"Device {device_id} went offline."
    timestamp = datetime.fromisoformat(alerts[0]["timestamp"])
    assert timestamp.utcoffset() == timedelta(0)

    invalid_response = client.patch(
        f"/devices/{device_id}/status", json={"status": "unknown"}
    )
    assert invalid_response.status_code == 422
    assert client.get(f"/devices/{device_id}").json()["status"] == "offline"
    assert len(client.get("/alerts").json()) == 1

    assert (
        client.patch(f"/devices/{device_id}/status", json={"status": "online"}).json()[
            "status"
        ]
        == "online"
    )
    assert len(client.get("/alerts").json()) == 1
    assert (
        client.patch(f"/devices/{device_id}/status", json={"status": "offline"}).json()[
            "status"
        ]
        == "offline"
    )
    assert len(client.get("/alerts").json()) == 2


def test_concurrent_offline_updates_create_one_alert(client: TestClient) -> None:
    created = client.post(
        "/devices",
        json={
            "device_id": "CONCURRENT-STATUS",
            "name": "Concurrent Device",
            "device_type": "Firewall",
            "ip_address": "192.0.2.13",
        },
    )
    assert created.status_code == 201
    barrier = Barrier(2, timeout=5)

    def mark_offline() -> int:
        barrier.wait()
        return client.patch(
            "/devices/CONCURRENT-STATUS/status", json={"status": " offline "}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(mark_offline)
        second = executor.submit(mark_offline)
        assert [first.result(), second.result()] == [200, 200]

    assert client.get("/devices/CONCURRENT-STATUS").json() == {
        **created.json(),
        "status": "offline",
    }
    assert len(client.get("/alerts").json()) == 1
    assert (
        client.patch(
            "/devices/CONCURRENT-STATUS/status", json={"status": "offline"}
        ).status_code
        == 200
    )
    assert len(client.get("/alerts").json()) == 1


def test_status_update_logs_include_request_id(client: TestClient) -> None:
    created = client.post(
        "/devices",
        json={
            "device_id": "RTR-TRACE",
            "name": "Traced Router",
            "device_type": "router",
            "ip_address": "192.0.2.12",
        },
    )
    assert created.status_code == 201
    handler = next(
        handler
        for handler in logging.getLogger("app").handlers
        if getattr(handler, "_netpulse_structlog_handler", False)
    )
    previous_stream = handler.stream
    output_stream = io.StringIO()
    handler.setStream(output_stream)
    try:
        response = client.patch(
            "/devices/RTR-TRACE/status",
            headers={"X-Request-ID": "status-trace-1"},
            json={"status": "offline"},
        )
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == "status-trace-1"
        events = [
            json.loads(line)
            for line in output_stream.getvalue().splitlines()
            if line.strip()
        ]
        assert {event["event"] for event in events} >= {
            "offline_alert_created",
            "device_status_changed",
            "request_completed",
        }
        assert all(event["request_id"] == "status-trace-1" for event in events)
    finally:
        handler.setStream(previous_stream)
