"""Thin routers for the staff, services, and schedule APIs."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, OptionalCurrentUser
from app.db.models.business import MemberRole
from app.db.models.staff import StaffStatus
from app.db.session import get_db
from app.modules.businesses.dependencies import BusinessContext, require_business_access
from app.modules.staff.schemas import (
    PublicStaffListResponse,
    ScheduleExceptionCreate,
    ScheduleExceptionListResponse,
    ScheduleExceptionRead,
    ScheduleExceptionUpdate,
    StaffCreate,
    StaffListResponse,
    StaffMemberDetail,
    StaffProfileRead,
    StaffServicesRead,
    StaffServicesUpdate,
    StaffStatusUpdate,
    StaffUpdate,
    WorkingHoursRead,
    WorkingHoursUpdate,
)
from app.modules.staff.service import StaffServiceManager

staff_router = APIRouter(tags=["Staff"])
staff_services_router = APIRouter(tags=["Services"])
staff_schedule_router = APIRouter(tags=["Schedules"])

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

StaffIdPath = Annotated[uuid.UUID, Path(description="Staff profile UUID")]


@staff_router.post(
    "/businesses/{business_id}/staff",
    response_model=StaffProfileRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a staff member to a business",
    description=(
        "Add an already-registered user (by email) as staff. The user is "
        "associated through BusinessMember with the STAFF role and a "
        "StaffProfile is created. Re-adding an inactive staff member "
        "reactivates the existing profile and returns 200."
    ),
    responses={
        200: {"description": "Inactive staff profile reactivated"},
        201: {"description": "Staff profile created"},
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | USER_NOT_FOUND"},
        409: {"description": "STAFF_ALREADY_EXISTS"},
        422: {
            "description": (
                "validation_error | USER_DISABLED | SERVICE_NOT_IN_BUSINESS | SERVICE_INACTIVE"
            )
        },
    },
)
def add_staff(
    payload: StaffCreate,
    ctx: OwnerAccess,
    db: DbSession,
    response: Response,
) -> StaffProfileRead:
    profile, reactivated = StaffServiceManager(db).add_staff(ctx.business, payload)
    response.status_code = status.HTTP_200_OK if reactivated else status.HTTP_201_CREATED
    return profile


@staff_router.get(
    "/businesses/{business_id}/staff",
    response_model=StaffListResponse | PublicStaffListResponse,
    summary="List staff for a business",
    description=(
        "List staff profiles with pagination and optional status/service "
        "filtering. Public callers only see ACTIVE staff of an ACTIVE business "
        "with public fields; active business members retain the richer member "
        "view. The optional service_id filter restricts public results to active "
        "staff assigned to an ACTIVE service of the same business."
    ),
    responses={
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {"description": "validation_error"},
    },
)
def list_staff(
    business_id: Annotated[uuid.UUID, Path(description="Business UUID")],
    current_user: OptionalCurrentUser,
    db: DbSession,
    service_id: uuid.UUID | None = None,
    staff_status: Annotated[
        StaffStatus | None,
        Query(alias="status", description="Filter by ACTIVE or INACTIVE status."),
    ] = None,
    include_inactive: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StaffListResponse | PublicStaffListResponse:
    return StaffServiceManager(db).list_staff(
        business_id,
        current_user,
        service_id=service_id,
        status_filter=staff_status,
        include_inactive=include_inactive,
        limit=limit,
        offset=offset,
    )


@staff_router.get(
    "/businesses/{business_id}/staff/{staff_id}",
    response_model=StaffProfileRead | StaffMemberDetail,
    summary="Get staff member details",
    description=(
        "Return a staff member belonging to the business. OWNER members see "
        "contact details and role; STAFF members see the public profile plus "
        "status and service assignments."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
    },
)
def get_staff(
    staff_id: StaffIdPath,
    ctx: MemberReadAccess,
    db: DbSession,
) -> StaffProfileRead | StaffMemberDetail:
    return StaffServiceManager(db).get_staff(
        ctx.business.id,
        staff_id,
        ctx.membership,
    )


@staff_router.patch(
    "/businesses/{business_id}/staff/{staff_id}",
    response_model=StaffProfileRead,
    summary="Update a staff profile",
    description=(
        "Partially update display name, phone, or status. Deactivation with "
        "upcoming confirmed bookings is rejected."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
        409: {"description": "STAFF_HAS_UPCOMING_BOOKINGS"},
        422: {"description": "validation_error"},
    },
)
def update_staff(
    staff_id: StaffIdPath,
    payload: StaffUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> StaffProfileRead:
    return StaffServiceManager(db).update_staff_in_business(
        ctx.business.id,
        staff_id,
        ctx.user,
        payload,
    )


@staff_router.patch(
    "/businesses/{business_id}/staff/{staff_id}/status",
    response_model=StaffProfileRead,
    summary="Activate or deactivate a staff profile",
    description="Owner-only status transition for a staff member.",
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
        409: {"description": "STAFF_HAS_UPCOMING_BOOKINGS"},
        422: {"description": "validation_error"},
    },
)
def set_staff_status(
    staff_id: StaffIdPath,
    payload: StaffStatusUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> StaffProfileRead:
    return StaffServiceManager(db).set_staff_status(
        ctx.business.id,
        staff_id,
        ctx.user,
        payload,
    )


@staff_services_router.get(
    "/businesses/{business_id}/staff/{staff_id}/services",
    response_model=StaffServicesRead,
    summary="List services assigned to a staff member",
    description=(
        "Return the service identifiers assigned to a staff member. Owners "
        "see the full set; staff members see active services only."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
    },
)
def list_staff_services(
    staff_id: StaffIdPath,
    ctx: MemberReadAccess,
    db: DbSession,
) -> StaffServicesRead:
    return StaffServiceManager(db).list_staff_services(
        ctx.business.id,
        staff_id,
        ctx.membership,
    )


@staff_services_router.put(
    "/businesses/{business_id}/staff/{staff_id}/services",
    response_model=StaffServicesRead,
    summary="Replace services assigned to a staff member",
    description=(
        "Atomically replace the complete set of services a staff member can "
        "perform. Every service must belong to the same business and be ACTIVE "
        "when newly assigned. Inactive staff cannot receive new assignments."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
        422: {
            "description": (
                "validation_error | STAFF_INACTIVE | SERVICE_NOT_IN_BUSINESS | SERVICE_INACTIVE"
            )
        },
    },
)
def replace_staff_services(
    staff_id: StaffIdPath,
    payload: StaffServicesUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> StaffServicesRead:
    return StaffServiceManager(db).replace_staff_services(
        ctx.business.id,
        staff_id,
        ctx.user,
        payload,
    )


@staff_schedule_router.get(
    "/businesses/{business_id}/staff/{staff_id}/working-hours",
    response_model=WorkingHoursRead,
    summary="Get staff working hours",
    description=(
        "Return recurring weekly working intervals. Multiple intervals per "
        "weekday model split shifts; gaps between intervals are breaks."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
    },
)
def get_working_hours(
    staff_id: StaffIdPath,
    ctx: MemberReadAccess,
    db: DbSession,
) -> WorkingHoursRead:
    return StaffServiceManager(db).get_working_hours(ctx.business.id, staff_id)


@staff_schedule_router.put(
    "/businesses/{business_id}/staff/{staff_id}/working-hours",
    response_model=WorkingHoursRead,
    summary="Replace staff working hours",
    description=(
        "Atomically replace the complete weekly working-hours set. Intervals "
        "must not overlap on a weekday and starts_at must precede ends_at. "
        "Inactive staff cannot receive new working hours."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
        422: {"description": "validation_error | STAFF_INACTIVE"},
    },
)
def replace_working_hours(
    staff_id: StaffIdPath,
    payload: WorkingHoursUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> WorkingHoursRead:
    return StaffServiceManager(db).replace_working_hours(
        ctx.business.id,
        staff_id,
        payload,
    )


@staff_schedule_router.get(
    "/businesses/{business_id}/staff/{staff_id}/schedule-exceptions",
    response_model=ScheduleExceptionListResponse,
    summary="List staff schedule exceptions",
    description=(
        "Return dated staff exceptions (BREAK, LEAVE, or UNAVAILABLE). "
        "Business-wide CLOSURE rows are excluded."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "NOT_A_BUSINESS_MEMBER"},
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
    },
)
def list_schedule_exceptions(
    staff_id: StaffIdPath,
    ctx: MemberReadAccess,
    db: DbSession,
) -> ScheduleExceptionListResponse:
    return StaffServiceManager(db).list_schedule_exceptions(
        ctx.business.id,
        staff_id,
    )


@staff_schedule_router.post(
    "/businesses/{business_id}/staff/{staff_id}/schedule-exceptions",
    response_model=ScheduleExceptionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a staff schedule exception",
    description=(
        "Create a dated staff exception (BREAK, LEAVE, or UNAVAILABLE). "
        "starts_at must be earlier than ends_at; datetimes must include a "
        "timezone offset. Date-only values are interpreted in the business "
        "timezone. CLOSURE is rejected because it is business-wide."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND | STAFF_NOT_FOUND"},
        409: {"description": "SCHEDULE_EXCEPTION_EXISTS | BOOKING_CONFLICTS"},
        422: {"description": "validation_error | STAFF_INACTIVE"},
    },
)
def create_schedule_exception(
    staff_id: StaffIdPath,
    payload: ScheduleExceptionCreate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ScheduleExceptionRead:
    return StaffServiceManager(db).create_schedule_exception(
        ctx.business.id,
        staff_id,
        payload,
    )


@staff_schedule_router.patch(
    "/businesses/{business_id}/staff/{staff_id}/schedule-exceptions/{exception_id}",
    response_model=ScheduleExceptionRead,
    summary="Update a staff schedule exception",
    description=(
        "Partially update a staff exception's timestamps, type, or reason. "
        "The merged range must remain valid and CLOSURE cannot target staff."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {
            "description": ("BUSINESS_NOT_FOUND | STAFF_NOT_FOUND | SCHEDULE_EXCEPTION_NOT_FOUND")
        },
        409: {"description": "SCHEDULE_EXCEPTION_EXISTS | BOOKING_CONFLICTS"},
        422: {"description": "validation_error | INVALID_TIME_RANGE"},
    },
)
def update_schedule_exception(
    staff_id: StaffIdPath,
    exception_id: Annotated[uuid.UUID, Path(description="Schedule exception UUID")],
    payload: ScheduleExceptionUpdate,
    ctx: OwnerAccess,
    db: DbSession,
) -> ScheduleExceptionRead:
    return StaffServiceManager(db).update_schedule_exception(
        ctx.business.id,
        staff_id,
        exception_id,
        payload,
    )


@staff_schedule_router.delete(
    "/businesses/{business_id}/staff/{staff_id}/schedule-exceptions/{exception_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a staff schedule exception",
    description="Remove a dated schedule exception from a staff member.",
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {
            "description": ("BUSINESS_NOT_FOUND | STAFF_NOT_FOUND | SCHEDULE_EXCEPTION_NOT_FOUND")
        },
    },
)
def delete_schedule_exception(
    staff_id: StaffIdPath,
    exception_id: Annotated[uuid.UUID, Path(description="Schedule exception UUID")],
    ctx: OwnerAccess,
    db: DbSession,
) -> Response:
    StaffServiceManager(db).delete_schedule_exception(
        ctx.business.id,
        staff_id,
        exception_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@staff_router.patch(
    "/staff/{staff_id}",
    response_model=StaffProfileRead,
    include_in_schema=False,
)
def legacy_update_staff(
    staff_id: StaffIdPath,
    payload: StaffUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> StaffProfileRead:
    return StaffServiceManager(db).update_staff(staff_id, current_user, payload)


@staff_services_router.put(
    "/staff/{staff_id}/services",
    response_model=StaffServicesRead,
    include_in_schema=False,
)
def legacy_replace_staff_services(
    staff_id: StaffIdPath,
    payload: StaffServicesUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> StaffServicesRead:
    return StaffServiceManager(db).replace_services(staff_id, current_user, payload)
