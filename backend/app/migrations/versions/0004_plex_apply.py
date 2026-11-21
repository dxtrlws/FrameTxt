"""Phase 4: the backed-up original Plex thumbnail per episode, and what FrameTxt uploaded.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("episode") as batch:
        batch.add_column(sa.Column("original_thumb_asset_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_episode_original_thumb", "asset", ["original_thumb_asset_id"], ["id"], ondelete="SET NULL")
    with op.batch_alter_table("card") as batch:
        batch.add_column(sa.Column("applied_thumb_url", sa.String(500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("card") as batch:
        batch.drop_column("applied_thumb_url")
    with op.batch_alter_table("episode") as batch:
        batch.drop_constraint("fk_episode_original_thumb", type_="foreignkey")
        batch.drop_column("original_thumb_asset_id")
