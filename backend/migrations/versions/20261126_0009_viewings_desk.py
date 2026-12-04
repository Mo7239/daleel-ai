"""viewings desk

The team dashboard's viewings (batch S2): a slot the team closed takes no new bookings, a viewing cancelled by
the team keeps why (internal) and who, and attended / no-show keeps who recorded it and when.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-26 01:40:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASON = sa.Enum('no_staff', 'unit_gone', 'customer_asked', 'duplicate', 'other', name='staffcancelreason',
                 native_enum=False, length=40)
STAFF_FKS = [('viewing_slot', 'closed_by_id'), ('booking', 'cancelled_by_id'), ('booking', 'marked_by_id')]


def upgrade() -> None:
    op.add_column('viewing_slot', sa.Column('closed_at', daleel.db.types.UTCDateTime(), nullable=True))
    op.add_column('viewing_slot', sa.Column('closed_by_id', sa.Uuid(), nullable=True))
    op.add_column('booking', sa.Column('cancel_reason', REASON, nullable=True))
    op.add_column('booking', sa.Column('cancelled_by_id', sa.Uuid(), nullable=True))
    op.add_column('booking', sa.Column('marked_at', daleel.db.types.UTCDateTime(), nullable=True))
    op.add_column('booking', sa.Column('marked_by_id', sa.Uuid(), nullable=True))
    for table, column in STAFF_FKS:
        op.create_foreign_key(f'fk_{table}_{column}_staff', table, 'staff', [column], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    for table, column in STAFF_FKS:
        op.drop_constraint(f'fk_{table}_{column}_staff', table, type_='foreignkey')
    for column in ('marked_by_id', 'marked_at', 'cancelled_by_id', 'cancel_reason'):
        op.drop_column('booking', column)
    op.drop_column('viewing_slot', 'closed_by_id')
    op.drop_column('viewing_slot', 'closed_at')
