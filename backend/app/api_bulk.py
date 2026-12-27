"""Library: act on several shows at once (the shows ticked in Library)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import aura, events, follow_style, placement, servers, worker
from .db import get_db, write_alone
from .models import Card, Episode, Job, Show

router = APIRouter(prefix="/api")

Action = Literal["layout", "redo", "approve", "send", "restore", "skip", "unskip"]


class ShowIds(BaseModel):
    show_ids: list[int] = Field(min_length=1, max_length=5000)


class BulkBody(ShowIds):
    action: Action


def _shows(db: Session, ids: list[int]) -> list[Show]:
    shows = list(db.scalars(select(Show).where(Show.id.in_(ids))))
    if not shows:
        raise HTTPException(404, "None of these shows were found")
    shows.sort(key=lambda s: (s.sort_title or s.title).casefold())
    return shows


def _cards(db: Session, shows: list[Show]) -> list[Card]:
    ids = [s.id for s in shows]
    stmt = select(Card).join(Episode, Episode.id == Card.episode_id).where(Episode.show_id.in_(ids))
    return list(db.scalars(stmt.order_by(Episode.show_id, Episode.season, Episode.number)))


def _to_approve(card: Card, cover: aura.Cover) -> bool:
    return card.status in ("needs_review", "stale") and card.current_version_id is not None and not cover.hands_off(card.episode, card)


def _to_send(card: Card, cover: aura.Cover) -> bool:
    # Like worker.enqueue_apply without the "another server still needs it" case (the show page covers that).
    return card.current_version_id is not None and (
        card.status == "approved" or (card.status == "stale" and card.applied_version_id is not None)
    ) and not cover.hands_off(card.episode, card)


@router.post("/shows/bulk/count")
def bulk_count(body: ShowIds, db: Session = Depends(get_db)) -> dict[str, Any]:
    """What each action would do to the ticked shows, so the bar and the confirm window can say so first
    (AI placement requests and the cards changed by hand that laying out again replaces included)."""
    shows = _shows(db, body.show_ids)
    cards = _cards(db, shows)
    cover = aura.Cover(db, [s.id for s in shows])
    restorable = worker.restorable(db, cards)
    per_show = []
    totals = {"layout": 0, "redo": 0, "ai_layout": 0, "ai_redo": 0, "by_hand": 0, "episodes": 0, "skipped": 0}
    changed = follow_style.changed_by_hand(db, [s.id for s in shows])
    for show in shows:
        eps = list(show.episodes)
        again = worker.would_lay_out(db, eps, force=True)
        n, redo = len(worker.would_lay_out(db, eps)), len(again)
        ai = placement.show_info(db, show)["ai"]
        per_show.append({"id": show.id, "title": show.title, "episodes": len(eps), "layout": n, "redo": redo, "ai": ai, "skipped": show.skipped})
        totals["layout"] += n
        totals["redo"] += redo
        totals["by_hand"] += sum(e.id in changed for e in again)
        totals["ai_layout"] += n if ai else 0
        totals["ai_redo"] += redo if ai else 0
        totals["episodes"] += len(eps)
        totals["skipped"] += 1 if show.skipped else 0
    return {
        "shows": per_show,
        **totals,
        "cards": len(cards),
        "approve": sum(_to_approve(c, cover) for c in cards),
        "send": sum(_to_send(c, cover) for c in cards),
        "restore": sum(not cover.to_pick(c.episode, c) for c in restorable),
        "restore_kept": sum(cover.to_pick(c.episode, c) for c in restorable),  # the artist's card stays there
    }


@router.post("/shows/bulk")
def bulk_action(body: BulkBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run one action on every ticked show, as each show's own button would: lay out (episodes with no card),
    lay out again (every episode), approve, send to the media server, put the originals back, skip or stop
    skipping. Skipped shows and seasons are left out of layouts, as everywhere."""
    if body.action == "approve":
        servers.hold_main(db, servers.main_id(db))
    else:
        write_alone(db)  # Make main can be changing which server the cards are on
    shows = _shows(db, body.show_ids)
    action = body.action
    out: dict[str, Any] = {"action": action, "shows": len(shows)}
    if action in ("layout", "redo"):
        eps = [e for s in shows for e in s.episodes]
        out |= worker.enqueue_layout(db, eps, force=action == "redo")
    elif action == "approve":
        approved = 0
        cover = aura.Cover(db, [s.id for s in shows])
        for card in _cards(db, shows):
            if _to_approve(card, cover):
                card.status = "approved"
                approved += 1
                events.log(db, "card", "card_approved", card.id, episode_id=card.episode_id, bulk=True)
        out["approved"] = approved
    elif action in ("send", "restore"):
        cards = _cards(db, shows)
        out |= worker.enqueue_apply(db, cards, restore=action == "restore")
    else:
        skip = action == "skip"
        cancelled = 0
        for show in shows:
            show.skipped = skip
        if skip:
            waiting = db.scalars(
                select(Job.id)
                .join(Card, Card.id == Job.card_id)
                .join(Episode, Episode.id == Card.episode_id)
                .where(Job.type == "layout", Job.status == "queued", Episode.show_id.in_([s.id for s in shows]))
            ).all()
            cancelled = worker.cancel_queued(db, list(waiting)) if waiting else 0
        out["cancelled"] = cancelled
        for show in shows:
            events.log(db, "show", "show_skipped" if skip else "show_unskipped", show.id, season=None, bulk=True)
    db.commit()
    return out
