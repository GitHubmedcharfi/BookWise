"""Staff management service: business logic and transactions live here."""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import (
    Booking,
    BookingStatus,
    Business,
    BusinessHours,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
    ScheduleException,
    ScheduleExceptionType,
    Service,
    ServiceStatus,
    StaffProfile,
    StaffService,
    StaffStatus,
    User,
    UserStatus,
    WorkingHours,
)
from app.modules.schedules.conflicts import find_conflicting_bookings
from app.modules.schedules.timestamps import resolve_schedule_datetime
from app.modules.staff.repository import StaffRepository
from app.modules.staff.schemas import (
    AssignedServiceRead,
    OwnerStaffListItem,
    PublicStaff,
    PublicStaffListItem,
    PublicStaffListResponse,
    ScheduleExceptionCreate,
    ScheduleExceptionListResponse,
    ScheduleExceptionRead,
    ScheduleExceptionUpdate,
    StaffCreate,
    StaffListResponse,
    StaffMemberDetail,
    StaffMemberListItem,
    StaffProfileRead,
    StaffServicesRead,
    StaffServicesUpdate,
    StaffStatusUpdate,
    StaffUpdate,
    WorkingHoursItem,
    WorkingHoursRead,
    WorkingHoursUpdate,
)

logger = logging.getLogger(__name__)


