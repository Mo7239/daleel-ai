"""a project's live 3D model

The live model ("الموديل الحي", batch M3): the compound in the browser, moved through freely. Its files sit under
one folder of the media store; this row says which folder and what the package holds.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-08 16:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import daleel.db.types

revision: str = '0019'
down_revision: str | None = '0018'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'project_live_model',
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('folder', sa.String(length=40), nullable=False),
        sa.Column('files', sa.JSON(), nullable=False),
        sa.Column('units', sa.JSON(), nullable=False),
        sa.Column('buildings', sa.JSON(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.Column('updated_at', daleel.db.types.UTCDateTime(), server_default=sa.text('utc_timestamp()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id'], name=op.f('fk_project_live_model_project_id_project'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_project_live_model')),
        sa.UniqueConstraint('project_id', name=op.f('uq_project_live_model_project_id')),
    )


def downgrade() -> None:
    op.drop_table('project_live_model')
