"""Pydantic v2 schemas for the businesses module."""

import uuid
from collections import defaultdict
from datetime import datetime, time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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

    model_config = ConfigDict(from_attributes=True)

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


class BusinessListItem(BusinessRead):
    """Single item in the GET /me/businesses response."""


class MyBusinessListResponse(BaseModel):
    items: list[BusinessListItem]
    total: int


class BusinessHoursInterval(BaseModel):
    """One recurring opening interval for a weekday.

    ``weekday`` follows ISO numbering: 0 = Monday, 6 = Sunday.  Multiple
    intervals for the same weekday model split shifts or lunch breaks; a
    weekday without intervals is closed.
    """

    weekday: int = Field(ge=0, le=6, description="0 = Monday, 6 = Sunday")
    opens_at: time = Field(description="Local opening time (business timezone).")
    closes_at: time = Field(description="Local closing time (business timezone).")

    @model_validator(mode="after")
    def validate_interval(self) -> "BusinessHoursInterval":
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
            ordered = sorted(intervals, key=lambda item: item.opens_at)
            for previous, current in zip(ordered, ordered[1:], strict=False):
                if current.opens_at < previous.closes_at:
                    raise ValueError(f"Opening intervals overlap on weekday {weekday}.")
        return self


class BusinessHoursRead(BaseModel):
    """Weekly business hours returned by the hours endpoints."""

    business_id: uuid.UUID
    hours: list[BusinessHoursItem]
