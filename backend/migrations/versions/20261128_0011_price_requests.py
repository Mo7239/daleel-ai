"""price requests

Prices from the team dashboard (batch S5): a price change is prepared, approved by an admin (or reviewed and
published by the admin who prepared it) and becomes a new price list version. Each unit's price gets its own
validity (`unit_price.valid_from` / `valid_until`, NULL = the list's), and a unit added from the dashboard is
listed only when its first price goes live (`unit.listed_at`; the units already there count as listed).

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-28 02:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0011'
down_revision: str | None = '0010'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('unit', sa.Column('listed_at', daleel.db.types.UTCDateTime(),
                                    server_default=sa.text('utc_timestamp()'), nullable=True))
    op.add_column('unit_price', sa.Column('valid_from', sa.Date(), nullable=True))
    op.add_column('unit_price', sa.Column('valid_until', sa.Date(), nullable=True))
    op.create_table(
        'price_request',
        sa.Column('code', sa.String(length=12), nullable=False),
        sa.Column('method', sa.Enum('percent', 'fixed', 'renew', 'new_unit', name='pricemethod', native_enum=False,
                                    length=40), nullable=False),
        sa.Column('percent', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('reason', sa.String(length=300), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('valid_until', sa.Date(), nullable=True),
        sa.Column('status', sa.Enum('pending', 'approved', 'rejected', 'cancelled', 'stale', name='pricerequeststatus',
                                    native_enum=False, length=40), nullable=False),
        sa.Column('requested_by_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), nullable=False),
        sa.Column('decided_by_id', sa.Uuid(), nullable=True),
        sa.Column('decided_at', daleel.db.types.UTCDateTime(), nullable=True),
        sa.Column('decision_note', sa.String(length=300), nullable=True),
        sa.Column('self_approved', sa.Boolean(), nullable=False),
        sa.Column('price_list_id', sa.Uuid(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.CheckConstraint('valid_until IS NULL OR valid_until >= starts_on',
                           name=op.f('ck_price_request_request_validity')),
        sa.ForeignKeyConstraint(['decided_by_id'], ['staff.id'], name='fk_price_request_decided_by_id_staff',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['price_list_id'], ['price_list.id'], name='fk_price_request_price_list_id_price_list',
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['requested_by_id'], ['staff.id'], name='fk_price_request_requested_by_id_staff',
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name='pk_price_request'),
        sa.UniqueConstraint('code', name='uq_price_request_code'),
    )
    op.create_index('ix_price_request_status', 'price_request', ['status'], unique=False)
    op.create_table(
        'price_request_line',
        sa.Column('request_id', sa.Uuid(), nullable=False),
        sa.Column('unit_id', sa.Uuid(), nullable=False),
        sa.Column('old_price_egp', sa.BigInteger(), nullable=True),
        sa.Column('new_price_egp', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['request_id'], ['price_request.id'],
                                name='fk_price_request_line_request_id_price_request', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['unit_id'], ['unit.id'], name='fk_price_request_line_unit_id_unit', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('request_id', 'unit_id', name='pk_price_request_line'),
    )


def downgrade() -> None:
    op.drop_table('price_request_line')
    op.drop_index('ix_price_request_status', table_name='price_request')
    op.drop_table('price_request')
    op.drop_column('unit_price', 'valid_until')
    op.drop_column('unit_price', 'valid_from')
    op.drop_column('unit', 'listed_at')
