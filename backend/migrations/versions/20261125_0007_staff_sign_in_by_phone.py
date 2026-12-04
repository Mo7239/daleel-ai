"""staff sign in by phone

Staff sign in with their mobile number and a password (the admin types the name and number and hands over a
generated temporary password). `staff.phone` is the login; `staff.email` stays, optional and unused for sign-in.
An account made before this has no number: an admin (or scripts/create_admin.py) gives it one.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-25 14:30:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('staff', sa.Column('phone', sa.String(length=20), nullable=True))
    op.create_unique_constraint('uq_staff_phone', 'staff', ['phone'])
    op.alter_column('staff', 'email', existing_type=sa.String(length=254), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE staff SET email = CONCAT(id, '@removed.invalid') WHERE email IS NULL")
    op.alter_column('staff', 'email', existing_type=sa.String(length=254), nullable=False)
    op.drop_constraint('uq_staff_phone', 'staff', type_='unique')
    op.drop_column('staff', 'phone')
