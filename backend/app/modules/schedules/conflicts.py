"""Booking conflict hooks for schedule exceptions."""

import uuid
from datetime import datetime
from typing import Any


def find_conflicting_bookings(
    business_id: uuid.UUID,
    staff_id: uuid.UUID | None,
    starts_at: datetime,
    ends_at: datetime,
) -> list[Any]:
    """Return confirmed bookings overlapping the proposed exception window.

    TODO(bookings): query the bookings table once the bookings module exists
    and return overlapping CONFIRMED bookings.  Callers must then respond 409
    listing the conflicting bookings.  The bookings module is intentionally out
    of scope for this use case, so the stub returns no conflicts.
    """
    return []
