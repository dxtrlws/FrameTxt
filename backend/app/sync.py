"""Background sync: mirror the enabled Plex TV libraries into the database.

Each enabled library is read with two paged requests (all shows, all episodes),
then upserted by Plex rating key. Shows and episodes Plex no longer has are
removed, unless FrameTxt has already made a card for them.

New episodes of a show that already has cards are laid out right after the sync, with
the show's Title style (Settings can turn this off). An episode that arrives with a
placeholder title ("Episode 5") is laid out on the sync where it gets its real title.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import aura, events, notify, plex_apply, servers, settings_store, worker
from .db import session_scope
from .models import Card, Episode, Job, Library, Show, utcnow
from .servers.base import EpisodeInfo, ServerError, ShowInfo
from .titles import is_placeholder_title, waiting_ids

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
    # Episodes that are new, or just got their real title: candidates for an automatic layout.
    fresh: list[int] = field(default_factory=list)


def _chunks(items: Sequence[str], size: int = _CHUNK) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _arrived(info: EpisodeInfo, stamp: datetime) -> datetime | None:
    """The server's added date, never later than now (a wrong clock on the server)."""
    return min(info.added_at, stamp) if info.added_at else None


def upsert_library(
    db: Session, library_id: int, shows: list[ShowInfo], episodes: list[EpisodeInfo], stamp: datetime, counts: SyncCounts, *,
    first: bool = False,
) -> None:
    """Write one library's shows and episodes. Pure DB work, so it can be tested without Plex."""
    show_keys = [s.remote_id for s in shows]
    by_key: dict[str, Show] = {}
    for chunk in _chunks(show_keys):
        for row in db.scalars(select(Show).where(Show.remote_id.in_(chunk))):
            by_key[row.remote_id] = row

    for info in shows:
        row = by_key.get(info.remote_id)
        if row is None:
            row = Show(remote_id=info.remote_id, library_id=library_id, title=info.title)
            db.add(row)
            by_key[info.remote_id] = row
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

    # When each episode arrived (Library: New this week): the server's own "added" date when it gives one,
    # filled in for episodes from before 2.0.1 too. Without one, a later sync's find time; a library's
    # first sync finds every episode, so none of those count as new.
    known = None if first else db.scalar(select(Episode.id).join(Show, Show.id == Episode.show_id).where(Show.library_id == library_id).limit(1))
    ep_keys = [e.remote_id for e in episodes]
    eps: dict[str, Episode] = {}
    for chunk in _chunks(ep_keys):
        for row in db.scalars(select(Episode).where(Episode.remote_id.in_(chunk))):
            eps[row.remote_id] = row

    fresh: list[Episode] = []
    seen: list[Episode] = []
    for info in episodes:
        show = by_key.get(info.show_remote_id)
        if show is None:
            continue  # episode of a show Plex didn't list (shouldn't happen); skip it
        row = eps.get(info.remote_id)
        if row is None:
            row = Episode(remote_id=info.remote_id, show_id=show.id)
            row.first_seen_at = _arrived(info, stamp) or (stamp if known is not None else None)
            db.add(row)
            eps[info.remote_id] = row
            counts.new_episodes += 1
            fresh.append(row)
        elif is_placeholder_title(row.title) and not is_placeholder_title(info.title):
            fresh.append(row)  # the real title arrived: it can be laid out now
        if row.first_seen_at is None:
            row.first_seen_at = _arrived(info, stamp)
        row.show_id = show.id
        row.season = info.season
        row.number = info.number
        row.title = info.title
        row.air_date = info.air_date
        row.server_thumb = info.thumb_ref
        row.file_path = info.file_path
        row.duration_ms = info.duration_ms
        row.kometa_overlay = info.has_kometa_overlay
        row.last_seen_at = stamp
        counts.episodes += 1
        seen.append(row)
        if info.has_kometa_overlay:
            counts.kometa_overlays += 1
    db.flush()
    waiting = waiting_ids(db, seen)
    counts.waiting_titles += sum(1 for row in seen if row.id in waiting)
    if not first:
        counts.fresh.extend(row.id for row in fresh)


def auto_layout_on(db: Session) -> bool:
    return settings_store.get(db, settings_store.AUTO_LAYOUT_KEY, "1") != "0"


