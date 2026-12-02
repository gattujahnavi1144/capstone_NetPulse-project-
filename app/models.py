import ipaddress
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


DeviceType = Literal["router", "switch", "server"]
DeviceStatus = Literal["online", "offline"]


class DeviceCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "device_id": "RTR-101",
                    "name": "Branch Router",
                    "device_type": "router",
                    "ip_address": "192.168.10.1",
                    "status": "online",
                },
                {
                    "name": "Core Switch",
                    "device_type": "switch",
                    "ip_address": "192.168.10.2",
                },
            ]
        },
    )

    device_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    device_type: DeviceType
    ip_address: ipaddress.IPv4Address
    status: DeviceStatus = "online"


class DeviceResponse(DeviceCreate):
    device_id: str = Field(min_length=1, max_length=64)


class DeviceSummaryResponse(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_types: list[DeviceType]


class DeviceProbeResponse(BaseModel):
    device_id: str
    reachable: bool
    simulated: bool


class StatusUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"status": "offline"}]},
    )

    status: DeviceStatus


class AlertResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1, max_length=64)
    message: str
    timestamp: datetime


class HealthResponse(BaseModel):
    status: Literal["ok"]
