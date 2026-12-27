"""Sending cards to Plex and putting the originals back (Phase 4).

What sends or restores starts with `write_alone`: Make main can be changing which server the cards are on."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assets, aura, kometa, worker
from .db import get_db, write_alone
from .models import Asset, Card, Episode, Show

router = APIRouter(prefix="/api")


def _card(db: Session, card_id: int) -> Card:
    card = db.get(Card, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")
    return card


@router.post("/cards/{card_id}/apply")
def apply_card(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Send one approved card to Plex (backs up the original first, then locks the thumbnail)."""
    write_alone(db)
    card = _card(db, card_id)
    if card.check_approval():
        db.commit()  # so its page offers Approve
        raise HTTPException(409, "Approve the card first")
    if card.status != "artist":
        aura.by_hand(db, card.episode)
    res = worker.enqueue_apply(db, [card], taken_over=True)
    if not res["queued"]:
        raise HTTPException(409, "Approve the card first" if card.status in ("needs_review", "stale") else "This card can't be sent right now")
    db.commit()
    return {**res, "card": {"id": card.id, "status": card.status}}


@router.post("/cards/{card_id}/restore")
def restore_card(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Put the original Plex thumbnail back and unlock it."""
    write_alone(db)
    card = _card(db, card_id)
    res = worker.enqueue_apply(db, [card], restore=True)
    if not res["queued"]:
        raise HTTPException(409, "This card isn't on the media server")
    db.commit()
    return {**res, "card": {"id": card.id, "status": card.status}}


class ShowScope(BaseModel):
    season: int | None = None


def _show_cards(db: Session, show_id: int, season: int | None) -> list[Card]:
    if db.get(Show, show_id) is None:
        raise HTTPException(404, "Show not found")
    stmt = select(Card).join(Episode, Episode.id == Card.episode_id).where(Episode.show_id == show_id)
    if season is not None:
        stmt = stmt.where(Episode.season == season)
    return list(db.scalars(stmt.order_by(Episode.season, Episode.number)))


@router.post("/shows/{show_id}/apply")
def apply_show(show_id: int, body: ShowScope, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Send every approved card of the show (or one season) to Plex."""
    write_alone(db)
    res = worker.enqueue_apply(db, _show_cards(db, show_id, body.season))
    db.commit()
    return res


@router.post("/shows/{show_id}/restore")
def restore_show(show_id: int, body: ShowScope, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Put the original Plex thumbnails back for every card of the show (or season) on Plex."""
    write_alone(db)
    res = worker.enqueue_apply(db, _show_cards(db, show_id, body.season), restore=True)
    db.commit()
    return res


@router.get("/episodes/{episode_id}/original")
def original_thumb(episode_id: int, w: int | None = None, db: Session = Depends(get_db)):
    """The Plex thumbnail as it was before FrameTxt's first upload."""
    ep = db.get(Episode, episode_id)
    row = db.get(Asset, ep.original_thumb_asset_id) if ep and ep.original_thumb_asset_id else None
    if row is None or not assets.abs_path(row).exists():
        raise HTTPException(404, "No backed-up original for this episode")
    path = assets.thumbnail_path(row, min(max(w, 64), 1920)) if w else assets.abs_path(row)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/plex/summary")
def plex_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """How many cards FrameTxt has on Plex, how many of those are locked, and how many changed since."""
    picking = aura.to_pick(db)  # sent, but the artist's card is what shows
    rows = [
        (status, locked)
        for card_id, status, locked in db.execute(
            select(Card.id, Card.status, Episode.thumb_locked).join(Episode, Episode.id == Card.episode_id)
            .where(Card.applied_version_id.is_not(None))
        )
        if card_id not in picking
    ]
    return {
        "on_plex": len(rows),
        "locked": sum(1 for _, locked in rows if locked),
        "changed": sum(1 for status, _ in rows if status == "stale"),
        "taken_over": sum(1 for status, _ in rows if status == "taken_over"),
    }


@router.post("/plex/check")
def plex_check() -> dict[str, Any]:
    """Sync now; every sync ends by checking the cards on Plex for changes."""
    from . import sync

    return {"job_id": sync.start_sync("check")}


# -- approved and waiting to be sent ---------------------------------------------------


def _approved(db: Session, show_id: int | None = None):
    stmt = (
        select(Card, Episode, Show)
        .join(Episode, Episode.id == Card.episode_id)
        .join(Show, Show.id == Episode.show_id)
        .where(Card.status == "approved", Card.current_version_id.is_not(None))
    )
    if show_id is not None:
        stmt = stmt.where(Show.id == show_id)
    return list(db.execute(stmt.order_by(Episode.season, Episode.number)))


@router.get("/ready")
def ready_to_send(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Approved cards not sent to Plex yet, show by show."""
    shows: dict[int, dict[str, Any]] = {}
    # With Kometa and labels on, a send takes `Overlay` off, so Kometa draws on top instead of over the card.
    label_plan = kometa.plan(db)
    labels_on = label_plan is not None and kometa.removed_overlay({"removed": label_plan[1]})
    for card, ep, show in _approved(db):
        row = shows.setdefault(
            show.id,
            {
                "show": {"id": show.id, "title": show.title, "year": show.year, "poster": show.poster_path},
                "sort": (show.sort_title or show.title).casefold(),
                "count": 0,
                "kometa": 0,
                "seasons": set(),
                "cards": [],
            },
        )
        row["count"] += 1
        row["kometa"] += 1 if ep.kometa_overlay and not labels_on else 0
        row["seasons"].add(ep.season)
        if len(row["cards"]) < 8:
            row["cards"].append(
                {"card_id": card.id, "version_id": card.current_version_id, "season": ep.season, "number": ep.number, "title": ep.title}
            )
    out = sorted(shows.values(), key=lambda r: r.pop("sort"))
    for r in out:
        r["seasons"] = sorted(r["seasons"])
    return {"shows": out, "count": sum(r["count"] for r in out)}


@router.post("/ready/send")
def send_all_ready(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Send every approved card, in every show, to Plex."""
    write_alone(db)
    res = worker.enqueue_apply(db, [card for card, _, _ in _approved(db)])
    db.commit()
    return res
