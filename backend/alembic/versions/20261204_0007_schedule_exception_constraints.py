"""add business-wide schedule exceptions and schedule constraints

Revision ID: 20261204_0007
Revises: 20261203_0006
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261204_0007"
down_revision: str | None = "20261203_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Business hours can explicitly mark a weekday as closed.  Closed rows do
    # not need opening/closing times.
    op.add_column(
        "business_hours",
        sa.Column(
            "is_closed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.alter_column("business_hours", "opens_at", existing_type=sa.Time(), nullable=True)
    op.alter_column("business_hours", "closes_at", existing_type=sa.Time(), nullable=True)
    op.drop_constraint(
        op.f("ck_business_hours_opens_before_closes"),
        "business_hours",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_business_hours_open_interval_valid"),
        "business_hours",
        "(is_closed = true) OR "
        "(opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at < closes_at)",
    )

    # Schedule exceptions are scoped to a business.  Existing staff exceptions
    # inherit the business from their staff profile.
    op.add_column(
        "schedule_exceptions",
        sa.Column("business_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        """
        UPDATE schedule_exceptions AS exception
        SET business_id = profile.business_id
        FROM staff_profiles AS profile
        WHERE exception.staff_id = profile.id
          AND exception.business_id IS NULL
        """
    )
    op.alter_column(
        "schedule_exceptions",
        "business_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.alter_column(
        "schedule_exceptions",
        "staff_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.create_foreign_key(
        op.f("fk_schedule_exceptions_business_id_businesses"),
        "schedule_exceptions",
        "businesses",
        ["business_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        op.f("ck_schedule_exceptions_type_valid"),
        "schedule_exceptions",
        type_="check",
    )
    op.execute(
        """
        UPDATE schedule_exceptions
        SET exception_type = 'LEAVE'
        WHERE exception_type IN ('VACATION', 'SICK_LEAVE', 'PERSONAL', 'OTHER')
        """
    )
    op.create_check_constraint(
        op.f("ck_schedule_exceptions_type_valid"),
        "schedule_exceptions",
        "exception_type IN ('BREAK', 'LEAVE', 'UNAVAILABLE', 'CLOSURE')",
    )
    op.create_check_constraint(
        op.f("ck_schedule_exceptions_scope_valid"),
        "schedule_exceptions",
        "(exception_type = 'CLOSURE' AND staff_id IS NULL) OR "
        "(exception_type IN ('BREAK', 'LEAVE', 'UNAVAILABLE') AND staff_id IS NOT NULL)",
    )
    op.alter_column(
        "schedule_exceptions",
        "exception_type",
        existing_type=sa.String(length=24),
        server_default="LEAVE",
    )
    op.create_index(
        "ix_schedule_exceptions_business_id_starts_at",
        "schedule_exceptions",
        ["business_id", "starts_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_schedule_exceptions_business_id_starts_at",
        table_name="schedule_exceptions",
    )
    op.drop_constraint(
        op.f("ck_schedule_exceptions_scope_valid"),
        "schedule_exceptions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_schedule_exceptions_type_valid"),
        "schedule_exceptions",
        type_="check",
    )
    op.alter_column(
        "schedule_exceptions",
        "exception_type",
        existing_type=sa.String(length=24),
        server_default="OTHER",
    )
    op.execute(
        """
        DELETE FROM schedule_exceptions
        WHERE staff_id IS NULL
        """
    )
    op.execute(
        """
        UPDATE schedule_exceptions
        SET exception_type = 'OTHER'
        WHERE exception_type IN ('BREAK', 'LEAVE')
        """
    )
    op.alter_column(
        "schedule_exceptions",
        "staff_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.drop_constraint(
        op.f("fk_schedule_exceptions_business_id_businesses"),
        "schedule_exceptions",
        type_="foreignkey",
    )
    op.drop_column("schedule_exceptions", "business_id")
    op.create_check_constraint(
        op.f("ck_schedule_exceptions_type_valid"),
        "schedule_exceptions",
        "exception_type IN ('VACATION', 'SICK_LEAVE', 'PERSONAL', 'UNAVAILABLE', 'OTHER')",
    )

    op.drop_constraint(
        op.f("ck_business_hours_open_interval_valid"),
        "business_hours",
        type_="check",
    )
    op.execute(
        """
        DELETE FROM business_hours
        WHERE is_closed = true OR opens_at IS NULL OR closes_at IS NULL
        """
    )
    op.alter_column("business_hours", "opens_at", existing_type=sa.Time(), nullable=False)
    op.alter_column("business_hours", "closes_at", existing_type=sa.Time(), nullable=False)
    op.create_check_constraint(
        op.f("ck_business_hours_opens_before_closes"),
        "business_hours",
        "opens_at < closes_at",
    )
    op.drop_column("business_hours", "is_closed")
