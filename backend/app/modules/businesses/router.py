"""Thin routers for the businesses module.

All business logic lives in BusinessService; this file only wires HTTP
verbs to service calls and declares the OpenAPI metadata.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, OptionalCurrentUser
from app.db.models.business import MemberRole
from app.db.session import get_db
from app.modules.businesses.dependencies import BusinessContext, require_business_access
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessHoursRead,
    BusinessHoursUpdate,
    BusinessRead,
    BusinessScheduleExceptionCreate,
    BusinessScheduleExceptionUpdate,
    BusinessStatusUpdate,
    BusinessUpdate,
    MyBusinessListResponse,
    PublicBusiness,
    PublicBusinessListResponse,
)
from app.modules.businesses.service import BusinessService
from app.modules.staff.schemas import ScheduleExceptionListResponse, ScheduleExceptionRead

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
    "/businesses",
    response_model=PublicBusinessListResponse,
    summary="Browse public businesses",
    description=(
        "List ACTIVE businesses visible to visitors. The optional q parameter "
        "matches business name or address case-insensitively. Results are "
        "ordered by name and then id for a stable order. No authentication is "
        "required."
    ),
    responses={
        422: {"description": "validation_error"},
    },
)
def list_public_businesses(
    db: DbSession,
    q: Annotated[
        str | None,
        Query(description="Case-insensitive match on business name or address."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PublicBusinessListResponse:
    return BusinessService(db).list_public(query=q, limit=limit, offset=offset)


@router.get(
    "/businesses/{business_id}",
    response_model=BusinessRead | PublicBusiness,
    summary="Get a business profile",
    description=(
        "Return the full member view to an ACTIVE OWNER or STAFF member. "
        "Anonymous callers and non-members receive the public profile for "
        "ACTIVE businesses. Non-ACTIVE businesses return the same 404 as a "
        "nonexistent business."
    ),
    responses={
        401: {"description": "invalid_token | token_expired"},
        404: {"description": "BUSINESS_NOT_FOUND"},
    },
)
def get_business(
    business_id: Annotated[uuid.UUID, Path(description="Business UUID")],
    current_user: OptionalCurrentUser,
    db: DbSession,
) -> BusinessRead | PublicBusiness:
    return BusinessService(db).get_visible(business_id, current_user)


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


@business_hours_router.get(
    "/businesses/{business_id}/schedule-exceptions",
    response_model=ScheduleExceptionListResponse,
    summary="List business-wide schedule exceptions",
    description=(
        "Return business-wide closures (staff_id is null). Owners and staff "
        "members may read. Optional from/to dates are interpreted in the "
        "business timezone; the filtered range is bounded to 366 days."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error"},
    },
)
def list_business_schedule_exceptions(
    ctx: MemberReadAccess,
    db: DbSession,
    from_date: Annotated[
        date | None,
        Query(alias="from", description="Inclusive local start date (YYYY-MM-DD)."),
    ] = None,
    to_date: Annotated[
        date | None,
        Query(alias="to", description="Inclusive local end date (YYYY-MM-DD)."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ScheduleExceptionListResponse:
    return BusinessService(db).list_schedule_exceptions(
        ctx.business,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )


@business_hours_router.post(
    "/businesses/{business_id}/schedule-exceptions",
    response_model=ScheduleExceptionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a business-wide closure",
    description=(
        "Create a dated business-wide closure (type CLOSURE, staff_id null). "
        "Only an active OWNER may write. Date-only values are interpreted at "
        "local midnight in the business timezone."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        409: {"description": "SCHEDULE_EXCEPTION_EXISTS | BOOKING_CONFLICTS"},
        422: {"description": "validation_error"},
    },
)
def create_business_schedule_exception(
    payload: BusinessScheduleExceptionCreate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ScheduleExceptionRead:
    return BusinessService(db).create_schedule_exception(ctx.business, payload)


@business_hours_router.patch(
    "/businesses/{business_id}/schedule-exceptions/{exception_id}",
    response_model=ScheduleExceptionRead,
    summary="Update a business-wide closure",
    description=(
        "Partially update a business closure's timestamps or reason. The type "
        "remains CLOSURE and the merged range must stay valid."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | SCHEDULE_EXCEPTION_NOT_FOUND"},
        409: {"description": "SCHEDULE_EXCEPTION_EXISTS | BOOKING_CONFLICTS"},
        422: {"description": "validation_error | INVALID_TIME_RANGE"},
    },
)
def update_business_schedule_exception(
    exception_id: Annotated[uuid.UUID, Path(description="Schedule exception UUID")],
    payload: BusinessScheduleExceptionUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ScheduleExceptionRead:
    return BusinessService(db).update_schedule_exception(
        ctx.business,
        exception_id,
        payload,
    )


@business_hours_router.delete(
    "/businesses/{business_id}/schedule-exceptions/{exception_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a business-wide closure",
    description="Remove a dated business-wide closure.",
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | SCHEDULE_EXCEPTION_NOT_FOUND"},
    },
)
def delete_business_schedule_exception(
    exception_id: Annotated[uuid.UUID, Path(description="Schedule exception UUID")],
    ctx: OwnerAccess,
    db: DbSession,
) -> Response:
    BusinessService(db).delete_schedule_exception(ctx.business, exception_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
