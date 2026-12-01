"""Business service: all business logic and database transactions live here."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import User
from app.db.models.business import (
    Business,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
)
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessListItem,
    BusinessRead,
    BusinessUpdate,
    MyBusinessListResponse,
)

logger = logging.getLogger(__name__)

# Error factories ---------------------------------------------------------


def _not_found() -> AppError:
    return AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")


def _not_a_member() -> AppError:
    return AppError(403, "NOT_A_BUSINESS_MEMBER", "You are not a member of this business.")


def _insufficient_role() -> AppError:
    return AppError(
        403,
        "INSUFFICIENT_BUSINESS_ROLE",
        "You do not have the required role for this action.",
    )


def _business_suspended() -> AppError:
    return AppError(
        403,
        "BUSINESS_SUSPENDED",
        "This business is suspended and cannot be modified.",
    )


# Helpers -----------------------------------------------------------------


def _to_read(business: Business, role: str) -> BusinessRead:
    return BusinessRead(
        id=business.id,
        name=business.name,
        description=business.description,
        address=business.address,
        phone=business.phone,
        timezone=business.timezone,
        currency=business.currency,
        status=business.status,
        created_at=business.created_at,
        updated_at=business.updated_at,
        my_role=role,
    )


# Service -----------------------------------------------------------------


class BusinessService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # POST /businesses
    # ------------------------------------------------------------------

    def create(self, payload: BusinessCreate, owner: User) -> BusinessRead:
        """Create a business and an OWNER membership in a single transaction."""
        currency = (payload.currency or settings.default_currency).upper()

        business = Business(
            name=payload.name,
            description=payload.description,
            address=payload.address,
            phone=payload.phone,
            timezone=payload.timezone,
            currency=currency,
            status=BusinessStatus.ACTIVE.value,
        )
        self.db.add(business)
        self.db.flush()  # populate business.id before creating member

        member = BusinessMember(
            business_id=business.id,
            user_id=owner.id,
            role=MemberRole.OWNER.value,
            status=MemberStatus.ACTIVE.value,
        )
        self.db.add(member)
        self.db.commit()
        self.db.refresh(business)

        logger.info(
            "Business created",
            extra={"business_id": str(business.id)},
        )
        return _to_read(business, MemberRole.OWNER.value)

    # ------------------------------------------------------------------
    # PATCH /businesses/{business_id}
    # ------------------------------------------------------------------

    def update(
        self,
        business: Business,
        membership: BusinessMember,
        payload: BusinessUpdate,
    ) -> BusinessRead:
        """Apply a partial update to *business* on behalf of *membership*.

        Pre-conditions (enforced by the dependency before calling this):
        - caller is an ACTIVE OWNER of *business*
        - business is not currently SUSPENDED (unless allow_suspended=True, never here)
        """
        present = payload.present_fields()

        # Reject currency change ----------------------------------------
        if "currency" in present:
            raise AppError(
                422,
                "FIELD_IMMUTABLE",
                "currency cannot be changed after the business is created.",
            )

        # Apply mutable fields ------------------------------------------
        if "name" in present:
            # validator already rejects None / blank, so value is a clean str
            business.name = payload.name  # type: ignore[assignment]

        if "description" in present:
            business.description = payload.description

        if "address" in present:
            business.address = payload.address

        if "phone" in present:
            business.phone = payload.phone

        if "timezone" in present:
            # TODO: Revisit timezone changes once bookings exist; existing
            # appointment times in the old timezone may need recalculation.
            business.timezone = payload.timezone  # type: ignore[assignment]

        if "status" in present:
            new_status = payload.status
            # Reject SUSPENDED – reserved for platform admins (later step)
            if new_status == BusinessStatus.SUSPENDED.value:
                raise AppError(
                    422,
                    "INVALID_STATUS_TRANSITION",
                    "Status SUSPENDED can only be set by platform administrators.",
                )
            if new_status not in (BusinessStatus.ACTIVE.value, BusinessStatus.PAUSED.value):
                raise AppError(
                    422,
                    "INVALID_STATUS_TRANSITION",
                    f"Invalid status value '{new_status}'.",
                )
            old_status = business.status
            business.status = new_status
            if old_status != new_status:
                action = "paused" if new_status == BusinessStatus.PAUSED.value else "resumed"
                logger.info(
                    "Business %s",
                    action,
                    extra={"business_id": str(business.id)},
                )

        self.db.commit()
        self.db.refresh(business)

        logger.info(
            "Business updated",
            extra={"business_id": str(business.id)},
        )
        return _to_read(business, membership.role)

    # ------------------------------------------------------------------
    # GET /me/businesses
    # ------------------------------------------------------------------

    def list_for_user(self, user: User) -> MyBusinessListResponse:
        """Return all businesses where *user* has an ACTIVE membership."""
        rows = self.db.execute(
            select(Business, BusinessMember)
            .join(BusinessMember, BusinessMember.business_id == Business.id)
            .where(
                BusinessMember.user_id == user.id,
                BusinessMember.status == MemberStatus.ACTIVE.value,
            )
            .order_by(Business.name)
            .limit(100)
        ).all()

        items = [
            BusinessListItem(
                id=business.id,
                name=business.name,
                description=business.description,
                address=business.address,
                phone=business.phone,
                timezone=business.timezone,
                currency=business.currency,
                status=business.status,
                created_at=business.created_at,
                updated_at=business.updated_at,
                my_role=member.role,
            )
            for business, member in rows
        ]
        return MyBusinessListResponse(items=items, total=len(items))

    # ------------------------------------------------------------------
    # Shared lookups (also used by dependencies.py)
    # ------------------------------------------------------------------

    def get_business(self, business_id: uuid.UUID) -> Business | None:
        return self.db.get(Business, business_id)

    def get_active_membership(
        self, business_id: uuid.UUID, user_id: uuid.UUID
    ) -> BusinessMember | None:
        return self.db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == business_id,
                BusinessMember.user_id == user_id,
                BusinessMember.status == MemberStatus.ACTIVE.value,
            )
        )
