"""contribution payments (ZUS actually paid)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contribution_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("social", sa.String(length=20), nullable=False),
        sa.Column("health", sa.String(length=20), nullable=False),
        sa.Column("labor_fund", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contribution_payments")),
    )
    op.create_index(
        op.f("ix_contribution_payments_paid_on"), "contribution_payments", ["paid_on"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_contribution_payments_paid_on"), table_name="contribution_payments")
    op.drop_table("contribution_payments")
