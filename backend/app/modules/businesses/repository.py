"""Database access for businesses, opening hours, and business closures."""

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessHours, BusinessMember, ScheduleException
from app.db.models.business import BusinessStatus, MemberStatus


class BusinessRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, business_id: uuid.UUID) -> Business | None:
        return self.db.get(Business, business_id)

    def get_membership(
        self,
        business_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        active_only: bool = True,
    ) -> BusinessMember | None:
        statement = select(BusinessMember).where(
            BusinessMember.business_id == business_id,
            BusinessMember.user_id == user_id,
        )
        if active_only:
            statement = statement.where(BusinessMember.status == MemberStatus.ACTIVE.value)
        return self.db.scalar(statement)

    def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        limit: int = 100,
    ) -> list[tuple[Business, BusinessMember]]:
        rows = self.db.execute(
            select(Business, BusinessMember)
            .join(BusinessMember, BusinessMember.business_id == Business.id)
            .where(BusinessMember.user_id == user_id)
            .order_by(Business.name)
            .limit(limit)
        ).all()
        return [(business, member) for business, member in rows]

    def list_public(
        self,
        *,
        query: str | None,
        limit: int,
        offset: int,
    ) -> list[Business]:
        statement = self._apply_public_filters(select(Business), query)
        return list(
            self.db.scalars(
                statement.order_by(Business.name.asc(), Business.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )

    def count_public(self, *, query: str | None) -> int:
        statement = self._apply_public_filters(select(func.count(Business.id)), query)
        return self.db.scalar(statement) or 0

    @staticmethod
    def _apply_public_filters(statement, query: str | None):
        statement = statement.where(Business.status == BusinessStatus.ACTIVE.value)
        if query:
            pattern = f"%{query}%"
            statement = statement.where(
                or_(
                    Business.name.ilike(pattern),
                    Business.address.ilike(pattern),
                )
            )
        return statement

    def add_business(self, business: Business) -> None:
        self.db.add(business)

    def add_member(self, member: BusinessMember) -> None:
        self.db.add(member)

    def list_hours(self, business_id: uuid.UUID) -> list[BusinessHours]:
        return list(
            self.db.scalars(
                select(BusinessHours)
                .where(BusinessHours.business_id == business_id)
                .order_by(BusinessHours.weekday, BusinessHours.opens_at)
            )
        )

    def replace_hours(
        self,
        business_id: uuid.UUID,
        intervals: Iterable[BusinessHours],
    ) -> None:
        self.db.execute(delete(BusinessHours).where(BusinessHours.business_id == business_id))
        for interval in intervals:
            self.db.add(interval)

    def list_business_exceptions(
        self,
        business_id: uuid.UUID,
        *,
        range_start: datetime | None = None,
        range_end: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ScheduleException]:
        statement = self._business_exception_statement(
            business_id,
            range_start=range_start,
            range_end=range_end,
        )
        return list(
            self.db.scalars(
                statement.order_by(ScheduleException.starts_at, ScheduleException.id)
                .limit(limit)
                .offset(offset)
            )
        )

    def count_business_exceptions(
        self,
        business_id: uuid.UUID,
        *,
        range_start: datetime | None = None,
        range_end: datetime | None = None,
    ) -> int:
        statement = self._business_exception_statement(
            business_id,
            range_start=range_start,
            range_end=range_end,
        )
        return self.db.scalar(select(func.count()).select_from(statement.subquery())) or 0

    def get_business_exception(
        self,
        business_id: uuid.UUID,
        exception_id: uuid.UUID,
    ) -> ScheduleException | None:
        return self.db.scalar(
            select(ScheduleException).where(
                ScheduleException.id == exception_id,
                ScheduleException.business_id == business_id,
                ScheduleException.staff_id.is_(None),
            )
        )

    def find_exact_business_exception(
        self,
        business_id: uuid.UUID,
        exception_type: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> ScheduleException | None:
        statement = select(ScheduleException).where(
            ScheduleException.business_id == business_id,
            ScheduleException.staff_id.is_(None),
            ScheduleException.exception_type == exception_type,
            ScheduleException.starts_at == starts_at,
            ScheduleException.ends_at == ends_at,
        )
        if exclude_id is not None:
            statement = statement.where(ScheduleException.id != exclude_id)
        return self.db.scalar(statement.limit(1))

    def add_exception(self, exception: ScheduleException) -> None:
        self.db.add(exception)

    def delete_exception(self, exception: ScheduleException) -> None:
        self.db.delete(exception)

    @staticmethod
    def _business_exception_statement(
        business_id: uuid.UUID,
        *,
        range_start: datetime | None,
        range_end: datetime | None,
    ):
        statement = select(ScheduleException).where(
            ScheduleException.business_id == business_id,
            ScheduleException.staff_id.is_(None),
        )
        if range_start is not None:
            statement = statement.where(ScheduleException.ends_at > range_start)
        if range_end is not None:
            statement = statement.where(ScheduleException.starts_at < range_end)
        return statement
