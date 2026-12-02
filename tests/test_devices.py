from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


def test_device_crud_flow() -> None:
    client = TestClient(create_app())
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


def test_device_rejects_non_ipv4_address() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/devices",
        json={"name": "router-01", "device_type": "router", "ip_address": "2001:db8::1"},
    )
    assert response.status_code == 422


def test_health_endpoint() -> None:
    client = TestClient(create_app())
    assert client.get("/health").json() == {"status": "ok"}


def test_openapi_includes_model_examples_and_error_responses() -> None:
    client = TestClient(create_app())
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


def test_offline_alert_is_created_only_on_online_to_offline_transition() -> None:
    client = TestClient(create_app())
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


