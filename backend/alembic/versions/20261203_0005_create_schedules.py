"""create business_hours, working_hours, schedule_exceptions; add staff phone

Revision ID: 20261203_0005
Revises: 20261201_0004
Create Date: 2026-12-03

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_0005"
down_revision: str | None = "20261201_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "staff_profiles",
        sa.Column("phone", sa.String(length=32), nullable=True),
    )

    op.create_table(
        "business_hours",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=False),
        sa.Column("closes_at", sa.Time(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "weekday BETWEEN 0 AND 6",
            name=op.f("ck_business_hours_weekday_valid"),
        ),
        sa.CheckConstraint(
            "opens_at < closes_at",
            name=op.f("ck_business_hours_opens_before_closes"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name=op.f("fk_business_hours_business_id_businesses"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_business_hours")),
        sa.UniqueConstraint(
            "business_id",
            "weekday",
            "opens_at",
            "closes_at",
            name="business_id_weekday_interval",
        ),
    )
    op.create_index(
        "ix_business_hours_business_id_weekday",
        "business_hours",
        ["business_id", "weekday"],
        unique=False,
    )

    op.create_table(
        "working_hours",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("staff_id", sa.Uuid(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.Time(), nullable=False),
        sa.Column("ends_at", sa.Time(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "weekday BETWEEN 0 AND 6",
            name=op.f("ck_working_hours_weekday_valid"),
        ),
        sa.CheckConstraint(
            "starts_at < ends_at",
            name=op.f("ck_working_hours_starts_before_ends"),
        ),
        sa.ForeignKeyConstraint(
            ["staff_id"],
            ["staff_profiles.id"],
            name=op.f("fk_working_hours_staff_id_staff_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_working_hours")),
        sa.UniqueConstraint(
            "staff_id",
            "weekday",
            "starts_at",
            "ends_at",
            name="staff_id_weekday_interval",
        ),
    )
    op.create_index(
        "ix_working_hours_staff_id_weekday",
        "working_hours",
        ["staff_id", "weekday"],
        unique=False,
    )

    op.create_table(
        "schedule_exceptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("staff_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "exception_type",
            sa.String(length=24),
            server_default="OTHER",
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "ends_at > starts_at",
            name=op.f("ck_schedule_exceptions_ends_after_starts"),
        ),
        sa.CheckConstraint(
            "exception_type IN ('VACATION', 'SICK_LEAVE', 'PERSONAL', 'UNAVAILABLE', 'OTHER')",
            name=op.f("ck_schedule_exceptions_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["staff_id"],
            ["staff_profiles.id"],
            name=op.f("fk_schedule_exceptions_staff_id_staff_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schedule_exceptions")),
    )
    op.create_index(
        "ix_schedule_exceptions_staff_id_starts_at",
        "schedule_exceptions",
        ["staff_id", "starts_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_schedule_exceptions_staff_id_starts_at",
        table_name="schedule_exceptions",
    )
    op.drop_table("schedule_exceptions")

    op.drop_index("ix_working_hours_staff_id_weekday", table_name="working_hours")
    op.drop_table("working_hours")

    op.drop_index(
        "ix_business_hours_business_id_weekday",
        table_name="business_hours",
    )
    op.drop_table("business_hours")

    op.drop_column("staff_profiles", "phone")
