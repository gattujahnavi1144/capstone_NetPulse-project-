import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.main import create_app
from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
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
    test_session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )
    Base.metadata.create_all(bind=test_engine)
    monkeypatch.setattr("app.db.database.SessionLocal", test_session_factory)
    monkeypatch.setattr("app.main.engine", test_engine)

    try:
        with TestClient(create_app()) as test_client:
            yield test_client
    finally:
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


