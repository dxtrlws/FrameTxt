"""Database tables (see the Database design section of docs/FrameTxt-Plan.md).

Phase 1 writes to setting, plex_server, library, show, episode, job and event.
The remaining tables (still, theme, card, card_version, asset, ai_model) are
created now so later phases don't need to reshape the schema.

All timestamps are stored as naive UTC.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    and_,
    false,
    or_,
    true,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    validates,
)
from sqlalchemy.sql.elements import ColumnElement


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Pictures are cached in the browser by these ids (card, version, still, asset, episode, show), so an id is
# never given out again after its row is deleted (SQLite AUTOINCREMENT; migration 0010).
NEVER_REUSED_IDS = {"sqlite_autoincrement": True}


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "setting"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class MediaServer(Base):
    """A connected media server. Was `plex_server` until migration 0008.

    One is the `main` server: its libraries make up the Library, its posters and stills are used, and its sent
    state is on `episode` / `card`. Others (`extra`, migration 0009) get every card too; their libraries are listed
    without shows, and their episodes are matched to the main server's in `episode_link`."""

    __tablename__ = "media_server"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="plex", server_default="plex", nullable=False)  # servers.KINDS
    role: Mapped[str] = mapped_column(String(10), default="main", server_default="main", nullable=False)  # main / extra
    name: Mapped[str] = mapped_column(String(200), nullable=False)  # what it's called here
    own_name: Mapped[str | None] = mapped_column(String(200))  # what it calls itself, when the owner gave it another name
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False)  # encrypted
    server_uid: Mapped[str | None] = mapped_column(String(100))  # the server's own id (Plex: machine identifier)
    version: Mapped[str | None] = mapped_column(String(50))
    media_path: Mapped[str | None] = mapped_column(String(500))  # where it has the folder that's mounted at /media here
    # Another server's: "needed" while its library mapping waits for the owner to look at it (nothing is sent there until
    # then), "done" once they have, until the next sync has read it (that one sends nothing there by itself), else "".
    mapping_check: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    libraries: Mapped[list[Library]] = relationship(back_populates="server", cascade="all, delete-orphan", passive_deletes=True)

    @property
    def held(self) -> bool:
        """Nothing is sent there until its library mapping is checked."""
        return self.role != "main" and self.mapping_check == "needed"


class Library(Base):
    """A TV library on a media server. Only the main server's have shows here (`shows`); of another server's, the last
    sync's count is kept (`shows_there`). Anything that means "the libraries" has to ask for the main server's.

    Another server's library gets the cards of one of the main server's (`source_id`), or of any of them (None). When
    that one is gone it gets nothing until the owner chooses again (`source_lost`). `enabled` is off: nothing is sent there."""

    __tablename__ = "library"
    __table_args__ = (UniqueConstraint("server_id", "remote_key", name="uq_library_server_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    server_id: Mapped[int] = mapped_column(ForeignKey("media_server.id", ondelete="CASCADE"), nullable=False)
    remote_key: Mapped[str] = mapped_column(String(100), nullable=False)  # the library's id on the server
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_apply: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    spoiler_safe: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    shows_there: Mapped[int | None] = mapped_column(Integer)  # another server's: None until a sync has read it
    source_id: Mapped[int | None] = mapped_column(ForeignKey("library.id", ondelete="SET NULL"))
    source_lost: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    server: Mapped[MediaServer] = relationship(back_populates="libraries")
    shows: Mapped[list[Show]] = relationship(back_populates="library", cascade="all, delete-orphan", passive_deletes=True)


class Show(Base):
    __tablename__ = "show"
    __table_args__ = NEVER_REUSED_IDS

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("library.id", ondelete="CASCADE"), nullable=False, index=True)
    remote_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)  # the show's id on the server
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)
    imdb_id: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    sort_title: Mapped[str | None] = mapped_column(String(300))
    year: Mapped[int | None] = mapped_column(Integer)
    genres: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    poster_path: Mapped[str | None] = mapped_column(String(500))
    spoiler_safe_override: Mapped[bool | None] = mapped_column(Boolean)
    # Skipped: FrameTxt leaves the show (or these seasons) out of layouts; one episode laid out by hand still works.
    skipped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    skipped_seasons: Mapped[list[int] | None] = mapped_column(JSON)
    # AURA (aura.py): the title-card sets saved there for this show, [{"id", "title", "creator", "auto_download"}],
    # and "Ignore AURA for this show".
    aura_sets: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    aura_off: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    library: Mapped[Library] = relationship(back_populates="shows")
    episodes: Mapped[list[Episode]] = relationship(
        back_populates="show",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by=lambda: [Episode.season, Episode.number],
    )
    theme: Mapped[Theme | None] = relationship(back_populates="show", cascade="all, delete-orphan", uselist=False)

    def skips(self, season: int) -> bool:
        """True when FrameTxt leaves this season out of layouts (the whole show, or the season, is skipped)."""
        return self.skipped or season in (self.skipped_seasons or [])


