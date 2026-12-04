"""support

الدعم الفني (batch S1): a plain chat between a customer and the team. One thread per customer (shared by the whole
team: nobody claims it), its messages in order.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-01 00:40:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0013'
down_revision: str | None = '0012'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'support_thread',
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.Enum('open', 'closed', name='supportstatus', native_enum=False, length=40),
                  nullable=False),
        sa.Column('last_from', sa.Enum('customer', 'staff', name='supportauthor', native_enum=False, length=40),
                  nullable=True),
        sa.Column('last_message_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('waiting_since', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('last_staff_id', sa.Uuid(), nullable=True),
        sa.Column('team_seen_id', sa.BigInteger(), nullable=True),
        sa.Column('customer_seen_id', sa.BigInteger(), nullable=True),
        sa.Column('customer_read_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('closed_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('closed_by_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['closed_by_id'], ['staff.id'], name='fk_support_thread_closed_by_id_staff',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['customer_id'], ['customer.id'], name='fk_support_thread_customer_id_customer',
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['last_staff_id'], ['staff.id'], name='fk_support_thread_last_staff_id_staff',
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name='pk_support_thread'),
        sa.UniqueConstraint('customer_id', name='uq_support_thread_customer_id'),
    )
    op.create_index('ix_support_thread_inbox', 'support_thread', ['status', 'last_from', 'waiting_since'])
    op.create_table(
        'support_message',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('thread_id', sa.Uuid(), nullable=False),
        sa.Column('author', sa.Enum('customer', 'staff', name='supportauthor', native_enum=False, length=40),
                  nullable=False),
        sa.Column('staff_id', sa.Uuid(), nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['staff_id'], ['staff.id'], name='fk_support_message_staff_id_staff',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['thread_id'], ['support_thread.id'],
                                name='fk_support_message_thread_id_support_thread', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name='pk_support_message'),
    )
    op.create_index('ix_support_message_thread', 'support_message', ['thread_id', 'id'])


def downgrade() -> None:
    op.drop_table('support_message')                # its indexes go with it
    op.drop_table('support_thread')
