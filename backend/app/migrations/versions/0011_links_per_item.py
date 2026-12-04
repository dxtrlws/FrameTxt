"""An episode can be linked to several items on another server (docs/MediaServers-Plan.md step 6).

Tofa keeps a series' TV and 4K libraries as two shows, each with its own episodes and pictures; both should get
the card. `episode_link` was one row per episode per server; it is now one row per item there
(`server_id`, `remote_id`), and an episode can have several. Rows that already point at the same item twice
(not expected) keep the oldest.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM episode_link WHERE id NOT IN (SELECT MIN(id) FROM episode_link GROUP BY server_id, remote_id)"
    )
    with op.batch_alter_table("episode_link", recreate="always") as batch:
        batch.drop_constraint("uq_episode_link", type_="unique")
        batch.create_unique_constraint("uq_episode_link_remote", ["server_id", "remote_id"])
        batch.create_index("ix_episode_link_episode", ["episode_id"])


def downgrade() -> None:
    op.execute(
        "DELETE FROM episode_link WHERE id NOT IN (SELECT MIN(id) FROM episode_link GROUP BY episode_id, server_id)"
    )
    with op.batch_alter_table("episode_link", recreate="always") as batch:
        batch.drop_index("ix_episode_link_episode")
        batch.drop_constraint("uq_episode_link_remote", type_="unique")
        batch.create_unique_constraint("uq_episode_link", ["episode_id", "server_id"])
