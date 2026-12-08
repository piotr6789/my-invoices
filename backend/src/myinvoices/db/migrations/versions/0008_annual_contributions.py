"""contributions paid in a calendar year (for the annual settlement)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "annual_contributions",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("social", sa.String(length=20), nullable=False),
        sa.Column("health", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_annual_contributions")),
    )


def downgrade() -> None:
    op.drop_table("annual_contributions")
