"""Background workers for card jobs (layout, apply to Plex, restore), plus queue helpers.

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

from . import aura, events, notify, settings_store
from .ai.providers import AIError
from .db import session_scope, write_alone
from .models import ArtistCard, Card, Episode, Job, Library, Show, utcnow
from .pipeline import PipelineError, run_card
from .plex_apply import ApplyError, apply_card, restore_card
from .servers.base import ServerError
from .titles import waiting_ids
from .tmdb import TMDBError

log = logging.getLogger("frametxt.worker")

# Failures that retrying can't fix until a setting changes (e.g. Plex signed out).
NO_RETRY_KINDS = {"unauthorized", "plex_unauthorized", "tmdb_unauthorized"}
BUSY_STATUSES = ("queued", "generating", "applying", "restoring")
CARD_JOBS = ("layout", "apply", "restore")
# Card status while each job type waits or runs.
JOB_STATUS = {"layout": "queued", "apply": "applying", "restore": "restoring"}
DONE_STATUSES = ("needs_review", "approved", "applied")

_claim_lock = threading.Lock()


# -- queue helpers -----------------------------------------------------------------


def _options(refresh_stills: bool | list[str], still_id: int | None, ai: bool = False, auto: bool = False) -> str | None:
    opts: dict = {}
    if auto:
        opts["auto"] = True  # queued by a sync: part of a "new cards to review" message
    if ai:
        opts["ai"] = True  # "Ask AI" in the editor: AI placement whatever the show's setting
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


def _layout_skip(ep: Episode, force: bool, waiting: set[int], cover: aura.Cover, by_hand: bool = False) -> str | None:
    """Why enqueue_layout would skip this episode ("skipped", "artist", "artist_time", "title", "busy", "done"),
    or None. A skipped show or season, an episode with an artist's card and one still waiting for the artist (aura.py)
    are left out unless the episode is laid out by hand. An episode waiting for its real title is skipped until
    it has a layout (one laid out by hand anyway is treated like the rest)."""
    card = ep.card
    if not by_hand and ep.show.skips(ep.season):
        return "skipped"
    if not by_hand:
        why = cover.why_not(ep)
        if why is not None:
            return "artist" if why == "artist" else "artist_time"
    if ep.id in waiting and (card is None or card.current_version_id is None):
        return "title"
    if card is not None and card.status in BUSY_STATUSES:
        return "busy"
    if card is not None and card.status in DONE_STATUSES and not force:
        return "done"
    return None


def would_lay_out(db: Session, episodes: list[Episode], *, force: bool = False) -> list[Episode]:
    """The ones of these episodes enqueue_layout would queue (for "this will send N AI requests")."""
    waiting, cover = waiting_ids(db, episodes), aura.Cover.of(db, episodes)
    return [ep for ep in episodes if _layout_skip(ep, force, waiting, cover) is None]


def skipped_count(episodes: list[Episode]) -> int:
    """How many of these episodes are in a skipped show or season (left out of layouts)."""
    return sum(1 for ep in episodes if ep.show.skips(ep.season))


def enqueue_layout(
    db: Session,
    episodes: list[Episode],
    *,
    force: bool = False,
    refresh_stills: bool | list[str] = False,
    still_id: int | None = None,
    ai: bool = False,
    any_title: bool = False,
    auto: bool = False,
    send_again: bool = False,
) -> dict:
    """Queue layout for these episodes. Skips episodes of a skipped show or season, with an artist's card (or
    waiting for one), and waiting for a real title (unless any_title: one laid out by hand), cards already queued/running, and (unless
    force) cards that already have a layout. `send_again`: sent before, so they go out again without review. A card that waits
    for Fresh TMDB stills, which may leave it as it is, is laid out after that."""
    from . import fresh_stills

    queued = skipped_title = skipped_done = skipped_busy = skipped_show = skipped_artist = 0
    waiting = set() if any_title else waiting_ids(db, episodes)
    cover = aura.Cover.of(db, episodes)
    for ep in episodes:
        skip = _layout_skip(ep, force, waiting, cover, by_hand=any_title)
        if skip == "skipped":
            skipped_show += 1
            continue
        if skip in ("artist", "artist_time"):
            skipped_artist += 1
            continue
        if skip == "title":
            skipped_title += 1
            continue
        if skip == "busy":
            if force and not send_again:
                ep.card.send_again = False  # asked for in another way meanwhile: that waits in Review
                if not any_title and fresh_stills.lay_out_after(db, ep.card):
                    queued += 1
                    continue
            skipped_busy += 1
            continue
        if skip == "done":
            skipped_done += 1
            continue
        if any_title:
            aura.by_hand(db, ep, picked=False)
        card = ep.card
        if card is None:
            card = Card(episode_id=ep.id, status="none")
            db.add(card)
            db.flush()
        card.status = "queued"
        card.send_again, card.redo_after = send_again, False
        db.add(Job(type="layout", card_id=card.id, status="queued", message=_options(refresh_stills, still_id, ai, auto)))
        queued += 1
    db.flush()
    if queued:
        wake()
    return {
        "queued": queued,
        "skipped_waiting_title": skipped_title,
        "skipped_done": skipped_done,
        "skipped_busy": skipped_busy,
        "skipped_show": skipped_show,
        "skipped_artist": skipped_artist,
    }


def enqueue_apply(db: Session, cards: list[Card], *, restore: bool = False, taken_over: bool = False) -> dict:
    """Queue sending cards to Plex (approved ones, or stale ones already on Plex), or putting
    the originals back (only cards FrameTxt applied). Cards another app keeps replacing
    ("taken_over") are only sent when asked for one by one (`taken_over=True`), and so are episodes with an
    artist's card. A card already on the
    main server is sent again when another server still needs it (added later, failed, or replaced there)."""
    from .servers import links

    queued = skipped = 0
    resend = ("stale", "taken_over") if taken_over else ("stale",)
    kind = "restore" if restore else "apply"
    cover = None if restore or taken_over or not aura.config(db).on else aura.Cover.of(db, [c.episode for c in cards])
    can_restore = {c.id for c in restorable(db, cards)} if restore else set()
    for card in cards:
        if not restore:
            card.check_approval()
        if restore:
            ok = card.id in can_restore
        elif cover is not None and cover.hands_off(card.episode, card):
            ok = False
        else:
            ok = card.current_version_id is not None and (
                card.status == "approved"
                or (card.status in resend and card.applied_version_id is not None)
                or (
                    card.status == "applied" and card.applied_version_id == card.current_version_id
                    and links.has_unsent(db, card.episode_id, taken_over)
                )
            )
        if not ok:
            skipped += 1
            continue
        message = "opts:" + json.dumps({"by_hand": True}) if taken_over and not restore else None
        card.status = JOB_STATUS[kind]
        db.add(Job(type=kind, card_id=card.id, status="queued", message=message))
        queued += 1
    db.flush()
    if queued:
        wake()
    return {"queued": queued, "skipped": skipped}


def restorable(db: Session, cards: list[Card]) -> list[Card]:
    """The cards Restore has something to put back for: on the main server, on another server or next to the video.
    The last two can still have FrameTxt's card when the main server doesn't (an artist's card came back there, or
    another server had a problem during a Restore), whatever happened to the card since."""
    from .servers import links

    elsewhere = links.with_ours(db) if any(c.applied_version_id is None for c in cards) else {}
    return [
        c for c in cards
        if c.status not in BUSY_STATUSES
        and (c.applied_version_id is not None or c.episode_id in elsewhere or c.episode.local_thumb_path is not None)
    ]


def over_artists(db: Session, show: Show) -> list[Card]:
    """This show's cards that went over an artist's and still show somewhere, where Restore brings the artist's back
    ("Use AURA again" offers it). One whose original is another picture anywhere is left out."""
    from .servers import links

    if not aura.config(db).on:
        return []
    cards = list(db.scalars(select(Card).join(Episode, Episode.id == Card.episode_id).where(Episode.show_id == show.id)))
    stmt = select(ArtistCard).join(Episode, Episode.id == ArtistCard.episode_id).where(Episode.show_id == show.id, ArtistCard.image_id != "")
    rows = {r.episode_id: r for r in db.scalars(stmt)}
    ours = links.with_ours(db, show.id)
    return [
        c for c in restorable(db, cards)
        if (row := rows.get(c.episode_id)) is not None and (row.on_server or row.in_original is not False)
        and all(link.in_original is not False for link in ours.get(c.episode_id, []))
    ]


def enqueue_server_send(db: Session, cards: list[Card], server_id: int, *, by_hand: bool = False) -> dict:
    """Queue sending cards already on the main server to one other server only (the show page's pills and
    server boxes). A card goes when that server still needs it (`links.to_send`); `by_hand` also sends it
    where another app keeps replacing it ("taken_over"). Cards waiting for a pick between FrameTxt's and the
    artist's on the main server are left out unless it's `by_hand`."""
    from .servers import links

    queued = skipped = 0
    cover = None if by_hand else aura.Cover.of(db, [c.episode for c in cards])
    for card in cards:
        ok = (cover is None or not cover.hands_off(card.episode, card)) and (
            card.current_version_id is not None
            and card.applied_version_id == card.current_version_id
            and card.status in ("applied", "stale", "taken_over")
            and bool(links.to_send(db, card.episode_id, card.current_version_id, by_hand, server_id))
        )
        if not ok:
            skipped += 1
            continue
        opts = {"by_hand": by_hand, "server_id": server_id, "was": card.status}
        card.status = JOB_STATUS["apply"]
        db.add(Job(type="apply", card_id=card.id, status="queued", message="opts:" + json.dumps(opts)))
        queued += 1
    db.flush()
    if queued:
        wake()
    return {"queued": queued, "skipped": skipped}


def _undo_status(cover: aura.Cover, card: Card, kind: str) -> None:
    """A failed or cancelled apply/restore leaves the card as it was (back to picking one, with the artist's card there)."""
    sent = card.applied_version_id is not None
    if (kind == "apply" or sent) and aura.back_to_review(cover, card):
        return
    if kind == "apply":
        card.status = "applied" if sent and card.applied_version_id == card.current_version_id else card.off_server()
    elif kind == "restore":
        if sent and card.applied_version_id == card.current_version_id:
            card.status = "applied"
        else:
            card.status = "artist" if not sent and cover.artist(card.episode) is not None else card.off_server()


def _undo_layout(card: Card) -> None:
    """A failed or cancelled layout is given up. A sent card that was only being redone for a new style is still sent."""
    if card.send_again and card.applied_version_id is not None and card.applied_version_id == card.current_version_id:
        card.status = "applied"
    else:
        card.status = "needs_review" if card.current_version_id else "none"
        aura.never_made(card)
    card.send_again = card.redo_after = False


def is_paused(db: Session) -> bool:
    return settings_store.get(db, settings_store.QUEUE_PAUSED_KEY) == "1"


def set_paused(db: Session, paused: bool) -> None:
    settings_store.put(db, settings_store.QUEUE_PAUSED_KEY, "1" if paused else "0")
    events.log(db, "queue", "queue_paused" if paused else "queue_resumed")
    if not paused:
        wake()


def retry_failed(db: Session, job_ids: list[int] | None = None) -> dict:
    """Re-queue failed jobs, except ones that need a setting fixed first. A failed send isn't tried again over an
    artist's card that's there now: it's cleared, and the card waits for a pick (or stepped aside). Nor over a picture
    that's kept on what became the main server after it failed, unless the card was approved again. Nor a card that was
    made anew since: nobody has reviewed that one. A layout isn't tried again over an edit made since. A busy card gets no
    second job: what failed stays until the card is done, and Try again looks at it again then. Of several failed Fresh TMDB
    stills only the last is tried again: its result is the one on the show's page."""
    from . import follow_style, fresh_stills

    stmt = select(Job).where(Job.type.in_(CARD_JOBS), Job.status == "failed")
    if job_ids:
        stmt = stmt.where(Job.id.in_(job_ids))
    retried = skipped = skipped_artist = 0
    cover = aura.Cover(db)
    waiting = set(fresh_stills.was(db))
    for job in db.scalars(stmt.order_by(Job.run_id.desc(), Job.id)):
        card = db.get(Card, job.card_id) if job.card_id else None
        if job.run_id and (job.message or "") not in NO_RETRY_KINDS:
            if fresh_stills.again(db, job):
                retried += 1
                waiting.add(job.card_id)
            continue
        if card is not None and card.status in BUSY_STATUSES:
            if job.type == "apply" and card.send_again and card.status in ("queued", "generating") and card.id not in waiting:
                job.status = "cleared"  # it's being laid out again, and goes out after that
            continue
        if job.type == "apply" and card is not None and cover.hands_off(card.episode, card):
            job.status = "cleared"
            skipped_artist += 1
            continue
        if job.type == "apply" and card is not None and card.episode.keeps_theirs and card.status != "approved":
            job.status = "cleared"
            continue
        if job.type == "apply" and card is not None:
            if card.status in ("needs_review", "failed") or not card.reviewed:
                job.status = "cleared"
                continue
        if job.type == "layout" and card is not None and card.status != "failed" and card.episode_id in follow_style.changed_by_hand(db, [card.episode.show_id]):
            job.status = "cleared"  # someone edited the card since
            continue
        if (job.message or "") in NO_RETRY_KINDS:
            skipped += 1
            continue
        job.status = "queued"
        job.error = None
        job.message = None
        job.finished_at = None
        if card is not None:
            card.status = JOB_STATUS.get(job.type, "queued")
        retried += 1
    db.flush()
    if retried:
        wake()
    return {"retried": retried, "skipped_needs_fix": skipped, "skipped_artist": skipped_artist}


def clear_failed(db: Session, job_ids: list[int] | None = None) -> int:
    """Take failed jobs off Activity (kept as "cleared" until the database is compacted).
    A card left "failed" goes back to its last good state."""
    from . import fresh_stills

    stmt = select(Job).where(Job.type.in_(CARD_JOBS), Job.status == "failed")
    if job_ids:
        stmt = stmt.where(Job.id.in_(job_ids))
    n, runs = 0, set()
    for job in db.scalars(stmt):
        job.status = "cleared"
        runs.add(job.run_id)
        card = db.get(Card, job.card_id) if job.card_id else None
        if card is not None and fresh_stills.status(db, card) == "failed":
            now, redo = card.status, card.redo_after
            _undo_layout(card)
            if now != "failed":  # it waits for Fresh TMDB stills, and goes back to this
                good, card.status, card.redo_after = card.status, now, redo
                fresh_stills.set_status(db, card, good)
        n += 1
    fresh_stills.recount(db, runs)
    if n:
        events.log(db, "queue", "queue_cleared", cleared=n)
    return n


def cancel_queued(db: Session, job_ids: list[int] | None = None) -> int:
    from . import fresh_stills

    stmt = select(Job).where(Job.type.in_(CARD_JOBS), Job.status == "queued")
    if job_ids:
        stmt = stmt.where(Job.id.in_(job_ids))
    n = 0
    cover = aura.Cover(db)
    for job in db.scalars(stmt):
        job.status = "cancelled"
        job.finished_at = utcnow()
        card = db.get(Card, job.card_id) if job.card_id else None
        if job.run_id:
            fresh_stills.cancelled(db, job)
        elif card is not None and job.type in ("apply", "restore"):
            _undo_status(cover, card, job.type)
            card.send_again = card.redo_after = False
        elif card is not None and card.status == "queued":
            _undo_layout(card)
        n += 1
    return n


def summary(db: Session) -> dict:
    counts = dict(
        db.execute(select(Job.status, func.count(Job.id)).where(Job.type.in_(CARD_JOBS)).group_by(Job.status)).all()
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
        for job in db.scalars(select(Job).where(Job.type.in_(CARD_JOBS), Job.status == "running")):
            job.status = "queued"
        for card in db.scalars(select(Card).where(Card.status == "generating")):
            card.status = "queued"


# -- workers -----------------------------------------------------------------------

_wake = threading.Event()


def wake() -> None:
    _wake.set()


def _claim() -> tuple[int, int | None, dict, str] | None:
    with _claim_lock, session_scope() as db:
        if is_paused(db):
            return None
        job = db.scalars(select(Job).where(Job.type.in_(CARD_JOBS), Job.status == "queued").order_by(Job.id)).first()
        if job is None:
            return None
        job.status = "running"
        job.started_at = utcnow()
        job.attempts += 1
        options = {"fresh": True} if job.run_id else _parse_options(job.message)
        job.message = "Starting"
        return job.id, job.card_id, options, job.type


def _finish(
    job_id: int, card_id: int | None, *, error: str | None = None, kind: str | None = None, job_type: str = "layout"
) -> None:
    from . import fresh_stills

    if error:
        log.warning("Job %s failed: %s for card %s: %s (%s)", job_id, job_type, card_id, error, kind)
    else:
        log.info("Job %s done: %s for card %s", job_id, job_type, card_id)
    with session_scope() as db:
        write_alone(db)
        job = db.get(Job, job_id)
        if job is not None:
            job.status = "failed" if error else "succeeded"
            job.error = error
            job.message = kind if error else None
            job.progress = 1.0
            job.finished_at = utcnow()
        _settle(db, job, card_id, error, kind, job_type)
        if job is not None and job.run_id is not None:
            fresh_stills.follow_up(db, job)


def _settle(db: Session, job: Job | None, card_id: int | None, error: str | None, kind: str | None, job_type: str) -> None:
    """What the end of a job means for its card, and for the card's older failed jobs."""
    from . import fresh_stills

    fresh = job is not None and job.run_id is not None
    if fresh and fresh_stills.finished(db, job, error):
        return
    if not error and card_id:
        # The same work went through this time: older failures for this card are fixed.
        runs = set()
        for old in db.scalars(
            select(Job).where(Job.card_id == card_id, Job.type == job_type, Job.status == "failed", Job.id != (job.id if job else None))
        ):
            if fresh and job.details.get("outcome") not in fresh_stills.MADE and not old.run_id:
                continue  # it left the card alone, so what failed before still did
            if old.run_id and not fresh:
                continue  # TMDB still hasn't been asked
            old.status = "cleared"
            if fresh and old.run_id and old.run_id > job.run_id:
                old.details = dict(job.details)  # retried by way of an older run: the newest one's result is the one shown
            runs.add(old.run_id)
        fresh_stills.recount(db, runs)
        if job_type == "layout" and not fresh:
            fresh_stills.replaced(db, card_id)
    if error and card_id and job_type in ("apply", "restore"):
        card = db.get(Card, card_id)
        if card is not None:
            _undo_status(aura.Cover(db, [card.episode.show_id]), card, job_type)
            events.log(db, "card", f"card_{job_type}_failed", card_id, error=error, kind=kind, episode_id=card.episode_id)
        return
    if error and card_id:
        card = db.get(Card, card_id)
        if card is not None and not aura.back_to_review(aura.Cover(db, [card.episode.show_id]), card):
            card.status = "failed"
            aura.never_made(card)
        ep = db.get(Episode, card.episode_id) if card else None
        show = db.get(Show, ep.show_id) if ep else None
        events.log(
            db, "card", "card_failed", card_id, error=error, kind=kind,
            show=show.title if show else None, season=ep.season if ep else None, number=ep.number if ep else None,
        )


def process_one() -> bool:
    """Run the next queued job. Returns False when there was nothing to do."""
    from . import fresh_stills

    claimed = _claim()
    if claimed is None:
        return False
    job_id, card_id, options, job_type = claimed
    log.info("Job %s started: %s for card %s%s", job_id, job_type, card_id, f" {options}" if options else "")

    def progress(msg: str) -> None:
        try:  # cosmetic: never let a busy database fail the layout
            with session_scope() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.message = msg[:500]
        except Exception:  # noqa: BLE001
            log.debug("Couldn't update progress for job %s", job_id)

    refresh = options.get("refresh", False)
    fin = {"job_type": job_type}
    try:
        if card_id is None:
            raise PipelineError("Job has no card", "error")
        if job_type == "apply":
            apply_card(
                card_id, progress, by_hand=bool(options.get("by_hand")),
                server_id=options.get("server_id"), was=options.get("was") or "applied",
            )
        elif job_type == "restore":
            restore_card(card_id, progress)
        elif options.get("fresh"):
            fresh_stills.run(job_id, say=progress)
            _artist_meanwhile(card_id)
        else:
            version_id = run_card(
                card_id,
                refresh_stills=set(refresh) if isinstance(refresh, list) else bool(refresh),
                still_id=options.get("still_id"),
                ai=bool(options.get("ai")),
                progress=progress,
            )
            _artist_meanwhile(card_id)
            if not _style_changed(job_id, card_id, options):  # else it's laid out once more first
                _auto_apply(card_id, version_id, new=bool(options.get("auto")))
                if options.get("auto"):
                    notify.note_ready(card_id)
        _finish(job_id, card_id, **fin)
    except (PipelineError, ApplyError) as exc:
        _finish(job_id, card_id, error=str(exc), kind=exc.kind, **fin)
    except TMDBError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"tmdb_{exc.kind}", **fin)
    except ServerError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"plex_{exc.kind}", **fin)
    except AIError as exc:
        _finish(job_id, card_id, error=str(exc), kind=f"ai_{exc.kind}", **fin)
    except Exception as exc:  # noqa: BLE001
        log.exception("%s job %s crashed", job_type.capitalize(), job_id)
        _finish(job_id, card_id, error=f"Unexpected error: {exc.__class__.__name__}: {exc}", kind="error", **fin)
    if card_id is not None:
        try:
            _style_changed(job_id, card_id, options)
        except Exception:  # noqa: BLE001 - the job itself is done
            log.exception("Couldn't check whether card %s needs the new default style", card_id)
    if options.get("auto"):
        try:
            notify.flush_ready(_layouts_busy)
        except Exception:  # noqa: BLE001 - a message never fails a job
            log.exception("Couldn't send the new cards message")
    return True


