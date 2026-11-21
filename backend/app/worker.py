"""Background workers for card layout jobs, plus queue helpers (enqueue, pause, retry).

Jobs live in the `job` table, so the queue survives restarts. A small pool of
threads claims queued jobs one at a time.
"""

from __future__ import annotations

import json
import logging
import os
import threading

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import events, settings_store
from .ai.providers import AIError
from .db import session_scope
from .models import Card, Episode, Job, Show, utcnow
from .pipeline import PipelineError, run_card
from .plex.client import PlexError
from .titles import is_placeholder_title
from .tmdb import TMDBError

log = logging.getLogger("frametxt.worker")

# Failures that retrying can't fix until a setting changes (e.g. Plex signed out).
NO_RETRY_KINDS = {"unauthorized", "plex_unauthorized", "tmdb_unauthorized"}
BUSY_STATUSES = ("queued", "generating")
DONE_STATUSES = ("needs_review", "approved", "applied")

_claim_lock = threading.Lock()


# -- queue helpers -----------------------------------------------------------------


def _options(refresh_stills: bool | list[str], still_id: int | None, draw_art: bool | str = False) -> str | None:
    opts: dict = {}
    if draw_art:
        opts["draw_art"] = draw_art  # True, or "redraw" to replace existing art
    if refresh_stills:
        opts["refresh"] = True if refresh_stills is True else sorted(refresh_stills)
    if still_id is not None:
        opts["still_id"] = still_id
    return "opts:" + json.dumps(opts) if opts else None


def _parse_options(message: str | None) -> dict:
    if message and message.startswith("opts:"):
        try:
            return json.loads(message[5:])
        except ValueError:
            return {}
    return {"refresh": True} if message == "refresh" else {}


def enqueue_layout(
    db: Session,
    episodes: list[Episode],
    *,
    force: bool = False,
    refresh_stills: bool | list[str] = False,
    still_id: int | None = None,
    draw_art: bool | str = False,
) -> dict:
    """Queue layout for these episodes. Skips placeholder titles, cards already
    queued/running, and (unless force) cards that already have a layout."""
    queued = skipped_title = skipped_done = skipped_busy = 0
    for ep in episodes:
        if is_placeholder_title(ep.title):
            skipped_title += 1
            continue
        card = ep.card
        if card is None:
            card = Card(episode_id=ep.id, status="none")
            db.add(card)
            db.flush()
        if card.status in BUSY_STATUSES:
            skipped_busy += 1
            continue
        if card.status in DONE_STATUSES and not force:
            skipped_done += 1
            continue
        card.status = "queued"
        db.add(Job(type="layout", card_id=card.id, status="queued", message=_options(refresh_stills, still_id, draw_art)))
        queued += 1
    db.flush()
    if queued:
        wake()
    return {"queued": queued, "skipped_waiting_title": skipped_title, "skipped_done": skipped_done, "skipped_busy": skipped_busy}


def is_paused(db: Session) -> bool:
    return settings_store.get(db, settings_store.QUEUE_PAUSED_KEY) == "1"


def set_paused(db: Session, paused: bool) -> None:
    settings_store.put(db, settings_store.QUEUE_PAUSED_KEY, "1" if paused else "0")
    events.log(db, "queue", "queue_paused" if paused else "queue_resumed")
    if not paused:
        wake()


def retry_failed(db: Session, job_ids: list[int] | None = None) -> dict:
    """Re-queue failed layout jobs, except ones that need a setting fixed first."""
    stmt = select(Job).where(Job.type == "layout", Job.status == "failed")
    if job_ids:
        stmt = stmt.where(Job.id.in_(job_ids))
    retried = skipped = 0
    for job in db.scalars(stmt):
        if (job.message or "") in NO_RETRY_KINDS:
            skipped += 1
            continue
        job.status = "queued"
        job.error = None
        job.message = None
        job.finished_at = None
        if job.card_id:
            card = db.get(Card, job.card_id)
            if card is not None:
                card.status = "queued"
        retried += 1
    db.flush()
    if retried:
        wake()
    return {"retried": retried, "skipped_needs_fix": skipped}


