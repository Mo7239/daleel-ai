"""accounts and sessions

Customers: contacts become optional (at least one), verified dates, unique-only-when-verified contacts,
notification channel, login lockout, marketing consent off by default.
Staff: two roles (owner → admin, the rest → staff), temporary passwords, disable/delete dates.
New: auth_session + auth_refresh_token.

Existing customers predate verification (all demo data): their email counts as verified at creation, so they
can still log in.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-21 03:40:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UTC = daleel.db.types.UTCDateTime


def upgrade() -> None:
    # ---------------------------------------------------------------- customer
    op.drop_constraint('uq_customer_email', 'customer', type_='unique')
    op.drop_constraint('uq_customer_phone_e164', 'customer', type_='unique')
    op.alter_column('customer', 'phone_e164', existing_type=sa.String(length=20), nullable=True)
    op.alter_column('customer', 'email', existing_type=sa.String(length=254), nullable=True)
    op.create_index(op.f('ix_customer_phone_e164'), 'customer', ['phone_e164'], unique=False)
    op.create_index(op.f('ix_customer_email'), 'customer', ['email'], unique=False)

    op.add_column('customer', sa.Column('phone_verified_at', UTC(), nullable=True))
    op.add_column('customer', sa.Column('email_verified_at', UTC(), nullable=True))
    op.execute("UPDATE customer SET email_verified_at = created_at")        # see the module docstring

    op.add_column('customer', sa.Column(
        'verified_phone', sa.String(length=20),
        sa.Computed('if(phone_verified_at is null, null, phone_e164)', persisted=True), nullable=True))
    op.add_column('customer', sa.Column(
        'verified_email', sa.String(length=254),
        sa.Computed('if(email_verified_at is null, null, email)', persisted=True), nullable=True))
    op.create_unique_constraint(op.f('uq_customer_verified_phone'), 'customer', ['verified_phone'])
    op.create_unique_constraint(op.f('uq_customer_verified_email'), 'customer', ['verified_email'])

    # NOT NULL columns on a table with rows: a server default fills them, then it is dropped (the app sets them)
    op.add_column('customer', sa.Column(
        'notify_channel', sa.Enum('email', 'sms', 'whatsapp', name='notifychannel', native_enum=False, length=40),
        server_default='email', nullable=False))
    op.add_column('customer', sa.Column('failed_login_count', sa.Integer(), server_default='0', nullable=False))
    op.alter_column('customer', 'notify_channel', server_default=None, existing_type=sa.String(length=40),
                    existing_nullable=False)
    op.alter_column('customer', 'failed_login_count', server_default=None, existing_type=sa.Integer(),
                    existing_nullable=False)
    op.add_column('customer', sa.Column('locked_until', UTC(), nullable=True))
    op.add_column('customer', sa.Column('last_login_at', UTC(), nullable=True))

    op.create_check_constraint(op.f('ck_customer_has_contact'), 'customer',
                               'phone_e164 IS NOT NULL OR email IS NOT NULL')
    op.create_check_constraint(op.f('ck_customer_verified_phone_exists'), 'customer',
                               'phone_verified_at IS NULL OR phone_e164 IS NOT NULL')
    op.create_check_constraint(op.f('ck_customer_verified_email_exists'), 'customer',
                               'email_verified_at IS NULL OR email IS NOT NULL')

    # ---------------------------------------------------------------- staff
    op.execute("UPDATE staff SET role = CASE WHEN role = 'owner' THEN 'admin' ELSE 'staff' END")
    op.add_column('staff', sa.Column('must_change_password', sa.Boolean(), server_default=sa.false(),
                                     nullable=False))
    op.alter_column('staff', 'must_change_password', server_default=None, existing_type=sa.Boolean(),
                    existing_nullable=False)
    op.add_column('staff', sa.Column('created_by_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_staff_created_by_id_staff'), 'staff', 'staff', ['created_by_id'], ['id'],
                          ondelete='SET NULL')
    op.add_column('staff', sa.Column('disabled_at', UTC(), nullable=True))
    op.add_column('staff', sa.Column('deleted_at', UTC(), nullable=True))
    op.execute("UPDATE staff SET disabled_at = utc_timestamp() WHERE is_active = 0")
    op.drop_column('staff', 'is_active')

    # ---------------------------------------------------------------- sessions
    op.create_table('auth_session',
    sa.Column('subject_type', sa.Enum('customer', 'staff', name='sessionsubject', native_enum=False, length=40),
              nullable=False),
    sa.Column('subject_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', UTC(), nullable=False),
    sa.Column('last_used_at', UTC(), nullable=False),
    sa.Column('expires_at', UTC(), nullable=False),
    sa.Column('max_expires_at', UTC(), nullable=False),
    sa.Column('revoked_at', UTC(), nullable=True),
    sa.Column('revoke_reason', sa.Enum('logout', 'logout_all', 'password_changed', 'token_reuse', 'disabled',
                                       name='revokereason', native_enum=False, length=40), nullable=True),
    sa.Column('user_agent', sa.String(length=255), nullable=True),
    sa.Column('ip', sa.String(length=45), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_session'))
    )
    op.create_index('ix_auth_session_subject', 'auth_session', ['subject_type', 'subject_id'], unique=False)
    op.create_table('auth_refresh_token',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('issued_at', UTC(), nullable=False),
    sa.Column('used_at', UTC(), nullable=True),
    sa.ForeignKeyConstraint(['session_id'], ['auth_session.id'],
                            name=op.f('fk_auth_refresh_token_session_id_auth_session'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash', name=op.f('pk_auth_refresh_token'))
    )
    op.create_index(op.f('ix_auth_refresh_token_session_id'), 'auth_refresh_token', ['session_id'], unique=False)


def downgrade() -> None:
    """Only valid while every customer still has BOTH a phone and an email (the old schema required them)."""
    op.drop_table('auth_refresh_token')                 # its indexes go with it
    op.drop_table('auth_session')

    op.add_column('staff', sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.alter_column('staff', 'is_active', server_default=None, existing_type=sa.Boolean(), existing_nullable=False)
    op.execute("UPDATE staff SET is_active = 0 WHERE disabled_at IS NOT NULL OR deleted_at IS NOT NULL")
    op.drop_column('staff', 'deleted_at')
    op.drop_column('staff', 'disabled_at')
    op.drop_constraint(op.f('fk_staff_created_by_id_staff'), 'staff', type_='foreignkey')
    op.drop_column('staff', 'created_by_id')
    op.drop_column('staff', 'must_change_password')
    op.execute("UPDATE staff SET role = CASE WHEN role = 'admin' THEN 'owner' ELSE 'sales_rep' END")

    op.drop_constraint(op.f('ck_customer_verified_email_exists'), 'customer', type_='check')
    op.drop_constraint(op.f('ck_customer_verified_phone_exists'), 'customer', type_='check')
    op.drop_constraint(op.f('ck_customer_has_contact'), 'customer', type_='check')
    op.drop_column('customer', 'last_login_at')
    op.drop_column('customer', 'locked_until')
    op.drop_column('customer', 'failed_login_count')
    op.drop_column('customer', 'notify_channel')
    op.drop_constraint(op.f('uq_customer_verified_email'), 'customer', type_='unique')
    op.drop_constraint(op.f('uq_customer_verified_phone'), 'customer', type_='unique')
    op.drop_column('customer', 'verified_email')
    op.drop_column('customer', 'verified_phone')
    op.drop_column('customer', 'email_verified_at')
    op.drop_column('customer', 'phone_verified_at')
    op.drop_index(op.f('ix_customer_email'), table_name='customer')
    op.drop_index(op.f('ix_customer_phone_e164'), table_name='customer')
    op.alter_column('customer', 'email', existing_type=sa.String(length=254), nullable=False)
    op.alter_column('customer', 'phone_e164', existing_type=sa.String(length=20), nullable=False)
    op.create_unique_constraint(op.f('uq_customer_phone_e164'), 'customer', ['phone_e164'])
    op.create_unique_constraint(op.f('uq_customer_email'), 'customer', ['email'])