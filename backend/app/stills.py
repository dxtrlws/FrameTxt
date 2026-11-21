"""Collect candidate stills for an episode.

Sources, in the order they're tried:
1. TMDB episode stills (needs a TMDB key). Tried first by default: Plex thumbnails
   are sometimes replaced by other apps (or, later, by FrameTxt itself).
2. Plex's current thumbnail, unless switched off in Settings or the library is
   spoiler-safe (Plex may have picked any frame of the episode).
3. Frames grabbed from the video file with ffmpeg (needs /media mapped), only when
   1-2 gave nothing good, since it's the slowest.
You can also fetch fresh TMDB stills for a card, or pick a still by hand.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assets, media
from .imaging.quality import assess
from .models import Episode, Show, Still
from .plex.client import PlexClient, PlexError
from .tmdb import TMDB, TMDBError

log = logging.getLogger("frametxt.stills")

GOOD_ENOUGH = 0.62  # stop looking once a still scores this well
SOURCES = ("tmdb", "plex", "frame")


def source_bonus(source: str, prefer: str) -> float:
    """Nudge the preferred source ahead of a slightly sharper still from elsewhere."""
    if source == prefer:
        return 0.12
    return {"frame": -0.02}.get(source, 0.0)


@dataclass
class StillSources:
    plex: PlexClient | None
    tmdb: TMDB | None
    plex_prefix: str | None
    media_root: Path
    spoiler_safe: bool = False
    frames_enabled: bool = True
    use_plex: bool = True  # Settings: "Use Plex's current thumbnails"
    prefer: str = "tmdb"  # "tmdb" or "plex"

    def allowed(self, source: str) -> bool:
        if source == "plex":
            return self.use_plex and not self.spoiler_safe
        return True


@dataclass
class Gathered:
    stills: list[Still]
    notes: list[str] = field(default_factory=list)  # why a source gave nothing


def _store(db: Session, episode: Episode, source: str, data: bytes, prefer: str = "tmdb") -> Still | None:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except OSError:
        return None
    q = assess(img)
    if q.reject:
        log.debug("Rejected %s still for episode %s: %s", source, episode.id, q.reject)
        return None
    asset = assets.save_image(db, "still", data)
    existing = db.scalars(select(Still).where(Still.episode_id == episode.id, Still.asset_id == asset.id)).first()
    if existing is not None:
        return None if existing.hidden else existing  # deleted by the user: don't bring it back
    still = Still(
        episode_id=episode.id,
        source=source,
        asset_id=asset.id,
        width=q.width,
        height=q.height,
        quality_score=round(min(1.0, q.score + source_bonus(source, prefer)), 3),
        chosen=False,
    )
    db.add(still)
    db.commit()  # release the write lock before the next download
    return still


def _best(stills: list[Still]) -> float:
    return max((s.quality_score or 0.0 for s in stills), default=0.0)


def gather(
    db: Session, episode: Episode, show: Show, src: StillSources, *, refresh: bool | set[str] = False
) -> Gathered:
    """Stills for the episode. `refresh=True` fetches every source again;
    a set like {"tmdb"} re-fetches just those sources and keeps the rest."""
    refresh_set: set[str] = set(SOURCES) if refresh is True else set(refresh or ())
    have = [s for s in db.scalars(select(Still).where(Still.episode_id == episode.id, Still.hidden.is_(False))) if src.allowed(s.source)]
    if not refresh_set and have:
        return Gathered(have)

    out: list[Still] = [s for s in have if s.source not in refresh_set]
    notes: list[str] = []

    def fetch_tmdb() -> None:
        if src.tmdb is None:
            notes.append("no_tmdb_key")
            return
        if episode.number is None:
            return
        try:
            if show.tmdb_id is None:
                show.tmdb_id = src.tmdb.find_show(tvdb_id=show.tvdb_id, imdb_id=show.imdb_id)
                db.commit()
            if show.tmdb_id is None:
                notes.append("tmdb_show_not_found")
                return
            found = 0
            for st in src.tmdb.episode_stills(show.tmdb_id, episode.season, episode.number)[:4]:
                s = _store(db, episode, "tmdb", src.tmdb.download(st.file_path), src.prefer)
                if s and s not in out:
                    out.append(s)
                    found += 1
            if not found:
                notes.append("tmdb_no_stills")
        except TMDBError as exc:
            notes.append(f"tmdb: {exc}")
            if exc.kind == "unauthorized":
                raise

    def fetch_plex() -> None:
        if src.plex is None or not episode.plex_thumb_url or not src.allowed("plex"):
            return
        try:
            # Once FrameTxt has sent a card to Plex, Plex's thumbnail is that card: use the backed-up original.
            backup = db.get(assets.Asset, episode.original_thumb_asset_id) if episode.original_thumb_asset_id else None
            if backup is not None and assets.abs_path(backup).exists():
                data = assets.abs_path(backup).read_bytes()
            else:
                data = src.plex.image(episode.plex_thumb_url).content
            s = _store(db, episode, "plex", data, src.prefer)
            if s and s not in out:
                out.append(s)
            elif not s:
                notes.append("plex_thumb_unusable")
        except PlexError as exc:
            notes.append(f"plex: {exc}")

    def fetch_frames() -> None:
        if not src.frames_enabled:
            return
        path = media.map_path(episode.file_path, src.plex_prefix, src.media_root)
        if path is None or not path.is_file():
            notes.append("video_file_not_in_media")
            return
        if not media.tools_available():
            notes.append("ffmpeg_missing")
            return
        try:
            duration = (episode.duration_ms or 0) / 1000 or media.probe_duration(path)
            for t in media.frame_times(duration, src.spoiler_safe):
                s = _store(db, episode, "frame", media.grab_frame(path, t), src.prefer)
                if s and s not in out:
                    out.append(s)
        except media.MediaError as exc:
            notes.append(f"frames: {exc}")

    fetchers = {"tmdb": fetch_tmdb, "plex": fetch_plex}
    for source in ("tmdb", "plex") if src.prefer == "tmdb" else ("plex", "tmdb"):
        if source in refresh_set or not any(s.source == source for s in out):
            fetchers[source]()
    has_frames = any(s.source == "frame" for s in out)
    if "frame" in refresh_set or (_best(out) < GOOD_ENOUGH and not has_frames):
        fetch_frames()

    return Gathered(out, notes)
