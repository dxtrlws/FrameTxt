"""Collect candidate stills for an episode, cheapest source first.

1. Plex's current thumbnail (skipped in spoiler-safe mode: Plex may have picked
   any frame of the episode).
2. TMDB episode stills (needs a TMDB key).
3. Frames grabbed from the video file with ffmpeg (needs /media mapped). Only
   used when 1-2 gave nothing good, since it's the slowest.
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
SOURCE_BONUS = {"tmdb": 0.04, "plex": 0.0, "frame": -0.02}


@dataclass
class StillSources:
    plex: PlexClient | None
    tmdb: TMDB | None
    plex_prefix: str | None
    media_root: Path
    spoiler_safe: bool = False
    frames_enabled: bool = True


@dataclass
class Gathered:
    stills: list[Still]
    notes: list[str] = field(default_factory=list)  # why a source gave nothing


def _store(db: Session, episode: Episode, source: str, data: bytes) -> Still | None:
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
        return existing
    still = Still(
        episode_id=episode.id,
        source=source,
        asset_id=asset.id,
        width=q.width,
        height=q.height,
        quality_score=round(min(1.0, q.score + SOURCE_BONUS.get(source, 0.0)), 3),
        chosen=False,
    )
    db.add(still)
    db.flush()
    return still


def _best(stills: list[Still]) -> float:
    return max((s.quality_score or 0.0 for s in stills), default=0.0)


def gather(db: Session, episode: Episode, show: Show, src: StillSources, *, refresh: bool = False) -> Gathered:
    if not refresh:
        have = list(db.scalars(select(Still).where(Still.episode_id == episode.id)))
        if src.spoiler_safe:
            have = [s for s in have if s.source != "plex"]
        if have:
            return Gathered(have)

    out: list[Still] = []
    notes: list[str] = []

    # 1. Plex thumbnail
    if src.plex is not None and episode.plex_thumb_url and not src.spoiler_safe:
        try:
            data = src.plex.image(episode.plex_thumb_url).content
            s = _store(db, episode, "plex", data)
            if s:
                out.append(s)
            else:
                notes.append("plex_thumb_unusable")
        except PlexError as exc:
            notes.append(f"plex: {exc}")

    # 2. TMDB stills
    if src.tmdb is not None and episode.number is not None:
        try:
            if show.tmdb_id is None:
                show.tmdb_id = src.tmdb.find_show(tvdb_id=show.tvdb_id, imdb_id=show.imdb_id)
            if show.tmdb_id is None:
                notes.append("tmdb_show_not_found")
            else:
                for st in src.tmdb.episode_stills(show.tmdb_id, episode.season, episode.number)[:3]:
                    s = _store(db, episode, "tmdb", src.tmdb.download(st.file_path))
                    if s:
                        out.append(s)
                if not any(s.source == "tmdb" for s in out):
                    notes.append("tmdb_no_stills")
        except TMDBError as exc:
            notes.append(f"tmdb: {exc}")
            if exc.kind == "unauthorized":
                raise

    # 3. Frames from the file
    if src.frames_enabled and _best(out) < GOOD_ENOUGH:
        path = media.map_path(episode.file_path, src.plex_prefix, src.media_root)
        if path is None or not path.is_file():
            notes.append("video_file_not_in_media")
        elif not media.tools_available():
            notes.append("ffmpeg_missing")
        else:
            try:
                duration = (episode.duration_ms or 0) / 1000 or media.probe_duration(path)
                for t in media.frame_times(duration, src.spoiler_safe):
                    s = _store(db, episode, "frame", media.grab_frame(path, t))
                    if s:
                        out.append(s)
            except media.MediaError as exc:
                notes.append(f"frames: {exc}")

    return Gathered(out, notes)
