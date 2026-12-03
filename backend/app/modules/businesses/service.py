"""Business service: business logic and database transactions live here."""

import logging

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import BusinessHours, User
from app.db.models.business import (
    Business,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
)
from app.modules.businesses.repository import BusinessRepository
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessHoursItem,
    BusinessHoursRead,
    BusinessHoursUpdate,
    BusinessListItem,
    BusinessRead,
    BusinessStatusUpdate,
    BusinessUpdate,
    MyBusinessListResponse,
)

logger = logging.getLogger(__name__)


def _to_read(
    business: Business,
    role: str,
    membership_status: str,
) -> BusinessRead:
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
        membership_status=membership_status,
    )


def _apply_owner_status(business: Business, new_status: str) -> None:
    """Validate and apply an owner-controlled lifecycle change."""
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


class BusinessService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = BusinessRepository(db)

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
        self.repository.add_business(business)

        try:
            self.db.flush()  # populate business.id before creating member
            member = BusinessMember(
                business_id=business.id,
                user_id=owner.id,
                role=MemberRole.OWNER.value,
                status=MemberStatus.ACTIVE.value,
            )
            self.repository.add_member(member)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        self.db.refresh(business)

        logger.info(
            "Business created",
            extra={"business_id": str(business.id)},
        )
        return _to_read(
            business,
            MemberRole.OWNER.value,
            MemberStatus.ACTIVE.value,
        )

    def get(self, business: Business, membership: BusinessMember) -> BusinessRead:
        """Return business details for an active member."""
        return _to_read(business, membership.role, membership.status)

    def update(
        self,
        business: Business,
        membership: BusinessMember,
        payload: BusinessUpdate,
    ) -> BusinessRead:
        """Apply a partial update to *business* on behalf of *membership*.

        Pre-conditions (enforced by the dependency before calling this):
        - caller is an ACTIVE OWNER of *business*
        - business is not currently SUSPENDED
        """
        present = payload.present_fields()

        if "currency" in present:
            raise AppError(
                422,
                "FIELD_IMMUTABLE",
                "currency cannot be changed after the business is created.",
            )

        if "name" in present:
            business.name = payload.name  # type: ignore[assignment]

        if "description" in present:
            business.description = payload.description

        if "address" in present:
            business.address = payload.address

        if "phone" in present:
            business.phone = payload.phone

        if "timezone" in present:
            business.timezone = payload.timezone  # type: ignore[assignment]

        if "status" in present:
            assert payload.status is not None
            _apply_owner_status(business, payload.status)

        self.db.commit()
        self.db.refresh(business)

        logger.info(
            "Business updated",
            extra={"business_id": str(business.id)},
        )
        return _to_read(business, membership.role, membership.status)

    def set_status(
        self,
        business: Business,
        membership: BusinessMember,
        payload: BusinessStatusUpdate,
    ) -> BusinessRead:
        """Activate or pause a business owned by the caller."""
        _apply_owner_status(business, payload.status)
        self.db.commit()
        self.db.refresh(business)
        return _to_read(business, membership.role, membership.status)

    def list_for_user(self, user: User) -> MyBusinessListResponse:
        """Return all businesses associated with *user*, with membership status."""
        rows = self.repository.list_for_user(user.id)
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
                membership_status=member.status,
            )
            for business, member in rows
        ]
        return MyBusinessListResponse(items=items, total=len(items))

    def get_hours(self, business: Business) -> BusinessHoursRead:
        rows = self.repository.list_hours(business.id)
        return BusinessHoursRead(
            business_id=business.id,
            hours=[
                BusinessHoursItem(
                    id=row.id,
                    weekday=row.weekday,
                    opens_at=row.opens_at,
                    closes_at=row.closes_at,
                )
                for row in rows
            ],
        )

    def replace_hours(
        self,
        business: Business,
        payload: BusinessHoursUpdate,
    ) -> BusinessHoursRead:
        """Atomically replace the complete weekly opening-hours set."""
        intervals = [
            BusinessHours(
                business_id=business.id,
                weekday=item.weekday,
                opens_at=item.opens_at,
                closes_at=item.closes_at,
            )
            for item in payload.hours
        ]

        try:
            self.repository.replace_hours(business.id, intervals)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        logger.info(
            "Business hours replaced",
            extra={"business_id": str(business.id)},
        )
        return self.get_hours(business)
