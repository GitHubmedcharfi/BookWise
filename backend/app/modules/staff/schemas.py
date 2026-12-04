"""Pydantic v2 schemas for the staff module."""

import uuid
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.db.models.schedule import ScheduleExceptionType
from app.db.models.service import ServiceStatus
from app.db.models.staff import StaffStatus
from app.modules.schedules.timestamps import (
    ensure_aware_utc,
    parse_datetime_or_date,
)


def _dedupe_uuids(values: list[uuid.UUID]) -> list[uuid.UUID]:
    """Return unique UUIDs preserving first-seen order."""
    seen: set[uuid.UUID] = set()
    result: list[uuid.UUID] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _normalize_display_name(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("display_name must not be blank.")
    return stripped


def _normalize_phone(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _validate_intervals(
    intervals: list["WorkingHoursInterval"],
) -> None:
    by_weekday: dict[int, list[WorkingHoursInterval]] = defaultdict(list)
    for interval in intervals:
        by_weekday[interval.weekday].append(interval)

    for weekday, day_intervals in by_weekday.items():
        ordered = sorted(day_intervals, key=lambda item: item.starts_at)
        for previous, current in zip(ordered, ordered[1:], strict=False):
            if current.starts_at <= previous.ends_at:
                raise ValueError(
                    "Working intervals overlap or touch on weekday "
                    f"{weekday}: {previous.starts_at}-{previous.ends_at} and "
                    f"{current.starts_at}-{current.ends_at}."
                )


class StaffCreate(BaseModel):
    """Request body for POST /businesses/{business_id}/staff."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "email": "barber@example.com",
                    "display_name": "Ali Barber",
                    "phone": "+216 55 000 000",
                    "service_ids": [],
                }
            ]
        }
    )

    email: EmailStr
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    service_ids: list[uuid.UUID] | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_display_name(value)

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        return _normalize_phone(value)

    @field_validator("service_ids")
    @classmethod
    def dedupe_service_ids(cls, value: list[uuid.UUID] | None) -> list[uuid.UUID] | None:
        if value is None:
            return None
        return _dedupe_uuids(value)


class StaffUpdate(BaseModel):
    """Partial-update body for PATCH /staff/{staff_id}."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    status: StaffStatus | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_empty_body(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data:
            raise ValueError("At least one field must be provided.")
        return data

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("display_name must not be null.")
        return _normalize_display_name(value)

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        return _normalize_phone(value)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: StaffStatus | None) -> StaffStatus:
        if value is None:
            raise ValueError("status must not be null.")
        return value

    def present_fields(self) -> set[str]:
        """Return the set of field names actually supplied in the request body."""
        return self.model_fields_set


class StaffServicesUpdate(BaseModel):
    """Request body for PUT /businesses/{business_id}/staff/{staff_id}/services."""

    service_ids: list[uuid.UUID]

    @field_validator("service_ids")
    @classmethod
    def dedupe_service_ids(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        return _dedupe_uuids(value)


class StaffStatusUpdate(BaseModel):
    """Request body for PATCH /businesses/{business_id}/staff/{staff_id}/status."""

    status: StaffStatus


class WorkingHoursInterval(BaseModel):
    """One recurring working interval for a staff member's weekday.

    ``weekday`` follows ISO numbering: 0 = Monday, 6 = Sunday.  Gaps between
    intervals represent breaks; a weekday without intervals is a day off.
    """

    weekday: int = Field(ge=0, le=6, description="0 = Monday, 6 = Sunday")
    starts_at: time = Field(description="Local start time (business timezone).")
    ends_at: time = Field(description="Local end time (business timezone).")

    @model_validator(mode="after")
    def validate_interval(self) -> "WorkingHoursInterval":
        if self.starts_at >= self.ends_at:
            raise ValueError("starts_at must be earlier than ends_at.")
        return self


class WorkingHoursItem(WorkingHoursInterval):
    """Stored working-hours interval with its identifier."""

    id: uuid.UUID


class WorkingHoursUpdate(BaseModel):
    """Full weekly replacement body for staff working hours."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "hours": [
                        {"weekday": 0, "starts_at": "09:00", "ends_at": "13:00"},
                        {"weekday": 0, "starts_at": "14:00", "ends_at": "18:00"},
                    ]
                }
            ]
        }
    )

    hours: list[WorkingHoursInterval] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_no_overlaps(self) -> "WorkingHoursUpdate":
        _validate_intervals(self.hours)
        return self


class WorkingHoursRead(BaseModel):
    """Weekly working hours for a staff member."""

    staff_id: uuid.UUID
    hours: list[WorkingHoursItem]


class ScheduleExceptionCreate(BaseModel):
    """Request body for POST staff schedule exceptions."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "starts_at": "2026-12-20T00:00:00Z",
                    "ends_at": "2026-12-27T00:00:00Z",
                    "type": "LEAVE",
                    "reason": "Annual leave",
                }
            ]
        }
    )

    starts_at: datetime | date
    ends_at: datetime | date
    type: ScheduleExceptionType = Field(
        default=ScheduleExceptionType.LEAVE,
        validation_alias=AliasChoices("type", "exception_type"),
        description="BREAK, LEAVE, or UNAVAILABLE. CLOSURE is business-wide only.",
    )
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def parse_timestamp(cls, value: object) -> object:
        return parse_datetime_or_date(value)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | date) -> datetime | date:
        if isinstance(value, datetime):
            return ensure_aware_utc(value)
        return value

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_range(self) -> "ScheduleExceptionCreate":
        if type(self.starts_at) is type(self.ends_at) and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at.")
        return self


