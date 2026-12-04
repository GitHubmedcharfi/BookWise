"""Thin routers for the service catalogue."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core.deps import OptionalCurrentUser
from app.db.models.business import MemberRole
from app.db.session import get_db
from app.modules.businesses.dependencies import BusinessContext, require_business_access
from app.modules.services.schemas import (
    PublicService,
    PublicServiceListResponse,
    ServiceCreate,
    ServiceListResponse,
    ServiceRead,
    ServiceUpdate,
)
from app.modules.services.service import ServiceCatalogue

router = APIRouter(tags=["Services"])

DbSession = Annotated[Session, Depends(get_db)]
OwnerAccess = Annotated[
    BusinessContext,
    Depends(require_business_access(roles=(MemberRole.OWNER,))),
]
ServiceIdPath = Annotated[uuid.UUID, Path(description="Service UUID")]


@router.post(
    "/businesses/{business_id}/services",
    response_model=ServiceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a service",
    description=(
        "Create a service in the business catalogue. Only an ACTIVE OWNER may "
        "write. Currency defaults to the business currency when omitted; prices "
        "are stored as exact NUMERIC amounts."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        409: {"description": "SERVICE_NAME_EXISTS"},
        422: {"description": "validation_error"},
    },
)
def create_service(
    payload: ServiceCreate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ServiceRead:
    return ServiceCatalogue(db).create(ctx.business, payload)


@router.get(
    "/businesses/{business_id}/services",
    response_model=ServiceListResponse | PublicServiceListResponse,
    summary="List business services",
    description=(
        "Owners see all services and may filter by status. Public callers and "
        "non-owners see only ACTIVE services while the business itself is ACTIVE. "
        "The optional q parameter matches service names case-insensitively."
    ),
    responses={
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error"},
    },
)
def list_services(
    business_id: Annotated[uuid.UUID, Path(description="Business UUID")],
    current_user: OptionalCurrentUser,
    db: DbSession,
    status_filter: Annotated[
        str | None,
        Query(alias="status", description="Owner-only filter: active or inactive."),
    ] = None,
    q: Annotated[
        str | None,
        Query(description="Case-insensitive match on service name."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ServiceListResponse | PublicServiceListResponse:
    return ServiceCatalogue(db).list(
        business_id,
        current_user,
        status_filter=status_filter,
        query=q,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/businesses/{business_id}/services/{service_id}",
    response_model=ServiceRead | PublicService,
    summary="Get a service",
    description=(
        "Return one service from the business catalogue. Public callers and "
        "non-owners see only ACTIVE services of an ACTIVE business. Owners see "
        "all statuses, including while the business is paused or suspended."
    ),
    responses={
        404: {"description": "BUSINESS_NOT_FOUND | SERVICE_NOT_FOUND"},
    },
)
def get_service(
    business_id: Annotated[uuid.UUID, Path(description="Business UUID")],
    service_id: ServiceIdPath,
    current_user: OptionalCurrentUser,
    db: DbSession,
) -> ServiceRead | PublicService:
    return ServiceCatalogue(db).get(business_id, service_id, current_user)


@router.patch(
    "/businesses/{business_id}/services/{service_id}",
    response_model=ServiceRead,
    summary="Update or deactivate a service",
    description=(
        "Partially update a service or change its status. Services are never "
        "hard-deleted; deactivation preserves historical bookings and existing "
        "staff assignments."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | SERVICE_NOT_FOUND"},
        409: {"description": "SERVICE_NAME_EXISTS"},
        422: {"description": "validation_error"},
    },
)
def update_service(
    service_id: ServiceIdPath,
    payload: ServiceUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ServiceRead:
    return ServiceCatalogue(db).update(ctx.business, service_id, payload)
