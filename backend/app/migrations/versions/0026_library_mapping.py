"""Which of the main server's libraries another server's library gets its cards from (none: any of them).

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("library") as batch:
        batch.add_column(sa.Column("source_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("source_lost", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.create_foreign_key("fk_library_source_id", "library", ["source_id"], ["id"], ondelete="SET NULL")
    op.add_column("episode_link", sa.Column("off", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("episode_link", "off")
    with op.batch_alter_table("library") as batch:
        batch.drop_constraint("fk_library_source_id", type_="foreignkey")
        batch.drop_column("source_lost")
        batch.drop_column("source_id")
