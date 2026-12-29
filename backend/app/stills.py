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
Settings → TMDB and stills → "Try first" can put Plex ahead of TMDB, or video frames first: then
frames are grabbed before anything else (even with frame grabs switched off) and TMDB /
Plex are only asked when no file was reachable or no frame was good. An episode that
already has stills but no frames gets frames on its next layout.
Last resort, when all of that gave no still at all (e.g. an episode TMDB doesn't
list, such as one only released on DVD): frames are grabbed even if frame grabs are
switched off, then Plex's thumbnail is used even if "Use Plex's current thumbnails"
is off (never for a spoiler-safe show). Stills found this way are listed in
Gathered.fallback so the card can say so.
You can also fetch fresh TMDB stills for a card, or pick a still by hand.

Black bars are cut off every still but an upload (imaging/bars.py), so the picture fills the card. The picture as it came
keeps its fingerprints on the still (`original_sha256`, `original_sha1`): they say whether it's one you deleted, one
the episode has already, or a card. A still from before that is replaced in the choices by a trimmed copy
(`trim_saved`), and stays as it was for the cards made from it.
"""

from __future__ import annotations

import hashlib
import io
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from PIL import Image
from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.orm import Session

from . import assets, aura, media
from .db import session_scope, write_alone_afresh
from .imaging import bars
from .imaging.quality import StillQuality, assess
from .models import ArtistCard, Card, Episode, Event, Show, Still
from .servers.base import ServerClient, ServerError
from .tmdb import TMDB, TMDBError, TMDBStill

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
    say: Callable[[str], None] | None = None  # progress for Activity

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
    silent: list[ServerError] = field(default_factory=list)  # the media server didn't answer, so it may have more


class StillRejected(ValueError):
    """The image can't be used as a still (`reason`: too_small / black / flat / not_an_image)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _sha1(data: bytes) -> str:
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def _judge(whole: Image.Image, cut: bytes | None) -> StillQuality:
    """How good the picture is without its bars."""
    return assess(whole) if cut is None else assess(Image.open(io.BytesIO(cut)), whole.size)


def _save(db: Session, data: bytes, cut: bytes | None, q: StillQuality) -> assets.Asset:
    """The still's file: the trimmed picture, as wide as it takes to fill a card, or the picture as it came."""
    return assets.save_image(db, "still", data) if cut is None else assets.save_image(db, "still", cut, max_width=q.width)


def store_upload(db: Session, episode: Episode, data: bytes, source: str = "upload", cut: bytes | None = None, checked: bool = True) -> Still:
    """A still you uploaded in the editor, kept exactly as it is, or a frame you picked from the video (`source` "frame",
    with `cut` and `checked` as in media.Frame). A deleted one is brought back (you chose it again)."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (OSError, Image.DecompressionBombError) as exc:
        raise StillRejected("not_an_image") from exc
    q = _judge(img, cut)
    if q.reject:
        raise StillRejected(q.reject)
    sha = hashlib.sha256(data).hexdigest()
    write_alone_afresh(db)  # the look through the library may be replacing this very picture
    still = next(iter(_offered_as(db, episode.id, sha, cut)), None) if source == "frame" else None
    if still is None:
        asset = _save(db, data, cut, q)
        still = db.scalars(select(Still).where(Still.episode_id == episode.id, Still.asset_id == asset.id)).first()
    if still is None:
        still = Still(
            episode_id=episode.id, source=source, asset_id=asset.id, width=q.width, height=q.height, chosen=False,
            original_sha256=sha, original_sha1=_sha1(data),
        )
        db.add(still)
    if source == "upload" or still.hidden or still.replaced:  # it's what you chose it as now, and an upload is never cut
        still.source = source
    still.hidden, still.replaced, still.bars_checked = False, False, checked
    still.quality_score = round(min(1.0, q.score + source_bonus("upload", "")), 3)  # picked by hand, like an upload
    db.flush()
    if source == "frame":  # another copy of it that was deleted doesn't count any more, now you picked it again
        deleted = select(Still).where(
            Still.episode_id == episode.id, Still.original_sha256 == sha, Still.source == "frame", Still.hidden.is_(True)
        )
        for s in db.scalars(deleted):
            s.hidden, s.replaced = False, True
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


def _original_uploaded(db: Session, episode: Episode, sha1: str, uploads: list[str]) -> bool:
    """The backed-up original was an app's upload. Kept with it; worked out for one backed up before 2.3."""
    if episode.original_uploaded is not None:
        return episode.original_uploaded
    return not _put_back(db, episode) and _uploaded(sha1, uploads)


