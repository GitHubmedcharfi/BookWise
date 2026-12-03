"""Thin routers for the businesses module.

All business logic lives in BusinessService; this file only wires HTTP
verbs to service calls and declares the OpenAPI metadata.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.db.models.business import MemberRole
from app.db.session import get_db
from app.modules.businesses.dependencies import BusinessContext, require_business_access
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessHoursRead,
    BusinessHoursUpdate,
    BusinessRead,
    BusinessStatusUpdate,
    BusinessUpdate,
    MyBusinessListResponse,
)
from app.modules.businesses.service import BusinessService

router = APIRouter(tags=["Businesses"])
business_hours_router = APIRouter(tags=["Schedules"])

DbSession = Annotated[Session, Depends(get_db)]

OwnerAccess = Annotated[
    BusinessContext,
    Depends(require_business_access(roles=(MemberRole.OWNER,))),
]
MemberReadAccess = Annotated[
    BusinessContext,
    Depends(
        require_business_access(
            roles=(MemberRole.OWNER, MemberRole.STAFF),
            allow_suspended=True,
        )
    ),
]


@router.post(
    "/businesses",
    response_model=BusinessRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a barbershop business",
    description=(
        "Create a business and atomically register the authenticated user as "
        "its OWNER. The default currency is applied when omitted."
    ),
    responses={
        401: {"description": "Not authenticated"},
        409: {"description": "Conflicting business data"},
        422: {"description": "Validation error (validation_error)"},
    },
)
def create_business(
    payload: BusinessCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> BusinessRead:
    """Create a new business profile.

    The authenticated user becomes the **OWNER** of the new business.
    Both the ``Business`` row and the ``BusinessMember`` row are created in
    a single atomic transaction; if either insert fails, neither is persisted.
    """
    return BusinessService(db).create(payload, current_user)


@router.get(
    "/businesses/{business_id}",
    response_model=BusinessRead,
    summary="Get business details",
    description=(
        "Return the full business profile to an active OWNER or STAFF member. "
        "Non-members cannot read private business information."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND"},
    },
)
def get_business(ctx: MemberReadAccess, db: DbSession) -> BusinessRead:
    return BusinessService(db).get(ctx.business, ctx.membership)


@router.patch(
    "/businesses/{business_id}",
    response_model=BusinessRead,
    summary="Update a business",
    description=(
        "Partially update a business profile. Only an ACTIVE OWNER may write. "
        "`currency` is immutable and `SUSPENDED` is reserved for platform "
        "administrators."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error | FIELD_IMMUTABLE | INVALID_STATUS_TRANSITION"},
    },
)
def update_business(
    payload: BusinessUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> BusinessRead:
    """Partially update a business profile.

    Only the caller's **ACTIVE OWNER** membership grants write access.
    Fields absent from the body are left unchanged.
    ``currency`` is immutable after creation.
    ``status`` can only be set to ``ACTIVE`` or ``PAUSED``; ``SUSPENDED`` is
    reserved for platform administrators.
    """
    return BusinessService(db).update(ctx.business, ctx.membership, payload)


@router.patch(
    "/businesses/{business_id}/status",
    response_model=BusinessRead,
    summary="Activate or pause a business",
    description=(
        "Owner-controlled lifecycle transition between ACTIVE and PAUSED. "
        "Platform-level SUSPENDED status cannot be set here."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error | INVALID_STATUS_TRANSITION"},
    },
)
def set_business_status(
    payload: BusinessStatusUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> BusinessRead:
    return BusinessService(db).set_status(ctx.business, ctx.membership, payload)


@router.get(
    "/me/businesses",
    response_model=MyBusinessListResponse,
    summary="List my businesses",
    description=(
        "Return every business associated with the authenticated user, "
        "including the caller's role and membership status."
    ),
    responses={
        401: {"description": "Not authenticated"},
    },
)
def list_my_businesses(
    current_user: CurrentUser,
    db: DbSession,
) -> MyBusinessListResponse:
    """Return all businesses associated with the authenticated user.

    Results are ordered by business name (ascending).
    At most 100 items are returned.
    The response includes the caller's role (``OWNER`` or ``STAFF``) and
    membership status in each business.
    """
    return BusinessService(db).list_for_user(current_user)


@business_hours_router.get(
    "/businesses/{business_id}/hours",
    response_model=BusinessHoursRead,
    summary="Get weekly business hours",
    description=(
        "Return all recurring opening intervals for the business. Multiple "
        "intervals per weekday represent split shifts; days without intervals "
        "are closed."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND"},
    },
)
def get_business_hours(ctx: MemberReadAccess, db: DbSession) -> BusinessHoursRead:
    return BusinessService(db).get_hours(ctx.business)


@business_hours_router.put(
    "/businesses/{business_id}/hours",
    response_model=BusinessHoursRead,
    summary="Replace weekly business hours",
    description=(
        "Atomically replace the complete weekly opening-hours set. Intervals "
        "must not overlap within a weekday and opens_at must precede closes_at."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error"},
    },
)
def replace_business_hours(
    payload: BusinessHoursUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> BusinessHoursRead:
    return BusinessService(db).replace_hours(ctx.business, payload)
