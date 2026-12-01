"""Pydantic v2 schemas for the businesses module."""

import uuid
from datetime import datetime
from typing import Annotated, Any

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


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class BusinessCreate(BaseModel):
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


class BusinessUpdate(BaseModel):
    """Partial-update body for PATCH /businesses/{business_id}.

    Only fields explicitly present in the request body are changed.
    An empty body (no fields at all) is rejected with 422.
    """

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str | None, Field(min_length=1, max_length=160)] = Field(
        default=...,  # sentinel – we detect absence via model_fields_set
        exclude=True,  # don't serialize the sentinel
    )
    description: str | None = Field(default=...)
    address: str | None = Field(default=...)
    phone: Annotated[str | None, Field(max_length=30)] = Field(default=...)
    timezone: str | None = Field(default=...)
    status: str | None = Field(default=...)
    currency: str | None = Field(default=...)

    # We use a plain dict to hold only what the caller sent.
    # Pydantic's model_fields_set gives us exactly the keys present in the body.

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
        # Actual immutability rejection is done in service.py with FIELD_IMMUTABLE code.
        return value

    def present_fields(self) -> set[str]:
        """Return the set of field names actually supplied in the request body."""
        return self.model_fields_set


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class BusinessRead(BaseModel):
    """Business representation returned by all three endpoints."""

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


class BusinessListItem(BusinessRead):
    """Single item in the GET /me/businesses response."""


class MyBusinessListResponse(BaseModel):
    items: list[BusinessListItem]
    total: int
