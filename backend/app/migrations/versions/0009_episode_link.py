"""Several media servers: the main one, and others that get every card too (step 4 of docs/MediaServers-Plan.md).

`media_server.role` is `main` (the source of shows, and where cards go first; the existing server) or `extra`.
`episode_link` holds an episode as another server knows it: its id there, the picture it shows, the backup of that
picture, and what FrameTxt sent. The main server's state stays on `episode` and `card` as before.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media_server") as batch:
        batch.add_column(sa.Column("role", sa.String(10), nullable=False, server_default="main"))
    op.create_table(
        "episode_link",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("episode_id", sa.Integer(), sa.ForeignKey("episode.id", ondelete="CASCADE"), nullable=False),
        sa.Column("server_id", sa.Integer(), sa.ForeignKey("media_server.id", ondelete="CASCADE"), nullable=False),
        sa.Column("remote_id", sa.String(100), nullable=False),
        sa.Column("library_key", sa.String(100), nullable=True),
        sa.Column("server_thumb", sa.String(500), nullable=True),
        sa.Column("original_asset_id", sa.Integer(), sa.ForeignKey("asset.id", ondelete="SET NULL"), nullable=True),
        sa.Column("state", sa.String(20), nullable=False, server_default=""),
        sa.Column("sent_version_id", sa.Integer(), nullable=True),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("sent_thumb", sa.String(500), nullable=True),
        sa.Column("locked", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("episode_id", "server_id", name="uq_episode_link"),
    )
    op.create_index("ix_episode_link_server", "episode_link", ["server_id"])


def downgrade() -> None:
    op.drop_index("ix_episode_link_server", table_name="episode_link")
    op.drop_table("episode_link")
    with op.batch_alter_table("media_server") as batch:
        batch.drop_column("role")
