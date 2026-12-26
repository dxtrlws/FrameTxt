"""Cards that were sent and are laid out again for a new default title style: they go out again without review. Kept with
the card, so a retry or a restart in between doesn't forget it. And cards that were busy when the style changed: they're
laid out again after that.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("card", sa.Column("send_again", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("card", sa.Column("redo_after", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("card", "redo_after")
    op.drop_column("card", "send_again")
