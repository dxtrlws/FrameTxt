"""Ids of deleted rows are never given out again (SQLite AUTOINCREMENT).

The browser caches card pictures, stills and originals by these ids for a year. Without AUTOINCREMENT SQLite
hands out the highest deleted id again: after a library's cards went (a server's library recreated, a show
removed), a new card 9 showed the old card 9's picture. Each table is rebuilt with its rows; the counter starts
after the highest id now there.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TABLES = ("show", "episode", "asset", "still", "card", "card_version")


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, recreate="always", table_kwargs={"sqlite_autoincrement": True}):
            pass


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, recreate="always"):
            pass
