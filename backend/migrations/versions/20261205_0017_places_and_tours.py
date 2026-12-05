"""places on the map and unit layouts with 3D tours

Places (batch T1): a project's pin (lat, lng); a unit has its own only when it isn't where its project is.

Tours: a project's unit layouts ("نماذج"): the plan (layout.json + its SVG) and its rooms, each with its area,
windows, neighbours and — indoors — its 360° and walk-to points. A unit takes the layout that matches its type,
bathrooms and finishing, or one chosen by hand (layout_id), or none (tour_off).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-05 10:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import daleel.db.types

revision: str = '0017'
down_revision: str | None = '0016'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('project', sa.Column('lat', sa.Numeric(precision=9, scale=6), nullable=True))
    op.add_column('project', sa.Column('lng', sa.Numeric(precision=9, scale=6), nullable=True))
    op.create_table(
        'unit_layout',
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(length=10), nullable=False),
        sa.Column('name_ar', sa.String(length=80), nullable=False),
        sa.Column('unit_type_code', sa.Enum('apartment_2br', 'apartment_3br', 'duplex', 'townhouse', 'land_plot',
                                            name='unittypecode', native_enum=False, length=40), nullable=False),
        sa.Column('bathrooms', sa.Integer(), nullable=False),
        sa.Column('finishing', sa.Enum('fully_finished', 'semi_finished', name='finishing', native_enum=False,
                                       length=40), nullable=False),
        sa.Column('plan', sa.JSON(), nullable=False),
        sa.Column('plan_svg', sa.Text().with_variant(mysql.MEDIUMTEXT(), 'mysql'), nullable=False),
        sa.Column('plan_origin_x', sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column('plan_origin_y', sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column('plan_scale', sa.Numeric(precision=8, scale=3), nullable=False),
        sa.Column('area_m2', sa.Numeric(precision=7, scale=1), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.Column('updated_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.CheckConstraint('bathrooms BETWEEN 1 AND 10', name=op.f('ck_unit_layout_bathrooms_range')),
        sa.ForeignKeyConstraint(['project_id'], ['project.id'], name=op.f('fk_unit_layout_project_id_project'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['unit_type_code'], ['unit_type.code'],
                                name=op.f('fk_unit_layout_unit_type_code_unit_type')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_unit_layout')),
        sa.UniqueConstraint('project_id', 'code', name=op.f('uq_unit_layout_project_id_code')),
    )
    op.create_index(op.f('ix_unit_layout_project_id'), 'unit_layout', ['project_id'], unique=False)
    op.create_table(
        'layout_room',
        sa.Column('layout_id', sa.Uuid(), nullable=False),
        sa.Column('key', sa.String(length=30), nullable=False),
        sa.Column('name_ar', sa.String(length=40), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('area_m2', sa.Numeric(precision=6, scale=1), nullable=False),
        sa.Column('outdoor', sa.Boolean(), nullable=False),
        sa.Column('windows', sa.Integer(), nullable=False),
        sa.Column('balcony', sa.Boolean(), nullable=False),
        sa.Column('joins', sa.JSON(), nullable=False),
        sa.Column('pano_key', sa.String(length=200), nullable=True),
        sa.Column('camera_x', sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column('camera_y', sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column('walk_to', sa.JSON(), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['layout_id'], ['unit_layout.id'], name=op.f('fk_layout_room_layout_id_unit_layout'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_layout_room')),
        sa.UniqueConstraint('layout_id', 'key', name=op.f('uq_layout_room_layout_id_key')),
    )
    op.add_column('unit', sa.Column('lat', sa.Numeric(precision=9, scale=6), nullable=True))
    op.add_column('unit', sa.Column('lng', sa.Numeric(precision=9, scale=6), nullable=True))
    op.add_column('unit', sa.Column('layout_id', sa.Uuid(), nullable=True))
    op.add_column('unit', sa.Column('tour_off', sa.Boolean(), server_default='0', nullable=False))
    op.create_foreign_key(op.f('fk_unit_layout_id_unit_layout'), 'unit', 'unit_layout', ['layout_id'], ['id'],
                          ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_unit_layout_id_unit_layout'), 'unit', type_='foreignkey')
    op.drop_column('unit', 'tour_off')
    op.drop_column('unit', 'layout_id')
    op.drop_column('unit', 'lng')
    op.drop_column('unit', 'lat')
    op.drop_table('layout_room')
    op.drop_index(op.f('ix_unit_layout_project_id'), table_name='unit_layout')
    op.drop_table('unit_layout')
    op.drop_column('project', 'lng')
    op.drop_column('project', 'lat')