def queue_new_episodes(db: Session, episode_ids: list[int]) -> dict:
    """Lay out these episodes when their show already has cards (the show's style is set),
    so a new episode looks like the rest. Shows never laid out, and skipped shows or seasons, are left alone. So are
    episodes with an artist's card (aura.py); ones that give the artist time first are held until that's over."""
    episode_ids = list(dict.fromkeys([*episode_ids, *aura.waited(db)]))
    if not episode_ids:
        return {"queued": 0, "shows": []}
    laid_out = set(
        db.scalars(select(Episode.show_id).join(Card, Card.episode_id == Episode.id).where(Card.current_version_id.is_not(None)))
    )
    eps = [
        ep
        for start in range(0, len(episode_ids), _CHUNK)
        for ep in db.scalars(select(Episode).where(Episode.id.in_(episode_ids[start : start + _CHUNK])))
        if (ep.card is None or ep.card.current_version_id is None) and not ep.show.skips(ep.season)
    ]
    eps, held = aura.hold(db, eps)
    if held:
        log.info("%d new episodes held to give the artist time first", held)
    eps = [ep for ep in eps if ep.show_id in laid_out]
    if not eps:
        return {"queued": 0, "shows": []}
    result = worker.enqueue_layout(db, eps, auto=True)
    waiting = waiting_ids(db, eps)
    shows = sorted({ep.show.title for ep in eps if ep.id not in waiting}) if result["queued"] else []
    return {"queued": result["queued"], "shows": shows}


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


_again = threading.Event()  # a sync was asked for while one was running: run once more after it


def start_sync(reason: str = "manual", *, background: bool = True, again_if_running: bool = False) -> int:
    """Queue a sync and run it in a background thread. Returns the job id
    (the existing one if a sync is already running). With `again_if_running`, a sync that is
    already running is followed by one more, so something Plex just added isn't missed."""
    with _start_lock:
        with session_scope() as db:
            job = running_job(db)
            if job is not None:
                if again_if_running:
                    _again.set()
                return job.id
            job = Job(type="sync", status="queued", message=f"Starting ({reason})")
            db.add(job)
            db.flush()
            job_id = job.id
        if background:
            threading.Thread(target=_run_then_again, args=(job_id,), name=f"sync-{job_id}", daemon=True).start()
        else:
            _run_then_again(job_id)
        return job_id


def _run_then_again(job_id: int) -> None:
    run_sync(job_id)
    if _again.is_set():
        _again.clear()
        start_sync("again", background=False)


def _update_job(job_id: int, **fields) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            for k, v in fields.items():
                setattr(job, k, v)


_running: set[int] = set()  # syncs that are still at work, also on what comes after their job is done (the change checks)


def busy(db: Session) -> bool:
    return bool(_running) or running_job(db) is not None


def run_sync(job_id: int) -> None:
    _running.add(job_id)
    try:
        _run_sync(job_id)
    finally:
        _running.discard(job_id)


