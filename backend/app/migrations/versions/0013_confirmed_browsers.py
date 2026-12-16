"""Signed-in devices: a browser that signed in from outside the home network waits for the owner to say
"Yes, it was me" (Settings → Sign-in and security). Browsers already signed in count as confirmed.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A plain ADD COLUMN (no table rebuild): SQLite allows it with a constant default.
    op.add_column("auth_session", sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("auth_session") as batch:
        batch.drop_column("confirmed")