class ScheduleExceptionUpdate(BaseModel):
    """Partial update body for a staff schedule exception."""

    model_config = ConfigDict(extra="forbid")

    starts_at: datetime | date | None = None
    ends_at: datetime | date | None = None
    type: ScheduleExceptionType | None = Field(
        default=None,
        validation_alias=AliasChoices("type", "exception_type"),
    )
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def reject_empty_body(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data:
            raise ValueError("At least one field must be provided.")
        return data

    @model_validator(mode="after")
    def reject_null_type(self) -> "ScheduleExceptionUpdate":
        if "type" in self.model_fields_set and self.type is None:
            raise ValueError("type must not be null.")
        return self

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def parse_timestamp(cls, value: object) -> object:
        return parse_datetime_or_date(value)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | date | None) -> datetime | date | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return ensure_aware_utc(value)
        return value

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    def present_fields(self) -> set[str]:
        return self.model_fields_set


class StaffProfileRead(BaseModel):
    """Full staff profile representation returned to business owners."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    display_name: str
    phone: str | None
    role: str
    status: str
    service_ids: list[uuid.UUID]
    created_at: datetime
    updated_at: datetime


class PublicStaffListItem(BaseModel):
    """Public/anonymous staff list item (never exposes email, user_id, or status)."""

    id: uuid.UUID
    display_name: str
    service_ids: list[uuid.UUID]


class PublicStaff(BaseModel):
    """Minimal public barber profile visible to visitors."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "d290f1ee-6c54-4b01-90e6-d701748f0851",
                    "display_name": "Ali Barber",
                }
            ]
        }
    )

    id: uuid.UUID
    display_name: str


class PublicStaffListResponse(BaseModel):
    """Paginated public barber list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "id": "d290f1ee-6c54-4b01-90e6-d701748f0851",
                            "display_name": "Ali Barber",
                        }
                    ],
                    "total": 1,
                    "limit": 50,
                    "offset": 0,
                }
            ]
        }
    )

    items: list[PublicStaff]
    total: int
    limit: int
    offset: int


class StaffMemberDetail(PublicStaffListItem):
    """Staff-member view of a colleague's profile (no contact PII)."""

    business_id: uuid.UUID
    status: str


class StaffMemberListItem(PublicStaffListItem):
    """Staff-member view of the business staff list (public fields + status)."""

    status: str


class OwnerStaffListItem(StaffProfileRead):
    """Owner view of the business staff list (full profile + email, user_id, role)."""


class StaffListResponse(BaseModel):
    """Paginated staff list response shaped by the caller's authorization."""

    items: list[OwnerStaffListItem | StaffMemberListItem | PublicStaffListItem]
    total: int
    limit: int
    offset: int


class AssignedServiceRead(BaseModel):
    """A service currently assigned to a staff member, with current status."""

    id: uuid.UUID
    name: str
    status: ServiceStatus
    duration_minutes: int
    buffer_minutes: int
    price_amount: Decimal
    currency: str


class StaffServicesRead(BaseModel):
    """Response body for the staff services endpoints."""

    staff_id: uuid.UUID
    service_ids: list[uuid.UUID]
    services: list[AssignedServiceRead]


class ScheduleExceptionRead(BaseModel):
    """A dated business closure or staff schedule exception."""

    id: uuid.UUID
    business_id: uuid.UUID
    staff_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime
    type: ScheduleExceptionType
    reason: str | None
    created_at: datetime
    updated_at: datetime


class ScheduleExceptionListResponse(BaseModel):
    items: list[ScheduleExceptionRead]
    total: int