def _uploaded(sha1: str, uploads: list[str]) -> bool:
    """Plex names an upload after the picture's SHA-1."""
    return any(sha1 in url for url in uploads)


def _bytes(asset: assets.Asset) -> bytes | None:
    path = assets.abs_path(asset)
    return path.read_bytes() if path.exists() else None


def _offered_as(db: Session, episode_id: int, sha256: str, cut: bytes | None) -> list[Still]:
    """The stills to choose from that are this picture already. With `cut`, only trimmed ones: an upload is never trimmed,
    so it doesn't stand in, and any other one had bars that weren't seen before, so it's replaced."""
    out = []
    same = select(Still, assets.Asset).join(assets.Asset, assets.Asset.id == Still.asset_id).where(
        Still.episode_id == episode_id, Still.original_sha256 == sha256, Still.offered()
    )
    for s, asset in db.execute(same).all():
        if not assets.abs_path(asset).exists():
            continue
        if cut is not None and asset.sha256 == sha256:
            s.replaced = s.source != "upload"
        else:
            out.append(s)
    return out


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
            sha1 = s.original_sha1 or _sha1(_bytes(asset) or b"")
            if s.original_sha256 == original:
                card = artists or _original_uploaded(db, episode, sha1, uploads)
            else:
                card = _uploaded(sha1, uploads)
            if card:
                log.info("Episode %s: still %s is a card with a title on it; not used", episode.id, s.id)
                continue
        out.append(s)
    return out


def fetch_plex_choices(db: Session, episode: Episode, plex: ServerClient, prefer: str = "tmdb", limit: int = 8, silent: list[ServerError] | None = None) -> tuple[list[Still], int]:
    """Download every thumbnail Plex offers for the episode that an app didn't upload (those carry
    text: FrameTxt's own cards, Kometa, other card makers). Returns (stills, how many were skipped
    as uploads). `silent` collects the errors of ones the server didn't answer about. Commits after each download."""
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
        except ServerError as exc:
            if silent is not None and exc.kind != "not_found":
                silent.append(exc)
            continue
        if s is not None and s not in out:
            out.append(s)
    return out, skipped


def _store(
    db: Session, episode: Episode, source: str, data: bytes, prefer: str = "tmdb", cut: bytes | None = None, checked: bool = True
) -> Still | None:
    """A picture found for the episode, without its black bars. For a video frame the caller looked for them (`cut` and
    `checked` as in media.Frame). None when it can't be used, or the user deleted it."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except OSError:
        return None
    if source != "frame" and (found := bars.of_picture(img)):
        cut = bars.to_jpeg(bars.trim(img, found))
    q = _judge(img, cut)
    if q.reject:
        log.debug("Rejected %s still for episode %s: %s", source, episode.id, q.reject)
        return None
    sha = hashlib.sha256(data).hexdigest()
    if have := _offered_as(db, episode.id, sha, cut):
        db.commit()
        return next((s for s in have if s.source == source), have[0])
    if db.scalars(select(Still).where(Still.episode_id == episode.id, Still.original_sha256 == sha, Still.hidden.is_(True))).first():
        return None  # deleted by the user (its file may have been freed in Storage): don't bring it back
    asset = _save(db, data, cut, q)
    still = Still(
        episode_id=episode.id,
        source=source,
        asset_id=asset.id,
        width=q.width,
        height=q.height,
        quality_score=round(min(1.0, q.score + source_bonus(source, prefer)), 3),
        chosen=False,
        original_sha256=sha,
        original_sha1=_sha1(data),
        bars_checked=checked,
    )
    db.add(still)
    db.commit()  # release the write lock before the next download
    return still


# -- stills saved before black bars were cut off --------------------------------------


MAX_COMPARED = 10  # frames held in memory at once


class _Cut(NamedTuple):
    picture: bytes
    quality: StillQuality
    better: float  # how much higher it scores than with its bars
    sha1: str  # of the file it was cut from


def _cut_saved(rows: list[tuple[Still, assets.Asset]], wanted: set[int]) -> dict[int, _Cut]:
    """What the `wanted` stills look like without their bars, by still id, for the ones that have any. `rows` are all the
    episode's stills. Reads files only."""
    whole = {s.id: a for s, a in rows if a.sha256 == s.original_sha256 and assets.abs_path(a).exists()}  # not trimmed yet

    def picture(still_id: int) -> Image.Image | None:
        try:
            return assets.open_image(whole[still_id])
        except OSError:
            return None

    # Frames of one video are compared, deleted ones too: they show the same bars.
    grabbed = [s for s, _ in rows if s.source == "frame" and s.id in whole]
    frames = [f for s in grabbed[-MAX_COMPARED:] if (f := picture(s.id))] if any(s.id in wanted for s in grabbed) else []
    out = {}
    for s, _ in rows:
        if s.id not in wanted or s.id not in whole or (img := picture(s.id)) is None:
            continue
        alike = [f for f in frames if f.size == img.size] if s.source == "frame" else []
        found = bars.of_frames(alike) if len(alike) >= bars.MIN_FRAMES else bars.of_picture(img)
        if found:
            cut = bars.to_jpeg(bars.trim(img, found))
            q = _judge(img, cut)
            out[s.id] = _Cut(cut, q, q.score - assess(img).score, _sha1(_bytes(whole[s.id]) or b""))
    return out


