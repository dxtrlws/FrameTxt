"""The libraries of the other servers are kept too, with how many shows each has there.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("library", sa.Column("shows_there", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("library", "shows_there")
