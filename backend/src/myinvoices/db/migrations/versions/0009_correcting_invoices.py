"""correcting invoices: their own numbers, the corrected invoice and the lines before

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NUMBER = ["number_year", "number_month", "number_seq"]


def upgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.add_column(sa.Column("number_kind", sa.String(3), nullable=False, server_default=""))
        batch.add_column(sa.Column("corrects_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("correction_reason", sa.String(300), nullable=True))
        batch.add_column(sa.Column("correction_year", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("correction_month", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_invoices_corrects_id_invoices", "invoices", ["corrects_id"], ["id"]
        )
        batch.drop_constraint("uq_invoices_number", type_="unique")
        batch.create_unique_constraint("uq_invoices_number", [*_NUMBER, "number_kind"])
    op.add_column(
        "invoice_lines", sa.Column("before", sa.Boolean(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    with op.batch_alter_table("invoice_lines") as batch:
        batch.drop_column("before")
    with op.batch_alter_table("invoices") as batch:
        batch.drop_constraint("uq_invoices_number", type_="unique")
        batch.create_unique_constraint("uq_invoices_number", _NUMBER)
        batch.drop_constraint("fk_invoices_corrects_id_invoices", type_="foreignkey")
        for column in (
            "correction_month",
            "correction_year",
            "correction_reason",
            "corrects_id",
            "number_kind",
        ):
            batch.drop_column(column)