def cancel_queued(db: Session, job_ids: list[int] | None = None) -> int:
    stmt = select(Job).where(Job.type == "layout", Job.status == "queued")
    if job_ids:
        stmt = stmt.where(Job.id.in_(job_ids))
    n = 0
    for job in db.scalars(stmt):
        job.status = "cancelled"
        job.finished_at = utcnow()
        card = db.get(Card, job.card_id) if job.card_id else None
        if card is not None and card.status == "queued":
            card.status = "needs_review" if card.current_version_id else "none"
        n += 1
    return n


def summary(db: Session) -> dict:
    counts = dict(
        db.execute(select(Job.status, func.count(Job.id)).where(Job.type == "layout").group_by(Job.status)).all()
    )
    return {
        "running": counts.get("running", 0),
        "queued": counts.get("queued", 0),
        "failed": counts.get("failed", 0),
        "paused": is_paused(db),
    }


def recover() -> None:
    """After a restart: put interrupted layout work back in the queue."""
    with session_scope() as db:
        for job in db.scalars(select(Job).where(Job.type == "layout", Job.status == "running")):
            job.status = "queued"
        for card in db.scalars(select(Card).where(Card.status == "generating")):
            card.status = "queued"


# -- workers -----------------------------------------------------------------------

_wake = threading.Event()


def wake() -> None:
    _wake.set()


def _claim() -> tuple[int, int | None, dict] | None:
    with _claim_lock, session_scope() as db:
        if is_paused(db):
            return None
        job = db.scalars(select(Job).where(Job.type == "layout", Job.status == "queued").order_by(Job.id)).first()
        if job is None:
            return None
        job.status = "running"
        job.started_at = utcnow()
        job.attempts += 1
        options = _parse_options(job.message)
        job.message = "Starting"
        return job.id, job.card_id, options


def _finish(job_id: int, card_id: int | None, *, error: str | None = None, kind: str | None = None) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            job.status = "failed" if error else "succeeded"
            job.error = error
            job.message = kind if error else None
            job.progress = 1.0
            job.finished_at = utcnow()
        if error and card_id:
            card = db.get(Card, card_id)
            if card is not None:
                card.status = "failed"
            ep = db.get(Episode, card.episode_id) if card else None
            show = db.get(Show, ep.show_id) if ep else None
            events.log(
                db, "card", "card_failed", card_id, error=error, kind=kind,
                show=show.title if show else None, season=ep.season if ep else None, number=ep.number if ep else None,
            )


def process_one() -> bool:
    """Run the next queued job. Returns False when there was nothing to do."""
    claimed = _claim()
    if claimed is None:
        return False
    job_id, card_id, options = claimed

    def progress(msg: str) -> None:
        try:  # cosmetic: never let a busy database fail the layout
            with session_scope() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.message = msg[:500]
        except Exception:  # noqa: BLE001
            log.debug("Couldn't update progress for job %s", job_id)

    refresh = options.get("refresh", False)
    try:
        if card_id is None:
            raise PipelineError("Job has no card", "error")
        run_card(
            card_id,
            refresh_stills=set(refresh) if isinstance(refresh, list) else bool(refresh),
            still_id=options.get("still_id"),
            draw_art=options.get("draw_art") or False,
            progress=progress,
        )
        _finish(job_id, card_id)
    except PipelineError as exc:
        _finish(job_id, card_id, error=str(exc), kind=exc.kind)
    except TMDBError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"tmdb_{exc.kind}")
    except PlexError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"plex_{exc.kind}")
    except AIError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"ai_{exc.kind}")
    except Exception as exc:  # noqa: BLE001
        log.exception("Layout job %s crashed", job_id)
        _finish(job_id, card_id, error=f"Unexpected error: {exc.__class__.__name__}: {exc}", kind="error")
    return True


class WorkerPool:
    def __init__(self, size: int | None = None) -> None:
        self.size = size if size is not None else int(os.environ.get("FRAMETXT_WORKERS", "2"))
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for i in range(self.size):
            t = threading.Thread(target=self._loop, name=f"layout-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        wake()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if process_one():
                    continue
            except Exception:  # noqa: BLE001
                log.exception("Worker loop error")
            _wake.wait(5)
            _wake.clear()
