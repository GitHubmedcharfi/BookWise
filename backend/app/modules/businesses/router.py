"""Thin router for the businesses module.

All business logic lives in BusinessService; this file only wires HTTP
verbs to service calls and declares the OpenAPI metadata.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.db.session import get_db
from app.modules.businesses.dependencies import BusinessContext, require_business_access
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessRead,
    BusinessUpdate,
    MyBusinessListResponse,
)
from app.modules.businesses.service import BusinessService

router = APIRouter(tags=["businesses"])

DbSession = Annotated[Session, Depends(get_db)]

# Reusable owner-only access dependency (used by PATCH endpoint).
_owner_access = Depends(require_business_access(roles=()))

# We instantiate the dependency once and annotate its return type for IDE support.
OwnerAccess = Annotated[BusinessContext, Depends(require_business_access())]


# ---------------------------------------------------------------------------
# POST /businesses
# ---------------------------------------------------------------------------


@router.post(
    "/businesses",
    response_model=BusinessRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a business",
    responses={
        401: {"description": "Not authenticated"},
        422: {"description": "Validation error (VALIDATION_ERROR)"},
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


# ---------------------------------------------------------------------------
# PATCH /businesses/{business_id}
# ---------------------------------------------------------------------------


@router.patch(
    "/businesses/{business_id}",
    response_model=BusinessRead,
    summary="Update a business",
    responses={
        401: {"description": "Not authenticated"},
        403: {
            "description": (
                "NOT_A_BUSINESS_MEMBER | INSUFFICIENT_BUSINESS_ROLE | BUSINESS_SUSPENDED"
            )
        },
        404: {"description": "BUSINESS_NOT_FOUND"},
        422: {
            "description": "VALIDATION_ERROR | FIELD_IMMUTABLE | INVALID_STATUS_TRANSITION"
        },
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


# ---------------------------------------------------------------------------
# GET /me/businesses
# ---------------------------------------------------------------------------


@router.get(
    "/me/businesses",
    response_model=MyBusinessListResponse,
    summary="List my businesses",
    responses={
        401: {"description": "Not authenticated"},
    },
)
def list_my_businesses(
    current_user: CurrentUser,
    db: DbSession,
) -> MyBusinessListResponse:
    """Return all businesses where the authenticated user has an **ACTIVE** membership.

    Results are ordered by business name (ascending).
    At most 100 items are returned.
    The response includes the caller's role (``OWNER`` or ``STAFF``) in each business.
    """
    return BusinessService(db).list_for_user(current_user)
