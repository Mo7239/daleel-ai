"""land plots and a unit's own bathrooms

Lands (batch L1): a plot in a land project is an ordinary unit (its code, block, status, photos, video, price and
viewings) plus one row in land_plot — what it may be built for, the building ratio, the height, the frontage, the
street, the facades, the utilities and the papers. Its type is "قطعة أرض" (the flat-only columns hold fixed values
nobody is shown). A land project gets one phase, like a rent project, so its blocks are buildings.

Bathrooms: every unit gets its own count, copied from its type (the form asks for it from now on).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-04 10:00:00+00:00
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0016'
down_revision: str | None = '0015'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('unit', sa.Column('bathrooms', sa.Integer(), nullable=True))
    op.execute("UPDATE unit u JOIN unit_type t ON t.code = u.unit_type_code SET u.bathrooms = t.bathrooms")
    op.execute("INSERT INTO unit_type (code, name_ar, bedrooms, bathrooms) "
               "SELECT 'land_plot', 'قطعة أرض', 0, 0 FROM DUAL "
               "WHERE NOT EXISTS (SELECT 1 FROM unit_type WHERE code = 'land_plot')")
    op.create_table(
        'land_plot',
        sa.Column('unit_id', sa.Uuid(), nullable=False),
        sa.Column('land_use', sa.Enum('residential', 'commercial', 'administrative', 'mixed', name='landuse',
                                      native_enum=False, length=40), nullable=False),
        sa.Column('build_ratio_pct', sa.Integer(), nullable=False),
        sa.Column('floors_above_ground', sa.Integer(), nullable=False),
        sa.Column('frontage_m', sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column('street_width_m', sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column('facades', sa.Integer(), nullable=False),
        sa.Column('utilities', sa.Enum('full', 'partial', 'none', name='utilities', native_enum=False, length=40),
                  nullable=False),
        sa.Column('papers', sa.Enum('registered', 'preliminary', 'allocation', name='landpapers', native_enum=False,
                                    length=40), nullable=False),
        sa.CheckConstraint('build_ratio_pct BETWEEN 1 AND 100', name=op.f('ck_land_plot_build_ratio_range')),
        sa.CheckConstraint('floors_above_ground BETWEEN 0 AND 40', name=op.f('ck_land_plot_floors_range')),
        sa.CheckConstraint('frontage_m > 0', name=op.f('ck_land_plot_frontage_positive')),
        sa.CheckConstraint('street_width_m > 0', name=op.f('ck_land_plot_street_positive')),
        sa.CheckConstraint('facades BETWEEN 1 AND 4', name=op.f('ck_land_plot_facades_range')),
        sa.ForeignKeyConstraint(['unit_id'], ['unit.id'], name=op.f('fk_land_plot_unit_id_unit'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('unit_id', name=op.f('pk_land_plot')),
    )
    # land projects made before this batch get their one phase (their blocks are its buildings)
    conn = op.get_bind()
    lands = conn.execute(sa.text("SELECT p.id FROM project p WHERE p.market = 'land' "
                                 "AND NOT EXISTS (SELECT 1 FROM phase f WHERE f.project_id = p.id)")).scalars().all()
    for project_id in lands:
        conn.execute(sa.text("INSERT INTO phase (id, project_id, code, name_ar, construction_status, construction_pct, "
                             "delivery_date) VALUES (:id, :p, 'P1', 'المشروع', 'ready', 100, UTC_DATE())"),
                     {"id": uuid.uuid4().hex, "p": project_id})


def downgrade() -> None:
    op.drop_table('land_plot')
    op.execute("DELETE FROM unit_type WHERE code = 'land_plot' "
               "AND NOT EXISTS (SELECT 1 FROM unit WHERE unit_type_code = 'land_plot')")
    op.drop_column('unit', 'bathrooms')
