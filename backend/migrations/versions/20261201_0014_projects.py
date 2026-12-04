"""projects

More than one project (batch P1): each project offers ONE market (تمليك / إيجار / أراضي), sits in one of Egypt's 27
governorates, and new projects give their listings codes from a short prefix (RH-001). The project that already exists
becomes تمليك in القاهرة (New Cairo), keeps its unit codes (A-019) and works exactly as before.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-01 19:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = '0014'
down_revision: str | None = '0013'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GOVERNORATES = ('cairo', 'giza', 'alexandria', 'qalyubia', 'dakahlia', 'sharqia', 'gharbia', 'monufia',
                'kafr_el_sheikh', 'beheira', 'damietta', 'port_said', 'ismailia', 'suez', 'fayoum', 'beni_suef',
                'minya', 'assiut', 'sohag', 'qena', 'luxor', 'aswan', 'red_sea', 'new_valley', 'matrouh',
                'north_sinai', 'south_sinai')


def upgrade() -> None:
    op.add_column('project', sa.Column('market', sa.Enum('sale', 'rent', 'land', name='market', native_enum=False,
                                                         length=40), nullable=False, server_default='sale'))
    op.add_column('project', sa.Column('governorate', sa.Enum(*GOVERNORATES, name='governorate', native_enum=False,
                                                              length=40), nullable=True))
    op.execute("UPDATE project SET governorate = 'cairo'")          # the existing project is in New Cairo
    op.alter_column('project', 'governorate', existing_type=sa.String(length=40), nullable=False)
    op.add_column('project', sa.Column('listing_prefix', sa.String(length=3), nullable=True))
    op.alter_column('project', 'total_area_feddan', existing_type=mysql.DECIMAL(precision=8, scale=2), nullable=True)
    op.create_index(op.f('ix_project_market'), 'project', ['market'], unique=False)
    op.create_unique_constraint(op.f('uq_project_listing_prefix'), 'project', ['listing_prefix'])
    op.create_unique_constraint(op.f('uq_project_name_ar'), 'project', ['name_ar'])


def downgrade() -> None:
    op.drop_constraint(op.f('uq_project_name_ar'), 'project', type_='unique')
    op.drop_constraint(op.f('uq_project_listing_prefix'), 'project', type_='unique')
    op.drop_index(op.f('ix_project_market'), table_name='project')
    op.execute("UPDATE project SET total_area_feddan = 0 WHERE total_area_feddan IS NULL")
    op.alter_column('project', 'total_area_feddan', existing_type=mysql.DECIMAL(precision=8, scale=2), nullable=False)
    op.drop_column('project', 'listing_prefix')
    op.drop_column('project', 'governorate')
    op.drop_column('project', 'market')