def _run_sync(job_id: int) -> None:
    started = time.monotonic()
    counts = SyncCounts()
    _update_job(job_id, status="running", started_at=utcnow(), progress=0.0, message="Connecting to the media server", attempts=1)
    try:
        with session_scope() as db:
            server = servers.current_server(db)
            if server is None:
                raise ServerError("No media server is connected yet", kind="not_configured")
            client = servers.client_for(db, server)
            servers.refresh_libraries(db, server, client)
            first = server.last_sync_at is None  # nothing it finds is new, also after this became the main server
            libs = [
                (lib.id, lib.remote_key, lib.title)
                for lib in db.scalars(
                    select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)).order_by(Library.title)
                )
            ]
            events.log(db, "job", "sync_started", job_id, libraries=[t for _, _, t in libs])
            log.info("Sync %s: reading %d libraries from %s", job_id, len(libs), server.name)

        stamp = utcnow()
        total = max(len(libs), 1)
        for i, (lib_id, key, title) in enumerate(libs):
            _update_job(job_id, progress=i / total, message=f"Reading shows in {title}")
            shows = list(client.shows(key))
            _update_job(job_id, progress=(i + 0.4) / total, message=f"Reading episodes in {title}")
            episodes = list(client.episodes(key))
            _update_job(job_id, progress=(i + 0.8) / total, message=f"Saving {title}")
            before = counts.new_episodes
            with session_scope() as db:
                upsert_library(db, lib_id, shows, episodes, stamp, counts, first=first)
            counts.libraries.append(title)
            log.info("Sync %s: %s has %d shows and %d episodes (%d new)", job_id, title, len(shows), len(episodes), counts.new_episodes - before)

        with session_scope() as db:
            prune(db, [lib_id for lib_id, _, _ in libs], stamp, counts)
            server = servers.current_server(db)
            if server is not None:
                server.last_sync_at = stamp

        # Artists' cards in AURA, before new episodes are laid out (talks to AURA: no open transaction)
        try:
            aura.refresh(client, say=lambda m: _update_job(job_id, message=m))
        except Exception:  # noqa: BLE001 - AURA never fails a sync
            log.exception("Checking AURA failed")

        with session_scope() as db:
            summary = {
                "shows": counts.shows,
                "episodes": counts.episodes,
                "new_episodes": counts.new_episodes,
                "waiting_titles": counts.waiting_titles,
                "kometa_overlays": counts.kometa_overlays,
                "removed_episodes": counts.removed_episodes,
                "removed_shows": counts.removed_shows,
                "libraries": counts.libraries,
                "auto_layout": 0,
                "seconds": round(time.monotonic() - started, 1),
            }
            if auto_layout_on(db):
                auto = queue_new_episodes(db, counts.fresh)
                log.info("Sync %s: %d new or newly titled episodes, %d queued for layout", job_id, len(counts.fresh), auto["queued"])
                summary["auto_layout"] = auto["queued"]
                if auto["queued"]:
                    events.log(db, "job", "auto_layout", job_id, episodes=auto["queued"], shows=auto["shows"])
            events.log(db, "job", "sync_finished", job_id, **summary)
            job = db.get(Job, job_id)
            assert job is not None
            job.status = "succeeded"
            job.progress = 1.0
            job.finished_at = utcnow()
            job.message = f"{counts.shows} shows · {counts.episodes} episodes" + (
                f" · {summary['auto_layout']} new episodes queued" if summary["auto_layout"] else ""
            )

        notify.fixed("sync", "The sync works again", "The sync finished. Nothing else to do.", page="/", link_label="Open Library")

        # Cards on Plex: did another app or a person replace any of them since?
        try:
            result = plex_apply.check_applied(client)
            with session_scope() as db:
                settings_store.put(db, settings_store.SYNC_CHECK_KEY, json.dumps({"at": iso_now(), **result}))
                if result["changed"]:
                    events.log(db, "job", "plex_check", job_id, **result)
            log.info("Sync %s: checked %d cards on Plex, %d changed", job_id, result["checked"], result["changed"])
        except Exception:  # noqa: BLE001 - the check never fails a sync
            log.exception("Checking the cards on Plex failed")

        # The other servers that get every card: match their episodes, check what was sent there.
        from .servers import finish, links

        links.sync_extras(job_id)
        with session_scope() as db:
            finish.look_for_videos(db)
    except ServerError as exc:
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
    notify.problem("sync", "The sync didn't finish", f"{message.rstrip('.')}. FrameTxt tries again at the next sync.")


def recover_interrupted_jobs() -> None:
    """A job still 'running' at startup was cut off by a restart."""
    with session_scope() as db:
        for job in db.scalars(select(Job).where(Job.type == "sync", Job.status.in_(("queued", "running")))):
            job.status = "failed"
            job.error = "FrameTxt restarted while this was running"
            job.message = "interrupted"
            job.finished_at = utcnow()


def schedule_hours() -> float:
    """FRAMETXT_SYNC_HOURS: how often the scheduled sync runs until it's set in Settings → New episodes and schedules (0: off)."""
    try:
        return max(0.0, float(os.environ.get("FRAMETXT_SYNC_HOURS", "6")))
    except ValueError:
        return 6.0


def iso_now() -> str:
    return utcnow().isoformat(timespec="seconds") + "Z"


class SyncScheduler:
    """Runs the scheduled sync while a server is connected: every few hours or once a day at a set time, as
    picked in Settings → New episodes and schedules (schedules.py). Looks once a minute, so a change there counts at once."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="sync-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        from . import schedules

        while not self._stop.wait(60):
            try:
                with session_scope() as db:
                    server = servers.current_server(db)
                    if server is None:
                        continue
                    enabled = db.scalars(
                        select(Library.id).where(Library.server_id == server.id, Library.enabled.is_(True))
                    ).first()
                    recent = latest_job(db)
                    last_attempt = (recent.finished_at or recent.created_at) if recent is not None else None
                    due = schedules.sync_due(db, server.last_sync_at, utcnow())
                if enabled is None or not due:
                    continue
                # After a failure (e.g. Plex is down) wait 15 minutes before trying again.
                if last_attempt is not None and (utcnow() - last_attempt).total_seconds() < 900:
                    continue
                start_sync("scheduled")
            except Exception:  # noqa: BLE001
                log.exception("Scheduled sync check failed")
