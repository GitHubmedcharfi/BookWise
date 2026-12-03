"""Database access for businesses and their weekly opening hours."""

import uuid
from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessHours, BusinessMember
from app.db.models.business import MemberStatus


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
