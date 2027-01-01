"""Look again at which artists' cards Jellyfin and Emby show: on the main server, a set that was only saved in AURA counted as
showing there (aura.py, `seen`). What was known stays until the next check has compared the pictures. Whether a backed-up
original is the artist's card came from the same guess, so `in_original` can be empty: it couldn't be told.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

ON_MAIN = (
    "episode_id in (select episode.id from episode join show on show.id = episode.show_id join library on library.id = show.library_id "
    "join media_server on media_server.id = library.server_id "
    "where media_server.role = 'main' and media_server.kind in ('jellyfin', 'emby'))"
)
# Only what was guessed while a server was the main one. As another server its answers came from comparing the pictures.
WAS_MAIN = (
    "server_id in (select id from media_server where kind in ('jellyfin', 'emby') and ("
    "id in (select entity_id from event where action in ('main_server_changed', 'server_connected')) "  # it became the main one, or was it from the start
    "or name in (select json_extract(details, '$.old') from event where action = 'main_server_changed')))"
)
# ArtistCard.image_key, as SQLite keeps the date
IMAGE_KEY = "image_id || '@' || coalesce(replace(replace(modified_at, ' ', 'T'), '.000000', ''), '')"


def upgrade() -> None:
    with op.batch_alter_table("artist_card") as batch:
        batch.alter_column("in_original", existing_type=sa.Boolean(), existing_server_default=sa.false(), nullable=True)
    op.execute(f"update artist_card set judged_image = null where {ON_MAIN}")  # noqa: S608
    op.execute(f"update artist_card set in_original = null where in_original = 1 and {ON_MAIN}")  # noqa: S608
    # One that was the main server before took its answers along
    op.execute(f"update episode_link set in_original = null where in_original = 1 and {WAS_MAIN}")  # noqa: S608
    # Where the artist has changed the card since, comparing would
    # say it isn't theirs, so those stay as they are.
    op.execute(
        f"update episode_link set judged_image = null where artist_there = 1 and {WAS_MAIN} "  # noqa: S608
        f"and judged_image = (select {IMAGE_KEY} from artist_card where artist_card.episode_id = episode_link.episode_id)"  # noqa: S608
    )


def downgrade() -> None:
    op.execute("update artist_card set in_original = 0 where in_original is null")
    with op.batch_alter_table("artist_card") as batch:
        batch.alter_column("in_original", existing_type=sa.Boolean(), existing_server_default=sa.false(), nullable=False)
