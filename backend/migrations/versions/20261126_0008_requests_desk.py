"""requests desk

The team dashboard's requests (batch S1): a rep claims a request, closes it with an outcome and a reply the
customer sees ("طلباتي"), and the team keeps internal notes on it.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-26 00:30:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OUTCOME = sa.Enum('agreed', 'follow_up', 'not_interested', 'unreachable', name='ticketoutcome', native_enum=False,
                  length=40)


def upgrade() -> None:
    op.add_column('handoff_ticket', sa.Column('claimed_at', daleel.db.types.UTCDateTime(), nullable=True))
    op.add_column('handoff_ticket', sa.Column('outcome', OUTCOME, nullable=True))
    op.add_column('handoff_ticket', sa.Column('reply_ar', sa.Text(), nullable=True))
    op.add_column('handoff_ticket', sa.Column('resolved_by_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_handoff_ticket_resolved_by_id_staff', 'handoff_ticket', 'staff', ['resolved_by_id'],
                          ['id'], ondelete='SET NULL')
    op.create_table(
        'ticket_note',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('ticket_id', sa.Uuid(), nullable=False),
        sa.Column('staff_id', sa.Uuid(), nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['ticket_id'], ['handoff_ticket.id'], name='fk_ticket_note_ticket_id_handoff_ticket',
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['staff_id'], ['staff.id'], name='fk_ticket_note_staff_id_staff', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name='pk_ticket_note'),
    )
    op.create_index('ix_ticket_note_ticket_id', 'ticket_note', ['ticket_id'])


def downgrade() -> None:
    op.drop_table('ticket_note')                    # its index goes with it
    op.drop_constraint('fk_handoff_ticket_resolved_by_id_staff', 'handoff_ticket', type_='foreignkey')
    op.drop_column('handoff_ticket', 'resolved_by_id')
    op.drop_column('handoff_ticket', 'reply_ar')
    op.drop_column('handoff_ticket', 'outcome')
    op.drop_column('handoff_ticket', 'claimed_at')
