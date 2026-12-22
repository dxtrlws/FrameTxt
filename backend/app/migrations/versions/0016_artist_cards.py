"""Artists' title cards from AURA (Settings → AURA): which episodes have one, and each show's AURA sets.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "artist_card",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("episode_id", sa.Integer(), sa.ForeignKey("episode.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("set_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("set_title", sa.String(300), nullable=False, server_default=""),
        sa.Column("creator", sa.String(200), nullable=False, server_default=""),
        sa.Column("image_id", sa.String(200), nullable=False, server_default=""),
        sa.Column("modified_at", sa.DateTime(), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(), nullable=True),
        sa.Column("auto_download", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("on_server", sa.Boolean(), nullable=True),
        sa.Column("judged_thumb", sa.String(500), nullable=True),
        sa.Column("judged_image", sa.String(250), nullable=True),
        sa.Column("in_original", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
    )
    # Plain ADD COLUMNs: a batch rebuild would drop the tables' AUTOINCREMENT (0010).
    op.add_column("show", sa.Column("aura_sets", sa.JSON(), nullable=True))
    op.add_column("show", sa.Column("aura_off", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("episode", sa.Column("own_card", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("episode", sa.Column("artist_wait_from", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("episode", "artist_wait_from")
    op.drop_column("episode", "own_card")
    op.drop_column("show", "aura_off")
    op.drop_column("show", "aura_sets")
    op.drop_table("artist_card")
