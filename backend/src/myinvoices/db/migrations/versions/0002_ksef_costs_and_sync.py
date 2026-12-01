"""ksef submission state, cost invoices and sync

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01 16:44:50.544339
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table(
        "cost_invoices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ksef_number", sa.String(length=36), nullable=False),
        sa.Column("seller_name", sa.String(length=300), nullable=False),
        sa.Column("seller_nip", sa.String(length=20), nullable=False),
        sa.Column("number", sa.String(length=100), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("acquired_on", sa.Date(), nullable=False),
        sa.Column("net", sa.String(length=40), nullable=False),
        sa.Column("vat", sa.String(length=40), nullable=False),
        sa.Column("invoice_type", sa.String(length=20), nullable=False),
        sa.Column("groups", sa.Text(), nullable=False),
        sa.Column("xml", sa.LargeBinary(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("included_in_revision", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cost_invoices")),
        sa.UniqueConstraint("ksef_number", name=op.f("uq_cost_invoices_ksef_number")),
    )
    with op.batch_alter_table("cost_invoices", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_cost_invoices_acquired_on"), ["acquired_on"], unique=False
        )

    op.create_table(
        "ksef_sync_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("trigger", sa.String(length=10), nullable=False),
        sa.Column("fetched", sa.Integer(), nullable=False),
        sa.Column("new", sa.Integer(), nullable=False),
        sa.Column("problems", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ksef_sync_runs")),
    )
    op.create_table(
        "ksef_sync_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("high_water_mark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ksef_sync_state")),
    )
    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("ksef_state", sa.String(length=10), server_default="none", nullable=False)
        )
        batch_op.add_column(sa.Column("ksef_reference", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("ksef_error", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("ksef_sent_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("ksef_xml", sa.LargeBinary(), nullable=True))


def downgrade() -> None:

    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.drop_column("ksef_xml")
        batch_op.drop_column("ksef_sent_at")
        batch_op.drop_column("ksef_error")
        batch_op.drop_column("ksef_reference")
        batch_op.drop_column("ksef_state")

    op.drop_table("ksef_sync_state")
    op.drop_table("ksef_sync_runs")
    with op.batch_alter_table("cost_invoices", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_cost_invoices_acquired_on"))

    op.drop_table("cost_invoices")
