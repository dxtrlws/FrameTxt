"""Plex becomes one kind of media server: `plex_server` -> `media_server` (+ `kind`), and the Plex
names for ids become general ones (step 0 of docs/MediaServers-Plan.md). Every row is kept.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite >= 3.26 points library.server_id's foreign key at the new name by itself.
    op.rename_table("plex_server", "media_server")
    with op.batch_alter_table("media_server") as batch:
        batch.add_column(sa.Column("kind", sa.String(20), nullable=False, server_default="plex"))
        batch.alter_column("machine_id", new_column_name="server_uid", existing_type=sa.String(100))
    with op.batch_alter_table("library") as batch:
        batch.alter_column("plex_key", new_column_name="remote_key", existing_type=sa.String(50), type_=sa.String(100))
    with op.batch_alter_table("show") as batch:
        batch.alter_column("rating_key", new_column_name="remote_id", existing_type=sa.String(50), type_=sa.String(100))
    with op.batch_alter_table("episode") as batch:
        batch.alter_column("rating_key", new_column_name="remote_id", existing_type=sa.String(50), type_=sa.String(100))
        batch.alter_column("plex_thumb_url", new_column_name="server_thumb", existing_type=sa.String(500))


def downgrade() -> None:
    with op.batch_alter_table("episode") as batch:
        batch.alter_column("server_thumb", new_column_name="plex_thumb_url", existing_type=sa.String(500))
        batch.alter_column("remote_id", new_column_name="rating_key", existing_type=sa.String(100), type_=sa.String(50))
    with op.batch_alter_table("show") as batch:
        batch.alter_column("remote_id", new_column_name="rating_key", existing_type=sa.String(100), type_=sa.String(50))
    with op.batch_alter_table("library") as batch:
        batch.alter_column("remote_key", new_column_name="plex_key", existing_type=sa.String(100), type_=sa.String(50))
    with op.batch_alter_table("media_server") as batch:
        batch.alter_column("server_uid", new_column_name="machine_id", existing_type=sa.String(100))
        batch.drop_column("kind")
    op.rename_table("media_server", "plex_server")
