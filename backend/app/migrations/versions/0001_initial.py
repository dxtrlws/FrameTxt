"""Initial schema: all tables from the FrameTxt plan.

Revision ID: 0001
Revises:
Create Date: 2026-11-20
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "setting",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.Text()),
        sa.Column("encrypted", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "plex_server",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("machine_id", sa.String(100)),
        sa.Column("version", sa.String(50)),
        sa.Column("last_sync_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "library",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("server_id", sa.Integer(), sa.ForeignKey("plex_server.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plex_key", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("auto_apply", sa.Boolean(), nullable=False),
        sa.Column("spoiler_safe", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("server_id", "plex_key", name="uq_library_server_key"),
    )
    op.create_table(
        "show",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("library.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating_key", sa.String(50), nullable=False, unique=True),
        sa.Column("tmdb_id", sa.Integer()),
        sa.Column("tvdb_id", sa.Integer()),
        sa.Column("imdb_id", sa.String(20)),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("sort_title", sa.String(300)),
        sa.Column("year", sa.Integer()),
        sa.Column("genres", sa.JSON(), nullable=False),
        sa.Column("poster_path", sa.String(500)),
        sa.Column("spoiler_safe_override", sa.Boolean()),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_show_library_id", "show", ["library_id"])
    op.create_table(
        "episode",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("show_id", sa.Integer(), sa.ForeignKey("show.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating_key", sa.String(50), nullable=False, unique=True),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer()),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("air_date", sa.Date()),
        sa.Column("plex_thumb_url", sa.String(500)),
        sa.Column("thumb_locked", sa.Boolean(), nullable=False),
        sa.Column("kometa_overlay", sa.Boolean(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_episode_show_season_number", "episode", ["show_id", "season", "number"])
    op.create_table(
        "asset",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("bytes", sa.Integer()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_asset_sha256", "asset", ["sha256"])
    op.create_table(
        "still",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("episode_id", sa.Integer(), sa.ForeignKey("episode.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("asset.id", ondelete="SET NULL")),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("quality_score", sa.Float()),
        sa.Column("chosen", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_still_episode_id", "still", ["episode_id"])
    op.create_table(
        "theme",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("show_id", sa.Integer(), sa.ForeignKey("show.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("palette", sa.JSON(), nullable=False),
        sa.Column("title_color", sa.String(9)),
        sa.Column("title_font", sa.String(100)),
        sa.Column("label_style", sa.JSON(), nullable=False),
        sa.Column("mood_keywords", sa.JSON(), nullable=False),
        sa.Column("scrim_style", sa.String(20), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "card",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("episode_id", sa.Integer(), sa.ForeignKey("episode.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("current_version_id", sa.Integer()),
        sa.Column("applied_version_id", sa.Integer()),
        sa.Column("applied_at", sa.DateTime()),
    )
    op.create_index("ix_card_status", "card", ["status"])
    op.create_table(
        "card_version",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("card_id", sa.Integer(), sa.ForeignKey("card.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("still_id", sa.Integer(), sa.ForeignKey("still.id", ondelete="SET NULL")),
        sa.Column("layers", sa.JSON(), nullable=False),
        sa.Column("safe_zones", sa.JSON(), nullable=False),
        sa.Column("layout_source", sa.String(20), nullable=False),
        sa.Column("model_used", sa.String(200)),
        sa.Column("render_asset_id", sa.Integer(), sa.ForeignKey("asset.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("card_id", "version_no", name="uq_card_version_no"),
    )
    op.create_table(
        "ai_model",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("base_url", sa.String(500)),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("api_key", sa.Text()),
        sa.Column("supports_vision", sa.Boolean(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "job",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("card_id", sa.Integer(), sa.ForeignKey("card.id", ondelete="CASCADE")),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("message", sa.String(500)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index("ix_job_type", "job", ["type"])
    op.create_index("ix_job_status", "job", ["status"])
    op.create_table(
        "event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("entity_id", sa.Integer()),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    op.create_index("ix_event_ts", "event", ["ts"])


def downgrade() -> None:
    for table in (
        "event",
        "job",
        "ai_model",
        "card_version",
        "card",
        "theme",
        "still",
        "asset",
        "episode",
        "show",
        "library",
        "plex_server",
        "setting",
    ):
        op.drop_table(table)
