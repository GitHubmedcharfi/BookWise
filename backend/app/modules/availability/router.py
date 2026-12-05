"""Thin public router for availability search."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.orm import Session

from app.core.deps import PublicOptionalUser
from app.db.session import get_db
from app.modules.availability.schemas import AvailabilityResponse
from app.modules.availability.service import AvailabilityService

router = APIRouter(tags=["Availability"])

DbSession = Annotated[Session, Depends(get_db)]


@router.get(
    "/businesses/{business_id}/availability",
    response_model=AvailabilityResponse,
    summary="Search service availability (public)",
    description=(
        "Return advisory appointment slots for an ACTIVE service of an ACTIVE "
        "business. Only ACTIVE staff assigned to the service are considered. "
        "Dates and weekday hours are interpreted in the business IANA timezone. "
        "Slots are not held or reserved (BR-009). "
        "Example request: "
        "`/api/v1/businesses/{business_id}/availability?service_id={service_id}`"
        "`&date_from=2026-12-07&date_to=2026-12-08`."
        "\n\n"
        "This endpoint is public and does not require authentication. "
        "Invalid or expired tokens are ignored (treated as anonymous). "
        "Responses include `Cache-Control: no-store` to prevent caching of "
        "advisory slot data."
    ),
    responses={
        404: {"description": "BUSINESS_NOT_FOUND | SERVICE_NOT_FOUND | STAFF_NOT_FOUND"},
        422: {"description": "validation_error"},
    },
)
def get_availability(
    business_id: Annotated[uuid.UUID, Path(description="Business UUID")],
    db: DbSession,
    service_id: Annotated[uuid.UUID, Query(description="ACTIVE service UUID")],
    date_from: Annotated[date, Query(description="First local date (YYYY-MM-DD)")],
    date_to: Annotated[
        date | None,
        Query(description="Last local date (YYYY-MM-DD); defaults to date_from"),
    ] = None,
    staff_id: Annotated[
        uuid.UUID | None,
        Query(description="Optional ACTIVE, service-qualified staff UUID"),
    ] = None,
    _current_user: PublicOptionalUser = None,
    response: Response = None,
) -> AvailabilityResponse:
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    return AvailabilityService(db).get_availability(
        business_id,
        service_id,
        date_from=date_from,
        date_to=date_to,
        staff_id=staff_id,
    )
