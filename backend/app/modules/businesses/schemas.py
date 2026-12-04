"""Pydantic v2 schemas for the businesses module."""

import uuid
from collections import defaultdict
from datetime import date, datetime, time
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.db.models.schedule import ScheduleExceptionType
from app.modules.schedules.timestamps import (
    ensure_aware_utc,
    parse_datetime_or_date,
)


def _validate_timezone(value: str) -> str:
    """Validate that *value* is a recognised IANA timezone name."""
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError  # noqa: PLC0415

        ZoneInfo(value)
    except (ImportError, ZoneInfoNotFoundError, KeyError) as exc:
        raise ValueError(f"'{value}' is not a valid IANA timezone name.") from exc
    return value


def _validate_currency(value: str) -> str:
    """Validate and normalise a three-letter currency code (e.g. 'TND', 'EUR')."""
    v = value.strip().upper()
    if len(v) != 3 or not v.isalpha():
        raise ValueError("Currency must be exactly three letters (e.g. 'TND', 'EUR').")
    return v


class BusinessCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Fade Factory",
                    "description": "Modern barbershop in downtown Tunis.",
                    "address": "12 Avenue Habib Bourguiba, Tunis",
                    "phone": "+216 71 000 000",
                    "timezone": "Africa/Tunis",
                    "currency": "TND",
                }
            ]
        }
    )

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None)
    address: str | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=30)
    timezone: str
    currency: str | None = Field(default=None)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name must not be blank.")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return _validate_timezone(value)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_currency(value)


class BusinessStatusUpdate(BaseModel):
    """Request body for PATCH /businesses/{business_id}/status.

    Owners may activate or pause their business.  ``SUSPENDED`` is a
    platform-level lifecycle state and is rejected at the service layer.
    """

    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("status must not be blank.")
        return value.strip().upper()


class BusinessUpdate(BaseModel):
    """Partial-update body for PATCH /businesses/{business_id}.

    Only fields explicitly present in the request body are changed.
    An empty body (no fields at all) is rejected with 422.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    address: str | None = None
    phone: str | None = Field(default=None, max_length=30)
    timezone: str | None = None
    status: str | None = None
    currency: str | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_empty_body(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data:
            raise ValueError("At least one field must be provided.")
        return data

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name must not be null.")
        value = value.strip()
        if not value:
            raise ValueError("Name must not be blank.")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("timezone must not be null.")
        return _validate_timezone(value)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("status must not be null.")
        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        return value

    def present_fields(self) -> set[str]:
        """Return the set of field names actually supplied in the request body."""
        return self.model_fields_set


class BusinessRead(BaseModel):
    """Business representation returned by business management endpoints."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f",
                    "name": "Fade Factory",
                    "description": "Modern barbershop in downtown Tunis.",
                    "address": "12 Avenue Habib Bourguiba, Tunis",
                    "phone": "+216 71 000 000",
                    "timezone": "Africa/Tunis",
                    "currency": "TND",
                    "status": "ACTIVE",
                    "created_at": "2026-12-04T09:00:00Z",
                    "updated_at": "2026-12-04T09:00:00Z",
                    "my_role": "OWNER",
                    "membership_status": "ACTIVE",
                }
            ]
        },
    )

    id: uuid.UUID
    name: str
    description: str | None
    address: str | None
    phone: str | None
    timezone: str
    currency: str
    status: str
    created_at: datetime
    updated_at: datetime
    my_role: str
    membership_status: str


class PublicBusiness(BaseModel):
    """Public business profile visible to visitors and non-members."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f",
                    "name": "Fade Factory",
                    "description": "Modern barbershop in downtown Tunis.",
                    "address": "12 Avenue Habib Bourguiba, Tunis",
                    "phone": "+216 71 000 000",
                    "timezone": "Africa/Tunis",
                    "currency": "TND",
                }
            ]
        },
    )

    id: uuid.UUID
    name: str
    description: str | None
    address: str | None
    phone: str | None
    timezone: str
    currency: str


class PublicBusinessListResponse(BaseModel):
    """Paginated public business list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "id": "6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f",
                            "name": "Fade Factory",
                            "description": "Modern barbershop in downtown Tunis.",
                            "address": "12 Avenue Habib Bourguiba, Tunis",
                            "phone": "+216 71 000 000",
                            "timezone": "Africa/Tunis",
                            "currency": "TND",
                        }
                    ],
                    "total": 1,
                    "limit": 20,
                    "offset": 0,
                }
            ]
        }
    )

    items: list[PublicBusiness]
    total: int
    limit: int
    offset: int


class BusinessListItem(BusinessRead):
    """Single item in the GET /me/businesses response."""


class MyBusinessListResponse(BaseModel):
    items: list[BusinessListItem]
    total: int