def _unchecked() -> ColumnElement[bool]:
    return and_(Still.offered(), Still.bars_checked.is_(False), Still.source != "upload")


def trim_saved(db: Session, episode_id: int) -> int:
    """Put a trimmed copy in the place of each of the episode's stills that has black bars, and return how many. The one
    it was cut from leaves the choices but stays as it is, for the cards made from it: they're drawn from it again.
    Commits what the session holds."""
    unchecked = select(Still).where(Still.episode_id == episode_id, _unchecked())
    wanted = {s.id for s in db.scalars(unchecked)}
    if not wanted:
        return 0
    stmt = select(Still, assets.Asset).join(assets.Asset, assets.Asset.id == Still.asset_id).where(Still.episode_id == episode_id)
    rows = [(s, a) for s, a in db.execute(stmt)]
    db.commit()  # nothing held open while the pictures are looked at
    cuts = _cut_saved(rows, wanted)
    write_alone_afresh(db)  # a layout and the look through the library can both be here
    trimmed = 0
    for s in list(db.scalars(unchecked)):
        if s.id not in wanted:
            continue  # saved meanwhile, so nobody looked at it
        s.bars_checked = True
        if s.id not in cuts:
            continue
        cut, q, better, sha1 = cuts[s.id]
        asset = _save(db, cut, cut, q)
        s.replaced = True
        db.add(Still(
            episode_id=episode_id, source=s.source, asset_id=asset.id, width=q.width, height=q.height,
            quality_score=None if s.quality_score is None else round(min(1.0, s.quality_score + better), 3), original_sha256=s.original_sha256, original_sha1=sha1, bars_checked=True,
            on_tmdb=s.on_tmdb, tmdb_new=s.tmdb_new,
        ))
        trimmed += 1
    db.commit()
    return trimmed


def in_choices(db: Session, still: Still) -> Still | None:
    """The still, or the trimmed copy that took its place (a page opened before that still names the old one). None when
    it was deleted."""
    if still.hidden:
        return None
    if not still.replaced:
        return still
    stmt = select(Still).where(
        Still.episode_id == still.episode_id, Still.original_sha256 == still.original_sha256, Still.offered()
    )
    return db.scalars(stmt.order_by((Still.source == still.source).desc(), Still.id.desc())).first()


class BarTrimmer:
    """Goes through the stills saved before black bars were cut off, once after the update (or after going back to an
    older backup), in the background. A layout does its own episode first, so nothing waits for this."""

    def __init__(self) -> None:
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="bar-trimmer", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        with session_scope() as db:
            episodes = list(db.scalars(select(Still.episode_id).where(_unchecked()).distinct()))
        trimmed = 0
        for episode_id in episodes:
            if self._stop.wait(0.05):  # leaves room for everything else on a small server
                return
            try:
                with session_scope() as db:
                    trimmed += trim_saved(db, episode_id)
            except Exception:  # noqa: BLE001 - the others can still be done; this one is tried at its next layout
                log.exception("Couldn't cut the black bars off the stills of episode %s", episode_id)
        if episodes:
            log.info("Looked for black bars on the stills of %s episodes: %s stills trimmed", len(episodes), trimmed)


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


