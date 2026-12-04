"""rental terms

Flats for rent (batch R1): a flat in a rent project is an ordinary unit (its code, building, facts, photos, video,
viewings) plus one row here — the deposit (an amount set per flat), the shortest contract and the furnishing. Its
monthly rent is its price (the same approval cycle), and its delivery date is the day it can be moved into.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02 10:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0015'
down_revision: str | None = '0014'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'rental_terms',
        sa.Column('unit_id', sa.Uuid(), nullable=False),
        sa.Column('deposit_egp', sa.Integer(), nullable=False),
        sa.Column('min_months', sa.Integer(), nullable=False),
        sa.Column('furnishing', sa.Enum('unfurnished', 'semi_furnished', 'furnished', name='furnishing',
                                        native_enum=False, length=40), nullable=False),
        sa.CheckConstraint('deposit_egp >= 0', name=op.f('ck_rental_terms_deposit_non_negative')),
        sa.CheckConstraint('min_months BETWEEN 1 AND 60', name=op.f('ck_rental_terms_min_months_range')),
        sa.ForeignKeyConstraint(['unit_id'], ['unit.id'], name=op.f('fk_rental_terms_unit_id_unit'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('unit_id', name=op.f('pk_rental_terms')),
    )


def downgrade() -> None:
    op.drop_table('rental_terms')
