"""Reusable FastAPI dependency factory for business-scoped authorization.

Usage example (one line in an endpoint):
    BusinessAccess = Annotated[BusinessContext, Depends(require_business_access())]

    @router.patch("/businesses/{business_id}")
    def update_business(
        payload: BusinessUpdate,
        ctx: Annotated[BusinessContext, Depends(require_business_access())],
        db: DbSession,
    ) -> BusinessRead:
        return BusinessService(db).update(ctx.business, ctx.membership, payload)

The dependency factory returns a *callable* that FastAPI resolves for every
request.  Reuse it across modules (services, staff, schedules, bookings) with
a single import:

    from app.modules.businesses.dependencies import require_business_access

    # Allow any ACTIVE member (OWNER or STAFF):
    Depends(require_business_access(roles=(MemberRole.OWNER, MemberRole.STAFF)))

    # Restrict to owners only, block suspended businesses:
    Depends(require_business_access())                 # defaults shown below
"""

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Path
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import User
from app.db.models.business import (
    Business,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
)
from app.db.session import get_db

DbSession = Annotated[Session, Depends(get_db)]


@dataclass
class BusinessContext:
    """Carries the resolved user, business, and membership for a request.

    Endpoints receive this via ``Depends(require_business_access(...))``.
    All three attributes are guaranteed to be non-None when the dependency
    resolves successfully.
    """

    user: User
    business: Business
    membership: BusinessMember


def require_business_access(
    roles: tuple[MemberRole, ...] = (MemberRole.OWNER,),
    allow_suspended: bool = False,
) -> "type[BusinessContext]":
    """Return a FastAPI dependency that enforces business-scoped authorization.

    Parameters
    ----------
    roles:
        The member roles that are permitted.  Defaults to ``(MemberRole.OWNER,)``.
    allow_suspended:
        When ``False`` (default) a ``BUSINESS_SUSPENDED`` error is raised if
        the business status is SUSPENDED.  Set to ``True`` only for read-only
        endpoints that must still work while suspended (not needed in Phase 1).

    Failure modes
    -------------
    - Business does not exist                       → 404 BUSINESS_NOT_FOUND
    - Caller has no ACTIVE membership               → 403 NOT_A_BUSINESS_MEMBER
    - Membership role is not in *roles*             → 403 INSUFFICIENT_BUSINESS_ROLE
    - Business is SUSPENDED and allow_suspended=False → 403 BUSINESS_SUSPENDED

    A platform administrator receives NO special access here; business profile
    management belongs to owners.  Admins manage tenant lifecycle in a later step.
    """

    def _dependency(
        business_id: Annotated[uuid.UUID, Path(description="The business UUID from the URL path.")],
        current_user: CurrentUser,
        db: DbSession,
    ) -> BusinessContext:
        # 1. Load business – never trust a business_id from the request body.
        business: Business | None = db.get(Business, business_id)
        if business is None:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        # 2. Load active membership for this user.
        from sqlalchemy import select  # local import avoids circular at module level

        membership: BusinessMember | None = db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == business_id,
                BusinessMember.user_id == current_user.id,
                BusinessMember.status == MemberStatus.ACTIVE.value,
            )
        )
        if membership is None:
            raise AppError(403, "NOT_A_BUSINESS_MEMBER", "You are not a member of this business.")

        # 3. Check role.
        if MemberRole(membership.role) not in roles:
            raise AppError(
                403,
                "INSUFFICIENT_BUSINESS_ROLE",
                "You do not have the required role for this action.",
            )

        # 4. Guard suspended businesses (unless the caller opts in).
        if not allow_suspended and business.status == BusinessStatus.SUSPENDED.value:
            raise AppError(
                403,
                "BUSINESS_SUSPENDED",
                "This business is suspended and cannot be modified.",
            )

        return BusinessContext(user=current_user, business=business, membership=membership)

    return _dependency  # type: ignore[return-value]