def _frames_at(db: Session, episode: Episode, src: StillSources, path: Path, offset: float = 0.0) -> Iterator[Still]:
    """Stills from the video at the usual moments, as they're grabbed."""
    duration = (episode.duration_ms or 0) / 1000 or media.probe_duration(path)
    shape = media.video_shape(path, duration)
    for t in media.frame_times(duration, src.spoiler_safe, offset):
        f = media.grab_still(path, t, shape)
        s = _store(db, episode, "frame", f.whole, src.prefer, f.cut, f.checked)
        if s is not None:
            yield s


def grab_frames(db: Session, episode: Episode, src: StillSources) -> FrameGrab:
    """Grab frames from the episode's video file now (asked for by hand, so even with frame
    grabs switched off in Settings). Each time it's asked again it samples other moments."""
    def frames() -> list[Still]:
        return list(db.scalars(select(Still).where(Still.episode_id == episode.id, Still.source == "frame", Still.offered())))

    have = frames()
    path, problem = locate_video(episode, src)
    if path is None:
        return FrameGrab(have, [], problem)
    ever = select(Still.id).where(Still.episode_id == episode.id, Still.source == "frame", Still.replaced.is_(False))
    rounds = len(db.scalars(ever).all()) // 4
    offset = (0.0, 0.05, 0.025, 0.075)[rounds % 4]
    added: list[Still] = []
    try:
        for s in _frames_at(db, episode, src, path, offset):
            if s.id not in {x.id for x in have} and s not in added:
                added.append(s)
    except media.MediaError as exc:
        return FrameGrab(frames(), added, "ffmpeg", str(exc))
    return FrameGrab(frames(), added)


# -- TMDB ------------------------------------------------------------------------------


TMDB_AT_ONCE = 4  # its best ones: a popular episode has dozens
TMDB_MOST = 20  # looked at when no other has room for the text


def _listed(db: Session, episode: Episode, show: Show, tmdb: TMDB) -> list[TMDBStill] | None:
    """What TMDB has for the episode, its best first. None when it doesn't know the show."""
    if show.tmdb_id is None:
        show.tmdb_id = tmdb.find_show(tvdb_id=show.tvdb_id, imdb_id=show.imdb_id)
        db.commit()
    return None if show.tmdb_id is None else tmdb.episode_stills(show.tmdb_id, episode.season, episode.number)


def _keep_tmdb(db: Session, episode: Episode, data: bytes, prefer: str) -> Still | None:
    """`_store`, remembering that TMDB has the picture when it was there from another source."""
    s = _store(db, episode, "tmdb", data, prefer)
    if s is not None and s.source != "tmdb" and not s.on_tmdb:
        s.on_tmdb = True
        db.commit()
    return s


def has_file(asset: assets.Asset | None) -> bool:
    return asset is not None and assets.abs_path(asset).exists()


@dataclass
class TmdbLook:
    have: list[Still]  # every TMDB still there is to choose from
    new: list[Still]  # the ones TMDB added, that no card had its turn with
    rest: list[TMDBStill]  # listed, but not downloaded
    known_show: bool = True


def _seen_paths(known: list[str] | None, listed: list[TMDBStill], tried: list[TMDBStill], got: set[str]) -> list[str]:
    """What to remember: all TMDB ever listed, as it can leave one out for a while, but not one that couldn't be downloaded
    or opened now. At the first look nobody can tell which of the ones below the best are new, so they aren't."""
    asked = {st.file_path for st in tried}
    now = [st.file_path for st in listed if st.file_path in got or st.file_path not in asked]
    return list(dict.fromkeys([*(known or []), *now]))


