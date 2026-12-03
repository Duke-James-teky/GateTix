"""Check-in device and offline scan payloads."""

from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class DeviceCreate(BaseModel):
    """Register a device that will scan tickets at the gate."""

    model_config = ConfigDict(str_strip_whitespace=True)

    label: str = Field(default="Check-in device", min_length=1, max_length=100)


class DeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    user_id: int
    label: str
    is_active: bool
    last_synced_at: datetime | None = None
    created_at: datetime


class DeviceRegistration(DeviceRead):
    """The registered device with its key, returned exactly once."""

    device_key: str = Field(
        description=(
            "Keep this on the device. It is shown once and only its hash is "
            "stored on the server."
        )
    )


class OfflineScanItem(BaseModel):
    """One scan captured while the device had no connection."""

    model_config = ConfigDict(str_strip_whitespace=True)

    client_scan_id: str = Field(
        min_length=4,
        max_length=80,
        description="The device's own unique id for this scan.",
    )
    code: str = Field(min_length=8, max_length=64)
    scanned_at: AwareDatetime


class OfflineSyncRequest(BaseModel):
    """A batch of offline scans uploaded by one device."""

    model_config = ConfigDict(str_strip_whitespace=True)

    device_key: str = Field(min_length=20, max_length=200)
    scans: list[OfflineScanItem] = Field(min_length=1, max_length=500)


class OfflineSyncSummary(BaseModel):
    """What happened to each scan in a batch."""

    total: int = Field(examples=[3])
    accepted: int = Field(default=0, examples=[2])
    duplicate: int = Field(default=0, examples=[0])
    invalid: int = Field(default=0, examples=[1])
    conflict: int = Field(
        default=0,
        description="Scans whose ticket was already used elsewhere. Never overridden.",
        examples=[0],
    )
    already_synced: int = Field(default=0, examples=[0])


class OfflineScanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: int
    ticket_id: int | None = None
    client_scan_id: str
    result: str
    scanned_at: datetime
    synced_at: datetime | None = None
