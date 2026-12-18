"""When FrameTxt first saw each episode in a sync (Library: New this week, Newest episodes first).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Episodes from before the update have no date (they don't count as new). A plain ADD COLUMN:
    # a batch rebuild would drop the table's AUTOINCREMENT (0010).
    op.add_column("episode", sa.Column("first_seen_at", sa.DateTime(), nullable=True))
    op.create_index("ix_episode_first_seen_at", "episode", ["first_seen_at"])


def downgrade() -> None:
    op.drop_index("ix_episode_first_seen_at", "episode")
    with op.batch_alter_table("episode") as batch:
        batch.drop_column("first_seen_at")
