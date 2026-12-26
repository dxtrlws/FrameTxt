"""Another server's library mapping can wait to be checked; nothing is sent there until it is.

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media_server", sa.Column("mapping_check", sa.String(10), nullable=False, server_default=""))
    # Libraries that lost theirs before this
    op.execute(
        "update media_server set mapping_check = 'needed' where role = 'extra' and id in "
        "(select server_id from library where source_lost = 1 and enabled = 1)"
    )


def downgrade() -> None:
    op.drop_column("media_server", "mapping_check")
