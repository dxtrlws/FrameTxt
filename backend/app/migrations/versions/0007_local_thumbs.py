"""Cards saved next to the video for other media servers: what FrameTxt wrote, and a copy of what was there.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("episode") as batch:
        batch.add_column(sa.Column("local_thumb_path", sa.String(1000), nullable=True))
        batch.add_column(sa.Column("local_thumb_sha256", sa.String(64), nullable=True))
        batch.add_column(sa.Column("local_original_asset_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("local_thumb_error", sa.String(500), nullable=True))
        batch.create_foreign_key("fk_episode_local_original", "asset", ["local_original_asset_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("episode") as batch:
        batch.drop_constraint("fk_episode_local_original", type_="foreignkey")
        batch.drop_column("local_thumb_error")
        batch.drop_column("local_original_asset_id")
        batch.drop_column("local_thumb_sha256")
        batch.drop_column("local_thumb_path")