class Episode(Base):
    __tablename__ = "episode"
    __table_args__ = (Index("ix_episode_show_season_number", "show_id", "season", "number"), NEVER_REUSED_IDS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    show_id: Mapped[int] = mapped_column(ForeignKey("show.id", ondelete="CASCADE"), nullable=False)
    remote_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)  # the episode's id on the server
    season: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    number: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    air_date: Mapped[date | None] = mapped_column(Date)
    server_thumb: Mapped[str | None] = mapped_column(String(500))  # the server's reference to its current picture
    file_path: Mapped[str | None] = mapped_column(String(1000))  # as the server sees it
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    thumb_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kometa_overlay: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The server's picture as it was before FrameTxt's first upload (Restore puts it back).
    original_thumb_asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id", ondelete="SET NULL"))
    # That original was an app's upload, so it likely has a title on it (None: not known). Asked when it's backed up:
    # after Restore the server says "upload" for any original.
    original_uploaded: Mapped[bool | None] = mapped_column(Boolean)
    # "Keep theirs" was chosen here while this was another server (`episode_link.state` "kept"), and nothing was sent since:
    # so it's still kept when it's another server again.
    keeps_theirs: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # The card saved next to the video for other media servers ("<video>-thumb.jpg", local_thumbs.py):
    # the file FrameTxt wrote (container path and its SHA-256), a byte-for-byte copy of a file that
    # was there before (put back on Restore), and the last problem saving or removing it.
    local_thumb_path: Mapped[str | None] = mapped_column(String(1000))
    local_thumb_sha256: Mapped[str | None] = mapped_column(String(64))
    local_original_asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id", ondelete="SET NULL"))
    local_thumb_error: Mapped[str | None] = mapped_column(String(500))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # When a sync first found it (None: from the library's first sync, or from before 1.14): New this week.
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)

    # What TMDB listed so far (file paths), so one it adds later is noticed however low it ranks. Not the ones that couldn't
    # be downloaded: they're tried again.
    tmdb_listed: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))

    # AURA: someone picked or worked on FrameTxt's card (the artist's doesn't cover this episode then), and since when a new
    # episode is held back to give the artist time (None: not held).
    own_card: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    artist_wait_from: Mapped[datetime | None] = mapped_column(DateTime)

    show: Mapped[Show] = relationship(back_populates="episodes")
    card: Mapped[Card | None] = relationship(back_populates="episode", uselist=False)


class ArtistCard(Base):
    """An artist's title card for an episode, saved in AURA (aura.py). One per episode.

    `on_server`: the media server shows it now (None: not known yet). That was worked out for the picture in
    `judged_thumb` and the image in `judged_image`, and is only asked again when one of them changes. `judged_image` None:
    it couldn't be told for sure, so `on_server` counts for now and the next check asks again."""

    __tablename__ = "artist_card"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episode.id", ondelete="CASCADE"), unique=True, nullable=False)
    set_id: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    set_title: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    creator: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    image_id: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    modified_at: Mapped[datetime | None] = mapped_column(DateTime)  # the artist's last change to it
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime)  # when AURA last put the set on the server
    auto_download: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    on_server: Mapped[bool | None] = mapped_column(Boolean)
    judged_thumb: Mapped[str | None] = mapped_column(String(500))
    judged_image: Mapped[str | None] = mapped_column(String(250))
    # The episode's backed-up original is this artist's card (FrameTxt's was sent over it by hand). None: it couldn't be told.
    in_original: Mapped[bool | None] = mapped_column(Boolean, default=False, server_default=false())
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    @property
    def image_key(self) -> str:
        return f"{self.image_id}@{self.modified_at.isoformat() if self.modified_at else ''}"