def look_on_tmdb(db: Session, episode: Episode, show: Show, src: StillSources) -> TmdbLook:
    """Download TMDB's stills for the episode again: its best ones, and any it added since the last look. New are the pictures
    FrameTxt didn't have as a TMDB still, unless TMDB listed them before (votes only moved them up). Raises TMDBError when
    TMDB can't say, with nothing saved."""
    trim_saved(db, episode.id)
    db.commit()
    listed = _listed(db, episode, show, src.tmdb) if episode.number is not None else []
    known_show = listed is not None
    listed = listed or []
    known = episode.tmdb_listed
    best, others = listed[:TMDB_AT_ONCE], listed[TMDB_AT_ONCE:]
    added = [st for st in others if known is not None and st.file_path not in known][:TMDB_MOST]
    pictures = [(st.file_path, data) for st in (*best, *added) if (data := _download(src.tmdb, st)) is not None and _opens(data)]
    had = set(db.scalars(select(Still.original_sha256).where(Still.episode_id == episode.id, Still.from_tmdb())))
    for path, data in pictures:
        s = _keep_tmdb(db, episode, data, src.prefer)
        if s is not None and s.original_sha256 not in had and (known is None or path not in known):
            s.tmdb_new = True
    if known_show:
        episode.tmdb_listed = _seen_paths(known, listed, [*best, *added], {path for path, _ in pictures})
    db.commit()
    stmt = select(Still, assets.Asset).join(assets.Asset, assets.Asset.id == Still.asset_id).where(
        Still.episode_id == episode.id, Still.from_tmdb(), Still.offered()
    )
    have = [s for s, asset in db.execute(stmt) if has_file(asset)]
    return TmdbLook(have, [s for s in have if s.tmdb_new], [st for st in others if st not in added][:TMDB_MOST - TMDB_AT_ONCE], known_show)


def _opens(data: bytes) -> bool:
    """It's a whole picture, not one cut off on the way."""
    try:
        Image.open(io.BytesIO(data)).load()
    except (OSError, Image.DecompressionBombError):
        return False
    return True


def fetch_listed(db: Session, episode: Episode, src: StillSources, listed: TMDBStill) -> Still | None:
    """One more of the stills TMDB lists. None when it can't be used."""
    data = _download(src.tmdb, listed)
    return _keep_tmdb(db, episode, data, src.prefer) if data is not None else None


def _download(tmdb: TMDB, listed: TMDBStill) -> bytes | None:
    """The picture, or None when it's listed but gone."""
    try:
        return tmdb.download(listed.file_path)
    except TMDBError as exc:
        if exc.kind != "not_found":
            raise
        log.info("TMDB lists %s but doesn't have it", listed.file_path)
        return None


def _best(stills: list[Still]) -> float:
    return max((s.quality_score or 0.0 for s in stills), default=0.0)


def gather(
    db: Session, episode: Episode, show: Show, src: StillSources, *, refresh: bool | set[str] = False
) -> Gathered:
    """Stills for the episode. `refresh=True` fetches every source again;
    a set like {"tmdb"} re-fetches just those sources and keeps the rest."""
    refresh_set: set[str] = set(SOURCES) if refresh is True else set(refresh or ())
    trim_saved(db, episode.id)
    have = [s for s in db.scalars(select(Still).where(Still.episode_id == episode.id, Still.offered())) if src.allowed(s.source)]
    have = _without_cards(db, episode, have, src.plex)
    # With video frames first, an episode that has stills but no frames yet (e.g. stills fetched
    # before the setting changed, or by a Title style preview) gets frames now.
    wants_frames = src.prefer == "frame" and bool(episode.file_path) and not any(s.source == "frame" for s in have)
    if not refresh_set and have and not wants_frames:
        return Gathered(have)

    out: list[Still] = [s for s in have if s.source not in refresh_set]
    notes: list[str] = []
    fallback: set[str] = set()
    silent: list[ServerError] = []
    uploads_only: list[bool] = []  # the server's picture is an app's upload, not known to be a card

    def fetch_tmdb() -> None:
        if src.tmdb is None:
            notes.append("no_tmdb_key")
            return
        if episode.number is None:
            return
        try:
            listed = _listed(db, episode, show, src.tmdb)
            if listed is None:
                notes.append("tmdb_show_not_found")
                return
            found = 0
            got = set()
            for st in listed[:TMDB_AT_ONCE]:
                data = src.tmdb.download(st.file_path)
                got |= {st.file_path} if _opens(data) else set()
                s = _keep_tmdb(db, episode, data, src.prefer)
                if s and s not in out:
                    out.append(s)
                    found += 1
            if episode.tmdb_listed is None:
                episode.tmdb_listed = _seen_paths(None, listed, listed[:TMDB_AT_ONCE], got)
                db.commit()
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
                uploaded = _original_uploaded(db, episode, _sha1(data), uploads)
            else:
                uploaded = _uploaded(_sha1(data), uploads) or episode.server_thumb in uploads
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
            if exc.kind != "not_found":
                silent.append(exc)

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
            for s in _frames_at(db, episode, src, path):
                if s not in out:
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

    return Gathered(out, notes, fallback, silent)
