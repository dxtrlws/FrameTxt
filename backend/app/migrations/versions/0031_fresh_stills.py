"""Fresh TMDB stills for a whole show (fresh_stills.py): which run a job is part of, the status its card
goes back to and how it went, which stills TMDB has too or are new, and what TMDB has listed for an episode so far.

Revision ID: 0031
Revises: 0030
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job", sa.Column("run_id", sa.Integer(), nullable=True))
    op.add_column("job", sa.Column("was", sa.String(20), nullable=True))
    op.add_column("job", sa.Column("then_lay_out", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("job", sa.Column("details", sa.JSON(), nullable=True))
    op.create_index("ix_job_run_id", "job", ["run_id"])
    op.add_column("still", sa.Column("on_tmdb", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("still", sa.Column("tmdb_new", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("episode", sa.Column("tmdb_listed", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("episode", "tmdb_listed")
    op.drop_column("still", "tmdb_new")
    op.drop_column("still", "on_tmdb")
    op.drop_index("ix_job_run_id", "job")
    for column in ("details", "then_lay_out", "was", "run_id"):
        op.drop_column("job", column)
