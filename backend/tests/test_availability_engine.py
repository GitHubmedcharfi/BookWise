"""Pure-function tests for the availability slot engine (use case 8)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.availability.engine import (
    AvailabilityStaff,
    LocalInterval,
    UtcInterval,
    compute_availability,
)
from app.modules.availability.provider import ACTIVE_STATUSES, BookingBusyIntervalProvider

STAFF_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_STAFF_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
MONDAY = date(2026, 12, 7)
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _local(start_hour: int, start_minute: int, end_hour: int, end_minute: int) -> LocalInterval:
    return LocalInterval(
        start=time(start_hour, start_minute),
        end=time(end_hour, end_minute),
    )


def _utc(year: int, month: int, day: int, hour: int, minute: int = 0) -> UtcInterval:
    start = datetime(year, month, day, hour, minute, tzinfo=UTC)
    return UtcInterval(start=start, end=start + timedelta(minutes=30))


def _staff(
    *,
    staff_id: uuid.UUID = STAFF_ID,
    display_name: str = "Ali Barber",
    working_hours: dict[int, list[LocalInterval]] | None = None,
    exceptions: list[UtcInterval] | None = None,
    busy_intervals: list[UtcInterval] | None = None,
) -> AvailabilityStaff:
    return AvailabilityStaff(
        staff_id=staff_id,
        display_name=display_name,
        working_hours=working_hours or {MONDAY.weekday(): [_local(9, 0, 17, 0)]},
        exceptions=exceptions or [],
        busy_intervals=busy_intervals or [],
    )


def _run(
    *,
    timezone_name: str = "UTC",
    date_from: date = MONDAY,
    date_to: date | None = None,
    now: datetime = NOW,
    duration_minutes: int = 60,
    buffer_minutes: int = 0,
    granularity_minutes: int = 15,
    business_hours: dict[int, list[LocalInterval]] | None = None,
    staff: list[AvailabilityStaff] | None = None,
    business_closures: list[UtcInterval] | None = None,
):
    return compute_availability(
        timezone_name=timezone_name,
        date_from=date_from,
        date_to=date_to or date_from,
        now=now,
        duration_minutes=duration_minutes,
        buffer_minutes=buffer_minutes,
        granularity_minutes=granularity_minutes,
        business_hours=business_hours
        if business_hours is not None
        else {MONDAY.weekday(): [_local(9, 0, 17, 0)]},
        staff=staff if staff is not None else [_staff()],
        business_closures=business_closures or [],
    )


def test_one_hour_service_returns_expected_first_and_last_starts() -> None:
    slots = _run()

    assert slots[0].starts_at == datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    assert slots[0].ends_at == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    assert slots[-1].starts_at == datetime(2026, 12, 7, 16, 0, tzinfo=UTC)
    assert slots[-1].ends_at == datetime(2026, 12, 7, 17, 0, tzinfo=UTC)
    assert len(slots) == 29
    assert slots[0].staff_id == STAFF_ID
    assert slots[0].staff_display_name == "Ali Barber"


def test_service_longer_than_remaining_working_interval_does_not_fit() -> None:
    slots = _run(
        duration_minutes=90,
        business_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]},
        staff=[_staff(working_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]})],
    )

    assert slots == []


def test_buffer_is_included_in_occupied_length_and_last_start() -> None:
    slots = _run(
        duration_minutes=30,
        buffer_minutes=10,
        granularity_minutes=5,
        business_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]},
        staff=[_staff(working_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]})],
    )

    assert slots[0].starts_at == datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    assert slots[-1].starts_at == datetime(2026, 12, 7, 9, 20, tzinfo=UTC)
    assert slots[-1].ends_at == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    assert [slot.starts_at.minute for slot in slots] == [0, 5, 10, 15, 20]


def test_staff_break_and_business_closure_block_overlaps_but_allow_touching() -> None:
    business_hours = {MONDAY.weekday(): [_local(9, 0, 11, 0)]}
    staff_hours = {MONDAY.weekday(): [_local(9, 0, 11, 0)]}
    break_interval = [
        UtcInterval(
            start=datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
            end=datetime(2026, 12, 7, 10, 15, tzinfo=UTC),
        )
    ]
    break_slots = _run(
        duration_minutes=30,
        business_hours=business_hours,
        staff=[_staff(working_hours=staff_hours, exceptions=break_interval)],
    )
    break_starts = [slot.starts_at.strftime("%H:%M") for slot in break_slots]
    assert "09:30" in break_starts
    assert "09:45" not in break_starts
    assert "10:00" not in break_starts
    assert "10:15" in break_starts

    closure = [
        UtcInterval(
            start=datetime(2026, 12, 7, 10, 1, tzinfo=UTC),
            end=datetime(2026, 12, 7, 10, 15, tzinfo=UTC),
        )
    ]
    closure_slots = _run(
        duration_minutes=30,
        business_hours=business_hours,
        staff=[_staff(working_hours=staff_hours)],
        business_closures=closure,
    )
    closure_starts = [slot.starts_at.strftime("%H:%M") for slot in closure_slots]
    assert "09:30" in closure_starts
    assert "09:45" not in closure_starts
    assert "10:15" in closure_starts


def test_multiple_working_intervals_do_not_span_the_gap() -> None:
    slots = _run(
        business_hours={MONDAY.weekday(): [_local(9, 0, 18, 0)]},
        staff=[
            _staff(
                working_hours={
                    MONDAY.weekday(): [
                        _local(9, 0, 12, 0),
                        _local(13, 0, 17, 0),
                    ]
                }
            )
        ],
    )

    starts = [slot.starts_at for slot in slots]
    assert datetime(2026, 12, 7, 11, 0, tzinfo=UTC) in starts
    assert datetime(2026, 12, 7, 13, 0, tzinfo=UTC) in starts
    assert all(
        not (
            datetime(2026, 12, 7, 12, 0, tzinfo=UTC) <= s < datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
        )
        for s in starts
    )
    assert all(
        slot.ends_at <= datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
        or slot.starts_at >= datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
        for slot in slots
    )


def test_closed_weekday_returns_no_slots_and_staff_hours_are_clipped_to_business() -> None:
    assert _run(business_hours={}) == []

    slots = _run(
        business_hours={MONDAY.weekday(): [_local(9, 0, 12, 0)]},
        staff=[_staff(working_hours={MONDAY.weekday(): [_local(8, 0, 14, 0)]})],
    )

    assert slots[0].starts_at == datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    assert slots[-1].starts_at == datetime(2026, 12, 7, 11, 0, tzinfo=UTC)
    assert all(slot.starts_at >= datetime(2026, 12, 7, 9, 0, tzinfo=UTC) for slot in slots)
    assert all(slot.ends_at <= datetime(2026, 12, 7, 12, 0, tzinfo=UTC) for slot in slots)


def test_past_slots_are_excluded() -> None:
    now = datetime(2026, 12, 7, 10, 7, tzinfo=UTC)
    slots = _run(now=now)

    assert slots[0].starts_at == datetime(2026, 12, 7, 10, 15, tzinfo=UTC)
    assert all(slot.starts_at >= now for slot in slots)

    assert _run(now=datetime(2026, 12, 7, 17, 1, tzinfo=UTC)) == []


def test_busy_interval_blocks_only_overlapping_slots() -> None:
    busy = [
        UtcInterval(
            start=datetime(2026, 12, 7, 9, 30, tzinfo=UTC),
            end=datetime(2026, 12, 7, 9, 45, tzinfo=UTC),
        )
    ]
    slots = _run(
        duration_minutes=15,
        business_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]},
        staff=[
            _staff(working_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]}, busy_intervals=busy)
        ],
    )

    starts = [slot.starts_at.strftime("%H:%M") for slot in slots]
    assert starts == ["09:00", "09:15", "09:45"]

    assert frozenset({"CONFIRMED"}) == ACTIVE_STATUSES
    assert (
        BookingBusyIntervalProvider().get_active_busy_intervals(
            [STAFF_ID],
            NOW,
            NOW + timedelta(days=1),
        )
        == []
    )


def test_africa_tunis_midnight_boundary_uses_business_timezone() -> None:
    slots = _run(
        timezone_name="Africa/Tunis",
        business_hours={MONDAY.weekday(): [_local(0, 0, 1, 0)]},
        staff=[_staff(working_hours={MONDAY.weekday(): [_local(0, 0, 1, 0)]})],
        duration_minutes=30,
    )

    assert slots[0].starts_at == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)
    assert slots[-1].starts_at == datetime(2026, 12, 6, 23, 30, tzinfo=UTC)
    assert slots[-1].ends_at == datetime(2026, 12, 7, 0, 0, tzinfo=UTC)


def test_europe_paris_spring_forward_skips_nonexistent_local_times() -> None:
    transition_date = date(2026, 3, 29)
    timezone = ZoneInfo("Europe/Paris")
    slots = _run(
        timezone_name="Europe/Paris",
        date_from=transition_date,
        now=datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
        duration_minutes=30,
        business_hours={transition_date.weekday(): [_local(0, 0, 4, 0)]},
        staff=[
            _staff(
                working_hours={transition_date.weekday(): [_local(0, 0, 4, 0)]},
            )
        ],
    )

    local_starts = [slot.starts_at.astimezone(timezone) for slot in slots]
    assert all(local.hour != 2 for local in local_starts)
    assert len(slots) == 11
    assert local_starts[0] == datetime(2026, 3, 29, 0, 0, tzinfo=timezone)
    assert local_starts[-1] == datetime(2026, 3, 29, 3, 30, tzinfo=timezone)
    assert slots[-1].ends_at == datetime(2026, 3, 29, 2, 0, tzinfo=UTC)


def test_slots_are_sorted_by_start_then_staff_display_name() -> None:
    slots = _run(
        business_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]},
        staff=[
            _staff(display_name="Zoe", working_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]}),
            _staff(
                staff_id=OTHER_STAFF_ID,
                display_name="Amy",
                working_hours={MONDAY.weekday(): [_local(9, 0, 10, 0)]},
            ),
        ],
        duration_minutes=30,
    )

    assert [(slot.starts_at, slot.staff_display_name) for slot in slots] == sorted(
        (slot.starts_at, slot.staff_display_name) for slot in slots
    )
    assert [slot.staff_display_name for slot in slots[:2]] == ["Amy", "Zoe"]