class BusinessHoursInterval(BaseModel):
    """One recurring opening interval for a weekday.

    ``weekday`` follows ISO numbering: 0 = Monday, 6 = Sunday.  Multiple
    intervals for the same weekday model split shifts or lunch breaks; a
    weekday without intervals is closed.  Set ``is_closed`` to mark a weekday
    explicitly closed; opening times are then optional.
    """

    weekday: int = Field(ge=0, le=6, description="0 = Monday, 6 = Sunday")
    is_closed: bool = Field(
        default=False,
        description="When true, the weekday is explicitly closed.",
    )
    opens_at: time | None = Field(
        default=None,
        description="Local opening time (business timezone); required unless closed.",
    )
    closes_at: time | None = Field(
        default=None,
        description="Local closing time (business timezone); required unless closed.",
    )

    @model_validator(mode="after")
    def validate_interval(self) -> "BusinessHoursInterval":
        if self.is_closed:
            return self
        if self.opens_at is None or self.closes_at is None:
            raise ValueError("opens_at and closes_at are required unless is_closed is true.")
        if self.opens_at >= self.closes_at:
            raise ValueError("opens_at must be earlier than closes_at.")
        return self


class BusinessHoursItem(BusinessHoursInterval):
    """Stored business-hours interval with its identifier."""

    id: uuid.UUID


class BusinessHoursUpdate(BaseModel):
    """Full weekly replacement body for PUT /businesses/{business_id}/hours."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "hours": [
                        {"weekday": 0, "opens_at": "09:00", "closes_at": "12:00"},
                        {"weekday": 0, "opens_at": "13:00", "closes_at": "18:00"},
                        {"weekday": 5, "opens_at": "10:00", "closes_at": "16:00"},
                    ]
                }
            ]
        }
    )

    hours: list[BusinessHoursInterval] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_no_overlaps(self) -> "BusinessHoursUpdate":
        by_weekday: dict[int, list[BusinessHoursInterval]] = defaultdict(list)
        for interval in self.hours:
            by_weekday[interval.weekday].append(interval)

        for weekday, intervals in by_weekday.items():
            closed = [interval for interval in intervals if interval.is_closed]
            if len(closed) > 1:
                raise ValueError(f"Duplicate closed rows for weekday {weekday}.")
            if closed and len(intervals) > 1:
                raise ValueError(f"Weekday {weekday} cannot be both closed and open.")

            open_intervals = [interval for interval in intervals if not interval.is_closed]
            ordered = sorted(open_intervals, key=lambda item: item.opens_at)
            for previous, current in zip(ordered, ordered[1:], strict=False):
                if previous.closes_at is None or current.opens_at is None:
                    continue
                if current.opens_at < previous.closes_at:
                    raise ValueError(
                        "Opening intervals overlap on weekday "
                        f"{weekday}: {previous.opens_at}-{previous.closes_at} and "
                        f"{current.opens_at}-{current.closes_at}."
                    )
        return self


class BusinessHoursRead(BaseModel):
    """Weekly business hours returned by the hours endpoints."""

    business_id: uuid.UUID
    hours: list[BusinessHoursItem]


class BusinessScheduleExceptionCreate(BaseModel):
    """Request body for a business-wide closure."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "starts_at": "2026-12-24T00:00:00Z",
                    "ends_at": "2026-12-26T00:00:00Z",
                    "type": "CLOSURE",
                    "reason": "Public holiday",
                }
            ]
        },
    )

    starts_at: datetime | date
    ends_at: datetime | date
    type: ScheduleExceptionType = Field(
        default=ScheduleExceptionType.CLOSURE,
        validation_alias=AliasChoices("type", "exception_type"),
        description="Business-wide exceptions must be CLOSURE.",
    )
    staff_id: uuid.UUID | None = Field(
        default=None,
        description="Must be null; closures are business-wide.",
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

    @field_validator("type")
    @classmethod
    def validate_closure_type(cls, value: ScheduleExceptionType) -> ScheduleExceptionType:
        if value != ScheduleExceptionType.CLOSURE:
            raise ValueError("Business-wide exceptions must use type CLOSURE.")
        return value

    @field_validator("staff_id")
    @classmethod
    def validate_staff_id(cls, value: uuid.UUID | None) -> uuid.UUID | None:
        if value is not None:
            raise ValueError("Business-wide closures cannot reference a staff member.")
        return value

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_range(self) -> "BusinessScheduleExceptionCreate":
        if type(self.starts_at) is type(self.ends_at) and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at.")
        return self


class BusinessScheduleExceptionUpdate(BaseModel):
    """Partial update body for a business-wide closure."""

    model_config = ConfigDict(extra="forbid")

    starts_at: datetime | date | None = None
    ends_at: datetime | date | None = None
    type: ScheduleExceptionType | None = Field(
        default=None,
        validation_alias=AliasChoices("type", "exception_type"),
    )
    staff_id: uuid.UUID | None = Field(
        default=None,
        description="Must be null; closures are business-wide.",
    )
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def reject_empty_body(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data:
            raise ValueError("At least one field must be provided.")
        return data

    @model_validator(mode="after")
    def reject_null_type(self) -> "BusinessScheduleExceptionUpdate":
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

    @field_validator("type")
    @classmethod
    def validate_closure_type(
        cls,
        value: ScheduleExceptionType | None,
    ) -> ScheduleExceptionType | None:
        if value is not None and value != ScheduleExceptionType.CLOSURE:
            raise ValueError("Business-wide exceptions must use type CLOSURE.")
        return value

    @field_validator("staff_id")
    @classmethod
    def validate_staff_id(cls, value: uuid.UUID | None) -> uuid.UUID | None:
        if value is not None:
            raise ValueError("Business-wide closures cannot reference a staff member.")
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
