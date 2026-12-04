"""Bulk database access for availability search."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Business,
    BusinessHours,
    ScheduleException,
    ScheduleExceptionType,
    Service,
    ServiceStatus,
    StaffProfile,
    StaffService,
    StaffStatus,
    WorkingHours,
)


class AvailabilityRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_business(self, business_id: uuid.UUID) -> Business | None:
        return self.db.get(Business, business_id)

    def get_active_service(
        self,
        business_id: uuid.UUID,
        service_id: uuid.UUID,
    ) -> Service | None:
        return self.db.scalar(
            select(Service).where(
                Service.id == service_id,
                Service.business_id == business_id,
                Service.status == ServiceStatus.ACTIVE.value,
            )
        )

    def list_qualified_staff(
        self,
        business_id: uuid.UUID,
        service_id: uuid.UUID,
    ) -> list[StaffProfile]:
        return list(
            self.db.scalars(
                select(StaffProfile)
                .join(StaffService, StaffService.staff_id == StaffProfile.id)
                .where(
                    StaffProfile.business_id == business_id,
                    StaffProfile.status == StaffStatus.ACTIVE.value,
                    StaffService.service_id == service_id,
                )
                .order_by(StaffProfile.display_name.asc(), StaffProfile.id.asc())
            )
        )

    def list_business_hours(self, business_id: uuid.UUID) -> list[BusinessHours]:
        return list(
            self.db.scalars(
                select(BusinessHours)
                .where(BusinessHours.business_id == business_id)
                .order_by(BusinessHours.weekday.asc(), BusinessHours.opens_at.asc())
            )
        )

    def list_working_hours(self, staff_ids: list[uuid.UUID]) -> list[WorkingHours]:
        if not staff_ids:
            return []
        return list(
            self.db.scalars(
                select(WorkingHours)
                .where(WorkingHours.staff_id.in_(staff_ids))
                .order_by(
                    WorkingHours.staff_id.asc(),
                    WorkingHours.weekday.asc(),
                    WorkingHours.starts_at.asc(),
                )
            )
        )

    def list_business_closures(
        self,
        business_id: uuid.UUID,
        *,
        range_start: datetime,
        range_end: datetime,
    ) -> list[ScheduleException]:
        return list(
            self.db.scalars(
                select(ScheduleException).where(
                    ScheduleException.business_id == business_id,
                    ScheduleException.staff_id.is_(None),
                    ScheduleException.exception_type == ScheduleExceptionType.CLOSURE.value,
                    ScheduleException.ends_at > range_start,
                    ScheduleException.starts_at < range_end,
                )
            )
        )

    def list_staff_exceptions(
        self,
        staff_ids: list[uuid.UUID],
        *,
        range_start: datetime,
        range_end: datetime,
    ) -> list[ScheduleException]:
        if not staff_ids:
            return []
        return list(
            self.db.scalars(
                select(ScheduleException).where(
                    ScheduleException.staff_id.in_(staff_ids),
                    ScheduleException.exception_type.in_(
                        [
                            ScheduleExceptionType.BREAK.value,
                            ScheduleExceptionType.LEAVE.value,
                            ScheduleExceptionType.UNAVAILABLE.value,
                        ]
                    ),
                    ScheduleException.ends_at > range_start,
                    ScheduleException.starts_at < range_end,
                )
            )
        )
