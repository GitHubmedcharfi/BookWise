"""Pydantic v2 schemas for the service catalogue."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models.service import ServiceStatus


def _normalize_name(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("name must not be blank.")
    return stripped


def _normalize_currency(value: str) -> str:
    normalized = value.strip().upper()
    if len(normalized) != 3 or not normalized.isalpha():
        raise ValueError("Currency must be exactly three letters (e.g. 'TND', 'EUR').")
    return normalized


def _normalize_status(value: ServiceStatus | str) -> ServiceStatus:
    if isinstance(value, ServiceStatus):
        return value
    try:
        return ServiceStatus(str(value).strip().upper())
    except ValueError as exc:
        raise ValueError("status must be active or inactive.") from exc


class ServiceCreate(BaseModel):
    """Request body for POST /businesses/{business_id}/services."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Signature Haircut",
                    "description": "Consultation, wash, cut, and finish.",
                    "duration_minutes": 45,
                    "buffer_minutes": 10,
                    "price_amount": "19.99",
                    "currency": "TND",
                    "status": "active",
                }
            ]
        },
    )

    name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    duration_minutes: int = Field(gt=0)
    buffer_minutes: int = Field(default=0, ge=0)
    price_amount: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    currency: str | None = Field(default=None, description="Defaults to the business currency.")
    status: ServiceStatus = ServiceStatus.ACTIVE

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_currency(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: ServiceStatus | str) -> ServiceStatus:
        return _normalize_status(value)


class ServiceUpdate(BaseModel):
    """Partial-update body for PATCH /businesses/{business_id}/services/{service_id}."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=160)
    description: str | None = None
    duration_minutes: int | None = Field(default=None, gt=0)
    buffer_minutes: int | None = Field(default=None, ge=0)
    price_amount: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    currency: str | None = None
    status: ServiceStatus | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_empty_body(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data:
            raise ValueError("At least one field must be provided.")
        return data

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("name must not be null.")
        return _normalize_name(value)

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("duration_minutes must not be null.")
        return value

    @field_validator("buffer_minutes")
    @classmethod
    def validate_buffer(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("buffer_minutes must not be null.")
        return value

    @field_validator("price_amount")
    @classmethod
    def validate_price(cls, value: Decimal | None) -> Decimal:
        if value is None:
            raise ValueError("price_amount must not be null.")
        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("currency must not be null.")
        return _normalize_currency(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: ServiceStatus | str | None) -> ServiceStatus:
        if value is None:
            raise ValueError("status must not be null.")
        return _normalize_status(value)

    def present_fields(self) -> set[str]:
        return self.model_fields_set


class ServiceRead(BaseModel):
    """Service representation returned by catalogue endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_id: uuid.UUID
    name: str
    description: str | None
    duration_minutes: int
    buffer_minutes: int
    price_amount: Decimal
    currency: str
    status: ServiceStatus
    created_at: datetime
    updated_at: datetime


class ServiceListResponse(BaseModel):
    items: list[ServiceRead]
    total: int
    limit: int
    offset: int


class PublicService(BaseModel):
    """Public service representation visible to visitors and non-members."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                    "name": "Signature Haircut",
                    "description": "Consultation, wash, cut, and finish.",
                    "duration_minutes": 45,
                    "buffer_minutes": 10,
                    "price_amount": "19.99",
                    "currency": "TND",
                }
            ]
        },
    )

    id: uuid.UUID
    name: str
    description: str | None
    duration_minutes: int
    buffer_minutes: int
    price_amount: Decimal
    currency: str


class PublicServiceListResponse(BaseModel):
    """Paginated public service catalogue."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                            "name": "Signature Haircut",
                            "description": "Consultation, wash, cut, and finish.",
                            "duration_minutes": 45,
                            "buffer_minutes": 10,
                            "price_amount": "19.99",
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

    items: list[PublicService]
    total: int
    limit: int
    offset: int
