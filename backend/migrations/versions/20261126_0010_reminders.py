"""reminders

A team member's own reminders (batch S3): a time, a short note, usually a customer; postponed as often as needed
(each move kept in `history`).

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-26 02:30:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0010'
down_revision: str | None = '0009'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'reminder',
        sa.Column('staff_id', sa.Uuid(), nullable=False),
        sa.Column('lead_id', sa.Uuid(), nullable=True),
        sa.Column('due_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.Column('note', sa.String(length=300), nullable=False),
        sa.Column('status', sa.Enum('open', 'done', 'cancelled', name='reminderstatus', native_enum=False,
                                    length=40), nullable=False),
        sa.Column('postponed', sa.Integer(), nullable=False),
        sa.Column('history', sa.JSON(), nullable=True),
        sa.Column('done_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['lead_id'], ['lead.id'], name='fk_reminder_lead_id_lead', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['staff_id'], ['staff.id'], name='fk_reminder_staff_id_staff', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name='pk_reminder'),
    )
    op.create_index('ix_reminder_staff_due', 'reminder', ['staff_id', 'status', 'due_at'])
    op.create_index('ix_reminder_lead_due', 'reminder', ['lead_id', 'status', 'due_at'])


def downgrade() -> None:
    op.drop_table('reminder')                       # its indexes go with it
