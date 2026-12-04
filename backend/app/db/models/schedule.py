import uuid
from datetime import datetime, time
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ScheduleExceptionType(StrEnum):
    BREAK = "BREAK"
    LEAVE = "LEAVE"
    UNAVAILABLE = "UNAVAILABLE"
    CLOSURE = "CLOSURE"


_EXCEPTION_TYPE_VALUES = ", ".join(f"'{value}'" for value in ScheduleExceptionType)


class BusinessHours(Base):
    """A single recurring opening interval for a business weekday.

    Several rows may exist for the same weekday to model split shifts or
    lunch breaks.  A weekday with no rows is considered closed.
    """

    __tablename__ = "business_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday_valid"),
        CheckConstraint(
            "(is_closed = true) OR "
            "(opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at < closes_at)",
            name="open_interval_valid",
        ),
        UniqueConstraint(
            "business_id",
            "weekday",
            "opens_at",
            "closes_at",
            name="business_id_weekday_interval",
        ),
        Index("ix_business_hours_business_id_weekday", "business_id", "weekday"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
    )
    weekday: Mapped[int] = mapped_column(nullable=False)
    is_closed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    opens_at: Mapped[time | None] = mapped_column(Time(timezone=False))
    closes_at: Mapped[time | None] = mapped_column(Time(timezone=False))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WorkingHours(Base):
    """A single recurring working interval for a staff member's weekday.

    Gaps between intervals represent breaks.  A weekday with no rows means the
    staff member does not work that day.
    """

    __tablename__ = "working_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday_valid"),
        CheckConstraint("starts_at < ends_at", name="starts_before_ends"),
        UniqueConstraint(
            "staff_id",
            "weekday",
            "starts_at",
            "ends_at",
            name="staff_id_weekday_interval",
        ),
        Index("ix_working_hours_staff_id_weekday", "staff_id", "weekday"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    staff_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    weekday: Mapped[int] = mapped_column(nullable=False)
    starts_at: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    ends_at: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ScheduleException(Base):
    """A dated exception to a business's or staff member's schedule.

    Business-wide closures have ``staff_id IS NULL`` and are scoped by
    ``business_id``.  Staff exceptions (BREAK, LEAVE, UNAVAILABLE) always
    reference a staff profile in the same business.
    """

    __tablename__ = "schedule_exceptions"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ends_after_starts"),
        CheckConstraint(
            f"exception_type IN ({_EXCEPTION_TYPE_VALUES})",
            name="type_valid",
        ),
        CheckConstraint(
            "(exception_type = 'CLOSURE' AND staff_id IS NULL) OR "
            "(exception_type IN ('BREAK', 'LEAVE', 'UNAVAILABLE') AND staff_id IS NOT NULL)",
            name="scope_valid",
        ),
        Index("ix_schedule_exceptions_business_id_starts_at", "business_id", "starts_at"),
        Index("ix_schedule_exceptions_staff_id_starts_at", "staff_id", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
    )
    staff_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=True,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exception_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ScheduleExceptionType.LEAVE.value,
        server_default=ScheduleExceptionType.LEAVE.value,
    )
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
