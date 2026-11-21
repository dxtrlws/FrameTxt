"""Phase 2: episode file path/duration for frame grabs; card version flags and reason.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-20
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("episode") as batch:
        batch.add_column(sa.Column("file_path", sa.String(1000)))
        batch.add_column(sa.Column("duration_ms", sa.Integer()))
    with op.batch_alter_table("card_version") as batch:
        batch.add_column(sa.Column("reason", sa.Text()))
        batch.add_column(sa.Column("flags", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("card_version") as batch:
        batch.drop_column("flags")
        batch.drop_column("reason")
    with op.batch_alter_table("episode") as batch:
        batch.drop_column("duration_ms")
        batch.drop_column("file_path")
