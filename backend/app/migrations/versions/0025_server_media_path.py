"""The media folder path belongs to a server: the main one gets the path that was shared until now.

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

KEY = "media.plex_prefix"
MAIN = "(select min(id) from media_server where role = 'main')"


def upgrade() -> None:
    op.add_column("media_server", sa.Column("media_path", sa.String(500), nullable=True))
    op.execute(f"update media_server set media_path = (select value from setting where key = '{KEY}') where id = {MAIN}")
    # Without a main server it waits in the settings for the first one.
    op.execute(f"delete from setting where key = '{KEY}' and {MAIN} is not null")


def downgrade() -> None:
    op.execute(
        "insert into setting (key, value, encrypted, updated_at) "
        f"select '{KEY}', media_path, 0, current_timestamp from media_server where id = {MAIN} and media_path is not null"
    )
    op.drop_column("media_server", "media_path")
