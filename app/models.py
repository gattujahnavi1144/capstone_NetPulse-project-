import ipaddress
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)


# Remove surrounding whitespace before status or IP validation.
# For example, " online " becomes "online"; internal spaces are not changed.
# Non-string values pass through unchanged so later validators can reject them
# rather than silently accepting a converted value such as str(123).
def trim_string(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


# Accept any user-entered type, including "Firewall", not just preset categories.
# Require a real string with 1-16 characters after trimming; whitespace-only
# values fail validation. This is not a uniqueness check: devices may share types.
DeviceType = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=16),
]
# BeforeValidator trims the input before Literal checks the allowed values.
# Only lowercase "online" and "offline" are valid: " offline " is accepted,
# while "OFFLINE", empty strings, null, and numbers are rejected.
DeviceStatus = Annotated[Literal["online", "offline"], BeforeValidator(trim_string)]


# FastAPI validates POST /devices against this schema before calling the route.
# Name, device_type, and ip_address are required; status defaults to "online".
# extra="forbid" rejects unrelated fields instead of silently ignoring them.
# Invalid request fields produce HTTP 422 and do not reach the device-saving code.
# Duplicate ID/name checks are business rules handled separately by DeviceService.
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

    # Supplied IDs must be strings of 1-64 characters, but need not be UUIDs.
    # Keep their text unchanged; absent/null IDs are generated as UUIDs by the route.
    device_id: str | None = Field(default=None, min_length=1, max_length=64)
    # Trim first, then require 1-100 characters; numbers and whitespace-only names fail.
    # Preserve the user's letter case for display; case folding is only for comparisons.
    name: Annotated[
        str,
        StringConstraints(
            strict=True, strip_whitespace=True, min_length=1, max_length=100
        ),
    ]
    device_type: DeviceType
    ip_address: ipaddress.IPv4Address
    status: DeviceStatus = "online"

    # Run before Pydantic parses the address so integers cannot become IPv4 addresses.
    # JSON clients must send a string; IPv4Address objects remain valid for Python callers.
    # Trim text, then let IPv4Address reject malformed addresses and IPv6 values.
    # ValueError becomes a field-specific HTTP 422 response for API requests.
    @field_validator("ip_address", mode="before")
    @classmethod
    def validate_ip_input(cls, value: object) -> object:
        if not isinstance(value, (str, ipaddress.IPv4Address)):
            raise ValueError("IP address must be an IPv4 address string")  # noqa: TRY004
        return trim_string(value)


class DeviceResponse(DeviceCreate):
    device_id: str = Field(min_length=1, max_length=64)


class DeviceSummaryResponse(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_types: list[DeviceType]


# Typed response parts for GET /analytics/devices keep each aggregate row explicit.
class DeviceTypeCount(BaseModel):
    device_type: str
    device_count: int


class DeviceStatusCount(BaseModel):
    status: str
    device_count: int


class DeviceTypeStatusCount(BaseModel):
    device_type: str
    status: str
    device_count: int


class DeviceAlertCount(BaseModel):
    device_id: str
    name: str
    device_type: str
    status: str
    alert_count: int


# The nullable name supports legacy alerts whose device row no longer exists.
class LatestDeviceAlert(BaseModel):
    alert_id: int | None
    device_id: str
    device_name: str | None
    message: str
    timestamp: datetime


# Full JSON contract for the read-only device and alert analytics endpoint.
class DeviceAnalyticsResponse(BaseModel):
    total_devices: int
    online_devices: int
    offline_devices: int
    device_counts_by_type: list[DeviceTypeCount]
    device_counts_by_status: list[DeviceStatusCount]
    device_counts_by_type_and_status: list[DeviceTypeStatusCount]
    total_alerts: int
    alerts_per_device: list[DeviceAlertCount]
    repeated_alert_devices: list[DeviceAlertCount]
    latest_alerts: list[LatestDeviceAlert]


class DeviceProbeResponse(BaseModel):
    device_id: str
    reachable: bool
    simulated: bool


# Validate the body of PATCH /devices/{device_id}/status independently of registration.
# Status has no default here, so {} is invalid; the shared DeviceStatus rule checks it.
# Reject additional fields such as name so this endpoint cannot edit other properties.
# Invalid bodies return HTTP 422 before status changes or alert creation can occur.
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