class EpisodeLink(Base):
    """An episode as another (`extra`) server knows it, and what FrameTxt sent there.

    `state`: "" (nothing sent) / sent / stale (something replaced the card there) / taken_over (replaced again
    after being sent again: not sent there in bulk any more) / kept ("Keep theirs": the picture there stays; not
    checked, sent or restored there until "Send ours again") / artist (it shows the artist's card from AURA: left
    alone by everything but a send of that one card by hand) / failed (`error` says why;
    with a `sent_version_id`, the card did get there).

    `artist_there`: whether the picture `judged_thumb` is the artist's card (also where nothing was sent), from the image in
    `judged_image` (None: not known for sure, so asked again). Otherwise only asked again when the picture changes, or, when it
    wasn't theirs, the image.

    One row per item on that server: an episode can have several there (Tofa keeps a show's TV and 4K copies as
    two shows, each with its own episodes and pictures), and each of them gets the card. An item there belongs
    to one FrameTxt episode (migration 0011)."""

    __tablename__ = "episode_link"
    __table_args__ = (
        UniqueConstraint("server_id", "remote_id", name="uq_episode_link_remote"),
        Index("ix_episode_link_server", "server_id"),
        Index("ix_episode_link_episode", "episode_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episode.id", ondelete="CASCADE"), nullable=False)
    server_id: Mapped[int] = mapped_column(ForeignKey("media_server.id", ondelete="CASCADE"), nullable=False)
    remote_id: Mapped[str] = mapped_column(String(100), nullable=False)  # the episode's id on that server
    library_key: Mapped[str | None] = mapped_column(String(100))  # its library there (Plex needs it to lock)
    server_thumb: Mapped[str | None] = mapped_column(String(500))  # the picture that server shows now (last sync)
    original_asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id", ondelete="SET NULL"))
    state: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    sent_version_id: Mapped[int | None] = mapped_column(Integer)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    sent_thumb: Mapped[str | None] = mapped_column(String(500))  # the picture reference the upload got
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    error: Mapped[str | None] = mapped_column(String(500))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    label_changes: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # like card.label_changes, on this server
    artist_there: Mapped[bool | None] = mapped_column(Boolean)
    judged_thumb: Mapped[str | None] = mapped_column(String(500))
    judged_image: Mapped[str | None] = mapped_column(String(250))
    # The original kept is the artist's card (FrameTxt's was sent over it by hand). None: AURA couldn't be asked then.
    in_original: Mapped[bool | None] = mapped_column(Boolean, default=False, server_default=false())
    # Its library there is turned off, or gets another library's cards now (`links.settle_off`): nothing is sent or
    # checked, but a card that's there can still be restored.
    off: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    server: Mapped[MediaServer] = relationship()


