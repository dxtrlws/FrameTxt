"""Layout API: queue layouts, read cards and their renders, manage the queue."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import (
    addresses,
    assets,
    aura,
    events,
    follow_style,
    fresh_stills,
    new_episodes,
    placement,
    plex_apply,
    settings_store,
    stills,
    storage,
    worker,
)
from .api import iso
from .db import get_db, write_alone
from .fonts import get_registry
from .models import Asset, Card, CardVersion, Episode, Job, Show, Still
from .servers import links
from .theme import clean_overrides, effective_style

router = APIRouter(prefix="/api")


class LayoutBody(BaseModel):
    force: bool = False  # lay out again even if a layout exists
    refresh_stills: bool = False  # fetch stills again from every source
    refresh_tmdb: bool = False  # fetch fresh stills from TMDB only (a whole show: fresh_stills.py)
    still_id: int | None = None  # use this still (episode layout only)
    season: int | None = None
    ai: bool = False  # "Ask AI" in the editor: the AI model picks whatever the show's setting (episode layout only)

    def refresh(self) -> bool | list[str]:
        return True if self.refresh_stills else (["tmdb"] if self.refresh_tmdb else False)


@router.post("/shows/{show_id}/layout")
def layout_show(show_id: int, body: LayoutBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.refresh_tmdb:
        write_alone(db)
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    if body.refresh_tmdb:
        if not settings_store.get(db, settings_store.TMDB_KEY):
            raise HTTPException(409, "Add a TMDB key in Settings first")
        return fresh_stills.start(db, show, body.season)
    eps = [e for e in show.episodes if body.season is None or e.season == body.season]
    return worker.enqueue_layout(db, eps, force=body.force or bool(body.refresh()), refresh_stills=body.refresh())


@router.post("/episodes/{episode_id}/layout")
def layout_episode(episode_id: int, body: LayoutBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    ep = db.get(Episode, episode_id)
    if ep is None:
        raise HTTPException(404, "Episode not found")
    if body.still_id is not None:
        still = db.get(Still, body.still_id)
        if still is None or still.episode_id != ep.id or stills.in_choices(db, still) is None:
            raise HTTPException(404, "That still doesn't belong to this episode")
    # One episode laid out by hand: its title is used as it is, even one that looks like a placeholder.
    out = worker.enqueue_layout(
        db, [ep], force=True, refresh_stills=body.refresh(), still_id=body.still_id, ai=body.ai, any_title=True
    )
    card_id = db.scalar(select(Card.id).where(Card.episode_id == ep.id))  # a new card isn't on ep.card yet
    return {**out, "card_id": card_id}


@router.get("/shows/{show_id}/layout/count")
def layout_show_count(
    show_id: int, force: bool = False, fresh: bool = False, season: int | None = None, db: Session = Depends(get_db),
) -> dict[str, Any]:
    """How many episodes a layout would queue, how many of their cards were changed by hand, and whether each would
    send an AI placement request, so the buttons can say so first. `fresh`: for Fresh TMDB stills, which leaves the ones
    changed by hand alone and sends at most that many requests."""
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    eps = [e for e in show.episodes if season is None or e.season == season]
    if fresh:
        n, by_hand = fresh_stills.count(db, show, season)
        info = placement.show_info(db, show)
        return {"episodes": n, "ai_requests": n if info["ai"] and info["usable"] else 0, "model": info["model"],
                "skipped": worker.skipped_count(eps), "by_hand": by_hand}
    queued = worker.would_lay_out(db, eps, force=force)
    n = len(queued)
    by_hand = follow_style.changed_by_hand(db, [show.id])
    info = placement.show_info(db, show)
    return {"episodes": n, "ai_requests": n if info["ai"] else 0, "model": info["model"], "skipped": worker.skipped_count(eps),
            "by_hand": sum(e.id in by_hand for e in queued)}


@router.get("/new-episodes")
def new_episodes_list(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Review's "New episodes" bar: episodes of laid-out shows with no card yet, by show; new shows never laid
    out; and how many AI placement requests laying them all out would send."""
    out = new_episodes.summary(db)
    shows = {s.id: s for s in db.scalars(select(Show).where(Show.id.in_([s["id"] for s in out["shows"]])))} if out["shows"] else {}
    ai = sum(s["episodes"] for s in out["shows"] if s["id"] in shows and placement.show_info(db, shows[s["id"]])["ai"])
    return {**out, "ai_requests": ai}


