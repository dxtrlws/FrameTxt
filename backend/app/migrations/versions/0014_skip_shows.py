"""Skip a show or season: FrameTxt leaves its episodes out of layouts (new episodes, Lay out all, Redo all).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMNs: a batch rebuild would drop the show table's AUTOINCREMENT (ids never reused, 0010).
    op.add_column("show", sa.Column("skipped", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("show", sa.Column("skipped_seasons", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("show") as batch:
        batch.drop_column("skipped_seasons")
        batch.drop_column("skipped")
