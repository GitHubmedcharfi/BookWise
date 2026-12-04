"""Pure availability slot computation.

This module deliberately has no database, FastAPI, or ORM imports so the slot
rules can be tested in isolation and reused by future booking flows.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class LocalInterval:
    """A recurring interval expressed as local wall-clock times."""

    start: time
    end: time


@dataclass(frozen=True, slots=True)
class UtcInterval:
    """An absolute interval expressed as timezone-aware UTC instants."""

    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class AvailabilityStaff:
    """The schedule inputs for one qualified staff member."""

    staff_id: UUID
    display_name: str
    working_hours: Mapping[int, Sequence[LocalInterval]]
    exceptions: Sequence[UtcInterval] = ()
    busy_intervals: Sequence[UtcInterval] = ()


@dataclass(frozen=True, slots=True)
class Slot:
    """A proposed appointment start/end for a staff member."""

    starts_at: datetime
    ends_at: datetime
    staff_id: UUID
    staff_display_name: str


def compute_availability(
    *,
    timezone_name: str,
    date_from: date,
    date_to: date,
    now: datetime,
    duration_minutes: int,
    buffer_minutes: int,
    granularity_minutes: int,
    business_hours: Mapping[int, Sequence[LocalInterval]],
    staff: Sequence[AvailabilityStaff],
    business_closures: Sequence[UtcInterval] = (),
) -> list[Slot]:
    """Return advisory slots for the requested local date range.

    Candidate starts are aligned to local midnight and stepped by
    ``granularity_minutes``. A candidate is valid only when the complete
    occupied interval (duration + buffer) fits inside the intersection of the
    business and staff working hours, does not overlap a closure/exception/busy
    interval, starts no earlier than ``now``, and maps to a real local time.
    """
    if date_to < date_from:
        raise ValueError("date_to must be on or after date_from.")
    if duration_minutes <= 0:
        raise ValueError("duration_minutes must be positive.")
    if buffer_minutes < 0:
        raise ValueError("buffer_minutes must not be negative.")
    if granularity_minutes <= 0:
        raise ValueError("granularity_minutes must be positive.")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")

    timezone = ZoneInfo(timezone_name)
    now_utc = now.astimezone(UTC)
    occupied = timedelta(minutes=duration_minutes + buffer_minutes)
    slots: list[Slot] = []

    day_count = (date_to - date_from).days + 1
    for day_offset in range(day_count):
        local_date = date_from + timedelta(days=day_offset)
        weekday = local_date.weekday()
        business_intervals = _utc_intervals(
            local_date,
            business_hours.get(weekday, ()),
            timezone,
        )
        if not business_intervals:
            continue

        for staff_member in staff:
            staff_intervals = _utc_intervals(
                local_date,
                staff_member.working_hours.get(weekday, ()),
                timezone,
            )
            allowed_intervals = _intersections(business_intervals, staff_intervals)
            if not allowed_intervals:
                continue

            for minute_of_day in range(0, 24 * 60, granularity_minutes):
                local_start = datetime.combine(
                    local_date,
                    time(minute_of_day // 60, minute_of_day % 60),
                )
                starts_at = _local_to_utc(local_start, timezone)
                if starts_at is None or starts_at < now_utc:
                    continue

                ends_at = starts_at + occupied
                if not _fits_any(starts_at, ends_at, allowed_intervals):
                    continue
                if _overlaps_any(starts_at, ends_at, business_closures):
                    continue
                if _overlaps_any(starts_at, ends_at, staff_member.exceptions):
                    continue
                if _overlaps_any(starts_at, ends_at, staff_member.busy_intervals):
                    continue

                slots.append(
                    Slot(
                        starts_at=starts_at,
                        ends_at=ends_at,
                        staff_id=staff_member.staff_id,
                        staff_display_name=staff_member.display_name,
                    )
                )

    slots.sort(key=lambda slot: (slot.starts_at, slot.staff_display_name, str(slot.staff_id)))
    return slots


def _local_to_utc(local_value: datetime, timezone: ZoneInfo) -> datetime | None:
    """Convert a naive local wall time to UTC, or return None if it does not exist."""
    local_value = local_value.replace(tzinfo=timezone)
    utc_value = local_value.astimezone(UTC)
    if utc_value.astimezone(timezone).replace(tzinfo=None) != local_value.replace(tzinfo=None):
        return None
    return utc_value


def _utc_intervals(
    local_date: date,
    intervals: Sequence[LocalInterval],
    timezone: ZoneInfo,
) -> list[UtcInterval]:
    result: list[UtcInterval] = []
    for interval in intervals:
        if interval.start >= interval.end:
            continue
        starts_at = _local_to_utc(datetime.combine(local_date, interval.start), timezone)
        ends_at = _local_to_utc(datetime.combine(local_date, interval.end), timezone)
        if starts_at is None or ends_at is None or ends_at <= starts_at:
            continue
        result.append(UtcInterval(start=starts_at, end=ends_at))
    return result


def _intersections(
    first: Sequence[UtcInterval],
    second: Sequence[UtcInterval],
) -> list[UtcInterval]:
    result: list[UtcInterval] = []
    for left in first:
        for right in second:
            starts_at = max(left.start, right.start)
            ends_at = min(left.end, right.end)
            if starts_at < ends_at:
                result.append(UtcInterval(start=starts_at, end=ends_at))
    return result


def _fits_any(starts_at: datetime, ends_at: datetime, intervals: Sequence[UtcInterval]) -> bool:
    return any(starts_at >= interval.start and ends_at <= interval.end for interval in intervals)


def _overlaps_any(
    starts_at: datetime,
    ends_at: datetime,
    intervals: Sequence[UtcInterval],
) -> bool:
    return any(starts_at < interval.end and interval.start < ends_at for interval in intervals)
