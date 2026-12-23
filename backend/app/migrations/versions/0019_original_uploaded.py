"""Whether the original backed up from the main server was an app's upload (stills.py, plex_apply.py).

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("episode", sa.Column("original_uploaded", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("episode", "original_uploaded")
