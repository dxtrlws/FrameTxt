"""Stills are kept without their black bars, and remember the picture they were cut from (stills.py). The ones there are
now haven't been cut, so their own fingerprint is the original's, also for ones the user deleted. A picture you uploaded that
FrameTxt had already kept its old source; now that uploads are never cut, History says which those are.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("still", sa.Column("original_sha256", sa.String(64), nullable=True))
    op.add_column("still", sa.Column("original_sha1", sa.String(40), nullable=True))
    op.add_column("still", sa.Column("bars_checked", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("still", sa.Column("replaced", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("update still set original_sha256 = (select sha256 from asset where asset.id = still.asset_id)")
    op.execute(
        "update still set source = 'upload' where id in "
        "(select json_extract(details, '$.still_id') from event where action = 'still_uploaded')"
    )


def downgrade() -> None:
    for column in ("replaced", "bars_checked", "original_sha1", "original_sha256"):
        op.drop_column("still", column)
