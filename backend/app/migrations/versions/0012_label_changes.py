"""Kometa and labels: the Plex labels sending a card changed, so Restore can undo them (docs/Kometa-Plan.md).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("card") as batch:
        batch.add_column(sa.Column("label_changes", sa.JSON(), nullable=True))
    with op.batch_alter_table("episode_link") as batch:
        batch.add_column(sa.Column("label_changes", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("episode_link") as batch:
        batch.drop_column("label_changes")
    with op.batch_alter_table("card") as batch:
        batch.drop_column("label_changes")
