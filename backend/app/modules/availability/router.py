"""Thin public router for availability search."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.availability.schemas import AvailabilityResponse
from app.modules.availability.service import AvailabilityService

router = APIRouter(tags=["Availability"])

DbSession = Annotated[Session, Depends(get_db)]


@router.get(
    "/businesses/{business_id}/availability",
    response_model=AvailabilityResponse,
    summary="Search service availability",
    description=(
        "Return advisory appointment slots for an ACTIVE service of an ACTIVE "
        "business. Only ACTIVE staff assigned to the service are considered. "
        "Dates and weekday hours are interpreted in the business IANA timezone. "
        "Slots are not held or reserved. Example request: "
        "`/api/v1/businesses/{business_id}/availability?service_id={service_id}`"
        "`&date_from=2026-12-07&date_to=2026-12-08`."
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
) -> AvailabilityResponse:
    return AvailabilityService(db).get_availability(
        business_id,
        service_id,
        date_from=date_from,
        date_to=date_to,
        staff_id=staff_id,
    )
