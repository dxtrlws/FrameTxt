"""Background sync: mirror the enabled Plex TV libraries into the database.

Each enabled library is read with two paged requests (all shows, all episodes),
then upserted by Plex rating key. Shows and episodes Plex no longer has are
removed, unless FrameTxt has already made a card for them.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import events, plex_apply, plex_service
from .db import session_scope
from .models import Card, Episode, Job, Library, Show, utcnow
from .plex.client import PlexError
from .plex.parse import EpisodeInfo, ShowInfo
from .titles import is_placeholder_title

log = logging.getLogger("frametxt.sync")

_start_lock = threading.Lock()
_CHUNK = 500


@dataclass
class SyncCounts:
    shows: int = 0
    episodes: int = 0
    new_episodes: int = 0
    waiting_titles: int = 0
    kometa_overlays: int = 0
    removed_episodes: int = 0
    removed_shows: int = 0
    libraries: list[str] = field(default_factory=list)


def _chunks(items: Sequence[str], size: int = _CHUNK) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def upsert_library(
    db: Session, library_id: int, shows: list[ShowInfo], episodes: list[EpisodeInfo], stamp: datetime, counts: SyncCounts
) -> None:
    """Write one library's shows and episodes. Pure DB work, so it can be tested without Plex."""
    show_keys = [s.rating_key for s in shows]
    by_key: dict[str, Show] = {}
    for chunk in _chunks(show_keys):
        for row in db.scalars(select(Show).where(Show.rating_key.in_(chunk))):
            by_key[row.rating_key] = row

    for info in shows:
        row = by_key.get(info.rating_key)
        if row is None:
            row = Show(rating_key=info.rating_key, library_id=library_id, title=info.title)
            db.add(row)
            by_key[info.rating_key] = row
        row.library_id = library_id
        row.title = info.title
        row.sort_title = info.sort_title
        row.year = info.year
        row.genres = list(info.genres)
        row.poster_path = info.poster_path
        row.tmdb_id = info.tmdb_id
        row.tvdb_id = info.tvdb_id
        row.imdb_id = info.imdb_id
        row.last_seen_at = stamp
    db.flush()
    counts.shows += len(shows)

    ep_keys = [e.rating_key for e in episodes]
    eps: dict[str, Episode] = {}
    for chunk in _chunks(ep_keys):
        for row in db.scalars(select(Episode).where(Episode.rating_key.in_(chunk))):
            eps[row.rating_key] = row

    for info in episodes:
        show = by_key.get(info.show_rating_key)
        if show is None:
            continue  # episode of a show Plex didn't list (shouldn't happen); skip it
        row = eps.get(info.rating_key)
        if row is None:
            row = Episode(rating_key=info.rating_key, show_id=show.id)
            db.add(row)
            eps[info.rating_key] = row
            counts.new_episodes += 1
        row.show_id = show.id
        row.season = info.season
        row.number = info.number
        row.title = info.title
        row.air_date = info.air_date
        row.plex_thumb_url = info.thumb_path
        row.file_path = info.file_path
        row.duration_ms = info.duration_ms
        row.kometa_overlay = info.has_kometa_overlay
        row.last_seen_at = stamp
        counts.episodes += 1
        if is_placeholder_title(info.title):
            counts.waiting_titles += 1
        if info.has_kometa_overlay:
            counts.kometa_overlays += 1
    db.flush()


def prune(db: Session, library_ids: list[int], stamp: datetime, counts: SyncCounts) -> None:
    """Remove what Plex no longer has (episodes with a FrameTxt card are kept)."""
    if not library_ids:
        return
    show_ids = select(Show.id).where(Show.library_id.in_(library_ids))
    has_card = select(Card.episode_id)
    stale_eps = (
        delete(Episode)
        .where(Episode.show_id.in_(show_ids), Episode.last_seen_at < stamp, Episode.id.not_in(has_card))
        .execution_options(synchronize_session=False)
    )
    counts.removed_episodes += db.execute(stale_eps).rowcount or 0
    has_eps = select(Episode.show_id)
    stale_shows = (
        delete(Show)
        .where(Show.library_id.in_(library_ids), Show.last_seen_at < stamp, Show.id.not_in(has_eps))
        .execution_options(synchronize_session=False)
    )
    counts.removed_shows += db.execute(stale_shows).rowcount or 0


# -- jobs --------------------------------------------------------------------


def running_job(db: Session) -> Job | None:
    return db.scalars(
        select(Job).where(Job.type == "sync", Job.status.in_(("queued", "running"))).order_by(Job.id.desc())
    ).first()


def latest_job(db: Session) -> Job | None:
    return db.scalars(select(Job).where(Job.type == "sync").order_by(Job.id.desc())).first()


def start_sync(reason: str = "manual", *, background: bool = True) -> int:
    """Queue a sync and run it in a background thread. Returns the job id
    (the existing one if a sync is already running)."""
    with _start_lock:
        with session_scope() as db:
            job = running_job(db)
            if job is not None:
                return job.id
            job = Job(type="sync", status="queued", message=f"Starting ({reason})")
            db.add(job)
            db.flush()
            job_id = job.id
        if background:
            threading.Thread(target=run_sync, args=(job_id,), name=f"sync-{job_id}", daemon=True).start()
        else:
            run_sync(job_id)
        return job_id


