"""booking, tax settings and payments

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01 19:42:49.111623
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table(
        "booking_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("booked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invoice_numbers", sa.Text(), nullable=False),
        sa.Column("cost_ids", sa.Text(), nullable=False),
        sa.Column("obligations", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_revisions")),
        sa.UniqueConstraint("year", "month", "number", name="uq_revision"),
    )
    with op.batch_alter_table("booking_revisions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_booking_revisions_year"), ["year"], unique=False)

    op.create_table(
        "deduction_rules",
        sa.Column("seller_nip", sa.String(length=20), nullable=False),
        sa.Column("percent", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=False),
        sa.PrimaryKeyConstraint("seller_nip", name=op.f("pk_deduction_rules")),
    )
    op.create_table(
        "month_states",
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("year", "month", name=op.f("pk_month_states")),
    )
    op.create_table(
        "obligation_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_obligation_payments")),
        sa.UniqueConstraint("year", "month", "kind", name="uq_payment"),
    )
    op.create_table(
        "payee_accounts",
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("account", sa.String(length=60), nullable=False),
        sa.PrimaryKeyConstraint("kind", name=op.f("pk_payee_accounts")),
    )
    op.create_table(
        "tax_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("income_tax_rate", sa.String(length=10), nullable=False),
        sa.Column("default_vat_deduction_percent", sa.String(length=10), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_settings")),
    )
    op.create_table(
        "zus_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("effective_year", sa.Integer(), nullable=False),
        sa.Column("effective_month", sa.Integer(), nullable=False),
        sa.Column("social", sa.String(length=20), nullable=False),
        sa.Column("health", sa.String(length=20), nullable=False),
        sa.Column("labor_fund", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_zus_entries")),
        sa.UniqueConstraint("effective_year", "effective_month", name="uq_zus_from"),
    )
    with op.batch_alter_table("cost_invoices", schema=None) as batch_op:
        batch_op.add_column(sa.Column("vat_deduction_percent", sa.String(length=10), nullable=True))


def downgrade() -> None:

    with op.batch_alter_table("cost_invoices", schema=None) as batch_op:
        batch_op.drop_column("vat_deduction_percent")

    op.drop_table("zus_entries")
    op.drop_table("tax_settings")
    op.drop_table("payee_accounts")
    op.drop_table("obligation_payments")
    op.drop_table("month_states")
    op.drop_table("deduction_rules")
    with op.batch_alter_table("booking_revisions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_booking_revisions_year"))

    op.drop_table("booking_revisions")
