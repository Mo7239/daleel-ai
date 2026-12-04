"""events for recommendations

The recommender's input (batch R1): where an event happened (`surface`: "home:for_you", "units", "similar", "chat")
and its details (`context`: the card's position, the filters applied, the reason shown), an index for "most viewed
this week", and `customer.is_synthetic` for the simulated customers (scripts/simulate_customers.py).
The new event kinds (impression, click, filter) need no change: kinds are stored as text.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-25 05:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('interaction_event', sa.Column('surface', sa.String(length=40), nullable=True))
    op.add_column('interaction_event', sa.Column('context', sa.JSON(), nullable=True))
    op.create_index('ix_event_kind_time', 'interaction_event', ['kind', 'occurred_at'], unique=False)
    op.add_column('customer', sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.execute("DELETE FROM customer WHERE is_synthetic")
    op.drop_column('customer', 'is_synthetic')
    op.drop_index('ix_event_kind_time', table_name='interaction_event')
    op.execute("DELETE FROM interaction_event WHERE kind IN ('impression', 'click', 'filter')")
    op.drop_column('interaction_event', 'context')
    op.drop_column('interaction_event', 'surface')
