"""create services, staff_profiles, staff_services, and bookings

Revision ID: 20261201_0004
Revises: 20261130_0003
Create Date: 2026-12-01

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261201_0004"
down_revision: str | None = "20261130_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "services",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "buffer_minutes",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("price_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="ACTIVE",
            nullable=False,
        ),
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
            "duration_minutes > 0",
            name=op.f("ck_services_duration_positive"),
        ),
        sa.CheckConstraint(
            "buffer_minutes >= 0",
            name=op.f("ck_services_buffer_non_negative"),
        ),
        sa.CheckConstraint(
            "price_amount >= 0",
            name=op.f("ck_services_price_non_negative"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name=op.f("ck_services_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name=op.f("fk_services_business_id_businesses"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_services")),
    )
    op.create_index(op.f("ix_services_business_id"), "services", ["business_id"], unique=False)
    op.create_index(
        "ix_services_business_id_status",
        "services",
        ["business_id", "status"],
        unique=False,
    )

    op.create_table(
        "staff_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="ACTIVE",
            nullable=False,
        ),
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
            "status IN ('ACTIVE', 'INACTIVE')",
            name=op.f("ck_staff_profiles_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name=op.f("fk_staff_profiles_business_id_businesses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_staff_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_profiles")),
        sa.UniqueConstraint(
            "business_id",
            "user_id",
            name=op.f("uq_staff_profiles_business_id_user_id"),
        ),
    )
    op.create_index(
        op.f("ix_staff_profiles_business_id"),
        "staff_profiles",
        ["business_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_staff_profiles_user_id"),
        "staff_profiles",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "staff_services",
        sa.Column("staff_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_staff_services_service_id_services"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["staff_id"],
            ["staff_profiles.id"],
            name=op.f("fk_staff_services_staff_id_staff_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("staff_id", "service_id", name=op.f("pk_staff_services")),
    )
    op.create_index(
        op.f("ix_staff_services_service_id"),
        "staff_services",
        ["service_id"],
        unique=False,
    )

    op.create_table(
        "bookings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("staff_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="CONFIRMED",
            nullable=False,
        ),
        sa.Column(
            "service_name_snapshot",
            sa.String(length=160),
            server_default="",
            nullable=False,
        ),
        sa.Column(
            "service_duration_snapshot",
            sa.Integer(),
            server_default="30",
            nullable=False,
        ),
        sa.Column(
            "price_amount_snapshot",
            sa.Numeric(precision=10, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "currency_snapshot",
            sa.String(length=3),
            server_default="TND",
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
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
            name=op.f("ck_bookings_ends_after_starts"),
        ),
        sa.CheckConstraint(
            "status IN ('CONFIRMED', 'CANCELLED', 'COMPLETED', 'NO_SHOW')",
            name=op.f("ck_bookings_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name=op.f("fk_bookings_business_id_businesses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["users.id"],
            name=op.f("fk_bookings_customer_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_bookings_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["staff_id"],
            ["staff_profiles.id"],
            name=op.f("fk_bookings_staff_id_staff_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bookings")),
    )
    op.create_index(
        "ix_bookings_business_id_starts_at",
        "bookings",
        ["business_id", "starts_at"],
        unique=False,
    )
    op.create_index(
        "ix_bookings_customer_id_starts_at",
        "bookings",
        ["customer_id", "starts_at"],
        unique=False,
    )
    op.create_index(
        "ix_bookings_staff_id_starts_at",
        "bookings",
        ["staff_id", "starts_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_bookings_staff_id_starts_at", table_name="bookings")
    op.drop_index("ix_bookings_customer_id_starts_at", table_name="bookings")
    op.drop_index("ix_bookings_business_id_starts_at", table_name="bookings")
    op.drop_table("bookings")

    op.drop_index(op.f("ix_staff_services_service_id"), table_name="staff_services")
    op.drop_table("staff_services")

    op.drop_index(op.f("ix_staff_profiles_user_id"), table_name="staff_profiles")
    op.drop_index(op.f("ix_staff_profiles_business_id"), table_name="staff_profiles")
    op.drop_table("staff_profiles")

    op.drop_index("ix_services_business_id_status", table_name="services")
    op.drop_index(op.f("ix_services_business_id"), table_name="services")
    op.drop_table("services")
