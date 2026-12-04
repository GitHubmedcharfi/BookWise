"""Timestamp parsing and business-timezone conversion for schedules."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def parse_datetime_or_date(value: object) -> object:
    """Parse an ISO-8601 datetime or date-only string.

    Date-only strings stay :class:`datetime.date` so the service layer can
    interpret them in the owning business's IANA timezone.
    """
    if value is None or isinstance(value, (datetime, date)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("Timestamp must not be blank.")
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return date.fromisoformat(text)
        normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        return datetime.fromisoformat(normalized)
    return value


def ensure_aware_utc(value: datetime) -> datetime:
    """Require an explicit timezone and normalise *value* to UTC."""
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("Datetimes must include a timezone offset (for example 'Z' or '+01:00').")
    return value.astimezone(UTC)


def local_date_start_utc(value: date, timezone_name: str) -> datetime:
    """Return local midnight for *value* as a UTC instant."""
    return datetime.combine(value, time.min, tzinfo=ZoneInfo(timezone_name)).astimezone(UTC)


def local_date_end_exclusive_utc(value: date, timezone_name: str) -> datetime:
    """Return local midnight after *value* as a UTC instant (exclusive end)."""
    return local_date_start_utc(value + timedelta(days=1), timezone_name)


def resolve_schedule_datetime(value: datetime | date, timezone_name: str) -> datetime:
    """Resolve an aware datetime or date-only value to a UTC instant."""
    if isinstance(value, datetime):
        return ensure_aware_utc(value)
    return local_date_start_utc(value, timezone_name)
