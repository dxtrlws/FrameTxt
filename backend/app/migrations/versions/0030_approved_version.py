"""Which version of a card was approved: only that one is sent (models.Card.reviewed).

Revision ID: 0030
Revises: 0029
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

# A card that waits to be sent was approved as it is, and so was one that was replaced, when another server got it as it is.
# Otherwise the version that was sent is the last we know was approved.
FILL = """
UPDATE card SET approved_version_id = CASE
    WHEN status IN ('approved', 'applying') THEN current_version_id
    WHEN status IN ('stale', 'taken_over') AND EXISTS (
        SELECT 1 FROM episode_link WHERE episode_link.episode_id = card.episode_id AND episode_link.sent_version_id = card.current_version_id
    ) THEN current_version_id
    ELSE applied_version_id END
"""


def upgrade() -> None:
    op.add_column("card", sa.Column("approved_version_id", sa.Integer(), nullable=True))
    op.execute(FILL)


def downgrade() -> None:
    op.drop_column("card", "approved_version_id")
