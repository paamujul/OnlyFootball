"""add players.rookie_year

Revision ID: b7a41c9d2e55
Revises: ca632fe3c06a
Create Date: 2026-11-21 10:00:00.000000

Nullable, no server default: unknown until sync_rookie_years fills it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7a41c9d2e55'
down_revision: Union[str, Sequence[str], None] = 'ca632fe3c06a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rookie_year', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.drop_column('rookie_year')
