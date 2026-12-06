"""a project's 3D model from the outside

The masterplan ("موديل المشروع", batch M1): the frames of one turn round the project and, per frame, each building's
outline and the units that can be seen there — what the website's project page draws its hotspots from.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-06 22:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0018'
down_revision: str | None = '0017'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'project_masterplan',
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('frame_count', sa.Integer(), nullable=False),
        sa.Column('aspect', sa.Numeric(precision=6, scale=4), nullable=False),
        sa.Column('frames', sa.JSON(), nullable=False),
        sa.Column('plan', sa.JSON(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.Column('updated_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id'], name=op.f('fk_project_masterplan_project_id_project'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_project_masterplan')),
        sa.UniqueConstraint('project_id', name=op.f('uq_project_masterplan_project_id')),
    )


def downgrade() -> None:
    op.drop_table('project_masterplan')
