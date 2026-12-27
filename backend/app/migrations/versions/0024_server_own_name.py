"""The owner can give a server another name: its own is kept next to it.

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media_server", sa.Column("own_name", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("media_server", "own_name")
