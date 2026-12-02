import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta
import io
import json
import logging
import re
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
import structlog
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base, get_session
from app.main import create_app
from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import get_device_service
from app.services.probe import simulate_device_probe
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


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
        json={"name": "router-01", "device_type": "router", "ip_address": "2001:db8::1"},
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

    duplicate_response = client.post("/devices", json=payload)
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


def test_request_id_middleware_validates_and_echoes_request_ids(client: TestClient) -> None:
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
        return output, [json.loads(line) for line in output.splitlines() if line.strip()]

    try:
        generated_response = client.get("/health")
        generated_request_id = generated_response.headers["X-Request-ID"]
        assert re.fullmatch(r"[0-9a-f]{32}", generated_request_id)
        generated_output, generated_events = read_events()
        assert len(generated_events) == 1
        assert generated_events[0]["event"] == "request_completed"
        assert generated_events[0]["level"] == "info"
        assert generated_events[0]["request_id"] == generated_request_id
        datetime.fromisoformat(str(generated_events[0]["timestamp"]).replace("Z", "+00:00"))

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
            datetime.fromisoformat(str(event["timestamp"]).replace("Z", "+00:00"))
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
        datetime.fromisoformat(str(invalid_events[0]["timestamp"]).replace("Z", "+00:00"))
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
    completed_event, completed_fields = logger.info.call_args.args[0], logger.info.call_args.kwargs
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

    with pytest.raises(Exception):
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


def test_device_summary_counts_statuses_and_sorts_unique_types(client: TestClient) -> None:
    devices = [
        {"device_id": "RTR-101", "name": "router-a", "device_type": "router", "ip_address": "192.0.2.1"},
        {
            "device_id": "SWT-101",
            "name": "switch-a",
            "device_type": "switch",
            "ip_address": "192.0.2.2",
            "status": "offline",
        },
        {"device_id": "RTR-102", "name": "router-b", "device_type": "router", "ip_address": "192.0.2.3"},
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
    assert [device["device_id"] for device in client.get("/devices?status=offline").json()] == [
        "SW-103"
    ]
    assert [
        device["device_id"]
        for device in client.get("/devices?device_type=router").json()
    ] == ["RTR-101", "RTR-102"]
    assert [device["device_id"] for device in client.get("/devices?search=BRANCH").json()] == [
        "RTR-101"
    ]
    assert [
        device["device_id"]
        for device in client.get("/devices?limit=1&offset=1").json()
    ] == ["RTR-102"]
    assert [
        device["device_id"] for device in client.get("/devices?offset=1").json()
    ] == ["RTR-102", "SW-103"]


def test_device_list_rejects_invalid_pagination(client: TestClient) -> None:
    for query in ("limit=0", "limit=101", "offset=-1"):
        response = client.get(f"/devices?{query}")
        assert response.status_code == 422


def test_simulated_probe_is_deterministic_and_has_no_side_effects(client: TestClient) -> None:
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


def test_openapi_includes_model_examples_and_error_responses(client: TestClient) -> None:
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


def test_offline_alert_is_created_only_on_online_to_offline_transition(client: TestClient) -> None:
    created_response = client.post(
        "/devices",
        json={"name": "router-online", "device_type": "router", "ip_address": "192.0.2.10"},
    )
    assert created_response.status_code == 201
    device_id = created_response.json()["device_id"]

    for _ in range(2):
        response = client.patch(f"/devices/{device_id}/status", json={"status": "offline"})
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


