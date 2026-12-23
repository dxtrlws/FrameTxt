"""Collect candidate stills for an episode.

Sources, in the order they're tried by default:
1. TMDB episode stills (needs a TMDB key). Tried first by default: Plex thumbnails
   are sometimes replaced by other apps (or, later, by FrameTxt itself).
2. Plex's current thumbnail, unless switched off in Settings or the library is
   spoiler-safe (Plex may have picked any frame of the episode). Never a card: an artist's
   (AURA), FrameTxt's own or another app's upload already has a title on it, so Plex's own
   pictures are used instead, also when such a card was saved as a still earlier.
3. Frames grabbed from the video file with ffmpeg (needs /media mapped), only when
   1-2 gave nothing good, since it's the slowest.
Settings → Stills → "Try first" can put Plex ahead of TMDB, or video frames first: then
frames are grabbed before anything else (even with frame grabs switched off) and TMDB /
Plex are only asked when no file was reachable or no frame was good. An episode that
already has stills but no frames gets frames on its next layout.
Last resort, when all of that gave no still at all (e.g. an episode TMDB doesn't
list, such as one only released on DVD): frames are grabbed even if frame grabs are
switched off, then Plex's thumbnail is used even if "Use Plex's current thumbnails"
is off (never for a spoiler-safe show). Stills found this way are listed in
Gathered.fallback so the card can say so.
You can also fetch fresh TMDB stills for a card, or pick a still by hand.
"""

from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assets, aura, media
from .imaging.quality import assess
from .models import ArtistCard, Card, Episode, Event, Show, Still
from .servers.base import ServerClient, ServerError
from .tmdb import TMDB, TMDBError

log = logging.getLogger("frametxt.stills")

GOOD_ENOUGH = 0.62  # stop looking once a still scores this well
SOURCES = ("tmdb", "plex", "frame")


def source_bonus(source: str, prefer: str) -> float:
    """Nudge the preferred source ahead of a slightly sharper still from elsewhere."""
    if source == prefer:
        return 0.12
    # A still you uploaded is the one you want: it comes first when the card is laid out again.
    return {"frame": -0.02, "upload": 0.5}.get(source, 0.0)


@dataclass
class StillSources:
    plex: ServerClient | None
    tmdb: TMDB | None
    plex_prefix: str | None
    media_root: Path
    spoiler_safe: bool = False
    frames_enabled: bool = True
    use_plex: bool = True  # Settings: "Use Plex's current thumbnails"
    prefer: str = "tmdb"  # "tmdb", "plex" or "frame" (Settings: "Try first")
    say: Callable[[str], None] | None = None  # progress for the Queue screen

    @property
    def frames_on(self) -> bool:
        """Frame grabs are on in Settings, or video frames are what to try first."""
        return self.frames_enabled or self.prefer == "frame"

    def allowed(self, source: str) -> bool:
        if source == "plex":
            return self.use_plex and not self.spoiler_safe
        return True

    def last_resort(self, source: str) -> bool:
        """May this source be used when nothing else gave a still, even though Settings skip it?"""
        if source == "plex":
            return not self.spoiler_safe  # a Plex thumbnail may show any moment of the episode
        return True


@dataclass
class Gathered:
    stills: list[Still]
    notes: list[str] = field(default_factory=list)  # why a source gave nothing
    fallback: set[str] = field(default_factory=set)  # sources used only because nothing else gave a still


class StillRejected(ValueError):
    """The image can't be used as a still (`reason`: too_small / black / flat / not_an_image)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def store_upload(db: Session, episode: Episode, data: bytes, source: str = "upload") -> Still:
    """A still you uploaded in the editor, or a frame you picked from the video (`source` "frame").
    A deleted one is brought back (you chose it again)."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (OSError, Image.DecompressionBombError) as exc:
        raise StillRejected("not_an_image") from exc
    q = assess(img)
    if q.reject:
        raise StillRejected(q.reject)
    asset = assets.save_image(db, "still", data)
    still = db.scalars(select(Still).where(Still.episode_id == episode.id, Still.asset_id == asset.id)).first()
    if still is None:
        still = Still(episode_id=episode.id, source=source, asset_id=asset.id, width=q.width, height=q.height, chosen=False)
        db.add(still)
    still.hidden = False
    still.quality_score = round(min(1.0, q.score + source_bonus("upload", "")), 3)  # picked by hand, like an upload
    db.flush()
    return still


