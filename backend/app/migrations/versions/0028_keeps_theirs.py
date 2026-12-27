"""An episode remembers "Keep theirs" while its server is the main one. And which of two libraries' cards another server gets
isn't decided by their names any more, so the first sync after the update sends nothing there by itself.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("episode", sa.Column("keeps_theirs", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("update media_server set mapping_check = 'done' where role = 'extra' and mapping_check = ''")


def downgrade() -> None:
    op.drop_column("episode", "keeps_theirs")
