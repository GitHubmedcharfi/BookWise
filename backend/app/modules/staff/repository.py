"""Database access for staff profiles and their schedules."""

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    BusinessHours,
    BusinessMember,
    ScheduleException,
    StaffProfile,
    User,
    WorkingHours,
)


class StaffRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_user_by_email(self, email: str) -> User | None:
        return self.db.scalar(select(User).where(func.lower(User.email) == email.lower()))

    def get_membership(
        self,
        business_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> BusinessMember | None:
        return self.db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == business_id,
                BusinessMember.user_id == user_id,
            )
        )

    def get_profile(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
    ) -> StaffProfile | None:
        return self.db.scalar(
            select(StaffProfile).where(
                StaffProfile.id == staff_id,
                StaffProfile.business_id == business_id,
            )
        )

    def get_profile_by_user(
        self,
        business_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> StaffProfile | None:
        return self.db.scalar(
            select(StaffProfile).where(
                StaffProfile.business_id == business_id,
                StaffProfile.user_id == user_id,
            )
        )

    def add_profile(self, profile: StaffProfile) -> None:
        self.db.add(profile)

    def add_membership(self, membership: BusinessMember) -> None:
        self.db.add(membership)

    def list_working_hours(self, staff_id: uuid.UUID) -> list[WorkingHours]:
        return list(
            self.db.scalars(
                select(WorkingHours)
                .where(WorkingHours.staff_id == staff_id)
                .order_by(WorkingHours.weekday, WorkingHours.starts_at)
            )
        )

    def replace_working_hours(
        self,
        staff_id: uuid.UUID,
        intervals: Iterable[WorkingHours],
    ) -> None:
        self.db.execute(delete(WorkingHours).where(WorkingHours.staff_id == staff_id))
        for interval in intervals:
            self.db.add(interval)

    def get_exception(
        self,
        staff_id: uuid.UUID,
        exception_id: uuid.UUID,
    ) -> ScheduleException | None:
        return self.db.scalar(
            select(ScheduleException).where(
                ScheduleException.id == exception_id,
                ScheduleException.staff_id == staff_id,
            )
        )

    def list_exceptions(self, staff_id: uuid.UUID) -> list[ScheduleException]:
        return list(
            self.db.scalars(
                select(ScheduleException)
                .where(ScheduleException.staff_id == staff_id)
                .order_by(ScheduleException.starts_at, ScheduleException.id)
            )
        )

    def find_exact_exception(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        exception_type: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> ScheduleException | None:
        statement = select(ScheduleException).where(
            ScheduleException.business_id == business_id,
            ScheduleException.staff_id == staff_id,
            ScheduleException.exception_type == exception_type,
            ScheduleException.starts_at == starts_at,
            ScheduleException.ends_at == ends_at,
        )
        if exclude_id is not None:
            statement = statement.where(ScheduleException.id != exclude_id)
        return self.db.scalar(statement.limit(1))

    def list_business_hours(self, business_id: uuid.UUID) -> list[BusinessHours]:
        return list(
            self.db.scalars(
                select(BusinessHours)
                .where(BusinessHours.business_id == business_id)
                .order_by(BusinessHours.weekday, BusinessHours.opens_at)
            )
        )

    def add_exception(self, exception: ScheduleException) -> None:
        self.db.add(exception)

    def delete_exception(self, exception: ScheduleException) -> None:
        self.db.delete(exception)