def _update_job(job_id: int, **fields) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            for k, v in fields.items():
                setattr(job, k, v)


def run_sync(job_id: int) -> None:
    started = time.monotonic()
    counts = SyncCounts()
    _update_job(job_id, status="running", started_at=utcnow(), progress=0.0, message="Connecting to Plex", attempts=1)
    try:
        with session_scope() as db:
            server = plex_service.current_server(db)
            if server is None:
                raise PlexError("No Plex server is connected yet", kind="not_configured")
            client = plex_service.client_for(db, server)
            plex_service.refresh_libraries(db, server, client)
            libs = [
                (lib.id, lib.plex_key, lib.title)
                for lib in db.scalars(
                    select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)).order_by(Library.title)
                )
            ]
            events.log(db, "job", "sync_started", job_id, libraries=[t for _, _, t in libs])

        stamp = utcnow()
        total = max(len(libs), 1)
        for i, (lib_id, key, title) in enumerate(libs):
            _update_job(job_id, progress=i / total, message=f"Reading shows in {title}")
            shows = list(client.shows(key))
            _update_job(job_id, progress=(i + 0.4) / total, message=f"Reading episodes in {title}")
            episodes = list(client.episodes(key))
            _update_job(job_id, progress=(i + 0.8) / total, message=f"Saving {title}")
            with session_scope() as db:
                upsert_library(db, lib_id, shows, episodes, stamp, counts)
            counts.libraries.append(title)

        with session_scope() as db:
            prune(db, [lib_id for lib_id, _, _ in libs], stamp, counts)
            server = plex_service.current_server(db)
            if server is not None:
                server.last_sync_at = stamp
            summary = {
                "shows": counts.shows,
                "episodes": counts.episodes,
                "new_episodes": counts.new_episodes,
                "waiting_titles": counts.waiting_titles,
                "kometa_overlays": counts.kometa_overlays,
                "removed_episodes": counts.removed_episodes,
                "removed_shows": counts.removed_shows,
                "libraries": counts.libraries,
                "seconds": round(time.monotonic() - started, 1),
            }
            events.log(db, "job", "sync_finished", job_id, **summary)
            job = db.get(Job, job_id)
            assert job is not None
            job.status = "succeeded"
            job.progress = 1.0
            job.finished_at = utcnow()
            job.message = f"{counts.shows} shows · {counts.episodes} episodes"

        # Cards on Plex: did another app or a person replace any of them since?
        try:
            result = plex_apply.check_applied(client)
            if result["changed"]:
                with session_scope() as db:
                    events.log(db, "job", "plex_check", job_id, **result)
        except Exception:  # noqa: BLE001 - the check never fails a sync
            log.exception("Checking the cards on Plex failed")
    except PlexError as exc:
        log.warning("Sync %s failed: %s", job_id, exc)
        _fail(job_id, str(exc), exc.kind)
    except Exception as exc:  # noqa: BLE001 - record any crash on the job instead of losing it
        log.exception("Sync %s crashed", job_id)
        _fail(job_id, f"Unexpected error: {exc.__class__.__name__}: {exc}", "error")


def _fail(job_id: int, message: str, kind: str) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            job.status = "failed"
            job.error = message
            job.message = kind
            job.finished_at = utcnow()
        events.log(db, "job", "sync_failed", job_id, error=message, kind=kind)


def recover_interrupted_jobs() -> None:
    """A job still 'running' at startup was cut off by a restart."""
    with session_scope() as db:
        for job in db.scalars(select(Job).where(Job.type == "sync", Job.status.in_(("queued", "running")))):
            job.status = "failed"
            job.error = "FrameTxt restarted while this was running"
            job.message = "interrupted"
            job.finished_at = utcnow()


class SyncScheduler:
    """Runs a sync every `hours` hours while a server is connected (0 turns it off)."""

    def __init__(self, hours: float) -> None:
        self.hours = hours
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.hours <= 0 or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="sync-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        interval = self.hours * 3600
        while not self._stop.wait(60):
            try:
                with session_scope() as db:
                    server = plex_service.current_server(db)
                    if server is None:
                        continue
                    last = server.last_sync_at
                    enabled = db.scalars(
                        select(Library.id).where(Library.server_id == server.id, Library.enabled.is_(True))
                    ).first()
                    recent = latest_job(db)
                    last_attempt = (recent.finished_at or recent.created_at) if recent is not None else None
                if enabled is None:
                    continue
                # After a failure (e.g. Plex is down) wait 15 minutes before trying again.
                if last_attempt is not None and (utcnow() - last_attempt).total_seconds() < 900:
                    continue
                if last is None or (utcnow() - last).total_seconds() >= interval:
                    start_sync("scheduled")
            except Exception:  # noqa: BLE001
                log.exception("Scheduled sync check failed")
