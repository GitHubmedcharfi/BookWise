"""Service catalogue business logic and transactions."""

import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import Business, BusinessMember, Service, User
from app.db.models.business import BusinessStatus, MemberRole
from app.db.models.service import ServiceStatus
from app.modules.services.repository import ServiceRepository
from app.modules.services.schemas import (
    PublicService,
    PublicServiceListResponse,
    ServiceCreate,
    ServiceListResponse,
    ServiceRead,
    ServiceUpdate,
)

logger = logging.getLogger(__name__)

_DUPLICATE_NAME_CONSTRAINT = "uq_services_business_id_active_name"


def _to_read(service: Service) -> ServiceRead:
    return ServiceRead(
        id=service.id,
        business_id=service.business_id,
        name=service.name,
        description=service.description,
        duration_minutes=service.duration_minutes,
        buffer_minutes=service.buffer_minutes,
        price_amount=service.price_amount,
        currency=service.currency,
        status=ServiceStatus(service.status),
        created_at=service.created_at,
        updated_at=service.updated_at,
    )


def _to_public(service: Service) -> PublicService:
    return PublicService(
        id=service.id,
        name=service.name,
        description=service.description,
        duration_minutes=service.duration_minutes,
        buffer_minutes=service.buffer_minutes,
        price_amount=service.price_amount,
        currency=service.currency,
    )


class ServiceCatalogue:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = ServiceRepository(db)

    def create(self, business: Business, payload: ServiceCreate) -> ServiceRead:
        if payload.status == ServiceStatus.ACTIVE and self.repository.active_name_exists(
            business.id,
            payload.name,
        ):
            raise AppError(
                409,
                "SERVICE_NAME_EXISTS",
                "An active service with this name already exists.",
            )

        service = Service(
            business_id=business.id,
            name=payload.name,
            description=payload.description,
            duration_minutes=payload.duration_minutes,
            buffer_minutes=payload.buffer_minutes,
            price_amount=payload.price_amount,
            currency=payload.currency or business.currency,
            status=payload.status.value,
        )
        self.repository.add(service)
        self._commit()

        self.db.refresh(service)
        logger.info(
            "Service created",
            extra={"business_id": str(business.id), "service_id": str(service.id)},
        )
        return _to_read(service)

    def list(
        self,
        business_id: uuid.UUID,
        caller: User | None,
        *,
        status_filter: str | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> ServiceListResponse | PublicServiceListResponse:
        business, membership = self._resolve_visibility(business_id, caller)
        is_owner = membership is not None and membership.role == MemberRole.OWNER.value

        if not is_owner and business.status != BusinessStatus.ACTIVE.value:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        normalized_query = query.strip() if query is not None else None
        if not normalized_query:
            normalized_query = None

        if is_owner:
            parsed_status = self._parse_status_filter(status_filter)
            statuses = (parsed_status,) if parsed_status is not None else tuple(ServiceStatus)
        else:
            statuses = (ServiceStatus.ACTIVE,)

        items = self.repository.list_for_business(
            business.id,
            statuses=statuses,
            query=normalized_query,
            limit=limit,
            offset=offset,
        )
        total = self.repository.count_for_business(
            business.id,
            statuses=statuses,
            query=normalized_query,
        )
        if is_owner:
            return ServiceListResponse(
                items=[_to_read(service) for service in items],
                total=total,
                limit=limit,
                offset=offset,
            )
        return PublicServiceListResponse(
            items=[_to_public(service) for service in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get(
        self,
        business_id: uuid.UUID,
        service_id: uuid.UUID,
        caller: User | None,
    ) -> ServiceRead | PublicService:
        business, membership = self._resolve_visibility(business_id, caller)
        is_owner = membership is not None and membership.role == MemberRole.OWNER.value

        if not is_owner and business.status != BusinessStatus.ACTIVE.value:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        service = self.repository.get_for_business(business.id, service_id)
        if service is None:
            raise AppError(404, "SERVICE_NOT_FOUND", "Service not found.")

        if not is_owner and service.status != ServiceStatus.ACTIVE.value:
            raise AppError(404, "SERVICE_NOT_FOUND", "Service not found.")

        return _to_read(service) if is_owner else _to_public(service)

    def update(
        self,
        business: Business,
        service_id: uuid.UUID,
        payload: ServiceUpdate,
    ) -> ServiceRead:
        service = self.repository.get_for_business(business.id, service_id)
        if service is None:
            raise AppError(404, "SERVICE_NOT_FOUND", "Service not found.")

        present = payload.present_fields()
        effective_name = payload.name if "name" in present else service.name
        effective_status = payload.status if "status" in present else ServiceStatus(service.status)

        if effective_status == ServiceStatus.ACTIVE and ("name" in present or "status" in present):
            assert effective_name is not None
            if self.repository.active_name_exists(
                business.id,
                effective_name,
                exclude_service_id=service.id,
            ):
                raise AppError(
                    409,
                    "SERVICE_NAME_EXISTS",
                    "An active service with this name already exists.",
                )

        if "name" in present:
            service.name = payload.name  # type: ignore[assignment]
        if "description" in present:
            service.description = payload.description
        if "duration_minutes" in present:
            service.duration_minutes = payload.duration_minutes  # type: ignore[assignment]
        if "buffer_minutes" in present:
            service.buffer_minutes = payload.buffer_minutes  # type: ignore[assignment]
        if "price_amount" in present:
            service.price_amount = payload.price_amount  # type: ignore[assignment]
        if "currency" in present:
            service.currency = payload.currency  # type: ignore[assignment]
        if "status" in present:
            service.status = effective_status.value

        self._commit()
        self.db.refresh(service)
        logger.info(
            "Service updated",
            extra={"business_id": str(business.id), "service_id": str(service.id)},
        )
        return _to_read(service)

    def _resolve_visibility(
        self,
        business_id: uuid.UUID,
        caller: User | None,
    ) -> tuple[Business, BusinessMember | None]:
        business = self.repository.get_business(business_id)
        if business is None:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        membership = (
            self.repository.get_membership(business.id, caller.id) if caller is not None else None
        )
        return business, membership

    @staticmethod
    def _parse_status_filter(value: str | None) -> ServiceStatus | None:
        if value is None:
            return None
        try:
            return ServiceStatus(value.strip().upper())
        except ValueError:
            raise AppError(
                422,
                "validation_error",
                "Request validation failed.",
                details=[
                    {
                        "field": "status",
                        "message": "status must be active or inactive.",
                    }
                ],
            ) from None

    def _commit(self) -> None:
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            if _DUPLICATE_NAME_CONSTRAINT in str(exc.orig):
                raise AppError(
                    409,
                    "SERVICE_NAME_EXISTS",
                    "An active service with this name already exists.",
                ) from None
            raise
