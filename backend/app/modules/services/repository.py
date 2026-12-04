"""Database access for the service catalogue."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessMember, Service
from app.db.models.business import MemberStatus
from app.db.models.service import ServiceStatus


class ServiceRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_business(self, business_id: uuid.UUID) -> Business | None:
        return self.db.get(Business, business_id)

    def get_membership(
        self,
        business_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> BusinessMember | None:
        return self.db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == business_id,
                BusinessMember.user_id == user_id,
                BusinessMember.status == MemberStatus.ACTIVE.value,
            )
        )

    def get_for_business(
        self,
        business_id: uuid.UUID,
        service_id: uuid.UUID,
    ) -> Service | None:
        return self.db.scalar(
            select(Service).where(
                Service.id == service_id,
                Service.business_id == business_id,
            )
        )

    def list_for_business(
        self,
        business_id: uuid.UUID,
        *,
        statuses: tuple[ServiceStatus, ...],
        query: str | None = None,
        limit: int,
        offset: int,
    ) -> list[Service]:
        statement = select(Service).where(
            Service.business_id == business_id,
            Service.status.in_([status.value for status in statuses]),
        )
        if query:
            statement = statement.where(Service.name.ilike(f"%{query}%"))
        return list(
            self.db.scalars(
                statement.order_by(Service.name.asc(), Service.id.asc()).limit(limit).offset(offset)
            )
        )

    def count_for_business(
        self,
        business_id: uuid.UUID,
        *,
        statuses: tuple[ServiceStatus, ...],
        query: str | None = None,
    ) -> int:
        statement = select(func.count(Service.id)).where(
            Service.business_id == business_id,
            Service.status.in_([status.value for status in statuses]),
        )
        if query:
            statement = statement.where(Service.name.ilike(f"%{query}%"))
        return self.db.scalar(statement) or 0

    def active_name_exists(
        self,
        business_id: uuid.UUID,
        name: str,
        *,
        exclude_service_id: uuid.UUID | None = None,
    ) -> bool:
        statement = select(Service.id).where(
            Service.business_id == business_id,
            Service.status == ServiceStatus.ACTIVE.value,
            func.lower(Service.name) == name.lower(),
        )
        if exclude_service_id is not None:
            statement = statement.where(Service.id != exclude_service_id)
        return self.db.scalar(statement.limit(1)) is not None

    def add(self, service: Service) -> None:
        self.db.add(service)
