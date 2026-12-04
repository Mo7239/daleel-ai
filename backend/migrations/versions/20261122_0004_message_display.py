"""message display

What the chat screen shows with an assistant reply, saved with it: the unit cards (a snapshot of each unit's
price and details at the moment of the reply, so an old message never changes when a price list does), the quick
replies, and whether it asked to confirm an action. NULL for customer messages and for replies before this.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-22 01:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('message', sa.Column('display', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('message', 'display')