def _shows_card(db: Session, episode: Episode) -> bool:
    """The server shows an artist's card or FrameTxt's own right now, as far as FrameTxt knows."""
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == episode.id)).first()
    if row is not None and row.on_server and row.judged_thumb == episode.server_thumb:
        return True
    card = db.scalars(select(Card).where(Card.episode_id == episode.id)).first()
    return card is not None and card.applied_version_id is not None and card.applied_thumb_url == episode.server_thumb


def _uploads(db: Session, episode: Episode, plex: ServerClient | None) -> list[str]:
    """The pictures apps uploaded for the episode. Empty when the server can't be asked or can't say (Jellyfin)."""
    if plex is None:
        return []
    remote_id = episode.remote_id
    db.commit()  # nothing held open while asking
    try:
        return [c["url"] for c in plex.thumb_choices(remote_id) if c["uploaded"]]
    except ServerError as exc:
        log.info("Episode %s: couldn't read its picture list (%s)", episode.id, exc)
        return []


def _put_back(db: Session, episode: Episode) -> bool:
    """Restore uploaded the original to the main server again, so its being an upload now doesn't say it was one."""
    stmt = select(Event.details).join(Card, Card.id == Event.entity_id).where(
        Event.entity_type == "card", Event.action == "card_restored", Card.episode_id == episode.id
    )
    return any(not (details or {}).get("server_id") for details in db.scalars(stmt))


def _original_uploaded(db: Session, episode: Episode, data: bytes, uploads: list[str]) -> bool:
    """The backed-up original was an app's upload. Kept with it; worked out for one backed up before 2.3."""
    if episode.original_uploaded is not None:
        return episode.original_uploaded
    return not _put_back(db, episode) and _uploaded(data, uploads)


def _uploaded(data: bytes, uploads: list[str]) -> bool:
    """Plex names an upload after the picture's SHA-1."""
    sha1 = hashlib.sha1(data, usedforsecurity=False).hexdigest()
    return any(sha1 in url for url in uploads)


def _without_cards(db: Session, episode: Episode, have: list[Still], plex: ServerClient | None) -> list[Still]:
    """The episode's stills, minus the server's pictures that turn out to be cards with a title on them."""
    if not any(s.source == "plex" for s in have):
        return have
    backup = db.get(assets.Asset, episode.original_thumb_asset_id) if episode.original_thumb_asset_id else None
    original = backup.sha256 if backup is not None else None
    artists = aura.original_is_artists(db, episode)
    uploads = _uploads(db, episode, plex)
    out = []
    for s in have:
        asset = db.get(assets.Asset, s.asset_id) if s.source == "plex" and s.asset_id else None
        if asset is not None:
            path = assets.abs_path(asset)
            data = path.read_bytes() if path.exists() else b""
            if asset.sha256 == original:
                card = artists or _original_uploaded(db, episode, data, uploads)
            else:
                card = _uploaded(data, uploads)
            if card:
                log.info("Episode %s: still %s is a card with a title on it; not used", episode.id, s.id)
                continue
        out.append(s)
    return out


def fetch_plex_choices(db: Session, episode: Episode, plex: ServerClient, prefer: str = "tmdb", limit: int = 8) -> tuple[list[Still], int]:
    """Download every thumbnail Plex offers for the episode that an app didn't upload (those carry
    text: FrameTxt's own cards, Kometa, other card makers). Returns (stills, how many were skipped
    as uploads). Commits after each download."""
    choices = plex.thumb_choices(episode.remote_id)
    shows_card = _shows_card(db, episode)  # the one shown is a card, also when the server can't say who put it there
    # A file next to the video can be a card too, also when it isn't the one shown: the artist's (AURA can save it there)
    # or FrameTxt's.
    file_is_card = shows_card or aura.original_is_artists(db, episode) or episode.local_thumb_path is not None
    theirs = [
        c for c in choices
        if not c["uploaded"] and not (shows_card and c["selected"]) and not (file_is_card and "local" in (c["provider"] or ""))
    ]
    skipped = len(choices) - len(theirs)
    out: list[Still] = []
    db.commit()  # nothing held open during downloads
    for c in theirs[:limit]:
        try:
            s = _store(db, episode, "plex", plex.choice_image(c["url"]).content, prefer)
        except ServerError:
            continue
        if s is not None and s not in out:
            out.append(s)
    return out, skipped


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
    sha = hashlib.sha256(data).hexdigest()
    deleted = select(Still.id).join(assets.Asset, assets.Asset.id == Still.asset_id).where(
        Still.episode_id == episode.id, Still.hidden.is_(True), assets.Asset.sha256 == sha
    )
    if db.scalars(deleted).first() is not None:
        return None  # deleted by the user (its file may have been freed in Storage): don't bring it back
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


