"""offers

"العروض" (batch S6): an offer (some units, a kind with its fixed email, maybe a discount until a day, who it goes
to), its units (a price change may give one its own discount or take it out), and its recipients (what happened
to each, and the token behind their click and unsubscribe links). A price change remembers what it does to a
unit's live offer.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-28 22:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0012'
down_revision: str | None = '0011'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, length=40)


def upgrade() -> None:
    op.create_table(
        'offer',
        sa.Column('code', sa.String(length=12), nullable=False),
        sa.Column('kind', _enum('offerkind', 'discount', 'new_units', 'price_drop', 'payment_plan'), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('plan_code', sa.String(length=40), nullable=True),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('audience', _enum('offeraudience', 'all', 'favorites', 'matching'), nullable=False),
        sa.Column('status', _enum('offerstatus', 'pending', 'live', 'rejected', 'cancelled', 'stopped'),
                  nullable=False),
        sa.Column('requested_by_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.Column('decided_by_id', sa.Uuid(), nullable=True),
        sa.Column('decided_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('decision_note', sa.String(length=300), nullable=True),
        sa.Column('self_approved', sa.Boolean(), nullable=False),
        sa.Column('stopped_by_id', sa.Uuid(), nullable=True),
        sa.Column('stopped_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.CheckConstraint('discount_pct IS NULL OR (discount_pct > 0 AND discount_pct < 100)',
                           name=op.f('ck_offer_discount_range')),
        sa.CheckConstraint('ends_on IS NULL OR ends_on >= starts_on', name=op.f('ck_offer_offer_dates')),
        sa.ForeignKeyConstraint(['requested_by_id'], ['staff.id'], name='fk_offer_requested_by_id_staff',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['decided_by_id'], ['staff.id'], name='fk_offer_decided_by_id_staff',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['stopped_by_id'], ['staff.id'], name='fk_offer_stopped_by_id_staff',
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name='pk_offer'),
        sa.UniqueConstraint('code', name='uq_offer_code'),
    )
    op.create_index('ix_offer_status', 'offer', ['status'], unique=False)
    op.create_table(
        'offer_unit',
        sa.Column('offer_id', sa.Uuid(), nullable=False),
        sa.Column('unit_id', sa.Uuid(), nullable=False),
        sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('offer_price_egp', sa.BigInteger(), nullable=True),
        sa.Column('removed_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(['offer_id'], ['offer.id'], name='fk_offer_unit_offer_id_offer', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['unit_id'], ['unit.id'], name='fk_offer_unit_unit_id_unit', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('offer_id', 'unit_id', name='pk_offer_unit'),
    )
    op.create_table(
        'offer_recipient',
        sa.Column('offer_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('channel', _enum('notifychannel', 'email', 'sms', 'whatsapp'), nullable=False),
        sa.Column('status', _enum('offerdelivery', 'queued', 'sent', 'waiting_channel', 'failed', 'removed',
                                  'no_consent'), nullable=False),
        sa.Column('token', sa.String(length=32), nullable=False),
        sa.Column('sent_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('clicked_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(['offer_id'], ['offer.id'], name='fk_offer_recipient_offer_id_offer',
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['customer_id'], ['customer.id'], name='fk_offer_recipient_customer_id_customer',
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('offer_id', 'customer_id', name='pk_offer_recipient'),
        sa.UniqueConstraint('token', name='uq_offer_recipient_token'),
    )
    op.create_index('ix_offer_recipient_customer', 'offer_recipient', ['customer_id', 'sent_at'], unique=False)
    op.add_column('price_request_line', sa.Column('offer_action', _enum('offeraction', 'keep', 'drop', 'replace'),
                                                  nullable=True))
    op.add_column('price_request_line', sa.Column('offer_pct', sa.Numeric(precision=5, scale=2), nullable=True))
    op.add_column('price_request_line', sa.Column('offer_price_egp', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column('price_request_line', 'offer_price_egp')
    op.drop_column('price_request_line', 'offer_pct')
    op.drop_column('price_request_line', 'offer_action')
    op.drop_table('offer_recipient')                 # its indexes go with it (one backs a foreign key)
    op.drop_table('offer_unit')
    op.drop_table('offer')