@router.post("/new-episodes/layout")
def new_episodes_layout(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Lay out every episode the "New episodes" bar counts."""
    return worker.enqueue_layout(db, new_episodes.to_lay_out(db))


class SkipBody(BaseModel):
    skipped: bool
    season: int | None = None  # None: the whole show


@router.put("/shows/{show_id}/skip")
def skip_show(show_id: int, body: SkipBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Skip (or stop skipping) a show or one season: its episodes are left out of new-episode layouts,
    Lay out all, Lay out all again and style re-layouts. Cards already made, in Plex too, are left as they are."""
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    if body.season is None:
        show.skipped = body.skipped
    else:
        if not any(e.season == body.season for e in show.episodes):
            raise HTTPException(404, "This show has no such season")
        seasons = set(show.skipped_seasons or [])
        seasons = seasons | {body.season} if body.skipped else seasons - {body.season}
        show.skipped_seasons = sorted(seasons) or None
    cancelled = 0
    if body.skipped:
        # Layouts of it still waiting in the queue are cancelled too (one already running finishes).
        waiting = db.scalars(
            select(Job.id)
            .join(Card, Card.id == Job.card_id)
            .join(Episode, Episode.id == Card.episode_id)
            .where(Job.type == "layout", Job.status == "queued", Episode.show_id == show.id)
            .where(True if body.season is None else Episode.season == body.season)
        ).all()
        cancelled = worker.cancel_queued(db, list(waiting)) if waiting else 0
    events.log(db, "show", "show_skipped" if body.skipped else "show_unskipped", show.id, season=body.season, cancelled=cancelled)
    return {"skipped": show.skipped, "skipped_seasons": show.skipped_seasons or [], "cancelled": cancelled}


# -- cards -------------------------------------------------------------------------


def _version_out(v: CardVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "version_no": v.version_no,
        "layout_source": v.layout_source,
        "model_used": v.model_used,
        "reason": v.reason,
        "flags": v.flags,
        "still_id": v.still_id,
        "layers": v.layers,
        "analysis": v.safe_zones,
        "created_at": iso(v.created_at),
    }


@router.get("/cards/{card_id}/versions/{version_id}")
def card_version(card_id: int, version_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """One version in full, for Compare versions in the editor (its still too, even one hidden since)."""
    v = db.get(CardVersion, version_id)
    if v is None or v.card_id != card_id:
        raise HTTPException(404, "Version not found")
    still = db.get(Still, v.still_id) if v.still_id else None
    return {**_version_out(v), "still": {"source": still.source, "width": still.width} if still else None}


@router.get("/cards/{card_id}")
def card_detail(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    card = db.get(Card, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")
    ep = card.episode
    versions = list(db.scalars(select(CardVersion).where(CardVersion.card_id == card.id).order_by(CardVersion.version_no.desc())))
    current = next((v for v in versions if v.id == card.current_version_id), versions[0] if versions else None)
    offered = list(db.scalars(select(Still).where(Still.episode_id == ep.id, Still.offered()).order_by(Still.quality_score.desc())))
    last_job = db.scalars(select(Job).where(Job.card_id == card.id).order_by(Job.id.desc())).first()
    return {
        "card": {
            "id": card.id, "status": card.status, "current_version_id": card.current_version_id,
            "applied_version_id": card.applied_version_id, "applied_at": iso(card.applied_at),
            "plex_change": plex_apply.last_change(db, card.id) if card.status in ("stale", "taken_over") else None,
            "servers": links.card_states(db, ep.id),  # the other servers that get every card
            "restorable": bool(worker.restorable(db, [card])),  # Restore has something to put back, on any server
        },
        "artist": _artist_out(db, card),
        "episode": {
            "id": ep.id, "title": ep.title, "season": ep.season, "number": ep.number,
            "thumb": ep.server_thumb, "show_id": ep.show_id, "show_title": ep.show.title,
            "kometa_overlay": ep.kometa_overlay, "thumb_locked": ep.thumb_locked,
            "has_original": ep.original_thumb_asset_id is not None,
        },
        "version": _version_out(current) if current else None,
        "versions": [{"id": v.id, "version_no": v.version_no, "created_at": iso(v.created_at), "layout_source": v.layout_source} for v in versions],
        "stills": [
            {"id": s.id, "source": s.source, "width": s.width, "height": s.height, "quality": s.quality_score, "chosen": s.chosen}
            for s in offered
        ],
        "last_error": (addresses.hide(last_job.error or "") or None) if last_job and last_job.status == "failed" else None,
        "style": _style_out(card),
    }


def _artist_out(db: Session, card: Card) -> dict[str, Any] | None:
    """The artist's card from AURA the server shows for this episode, and what happened between the two (the card's
    page). None without one."""
    ep = card.episode
    cover = aura.Cover(db, [ep.show_id])
    row = cover.artist(ep)
    if row is None:
        return None
    return {
        "creator": row.creator, "set_title": row.set_title, "at": iso(row.downloaded_at),
        "covers": not ep.own_card, "pick": cover.to_pick(ep, card), "history": aura.history(db, card),
    }


def _style_out(card: Card) -> dict[str, Any] | None:
    """The show's title style and what this episode changes on top of it (for the editor)."""
    row = card.episode.show.theme
    if row is None:
        return None
    fonts = get_registry()
    show_style = effective_style(row, fonts)
    return {
        "show": show_style,
        "overrides": clean_overrides(card.style_overrides, show_style, fonts),
        "fonts": fonts.names(),
    }


def _render_file(db: Session, version: CardVersion | None, width: int | None):
    if version is None or version.render_asset_id is None:
        raise HTTPException(404, "No render yet")
    asset = db.get(Asset, version.render_asset_id)
    if asset is None or storage.render_path(db, version) is None:  # an older one freed in Storage is drawn again
        raise HTTPException(404, "Render file is missing")
    path = assets.thumbnail_path(asset, width) if width else assets.abs_path(asset)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/cards/{card_id}/render")
def card_render(card_id: int, v: int | None = None, w: int | None = Query(default=None, ge=64, le=1920), db: Session = Depends(get_db)):
    """The current render (or version `v`). `v` also makes the URL change when a new version exists."""
    card = db.get(Card, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")
    version = db.get(CardVersion, v) if v else (db.get(CardVersion, card.current_version_id) if card.current_version_id else None)
    if version is not None and version.card_id != card.id:
        raise HTTPException(404, "Version not found")
    return _render_file(db, version, w)


@router.get("/stills/{still_id}/image")
def still_image(still_id: int, w: int | None = Query(default=None, ge=64, le=1920), db: Session = Depends(get_db)):
    still = db.get(Still, still_id)
    if still is None or still.asset_id is None:
        raise HTTPException(404, "Still not found")
    asset = db.get(Asset, still.asset_id)
    if asset is None or not assets.abs_path(asset).exists():
        raise HTTPException(404, "Still file is missing")
    path = assets.thumbnail_path(asset, w) if w else assets.abs_path(asset)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


# -- queue -------------------------------------------------------------------------


def _job_row(db: Session, job: Job) -> dict[str, Any]:
    card = db.get(Card, job.card_id) if job.card_id else None
    ep = card.episode if card else None
    return {
        "id": job.id,
        "type": job.type,
        "status": job.status,
        "message": job.message,
        "error": addresses.hide(job.error or "") or None,
        "attempts": job.attempts,
        "created_at": iso(job.created_at),
        "started_at": iso(job.started_at),
        "finished_at": iso(job.finished_at),
        "card_id": card.id if card else None,
        "version_id": card.current_version_id if card else None,
        "episode": {"id": ep.id, "title": ep.title, "season": ep.season, "number": ep.number, "thumb": ep.server_thumb} if ep else None,
        "show": {"id": ep.show.id, "title": ep.show.title} if ep else None,
        "needs_fix": (job.message or "") in worker.NO_RETRY_KINDS,
    }


@router.get("/queue")
def queue(db: Session = Depends(get_db)) -> dict[str, Any]:
    running = list(db.scalars(select(Job).where(Job.type.in_(worker.CARD_JOBS), Job.status == "running").order_by(Job.started_at)))
    failed = list(db.scalars(select(Job).where(Job.type.in_(worker.CARD_JOBS), Job.status == "failed").order_by(Job.finished_at.desc()).limit(200)))
    waiting = list(db.scalars(select(Job).where(Job.type.in_(worker.CARD_JOBS), Job.status == "queued").order_by(Job.id).limit(50)))
    return {
        "summary": worker.summary(db),
        "running": [_job_row(db, j) for j in running],
        "failed": [_job_row(db, j) for j in failed],
        "waiting": [_job_row(db, j) for j in waiting],
    }


class JobIds(BaseModel):
    job_ids: list[int] | None = None


@router.post("/queue/pause")
def pause(db: Session = Depends(get_db)) -> dict[str, Any]:
    worker.set_paused(db, True)
    return worker.summary(db)


@router.post("/queue/resume")
def resume(db: Session = Depends(get_db)) -> dict[str, Any]:
    worker.set_paused(db, False)
    return worker.summary(db)


@router.post("/queue/retry")
def retry(body: JobIds, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)  # Make main can be changing which server the cards are on
    done = worker.retry_failed(db, body.job_ids)
    db.commit()
    return done


@router.post("/queue/clear")
def clear(body: JobIds, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)
    n = worker.clear_failed(db, body.job_ids)
    db.commit()
    return {"cleared": n}


@router.post("/queue/cancel")
def cancel(body: JobIds, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)
    n = worker.cancel_queued(db, body.job_ids)
    db.commit()
    return {"cancelled": n}