@dataclass
class FrameGrab:
    stills: list[Still]  # every frame still of the episode, new ones included
    added: list[Still]
    problem: str | None = None  # no_path / not_mounted / not_found / ffmpeg_missing / ffmpeg
    detail: str | None = None


def locate_video(episode: Episode, src: StillSources) -> tuple[Path | None, str | None]:
    """The episode's video file under /media, or why there's none (no_path / not_mounted / not_found / ffmpeg_missing)."""
    if not episode.file_path:
        return None, "no_path"
    if not (src.media_root.is_dir() and any(src.media_root.iterdir())):
        return None, "not_mounted"
    path = media.locate(episode.file_path, src.plex_prefix, src.media_root)
    if path is None:
        return None, "not_found"
    if not media.tools_available():
        return None, "ffmpeg_missing"
    return path, None


def grab_frames(db: Session, episode: Episode, src: StillSources) -> FrameGrab:
    """Grab frames from the episode's video file now (asked for by hand, so even with frame
    grabs switched off in Settings). Each time it's asked again it samples other moments."""
    def frames() -> list[Still]:
        return list(db.scalars(select(Still).where(Still.episode_id == episode.id, Still.source == "frame", Still.hidden.is_(False))))

    have = frames()
    path, problem = locate_video(episode, src)
    if path is None:
        return FrameGrab(have, [], problem)
    rounds = len(db.scalars(select(Still.id).where(Still.episode_id == episode.id, Still.source == "frame")).all()) // 4
    offset = (0.0, 0.05, 0.025, 0.075)[rounds % 4]
    added: list[Still] = []
    try:
        duration = (episode.duration_ms or 0) / 1000 or media.probe_duration(path)
        for t in media.frame_times(duration, src.spoiler_safe, offset):
            s = _store(db, episode, "frame", media.grab_frame(path, t), src.prefer)
            if s and s.id not in {x.id for x in have} and s not in added:
                added.append(s)
    except media.MediaError as exc:
        return FrameGrab(frames(), added, "ffmpeg", str(exc))
    return FrameGrab(frames(), added)


def _best(stills: list[Still]) -> float:
    return max((s.quality_score or 0.0 for s in stills), default=0.0)