class StaffServiceManager:
    """Encapsulates staff profile management and service assignments."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = StaffRepository(db)

    def add_staff(
        self,
        business: Business,
        payload: StaffCreate,
    ) -> tuple[StaffProfileRead, bool]:
        """Add an existing user as staff (or reactivate an inactive profile).

        Returns ``(staff_profile_read, reactivated)`` where ``reactivated`` is
        True when an existing INACTIVE StaffProfile was restored to ACTIVE.
        """
        user = self.repository.get_user_by_email(payload.email)
        if user is None:
            raise AppError(404, "USER_NOT_FOUND", "User not found.")
        if user.status != UserStatus.ACTIVE.value:
            raise AppError(422, "USER_DISABLED", "User account is disabled.")

        membership = self.repository.get_membership(business.id, user.id)
        profile = self.repository.get_profile_by_user(business.id, user.id)

        if profile is not None and profile.status == StaffStatus.ACTIVE.value:
            raise AppError(
                409,
                "STAFF_ALREADY_EXISTS",
                "User is already an active staff member of this business.",
            )

        if (
            membership is not None
            and membership.role == MemberRole.STAFF.value
            and membership.status == MemberStatus.ACTIVE.value
            and profile is None
        ):
            raise AppError(
                409,
                "STAFF_ALREADY_EXISTS",
                "User is already an active staff member of this business.",
            )

        reactivated = False
        if membership is None:
            membership = BusinessMember(
                business_id=business.id,
                user_id=user.id,
                role=MemberRole.STAFF.value,
                status=MemberStatus.ACTIVE.value,
            )
            self.db.add(membership)
        elif (
            membership.role == MemberRole.STAFF.value
            and membership.status != MemberStatus.ACTIVE.value
        ):
            membership.status = MemberStatus.ACTIVE.value

        if profile is None:
            resolved_name = (
                payload.display_name if payload.display_name is not None else user.display_name
            )
            resolved_phone = payload.phone if payload.phone is not None else user.phone
            profile = StaffProfile(
                business_id=business.id,
                user_id=user.id,
                display_name=resolved_name,
                phone=resolved_phone,
                status=StaffStatus.ACTIVE.value,
            )
            self.repository.add_profile(profile)
        else:
            profile.status = StaffStatus.ACTIVE.value
            if payload.display_name is not None:
                profile.display_name = payload.display_name
            if payload.phone is not None:
                profile.phone = payload.phone
            reactivated = True

        self.db.flush()

        if payload.service_ids:
            existing_ids = set(
                self.db.scalars(
                    select(StaffService.service_id).where(StaffService.staff_id == profile.id)
                )
            )
            self._validate_service_assignments(business.id, payload.service_ids)
            for sid in payload.service_ids:
                if sid not in existing_ids:
                    self.db.add(StaffService(staff_id=profile.id, service_id=sid))

        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise AppError(
                409,
                "STAFF_ALREADY_EXISTS",
                "User is already an active staff member of this business.",
            ) from None
        self.db.refresh(profile)

        assigned_ids = self._load_service_ids_for_staff(profile.id, active_only=False)
        logger.info(
            "Staff profile reactivated" if reactivated else "Staff profile created",
            extra={"business_id": str(business.id), "staff_id": str(profile.id)},
        )
        return (
            self._to_owner_read(profile, user.email, membership.role, assigned_ids),
            reactivated,
        )

    def list_staff(
        self,
        business_id: uuid.UUID,
        caller: User | None,
        *,
        service_id: uuid.UUID | None = None,
        status_filter: StaffStatus | None = None,
        include_inactive: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> StaffListResponse | PublicStaffListResponse:
        """List staff profiles for *business_id* with role-based field visibility."""
        business = self.db.get(Business, business_id)
        if business is None:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        caller_membership: BusinessMember | None = None
        if caller is not None:
            caller_membership = self.db.scalar(
                select(BusinessMember).where(
                    BusinessMember.business_id == business_id,
                    BusinessMember.user_id == caller.id,
                    BusinessMember.status == MemberStatus.ACTIVE.value,
                )
            )

        is_member = caller_membership is not None
        if not is_member and business.status != BusinessStatus.ACTIVE.value:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")

        is_owner = (
            caller_membership is not None and caller_membership.role == MemberRole.OWNER.value
        )

        conditions = [StaffProfile.business_id == business_id]
        if not is_member:
            conditions.append(StaffProfile.status == StaffStatus.ACTIVE.value)
        elif status_filter is not None:
            conditions.append(StaffProfile.status == status_filter.value)
        elif not include_inactive:
            conditions.append(StaffProfile.status == StaffStatus.ACTIVE.value)

        if service_id is not None:
            service_filter = select(StaffService.staff_id).where(
                StaffService.service_id == service_id
            )
            if not is_owner:
                service_filter = service_filter.join(
                    Service, Service.id == StaffService.service_id
                ).where(
                    Service.business_id == business_id,
                    Service.status == ServiceStatus.ACTIVE.value,
                )
            conditions.append(StaffProfile.id.in_(service_filter))

        total = self.db.scalar(select(func.count(StaffProfile.id)).where(*conditions)) or 0

        if is_owner:
            rows = self.db.execute(
                select(StaffProfile, User.email, BusinessMember.role)
                .join(User, User.id == StaffProfile.user_id)
                .join(
                    BusinessMember,
                    (BusinessMember.business_id == StaffProfile.business_id)
                    & (BusinessMember.user_id == StaffProfile.user_id),
                )
                .where(*conditions)
                .order_by(StaffProfile.display_name.asc(), StaffProfile.id.asc())
                .limit(limit)
                .offset(offset)
            ).all()
            staff_ids = [profile.id for profile, _, _ in rows]
            services_map = self._load_service_ids_bulk(staff_ids, active_only=False)
            items: list[OwnerStaffListItem | StaffMemberListItem | PublicStaffListItem] = [
                OwnerStaffListItem(
                    id=profile.id,
                    business_id=profile.business_id,
                    user_id=profile.user_id,
                    email=email,
                    display_name=profile.display_name,
                    phone=profile.phone,
                    role=role,
                    status=profile.status,
                    service_ids=services_map.get(profile.id, []),
                    created_at=profile.created_at,
                    updated_at=profile.updated_at,
                )
                for profile, email, role in rows
            ]
            return StaffListResponse(items=items, total=total, limit=limit, offset=offset)

        profiles = list(
            self.db.scalars(
                select(StaffProfile)
                .where(*conditions)
                .order_by(StaffProfile.display_name.asc(), StaffProfile.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )

        if is_member:
            staff_ids = [profile.id for profile in profiles]
            services_map = self._load_service_ids_bulk(staff_ids, active_only=True)
            items = [
                StaffMemberListItem(
                    id=profile.id,
                    display_name=profile.display_name,
                    service_ids=services_map.get(profile.id, []),
                    status=profile.status,
                )
                for profile in profiles
            ]
            return StaffListResponse(items=items, total=total, limit=limit, offset=offset)

        return PublicStaffListResponse(
            items=[
                PublicStaff(id=profile.id, display_name=profile.display_name)
                for profile in profiles
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    def update_staff(
        self,
        staff_id: uuid.UUID,
        actor: User,
        payload: StaffUpdate,
    ) -> StaffProfileRead:
        """Update a staff profile's display_name and/or status."""
        staff, _, _ = self._authorize_staff_owner(staff_id, actor)
        present = payload.present_fields()

        if "display_name" in present:
            staff.display_name = payload.display_name  # type: ignore[assignment]

        if "phone" in present:
            staff.phone = payload.phone

        if "status" in present:
            target_status = payload.status  # type: ignore[assignment]
            self._apply_status_change(staff, target_status)

        self.db.commit()
        self.db.refresh(staff)

        user_email, role_value = self._load_staff_identity(staff)
        assigned_ids = self._load_service_ids_for_staff(staff.id, active_only=False)
        logger.info(
            "Staff profile updated",
            extra={"business_id": str(staff.business_id), "staff_id": str(staff.id)},
        )
        return self._to_owner_read(staff, user_email, role_value, assigned_ids)

    def replace_services(
        self,
        staff_id: uuid.UUID,
        actor: User,
        payload: StaffServicesUpdate,
    ) -> StaffServicesRead:
        """Atomically replace the set of services assigned to *staff_id*."""
        staff, _, _ = self._authorize_staff_owner(staff_id, actor)

        if staff.status != StaffStatus.ACTIVE.value:
            raise AppError(
                422,
                "STAFF_INACTIVE",
                "Cannot assign services to an inactive staff member.",
            )

        requested_ids = payload.service_ids
        existing_ids = set(
            self.db.scalars(
                select(StaffService.service_id).where(StaffService.staff_id == staff.id)
            )
        )
        requested_set = set(requested_ids)
        new_ids = [sid for sid in requested_ids if sid not in existing_ids]
        removed_ids = existing_ids - requested_set

        if requested_ids:
            self._validate_service_assignments(staff.business_id, requested_ids)

        if removed_ids:
            self.db.execute(
                delete(StaffService).where(
                    StaffService.staff_id == staff.id,
                    StaffService.service_id.in_(removed_ids),
                )
            )

        for sid in new_ids:
            self.db.add(StaffService(staff_id=staff.id, service_id=sid))

        self.db.commit()

        logger.info(
            "Staff services replaced",
            extra={"business_id": str(staff.business_id), "staff_id": str(staff.id)},
        )
        services_by_id = {
            service.id: service
            for service in self.db.scalars(select(Service).where(Service.id.in_(requested_ids)))
        }
        services = [services_by_id[sid] for sid in requested_ids]
        return self._to_staff_services_read(staff.id, services)

    def get_staff(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        membership: BusinessMember,
    ) -> StaffProfileRead | StaffMemberDetail:
        """Return a staff profile scoped to *business_id*.

        Owners receive contact details; non-owner members receive the public
        profile plus status and never see contact PII.
        """
        staff = self._get_staff_in_business(business_id, staff_id)

        if membership.role == MemberRole.OWNER.value:
            email, role_value = self._load_staff_identity(staff)
            service_ids = self._load_service_ids_for_staff(
                staff.id,
                active_only=False,
            )
            return self._to_owner_read(staff, email, role_value, service_ids)

        return StaffMemberDetail(
            id=staff.id,
            business_id=staff.business_id,
            display_name=staff.display_name,
            status=staff.status,
            service_ids=self._load_service_ids_for_staff(
                staff.id,
                active_only=True,
            ),
        )

    def update_staff_in_business(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        actor: User,
        payload: StaffUpdate,
    ) -> StaffProfileRead:
        self._get_staff_in_business(business_id, staff_id)
        return self.update_staff(staff_id, actor, payload)

    def set_staff_status(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        actor: User,
        payload: StaffStatusUpdate,
    ) -> StaffProfileRead:
        self._get_staff_in_business(business_id, staff_id)
        return self.update_staff(
            staff_id,
            actor,
            StaffUpdate(status=payload.status),
        )

    def list_staff_services(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        membership: BusinessMember,
    ) -> StaffServicesRead:
        staff = self._get_staff_in_business(business_id, staff_id)
        active_only = membership.role != MemberRole.OWNER.value
        services = self._load_assigned_services(staff.id, active_only=active_only)
        return self._to_staff_services_read(staff.id, services)

    def replace_staff_services(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        actor: User,
        payload: StaffServicesUpdate,
    ) -> StaffServicesRead:
        self._get_staff_in_business(business_id, staff_id)
        return self.replace_services(staff_id, actor, payload)

    def get_working_hours(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
    ) -> WorkingHoursRead:
        staff = self._get_staff_in_business(business_id, staff_id)
        rows = self.repository.list_working_hours(staff.id)
        return WorkingHoursRead(
            staff_id=staff.id,
            hours=[
                WorkingHoursItem(
                    id=row.id,
                    weekday=row.weekday,
                    starts_at=row.starts_at,
                    ends_at=row.ends_at,
                )
                for row in rows
            ],
        )

    def replace_working_hours(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        payload: WorkingHoursUpdate,
    ) -> WorkingHoursRead:
        staff = self._get_staff_in_business(business_id, staff_id)
        self._assert_staff_active(staff)

        intervals = [
            WorkingHours(
                staff_id=staff.id,
                weekday=item.weekday,
                starts_at=item.starts_at,
                ends_at=item.ends_at,
            )
            for item in payload.hours
        ]
        self._validate_working_hours_against_business(staff.business_id, intervals)

        try:
            self.repository.replace_working_hours(staff.id, intervals)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        logger.info(
            "Staff working hours replaced",
            extra={"business_id": str(business_id), "staff_id": str(staff.id)},
        )
        return self.get_working_hours(business_id, staff.id)

    def list_schedule_exceptions(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
    ) -> ScheduleExceptionListResponse:
        staff = self._get_staff_in_business(business_id, staff_id)
        rows = self.repository.list_exceptions(staff.id)
        items = [self._to_exception_read(row) for row in rows]
        return ScheduleExceptionListResponse(items=items, total=len(items))

    def create_schedule_exception(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        payload: ScheduleExceptionCreate,
    ) -> ScheduleExceptionRead:
        staff = self._get_staff_in_business(business_id, staff_id)
        self._assert_staff_active(staff)
        business = self._get_business(staff.business_id)

        starts_at, ends_at = self._resolve_exception_times(
            business,
            payload.starts_at,
            payload.ends_at,
        )
        self._assert_staff_exception_type(payload.type)
        self._validate_exception_range(starts_at, ends_at)
        self._assert_no_duplicate_staff_exception(
            staff,
            payload.type,
            starts_at,
            ends_at,
        )
        if payload.type in (
            ScheduleExceptionType.LEAVE,
            ScheduleExceptionType.UNAVAILABLE,
        ):
            self._assert_no_booking_conflicts(
                staff.business_id,
                staff.id,
                starts_at,
                ends_at,
            )

        exception = ScheduleException(
            business_id=staff.business_id,
            staff_id=staff.id,
            starts_at=starts_at,
            ends_at=ends_at,
            exception_type=payload.type.value,
            reason=payload.reason,
        )
        self.repository.add_exception(exception)
        self.db.commit()
        self.db.refresh(exception)

        logger.info(
            "Staff schedule exception created",
            extra={
                "business_id": str(business_id),
                "staff_id": str(staff.id),
                "exception_id": str(exception.id),
            },
        )
        return self._to_exception_read(exception)

    def update_schedule_exception(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        exception_id: uuid.UUID,
        payload: ScheduleExceptionUpdate,
    ) -> ScheduleExceptionRead:
        staff = self._get_staff_in_business(business_id, staff_id)
        business = self._get_business(staff.business_id)
        exception = self.repository.get_exception(staff.id, exception_id)
        if exception is None:
            raise AppError(
                404,
                "SCHEDULE_EXCEPTION_NOT_FOUND",
                "Schedule exception not found.",
            )

        present = payload.present_fields()
        starts_at = exception.starts_at
        ends_at = exception.ends_at
        exception_type = ScheduleExceptionType(exception.exception_type)

        if "starts_at" in present and payload.starts_at is not None:
            starts_at = resolve_schedule_datetime(payload.starts_at, business.timezone)
        if "ends_at" in present and payload.ends_at is not None:
            ends_at = resolve_schedule_datetime(payload.ends_at, business.timezone)
        if "type" in present and payload.type is not None:
            exception_type = payload.type

        self._assert_staff_exception_type(exception_type)
        self._validate_exception_range(starts_at, ends_at, update=True)
        self._assert_no_duplicate_staff_exception(
            staff,
            exception_type,
            starts_at,
            ends_at,
            exclude_id=exception.id,
        )
        if exception_type in (
            ScheduleExceptionType.LEAVE,
            ScheduleExceptionType.UNAVAILABLE,
        ):
            self._assert_no_booking_conflicts(
                staff.business_id,
                staff.id,
                starts_at,
                ends_at,
            )

        exception.starts_at = starts_at
        exception.ends_at = ends_at
        exception.exception_type = exception_type.value
        if "reason" in present:
            exception.reason = payload.reason

        self.db.commit()
        self.db.refresh(exception)
        return self._to_exception_read(exception)

    def delete_schedule_exception(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
        exception_id: uuid.UUID,
    ) -> None:
        staff = self._get_staff_in_business(business_id, staff_id)
        exception = self.repository.get_exception(staff.id, exception_id)
        if exception is None:
            raise AppError(
                404,
                "SCHEDULE_EXCEPTION_NOT_FOUND",
                "Schedule exception not found.",
            )
        self.repository.delete_exception(exception)
        self.db.commit()

    def _get_staff_in_business(
        self,
        business_id: uuid.UUID,
        staff_id: uuid.UUID,
    ) -> StaffProfile:
        staff = self.repository.get_profile(business_id, staff_id)
        if staff is None:
            raise AppError(404, "STAFF_NOT_FOUND", "Staff member not found.")
        return staff

    @staticmethod
    def _assert_staff_active(staff: StaffProfile) -> None:
        if staff.status != StaffStatus.ACTIVE.value:
            raise AppError(
                422,
                "STAFF_INACTIVE",
                "Cannot assign work to an inactive staff member.",
            )

    def _get_business(self, business_id: uuid.UUID) -> Business:
        business = self.db.get(Business, business_id)
        if business is None:
            raise AppError(404, "BUSINESS_NOT_FOUND", "Business not found.")
        return business

    @staticmethod
    def _resolve_exception_times(
        business: Business,
        starts_at,
        ends_at,
    ) -> tuple[datetime, datetime]:
        try:
            resolved_start = resolve_schedule_datetime(starts_at, business.timezone)
            resolved_end = resolve_schedule_datetime(ends_at, business.timezone)
        except ValueError as exc:
            raise AppError(422, "validation_error", str(exc)) from exc
        return resolved_start, resolved_end

    @staticmethod
    def _assert_staff_exception_type(exception_type: ScheduleExceptionType) -> None:
        if exception_type == ScheduleExceptionType.CLOSURE:
            raise AppError(
                422,
                "validation_error",
                "CLOSURE exceptions are business-wide and cannot target a staff member.",
            )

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

    def _assert_no_duplicate_staff_exception(
        self,
        staff: StaffProfile,
        exception_type: ScheduleExceptionType,
        starts_at: datetime,
        ends_at: datetime,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        duplicate = self.repository.find_exact_exception(
            staff.business_id,
            staff.id,
            exception_type.value,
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
        staff_id: uuid.UUID,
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

    def _validate_working_hours_against_business(
        self,
        business_id: uuid.UUID,
        intervals: list[WorkingHours],
    ) -> None:
        business_hours = self.repository.list_business_hours(business_id)
        by_weekday: dict[int, list[BusinessHours]] = {}
        for row in business_hours:
            by_weekday.setdefault(row.weekday, []).append(row)

        offending: list[dict[str, object]] = []
        for interval in intervals:
            day_rows = by_weekday.get(interval.weekday, [])
            if not day_rows or any(row.is_closed for row in day_rows):
                offending.append(
                    {
                        "weekday": interval.weekday,
                        "starts_at": interval.starts_at.isoformat(),
                        "ends_at": interval.ends_at.isoformat(),
                        "reason": "BUSINESS_CLOSED",
                    }
                )
                continue

            inside_business_hours = any(
                row.opens_at is not None
                and row.closes_at is not None
                and row.opens_at <= interval.starts_at
                and interval.ends_at <= row.closes_at
                for row in day_rows
                if not row.is_closed
            )
            if not inside_business_hours:
                offending.append(
                    {
                        "weekday": interval.weekday,
                        "starts_at": interval.starts_at.isoformat(),
                        "ends_at": interval.ends_at.isoformat(),
                        "reason": "OUTSIDE_BUSINESS_HOURS",
                    }
                )

        if offending:
            raise AppError(
                422,
                "validation_error",
                "Working hours must fall inside the business opening hours.",
                details=[{"field": "hours", "offending_intervals": offending}],
            )

    def _apply_status_change(
        self,
        staff: StaffProfile,
        target_status: StaffStatus,
    ) -> None:
        staff_membership = self.repository.get_membership(
            staff.business_id,
            staff.user_id,
        )

        if target_status == StaffStatus.INACTIVE:
            self._assert_no_upcoming_bookings(staff)
            staff.status = StaffStatus.INACTIVE.value
            if staff_membership is not None and staff_membership.role == MemberRole.STAFF.value:
                staff_membership.status = MemberStatus.INACTIVE.value
        else:
            staff.status = StaffStatus.ACTIVE.value
            if staff_membership is not None and staff_membership.role == MemberRole.STAFF.value:
                staff_membership.status = MemberStatus.ACTIVE.value

    def _assert_no_upcoming_bookings(self, staff: StaffProfile) -> None:
        now = datetime.now(UTC)
        upcoming_booking_id = self.db.scalar(
            select(Booking.id)
            .where(
                Booking.staff_id == staff.id,
                Booking.status == BookingStatus.CONFIRMED.value,
                Booking.starts_at > now,
            )
            .limit(1)
        )
        if upcoming_booking_id is not None:
            raise AppError(
                409,
                "STAFF_HAS_UPCOMING_BOOKINGS",
                "Cannot deactivate staff member with upcoming confirmed bookings.",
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

    def _authorize_staff_owner(
        self,
        staff_id: uuid.UUID,
        actor: User,
    ) -> tuple[StaffProfile, Business, BusinessMember]:
        """Verify *actor* is an ACTIVE OWNER of *staff_id*'s non-suspended business.

        Non-members receive 404 STAFF_NOT_FOUND so cross-tenant IDs are never disclosed.
        """
        staff = self.db.get(StaffProfile, staff_id)
        if staff is None:
            raise AppError(404, "STAFF_NOT_FOUND", "Staff member not found.")

        actor_membership = self.db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == staff.business_id,
                BusinessMember.user_id == actor.id,
                BusinessMember.status == MemberStatus.ACTIVE.value,
            )
        )
        if actor_membership is None:
            raise AppError(404, "STAFF_NOT_FOUND", "Staff member not found.")

        if actor_membership.role != MemberRole.OWNER.value:
            raise AppError(
                403,
                "INSUFFICIENT_BUSINESS_ROLE",
                "You do not have the required role for this action.",
            )

        business = self.db.get(Business, staff.business_id)
        if business is None or business.status == BusinessStatus.SUSPENDED.value:
            raise AppError(
                403,
                "BUSINESS_SUSPENDED",
                "This business is suspended and cannot be modified.",
            )

        return staff, business, actor_membership

    def _validate_service_assignments(
        self,
        business_id: uuid.UUID,
        service_ids: list[uuid.UUID],
    ) -> None:
        services_by_id = {
            service.id: service
            for service in self.db.scalars(select(Service).where(Service.id.in_(service_ids)))
        }

        invalid_ids = [
            sid
            for sid in service_ids
            if sid not in services_by_id or services_by_id[sid].business_id != business_id
        ]
        if invalid_ids:
            raise AppError(
                422,
                "SERVICE_NOT_IN_BUSINESS",
                "Some services do not belong to this business.",
                details=[
                    {
                        "field": "service_ids",
                        "invalid_service_ids": [str(sid) for sid in invalid_ids],
                    }
                ],
            )

        inactive_ids = [
            sid for sid in service_ids if services_by_id[sid].status != ServiceStatus.ACTIVE.value
        ]
        if inactive_ids:
            raise AppError(
                422,
                "SERVICE_INACTIVE",
                "Inactive services cannot be assigned.",
                details=[
                    {
                        "field": "service_ids",
                        "inactive_service_ids": [str(sid) for sid in inactive_ids],
                    }
                ],
            )

    def _load_service_ids_bulk(
        self,
        staff_ids: list[uuid.UUID],
        *,
        active_only: bool,
    ) -> dict[uuid.UUID, list[uuid.UUID]]:
        if not staff_ids:
            return {}

        statement = (
            select(StaffService.staff_id, StaffService.service_id)
            .join(Service, Service.id == StaffService.service_id)
            .where(StaffService.staff_id.in_(staff_ids))
            .order_by(Service.name.asc(), StaffService.service_id.asc())
        )
        if active_only:
            statement = statement.where(Service.status == ServiceStatus.ACTIVE.value)

        mapping: dict[uuid.UUID, list[uuid.UUID]] = {}
        for staff_id, sid in self.db.execute(statement).all():
            mapping.setdefault(staff_id, []).append(sid)
        return mapping

    def _load_service_ids_for_staff(
        self,
        staff_id: uuid.UUID,
        *,
        active_only: bool,
    ) -> list[uuid.UUID]:
        return self._load_service_ids_bulk([staff_id], active_only=active_only).get(staff_id, [])

    def _load_assigned_services(
        self,
        staff_id: uuid.UUID,
        *,
        active_only: bool,
    ) -> list[Service]:
        statement = (
            select(Service)
            .join(StaffService, StaffService.service_id == Service.id)
            .where(StaffService.staff_id == staff_id)
            .order_by(Service.name.asc(), Service.id.asc())
        )
        if active_only:
            statement = statement.where(Service.status == ServiceStatus.ACTIVE.value)
        return list(self.db.scalars(statement))

    @staticmethod
    def _to_staff_services_read(
        staff_id: uuid.UUID,
        services: list[Service],
    ) -> StaffServicesRead:
        return StaffServicesRead(
            staff_id=staff_id,
            service_ids=[service.id for service in services],
            services=[
                AssignedServiceRead(
                    id=service.id,
                    name=service.name,
                    status=ServiceStatus(service.status),
                    duration_minutes=service.duration_minutes,
                    buffer_minutes=service.buffer_minutes,
                    price_amount=service.price_amount,
                    currency=service.currency,
                )
                for service in services
            ],
        )

    def _load_staff_identity(self, staff: StaffProfile) -> tuple[str, str]:
        row = self.db.execute(
            select(User.email, BusinessMember.role)
            .join(
                BusinessMember,
                (BusinessMember.business_id == staff.business_id)
                & (BusinessMember.user_id == User.id),
            )
            .where(User.id == staff.user_id)
        ).first()
        if row is None:
            return "", MemberRole.STAFF.value
        return row[0], row[1]

    @staticmethod
    def _to_owner_read(
        profile: StaffProfile,
        email: str,
        role: str,
        service_ids: list[uuid.UUID],
    ) -> StaffProfileRead:
        return StaffProfileRead(
            id=profile.id,
            business_id=profile.business_id,
            user_id=profile.user_id,
            email=email,
            display_name=profile.display_name,
            phone=profile.phone,
            role=role,
            status=profile.status,
            service_ids=service_ids,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )
