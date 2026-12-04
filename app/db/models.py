from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class DeviceRow(Base):
    __tablename__ = "devices"

    # The database primary key rejects duplicate IDs, including writes outside the API.
    # It does not impose UUID syntax; the API separately checks the 1-64 character limit.
    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    device_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(15), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="online", nullable=False)


# Enforce unique strip().casefold() name keys at the database level, not just in the API.
# Protect both inserts and name updates while leaving device types reusable.
# New tables receive this index through metadata creation. create_all() does not add it
# to existing tables; those need the explicit migration, which refuses legacy conflicts.
DEVICE_NAME_INDEX = Index(
    "uq_devices_normalized_name", func.netpulse_name_key(DeviceRow.name), unique=True
)


class AlertRow(Base):
    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