def gather(
    db: Session, episode: Episode, show: Show, src: StillSources, *, refresh: bool | set[str] = False
) -> Gathered:
    """Stills for the episode. `refresh=True` fetches every source again;
    a set like {"tmdb"} re-fetches just those sources and keeps the rest."""
    refresh_set: set[str] = set(SOURCES) if refresh is True else set(refresh or ())
    have = [s for s in db.scalars(select(Still).where(Still.episode_id == episode.id, Still.hidden.is_(False))) if src.allowed(s.source)]
    have = _without_cards(db, episode, have, src.plex)
    # With video frames first, an episode that has stills but no frames yet (e.g. stills fetched
    # before the setting changed, or by a Title style preview) gets frames now.
    wants_frames = src.prefer == "frame" and bool(episode.file_path) and not any(s.source == "frame" for s in have)
    if not refresh_set and have and not wants_frames:
        return Gathered(have)

    out: list[Still] = [s for s in have if s.source not in refresh_set]
    notes: list[str] = []
    fallback: set[str] = set()
    uploads_only: list[bool] = []  # the server's picture is an app's upload, not known to be a card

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

    def fetch_plex(last_resort: bool = False, cards_too: bool = False) -> None:
        if src.plex is None:
            notes.append("plex_not_connected")
            return
        if not episode.server_thumb:
            notes.append("plex_no_thumb")
            return
        if not src.allowed("plex") and not last_resort:
            notes.append("plex_spoiler_safe" if src.spoiler_safe else "plex_off")
            return
        try:
            # Once FrameTxt has sent a card to Plex, Plex's thumbnail is that card: use the backed-up original.
            backup = db.get(assets.Asset, episode.original_thumb_asset_id) if episode.original_thumb_asset_id else None
            if backup is not None and assets.abs_path(backup).exists():
                data = assets.abs_path(backup).read_bytes()
            else:
                backup = None
                data = src.plex.image(episode.server_thumb).content
            card = aura.original_is_artists(db, episode) if backup is not None else _shows_card(db, episode)
            uploads = [] if card or cards_too else _uploads(db, episode, src.plex)
            if card or cards_too:
                uploaded = False
            elif backup is not None:
                uploaded = _original_uploaded(db, episode, data, uploads)
            else:
                uploaded = _uploaded(data, uploads) or episode.server_thumb in uploads
            if card or uploaded:
                if "plex_card" not in notes:
                    notes.append("plex_card")
                if not card:
                    uploads_only.append(True)
                if src.prefer == "plex" or _best(out) < GOOD_ENOUGH:
                    out.extend(s for s in fetch_plex_choices(db, episode, src.plex, src.prefer, limit=4)[0] if s not in out)
                return
            s = _store(db, episode, "plex", data, src.prefer)
            if s and s not in out:
                out.append(s)
                if last_resort:
                    fallback.add("plex")
            elif not s:
                notes.append("plex_thumb_unusable")
        except ServerError as exc:
            notes.append(f"plex: {exc}")

    def fetch_frames(last_resort: bool = False) -> None:
        if not src.frames_on and not last_resort:
            notes.append("frames_off")
            return
        if last_resort and "frames_off" in notes:
            notes.remove("frames_off")  # tried anyway; the reason it gave nothing follows
        before = len(out)
        path = media.locate(episode.file_path, src.plex_prefix, src.media_root)
        if path is None:
            notes.append("video_file_not_in_media")
            return
        if not media.tools_available():
            notes.append("ffmpeg_missing")
            return
        if src.say:
            src.say("Grabbing frames from the video")
        try:
            duration = (episode.duration_ms or 0) / 1000 or media.probe_duration(path)
            for t in media.frame_times(duration, src.spoiler_safe):
                s = _store(db, episode, "frame", media.grab_frame(path, t), src.prefer)
                if s and s not in out:
                    out.append(s)
        except media.MediaError as exc:
            notes.append(f"frames: {exc}")
        if last_resort and len(out) > before and not src.frames_on:
            fallback.add("frame")

    fetchers = {"tmdb": fetch_tmdb, "plex": fetch_plex}
    if src.prefer == "frame":
        # Frames first; TMDB and Plex only when no file was reachable or no frame was good.
        if "frame" in refresh_set or not any(s.source == "frame" for s in out):
            fetch_frames()
        for source in ("tmdb", "plex"):
            good = bool(out) and _best(out) >= GOOD_ENOUGH
            if source in refresh_set or (not good and not any(s.source == source for s in out)):
                fetchers[source]()
    else:
        for source in ("tmdb", "plex") if src.prefer == "tmdb" else ("plex", "tmdb"):
            if source in refresh_set or not any(s.source == source for s in out):
                fetchers[source]()
        has_frames = any(s.source == "frame" for s in out)
        if "frame" in refresh_set or (_best(out) < GOOD_ENOUGH and not has_frames):
            fetch_frames()

    # Last resort: nothing at all yet (e.g. TMDB doesn't list the episode). Frames first,
    # since a Plex thumbnail may already carry another app's text.
    if not out and not src.frames_on:
        fetch_frames(last_resort=True)
    if not out and not src.allowed("plex") and src.last_resort("plex"):
        fetch_plex(last_resort=True)
    if not out and uploads_only:
        fetch_plex(last_resort=True, cards_too=True)

    return Gathered(out, notes, fallback)
