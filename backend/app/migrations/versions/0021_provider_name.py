"""The sign-in provider's name with each browser that came in through it, so the list can still say it after the
provider was renamed or disconnected.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_session", sa.Column("provider_name", sa.String(200)))


def downgrade() -> None:
    op.drop_column("auth_session", "provider_name")
