"""add public business listing index

Revision ID: 20261204_0008
Revises: 20261204_0007
Create Date: 2026-12-04

"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261204_0008"
down_revision: str | None = "20261204_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        op.f("ix_businesses_status_name"),
        "businesses",
        ["status", "name"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_businesses_status_name"), table_name="businesses")
