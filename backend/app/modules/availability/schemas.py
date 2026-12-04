"""Pydantic schemas for public availability search."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AvailabilityServiceInfo(BaseModel):
    """The service whose occupied length drives the slot calculation."""

    id: uuid.UUID
    name: str
    duration_minutes: int
    buffer_minutes: int


class AvailabilitySlot(BaseModel):
    """One advisory start/end proposal for a qualified staff member."""

    starts_at: datetime
    ends_at: datetime
    staff_id: uuid.UUID
    staff_display_name: str


class AvailabilityResponse(BaseModel):
    """Advisory availability for a service over a local date range."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "timezone": "Africa/Tunis",
                    "service": {
                        "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                        "name": "Signature Haircut",
                        "duration_minutes": 30,
                        "buffer_minutes": 10,
                    },
                    "slots": [
                        {
                            "starts_at": "2026-12-07T09:00:00Z",
                            "ends_at": "2026-12-07T09:40:00Z",
                            "staff_id": "d290f1ee-6c54-4b01-90e6-d701748f0851",
                            "staff_display_name": "Ali Barber",
                        }
                    ],
                    "slots_are_advisory": True,
                    "notice": "Slots are advisory and are not held or reserved.",
                }
            ]
        }
    )

    timezone: str
    service: AvailabilityServiceInfo
    slots: list[AvailabilitySlot]
    slots_are_advisory: bool = Field(
        default=True,
        description="Slots are advisory and are not held or reserved.",
    )
    notice: str = Field(
        default="Slots are advisory and are not held or reserved.",
        description="Human-readable reminder that availability is not a reservation.",
    )
