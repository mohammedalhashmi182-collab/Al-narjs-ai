"""Additive orchestration tables. Does not alter any existing table.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid():
    return sa.Uuid()


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "market_opportunities" not in tables:
        op.create_table(
            "market_opportunities",
            sa.Column("id", _uuid(), primary_key=True),
            sa.Column("dedupe_key", sa.String(160), nullable=False),
            sa.Column("source", sa.String(40), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column("url", sa.String(500), nullable=True),
            sa.Column("state", sa.String(20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("dedupe_key", name="uq_market_opportunities_dedupe_key"),
        )
    if "pipeline_events" not in tables:
        op.create_table(
            "pipeline_events",
            sa.Column("id", _uuid(), primary_key=True),
            sa.Column("opportunity_id", _uuid(), nullable=False),
            sa.Column("from_state", sa.String(20), nullable=True),
            sa.Column("to_state", sa.String(20), nullable=False),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.ForeignKeyConstraint(
                ["opportunity_id"], ["market_opportunities.id"], ondelete="CASCADE"
            ),
        )
        op.create_index("ix_pipeline_events_opportunity_id", "pipeline_events", ["opportunity_id"])
    if "suppression_entries" not in tables:
        op.create_table(
            "suppression_entries",
            sa.Column("id", _uuid(), primary_key=True),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("kind", "fingerprint", name="uq_suppression_kind_fingerprint"),
        )


def downgrade() -> None:
    op.drop_table("suppression_entries")
    op.drop_table("pipeline_events")
    op.drop_table("market_opportunities")
