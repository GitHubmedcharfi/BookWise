"""Busy-interval provider contract for availability.

The bookings module is implemented in a later use case. Until then the
production provider returns no intervals; the interface and shared status
constant are ready for use case 10.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.booking import BookingStatus

ACTIVE_STATUSES = frozenset({BookingStatus.CONFIRMED.value})


@dataclass(frozen=True, slots=True)
class BusyInterval:
    """An active booking interval that must block availability."""

    staff_id: UUID
    starts_at: datetime
    ends_at: datetime


class BusyIntervalProvider(Protocol):
    """Loads active busy intervals for the qualified staff in a time window."""

    def get_active_busy_intervals(
        self,
        staff_ids: list[UUID],
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[BusyInterval]: ...


class BookingBusyIntervalProvider:
    """Bookings-backed provider placeholder for use case 10."""

    def __init__(self, db: Session | None = None) -> None:
        self.db = db

    def get_active_busy_intervals(
        self,
        staff_ids: list[UUID],
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[BusyInterval]:
        # TODO(bookings): query Booking.staff_id.in_(staff_ids),
        # status.in_(ACTIVE_STATUSES), starts_at < end_utc, ends_at > start_utc.
        return []
