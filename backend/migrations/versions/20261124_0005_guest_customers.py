"""guest customers

A visitor may send ONE chat message before signing up. They become a guest customer: `is_guest` true, no contact
(the "has a phone or an email" rule now exempts guests), and the sha256 of their browser cookie in
`guest_key_hash` (unique). Signing up moves the guest's conversation to the real account and deletes the guest.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-24 21:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('customer', sa.Column('is_guest', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('customer', sa.Column('guest_key_hash', sa.String(length=64), nullable=True))
    op.create_unique_constraint(op.f('uq_customer_guest_key_hash'), 'customer', ['guest_key_hash'])
    op.drop_constraint(op.f('ck_customer_has_contact'), 'customer', type_='check')
    op.create_check_constraint(op.f('ck_customer_has_contact'), 'customer',
                               'is_guest OR phone_e164 IS NOT NULL OR email IS NOT NULL')


def downgrade() -> None:
    op.execute("DELETE FROM customer WHERE is_guest")
    op.drop_constraint(op.f('ck_customer_has_contact'), 'customer', type_='check')
    op.create_check_constraint(op.f('ck_customer_has_contact'), 'customer',
                               'phone_e164 IS NOT NULL OR email IS NOT NULL')
    op.drop_constraint(op.f('uq_customer_guest_key_hash'), 'customer', type_='unique')
    op.drop_column('customer', 'guest_key_hash')
    op.drop_column('customer', 'is_guest')
