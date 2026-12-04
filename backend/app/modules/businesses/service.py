"""Business service: business logic and database transactions live here."""

import logging
import uuid
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import BusinessHours, ScheduleException, ScheduleExceptionType, User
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
    BusinessScheduleExceptionCreate,
    BusinessScheduleExceptionUpdate,
    BusinessStatusUpdate,
    BusinessUpdate,
    MyBusinessListResponse,
    PublicBusiness,
    PublicBusinessListResponse,
)
from app.modules.schedules.conflicts import find_conflicting_bookings
from app.modules.schedules.timestamps import (
    local_date_end_exclusive_utc,
    local_date_start_utc,
    resolve_schedule_datetime,
)
from app.modules.staff.schemas import ScheduleExceptionListResponse, ScheduleExceptionRead

logger = logging.getLogger(__name__)

_MAX_EXCEPTION_RANGE_DAYS = 366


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


def _to_public(business: Business) -> PublicBusiness:
    return PublicBusiness(
        id=business.id,
        name=business.name,
        description=business.description,
        address=business.address,
        phone=business.phone,
        timezone=business.timezone,
        currency=business.currency,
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

    def get_visible(
        self,
        business_id: uuid.UUID,
        caller: User | None,
    ) -> BusinessRead | PublicBusiness:
        """Return the member view to members, otherwise the public profile.

        Non-members (including anonymous callers) can only see ACTIVE
        businesses. Non-ACTIVE businesses are indistinguishable from missing
        businesses to preserve tenant privacy.
        """
        business = self.repository.get_by_id(business_id)
        if business is None:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        membership = (
            self.repository.get_membership(business.id, caller.id) if caller is not None else None
        )
        if membership is not None:
            return _to_read(business, membership.role, membership.status)

        if business.status != BusinessStatus.ACTIVE.value:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        return _to_public(business)

    def list_public(
        self,
        *,
        query: str | None,
        limit: int,
        offset: int,
    ) -> PublicBusinessListResponse:
        """List ACTIVE businesses with optional case-insensitive search."""
        normalized_query = query.strip() if query is not None else None
        if not normalized_query:
            normalized_query = None

        rows = self.repository.list_public(
            query=normalized_query,
            limit=limit,
            offset=offset,
        )
        total = self.repository.count_public(query=normalized_query)
        return PublicBusinessListResponse(
            items=[_to_public(business) for business in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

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
                    is_closed=row.is_closed,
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
                is_closed=item.is_closed,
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

    def list_schedule_exceptions(
        self,
        business: Business,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ScheduleExceptionListResponse:
        range_start, range_end = self._resolve_exception_range(
            business,
            from_date,
            to_date,
        )
        rows = self.repository.list_business_exceptions(
            business.id,
            range_start=range_start,
            range_end=range_end,
            limit=limit,
            offset=offset,
        )
        total = self.repository.count_business_exceptions(
            business.id,
            range_start=range_start,
            range_end=range_end,
        )
        return ScheduleExceptionListResponse(
            items=[self._to_exception_read(row) for row in rows],
            total=total,
        )

    def create_schedule_exception(
        self,
        business: Business,
        payload: BusinessScheduleExceptionCreate,
    ) -> ScheduleExceptionRead:
        starts_at, ends_at = self._resolve_exception_times(
            business,
            payload.starts_at,
            payload.ends_at,
        )
        self._validate_exception_range(starts_at, ends_at)
        self._assert_no_duplicate_exception(
            business.id,
            ScheduleExceptionType.CLOSURE.value,
            starts_at,
            ends_at,
        )
        self._assert_no_booking_conflicts(business.id, None, starts_at, ends_at)

        exception = ScheduleException(
            business_id=business.id,
            staff_id=None,
            starts_at=starts_at,
            ends_at=ends_at,
            exception_type=ScheduleExceptionType.CLOSURE.value,
            reason=payload.reason,
        )
        self.repository.add_exception(exception)
        self.db.commit()
        self.db.refresh(exception)

        logger.info(
            "Business schedule closure created",
            extra={
                "business_id": str(business.id),
                "exception_id": str(exception.id),
            },
        )
        return self._to_exception_read(exception)

    def update_schedule_exception(
        self,
        business: Business,
        exception_id: uuid.UUID,
        payload: BusinessScheduleExceptionUpdate,
    ) -> ScheduleExceptionRead:
        exception = self.repository.get_business_exception(business.id, exception_id)
        if exception is None:
            raise AppError(
                404,
                "SCHEDULE_EXCEPTION_NOT_FOUND",
                "Schedule exception not found.",
            )

        present = payload.present_fields()
        starts_at = exception.starts_at
        ends_at = exception.ends_at
        if "starts_at" in present and payload.starts_at is not None:
            starts_at = resolve_schedule_datetime(payload.starts_at, business.timezone)
        if "ends_at" in present and payload.ends_at is not None:
            ends_at = resolve_schedule_datetime(payload.ends_at, business.timezone)

        self._validate_exception_range(starts_at, ends_at, update=True)
        self._assert_no_duplicate_exception(
            business.id,
            ScheduleExceptionType.CLOSURE.value,
            starts_at,
            ends_at,
            exclude_id=exception.id,
        )
        self._assert_no_booking_conflicts(business.id, None, starts_at, ends_at)

        exception.starts_at = starts_at
        exception.ends_at = ends_at
        exception.exception_type = ScheduleExceptionType.CLOSURE.value
        if "reason" in present:
            exception.reason = payload.reason

        self.db.commit()
        self.db.refresh(exception)
        return self._to_exception_read(exception)

    def delete_schedule_exception(
        self,
        business: Business,
        exception_id: uuid.UUID,
    ) -> None:
        exception = self.repository.get_business_exception(business.id, exception_id)
        if exception is None:
            raise AppError(
                404,
                "SCHEDULE_EXCEPTION_NOT_FOUND",
                "Schedule exception not found.",
            )
        self.repository.delete_exception(exception)
        self.db.commit()

    @staticmethod
    def _resolve_exception_range(
        business: Business,
        from_date: date | None,
        to_date: date | None,
    ) -> tuple[datetime | None, datetime | None]:
        if from_date is not None and to_date is not None:
            if from_date > to_date:
                raise AppError(
                    422,
                    "validation_error",
                    "'from' must be on or before 'to'.",
                )
            if (to_date - from_date).days > _MAX_EXCEPTION_RANGE_DAYS:
                raise AppError(
                    422,
                    "validation_error",
                    f"The date range must not exceed {_MAX_EXCEPTION_RANGE_DAYS} days.",
                )
        range_start = (
            local_date_start_utc(from_date, business.timezone) if from_date is not None else None
        )
        range_end = (
            local_date_end_exclusive_utc(to_date, business.timezone)
            if to_date is not None
            else None
        )
        return range_start, range_end

    @staticmethod
    def _resolve_exception_times(
        business: Business,
        starts_at: datetime | date,
        ends_at: datetime | date,
    ) -> tuple[datetime, datetime]:
        try:
            resolved_start = resolve_schedule_datetime(starts_at, business.timezone)
            resolved_end = resolve_schedule_datetime(ends_at, business.timezone)
        except ValueError as exc:
            raise AppError(422, "validation_error", str(exc)) from exc
        return resolved_start, resolved_end

    @staticmethod
    def _validate_exception_range(
        starts_at: datetime,
        ends_at: datetime,
        *,
        update: bool = False,
    ) -> None:
        if ends_at <= starts_at:
            if update:
                raise AppError(
                    422,
                    "INVALID_TIME_RANGE",
                    "ends_at must be later than starts_at.",
                )
            raise AppError(
                422,
                "validation_error",
                "ends_at must be later than starts_at.",
            )

    def _assert_no_duplicate_exception(
        self,
        business_id: uuid.UUID,
        exception_type: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        duplicate = self.repository.find_exact_business_exception(
            business_id,
            exception_type,
            starts_at,
            ends_at,
            exclude_id=exclude_id,
        )
        if duplicate is not None:
            raise AppError(
                409,
                "SCHEDULE_EXCEPTION_EXISTS",
                "An identical schedule exception already exists.",
            )

    @staticmethod
    def _assert_no_booking_conflicts(
        business_id: uuid.UUID,
        staff_id: uuid.UUID | None,
        starts_at: datetime,
        ends_at: datetime,
    ) -> None:
        conflicts = find_conflicting_bookings(business_id, staff_id, starts_at, ends_at)
        if conflicts:
            # TODO(bookings): include a serialisable list of conflicting bookings.
            raise AppError(
                409,
                "BOOKING_CONFLICTS",
                "The schedule exception conflicts with existing bookings.",
            )

    @staticmethod
    def _to_exception_read(exception: ScheduleException) -> ScheduleExceptionRead:
        return ScheduleExceptionRead(
            id=exception.id,
            business_id=exception.business_id,
            staff_id=exception.staff_id,
            starts_at=exception.starts_at,
            ends_at=exception.ends_at,
            type=ScheduleExceptionType(exception.exception_type),
            reason=exception.reason,
            created_at=exception.created_at,
            updated_at=exception.updated_at,
        )
