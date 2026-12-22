"""Whether another server shows the artist's card from AURA (servers/links.py).

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("episode_link", sa.Column("artist_there", sa.Boolean(), nullable=True))
    op.add_column("episode_link", sa.Column("judged_thumb", sa.String(500), nullable=True))
    op.add_column("episode_link", sa.Column("judged_image", sa.String(250), nullable=True))


def downgrade() -> None:
    op.drop_column("episode_link", "judged_image")
    op.drop_column("episode_link", "judged_thumb")
    op.drop_column("episode_link", "artist_there")