def _layouts_busy(db: Session) -> bool:
    """Layouts still queued or running: the "new cards to review" message waits for them."""
    return bool(db.scalar(select(func.count()).select_from(Job).where(Job.type == "layout", Job.status.in_(("queued", "running")))))


def _artist_meanwhile(card_id: int) -> None:
    """An artist's card arrived while this one waited to be laid out: it steps aside at once."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is not None:
            aura.settle(db, [card.episode.show_id])


def _style_changed(job_id: int, card_id: int, options: dict) -> bool:
    """The default title style changed while this ran: the card was queued to be laid out again."""
    from . import follow_style

    return follow_style.redo_after(job_id, card_id, auto=bool(options.get("auto")))


def _auto_card(db: Session, card_id: int, new: bool, version_id: int | None) -> tuple[Card, Library] | None:
    from . import follow_style

    card = db.get(Card, card_id)
    if card is None or card.status != "needs_review" or card.episode.keeps_theirs:
        return None
    if card.current_version_id != version_id:
        return None  # edited or laid out again meanwhile: that one is reviewed
    if card.send_again and not follow_style.follows(db, card):
        card.send_again = False  # say the show got a style of its own meanwhile: that's reviewed
    show = db.get(Show, card.episode.show_id)
    library = db.get(Library, show.library_id) if show else None
    return (card, library) if library is not None and (card.send_again or (new and library.auto_apply)) else None


def _auto_apply(card_id: int, version_id: int, *, new: bool) -> None:
    """Approves and sends a version that skips review: a `new` episode's (its layout was queued by a sync) in a library set
    to "Lay out and send" (Settings → New episodes and schedules), and one that was sent and only laid out again for a new default title
    style (`card.send_again`). Any other layout waits in Review.
    For a show with a set in AURA, AURA is asked once more first, so an artist's card isn't replaced."""
    with session_scope() as db:
        if _auto_card(db, card_id, new, version_id) is None:
            return
    left = aura.arrived(card_id)
    with session_scope() as db:
        write_alone(db)  # it may have been queued again meanwhile
        found = _auto_card(db, card_id, new, version_id)
        if found is None:
            return
        card, library = found
        if left:
            card.send_again = False  # from here on it's like any card in Review
            return
        card.approve()
        events.log(
            db, "card", "card_auto_approved", card.id, episode_id=card.episode_id, library=library.title, again=card.send_again,
        )
        enqueue_apply(db, [card])


def pool_size() -> int:
    """How many jobs run at once (FRAMETXT_WORKERS)."""
    try:
        return max(0, int(os.environ.get("FRAMETXT_WORKERS", "2")))
    except ValueError:
        return 2


class WorkerPool:
    def __init__(self, size: int | None = None) -> None:
        self.size = size if size is not None else pool_size()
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