class Asset(Base):
    __tablename__ = "asset"
    __table_args__ = NEVER_REUSED_IDS

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # original_thumb / still / render / title_art (PNG)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Still(Base):
    __tablename__ = "still"
    __table_args__ = NEVER_REUSED_IDS

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episode.id", ondelete="CASCADE"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # plex / tmdb / frame
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id", ondelete="SET NULL"))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    quality_score: Mapped[float | None] = mapped_column(Float)
    chosen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Deleted by the user: never offered or downloaded again (kept so TMDB doesn't bring it back).
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    # The picture as it was downloaded or grabbed, before its black bars were cut off: what says whether it's one the
    # user deleted, one the episode has already, or a card. The asset's own fingerprint is the trimmed picture's.
    original_sha256: Mapped[str | None] = mapped_column(String(64))
    original_sha1: Mapped[str | None] = mapped_column(String(40))  # None: saved before 2.6, so it's the file's own
    bars_checked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    # A trimmed copy took its place in the still choices. Kept for the cards made from it (stills.trim_saved).
    replaced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    # TMDB has this picture too, though it came from elsewhere first (the server's picture often is TMDB's).
    on_tmdb: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    # Fresh TMDB stills found it, and the card hasn't had its turn with it: still new when that failed or was cancelled.
    tmdb_new: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    @classmethod
    def from_tmdb(cls) -> ColumnElement[bool]:
        return or_(cls.source == "tmdb", cls.on_tmdb.is_(True))

    @classmethod
    def offered(cls) -> ColumnElement[bool]:
        """The stills to choose from: not deleted, and not replaced by a trimmed copy."""
        return and_(cls.hidden.is_(False), cls.replaced.is_(False))


ANOTHER_CARD = 0  # in `Card.applied_version_id`


class Theme(Base):
    __tablename__ = "theme"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    show_id: Mapped[int] = mapped_column(ForeignKey("show.id", ondelete="CASCADE"), unique=True, nullable=False)
    palette: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    title_color: Mapped[str | None] = mapped_column(String(9))  # taken from the show poster
    title_font: Mapped[str | None] = mapped_column(String(100))
    label_style: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    mood_keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    scrim_style: Mapped[str] = mapped_column(String(20), default="vignette", nullable=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    show: Mapped[Show] = relationship(back_populates="theme")


class Card(Base):
    __tablename__ = "card"
    __table_args__ = NEVER_REUSED_IDS

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episode.id", ondelete="CASCADE"), unique=True, nullable=False)
    # none / queued / generating / needs_review / approved / applied / failed / stale / taken_over /
    # artist (FrameTxt's card is kept while an artist's card from AURA is on the server)
    status: Mapped[str] = mapped_column(String(20), default="none", nullable=False, index=True)
    current_version_id: Mapped[int | None] = mapped_column(Integer)
    # The version someone approved, or an automatic send did. Nothing else is sent, whatever the status says: that one also
    # changes for other reasons (a restart, a Restore, an artist's card, two things at once).
    approved_version_id: Mapped[int | None] = mapped_column(Integer)
    # 0 (`ANOTHER_CARD`): the server shows another of FrameTxt's cards for this episode, so it needs sending.
    applied_version_id: Mapped[int | None] = mapped_column(Integer)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime)
    # The thumbnail path Plex gave the upload; if Plex later shows another one, something changed it.
    applied_thumb_url: Mapped[str | None] = mapped_column(String(500))
    # Title style settings changed by hand for this episode only (see theme.OVERRIDE_KEYS);
    # they're kept when the card is laid out again. Empty = the show's style.
    style_overrides: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    # The Plex labels sending this card changed on the main server, {"added": [...], "removed": [...]},
    # so Restore can undo them (kometa.py). None = nothing changed.
    label_changes: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # It was sent and is laid out again for a new default title style: it goes out again without review (follow_style.py).
    send_again: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # The default title style changed during a job for this card: it's laid out again after it.
    redo_after: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    episode: Mapped[Episode] = relationship(back_populates="card")

    @validates("status")
    def _status(self, _key: str, value: str) -> str:
        if value == "needs_review":
            self.approved_version_id = None  # going back to Review takes the approval back
        elif value == "applied" and self.current_version_id is not None and self.current_version_id == self.applied_version_id:
            self.approved_version_id = self.current_version_id  # out of Review again, as it was sent
        return value

    @property
    def reviewed(self) -> bool:
        """It may be sent as it is now: this version was approved, or sent before."""
        return self.current_version_id is not None and self.current_version_id in (self.approved_version_id, self.applied_version_id)

    def approve(self) -> None:
        self.status, self.approved_version_id = "approved", self.current_version_id

    def check_approval(self) -> bool:
        """Back to Review when its status says it can be sent, but nobody approved it as it is now. True when it went."""
        if self.status not in ("approved", "stale", "taken_over") or self.current_version_id is None or self.reviewed:
            return False
        self.status = "needs_review"
        return True

    def off_server(self) -> str:
        """Its status when it isn't on the server and nothing is going on with it."""
        if self.current_version_id is None:
            return "none"
        return "approved" if self.current_version_id == self.approved_version_id else "needs_review"


class CardVersion(Base):
    __tablename__ = "card_version"
    __table_args__ = (UniqueConstraint("card_id", "version_no", name="uq_card_version_no"), NEVER_REUSED_IDS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("card.id", ondelete="CASCADE"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    still_id: Mapped[int | None] = mapped_column(ForeignKey("still.id", ondelete="SET NULL"))
    layers: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    safe_zones: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    layout_source: Mapped[str] = mapped_column(String(20), nullable=False)  # vision_model / rules / user
    model_used: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)  # the model's "why", or the rule that decided
    flags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)  # things review should look at
    render_asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AIModel(Base):
    __tablename__ = "ai_model"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)  # openai_compatible / anthropic / google / ollama
    base_url: Mapped[str | None] = mapped_column(String(500))
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    api_key: Mapped[str | None] = mapped_column(Text)  # encrypted
    supports_vision: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Job(Base):
    __tablename__ = "job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # sync / fetch_stills / layout / ...
    card_id: Mapped[int | None] = mapped_column(ForeignKey("card.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False, index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    message: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Only for Fresh TMDB stills on a whole show (fresh_stills.py): the run it's part of (an event), the status its card goes
    # back to when nothing changes, and how it went.
    run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    was: Mapped[str | None] = mapped_column(String(20))
    # Someone asked for an ordinary layout meanwhile (a new Title style, say): the card gets that after this.
    then_lay_out: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))


class Event(Base):
    __tablename__ = "event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class User(Base):
    """The owner account (FrameTxt has one). Only an Argon2id hash of the password is kept."""

    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AuthSession(Base):
    """A signed-in browser. Only the SHA-256 of the cookie's token is stored."""

    __tablename__ = "auth_session"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    persistent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # False while a browser that signed in from outside the home network waits for "Yes, it was me".
    confirmed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    signed_in_with: Mapped[str] = mapped_column(String(10), default="password", server_default="password", nullable=False)  # or "provider"
    provider_name: Mapped[str | None] = mapped_column(String(200))  # the provider's, as it was called then


class LinkedIdentity(Base):
    """The owner's one account at the sign-in provider: issuer and subject together say who it is. The label
    (an email or username there) is only for showing."""

    __tablename__ = "linked_identity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), unique=True, nullable=False)
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))
    linked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SignInAttempt(Base):
    """A browser sent to the sign-in provider that isn't back yet (oidc_flow.py). `user_id` is the owner whose password
    was checked, to link their account; None for signing in, with the "Keep me signed in" choice. Only the SHA-256 of
    the state and of the browser's cookie is stored."""

    __tablename__ = "sign_in_attempt"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    persistent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    browser_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    nonce: Mapped[str] = mapped_column(String(64), nullable=False)
    verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
