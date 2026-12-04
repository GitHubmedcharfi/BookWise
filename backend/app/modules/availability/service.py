"""Availability search business logic and data loading."""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import (
    Business,
    BusinessHours,
    BusinessStatus,
    ScheduleException,
    WorkingHours,
)
from app.modules.availability.engine import (
    AvailabilityStaff,
    LocalInterval,
    UtcInterval,
    compute_availability,
)
from app.modules.availability.provider import (
    BookingBusyIntervalProvider,
    BusyIntervalProvider,
)
from app.modules.availability.repository import AvailabilityRepository
from app.modules.availability.schemas import (
    AvailabilityResponse,
    AvailabilityServiceInfo,
    AvailabilitySlot,
)
from app.modules.schedules.timestamps import (
    local_date_end_exclusive_utc,
    local_date_start_utc,
)

_MAX_AVAILABILITY_RANGE_DAYS = 14


class AvailabilityService:
    def __init__(
        self,
        db: Session,
        busy_provider: BusyIntervalProvider | None = None,
    ) -> None:
        self.db = db
        self.repository = AvailabilityRepository(db)
        self.busy_provider = busy_provider or BookingBusyIntervalProvider(db)

    def get_availability(
        self,
        business_id: uuid.UUID,
        service_id: uuid.UUID,
        *,
        date_from: date,
        date_to: date | None,
        staff_id: uuid.UUID | None,
        now: datetime | None = None,
    ) -> AvailabilityResponse:
        now_utc = now or datetime.now(UTC)
        resolved_date_to = date_to or date_from

        business = self.repository.get_business(business_id)
        if business is None or business.status != BusinessStatus.ACTIVE.value:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        service = self.repository.get_active_service(business.id, service_id)
        if service is None:
            raise AppError(404, "SERVICE_NOT_FOUND", "Service not found.")

        self._validate_dates(business, date_from, resolved_date_to, now_utc)

        qualified_staff = self.repository.list_qualified_staff(business.id, service.id)
        if staff_id is not None:
            selected_staff = [member for member in qualified_staff if member.id == staff_id]
            if not selected_staff:
                raise AppError(404, "STAFF_NOT_FOUND", "Staff member not found.")
        else:
            selected_staff = qualified_staff

        service_info = AvailabilityServiceInfo(
            id=service.id,
            name=service.name,
            duration_minutes=service.duration_minutes,
            buffer_minutes=service.buffer_minutes,
        )
        if not selected_staff:
            return AvailabilityResponse(
                timezone=business.timezone,
                service=service_info,
                slots=[],
            )

        staff_ids = [member.id for member in selected_staff]
        range_start = local_date_start_utc(date_from, business.timezone)
        range_end = local_date_end_exclusive_utc(resolved_date_to, business.timezone)

        business_hours = self._business_hours_map(self.repository.list_business_hours(business.id))
        working_hours = self._working_hours_map(
            staff_ids,
            self.repository.list_working_hours(staff_ids),
        )
        business_closures = [
            UtcInterval(start=row.starts_at, end=row.ends_at)
            for row in self.repository.list_business_closures(
                business.id,
                range_start=range_start,
                range_end=range_end,
            )
        ]
        staff_exceptions = self._staff_exceptions_map(
            staff_ids,
            self.repository.list_staff_exceptions(
                staff_ids,
                range_start=range_start,
                range_end=range_end,
            ),
        )
        busy_intervals = self._busy_intervals_map(
            staff_ids,
            range_start=range_start,
            range_end=range_end,
        )

        staff_inputs = [
            AvailabilityStaff(
                staff_id=member.id,
                display_name=member.display_name,
                working_hours=working_hours.get(member.id, {}),
                exceptions=staff_exceptions.get(member.id, []),
                busy_intervals=busy_intervals.get(member.id, []),
            )
            for member in selected_staff
        ]
        slots = compute_availability(
            timezone_name=business.timezone,
            date_from=date_from,
            date_to=resolved_date_to,
            now=now_utc,
            duration_minutes=service.duration_minutes,
            buffer_minutes=service.buffer_minutes,
            granularity_minutes=settings.slot_granularity_minutes,
            business_hours=business_hours,
            staff=staff_inputs,
            business_closures=business_closures,
        )

        return AvailabilityResponse(
            timezone=business.timezone,
            service=service_info,
            slots=[
                AvailabilitySlot(
                    starts_at=slot.starts_at,
                    ends_at=slot.ends_at,
                    staff_id=slot.staff_id,
                    staff_display_name=slot.staff_display_name,
                )
                for slot in slots
            ],
        )

    @staticmethod
    def _validate_dates(
        business: Business,
        date_from: date,
        date_to: date,
        now: datetime,
    ) -> None:
        if date_to < date_from:
            raise AppError(
                422,
                "validation_error",
                "date_to must be on or after date_from.",
                details=[
                    {
                        "field": "date_to",
                        "message": "date_to must be on or after date_from.",
                    }
                ],
            )

        if (date_to - date_from).days > _MAX_AVAILABILITY_RANGE_DAYS:
            raise AppError(
                422,
                "validation_error",
                f"The date range must not exceed {_MAX_AVAILABILITY_RANGE_DAYS} days.",
                details=[
                    {
                        "field": "date_to",
                        "message": (
                            f"The date range must not exceed {_MAX_AVAILABILITY_RANGE_DAYS} days."
                        ),
                    }
                ],
            )

        horizon = now.astimezone(ZoneInfo(business.timezone)).date() + timedelta(
            days=settings.max_booking_horizon_days
        )
        if date_to > horizon:
            message = (
                f"date_to must not be more than {settings.max_booking_horizon_days} "
                "days in the future."
            )
            raise AppError(
                422,
                "validation_error",
                message,
                details=[{"field": "date_to", "message": message}],
            )

    @staticmethod
    def _business_hours_map(rows: list[BusinessHours]) -> dict[int, list[LocalInterval]]:
        closed_weekdays = {row.weekday for row in rows if row.is_closed}
        mapping: dict[int, list[LocalInterval]] = {}
        for row in rows:
            if row.weekday in closed_weekdays:
                continue
            if row.opens_at is None or row.closes_at is None:
                continue
            mapping.setdefault(row.weekday, []).append(
                LocalInterval(start=row.opens_at, end=row.closes_at)
            )
        return mapping

    @staticmethod
    def _working_hours_map(
        staff_ids: list[uuid.UUID],
        rows: list[WorkingHours],
    ) -> dict[uuid.UUID, dict[int, list[LocalInterval]]]:
        mapping: dict[uuid.UUID, dict[int, list[LocalInterval]]] = {
            staff_id: {} for staff_id in staff_ids
        }
        for row in rows:
            if row.staff_id not in mapping:
                continue
            mapping[row.staff_id].setdefault(row.weekday, []).append(
                LocalInterval(start=row.starts_at, end=row.ends_at)
            )
        return mapping

    @staticmethod
    def _staff_exceptions_map(
        staff_ids: list[uuid.UUID],
        rows: list[ScheduleException],
    ) -> dict[uuid.UUID, list[UtcInterval]]:
        mapping: dict[uuid.UUID, list[UtcInterval]] = {staff_id: [] for staff_id in staff_ids}
        for row in rows:
            if row.staff_id is None or row.staff_id not in mapping:
                continue
            mapping[row.staff_id].append(UtcInterval(start=row.starts_at, end=row.ends_at))
        return mapping

    def _busy_intervals_map(
        self,
        staff_ids: list[uuid.UUID],
        *,
        range_start: datetime,
        range_end: datetime,
    ) -> dict[uuid.UUID, list[UtcInterval]]:
        mapping: dict[uuid.UUID, list[UtcInterval]] = {staff_id: [] for staff_id in staff_ids}
        for item in self.busy_provider.get_active_busy_intervals(
            staff_ids,
            range_start,
            range_end,
        ):
            if item.staff_id not in mapping:
                continue
            mapping[item.staff_id].append(
                UtcInterval(
                    start=item.starts_at.astimezone(UTC),
                    end=item.ends_at.astimezone(UTC),
                )
            )
        return mapping
