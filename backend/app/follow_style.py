"""Cards already made follow the default title style (Settings -> Title style and fonts) when it changes.

Saving the defaults can lay out again every card that follows them. A card someone changed by hand stays as it is, and
so do the cards of a show with a Title style of its own, a skipped show or season, a library that's turned off, and an
episode with an artist's card. A card that was already sent goes out again without review (`card.send_again`, until it's
sent, someone works on it, or it can't go); any other waits in Review, one another app replaced included.

A card being laid out or sent at that moment may still get the old style, so it's marked, and the worker calls `redo_after`
when the job is done."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from . import aura, new_episodes, placement, worker
from . import style as style_mod
from .db import session_scope, write_alone
from .fonts import get_registry
from .models import Card, CardVersion, Episode, Job, Show, Theme
from .theme import user_defaults

AT_ONCE = 100  # cards queued per write, so nothing else waits long for the database


def _version_by_hand():
    """The card's version is someone's own: an edit, Ask AI or a still picked for this one card (`by_hand`, pipeline.py),
    or an older version put back. Laying the card out again replaces it."""
    every = aliased(CardVersion)
    newest = select(func.max(every.version_no)).where(every.card_id == Card.id).correlate(Card).scalar_subquery()
    return or_(
        CardVersion.layout_source == "user",
        CardVersion.version_no != newest,
        func.coalesce(CardVersion.safe_zones["by_hand"].as_boolean(), False).is_(True),
    )


def changed_by_hand(db: Session, show_ids: list[int]) -> set[int]:
    """The episodes of these shows whose card laying them all out again would take someone's own work from. One with only
    a style of its own (`style_overrides`) isn't here: a new layout keeps that."""
    stmt = (
        select(Card.episode_id)
        .join(CardVersion, CardVersion.id == Card.current_version_id)
        .join(Episode, Episode.id == Card.episode_id)
        .where(Episode.show_id.in_(show_ids), _version_by_hand())
    )
    return set(db.scalars(stmt))


def _following(db: Session, card_ids: list[int] | None = None) -> list[Card]:
    """The cards that follow the defaults, whatever they're doing now. One with a style of its own doesn't."""
    stmt = (
        select(Card, Theme.label_style)
        .join(CardVersion, CardVersion.id == Card.current_version_id)
        .join(Episode, Episode.id == Card.episode_id)
        .join(Show, Show.id == Episode.show_id)
        .outerjoin(Theme, Theme.show_id == Show.id)
        .where(Show.library_id.in_(new_episodes.turned_on(db)))
        .where(~_version_by_hand())
        .order_by(Show.id, Episode.season, Episode.number)
    )
    if card_ids is not None:
        stmt = stmt.where(Card.id.in_(card_ids))
    cards = [card for card, look in db.execute(stmt) if not card.style_overrides and not (look or {}).get("style")]
    cover = aura.Cover.of(db, [c.episode for c in cards])
    return [
        c for c in cards
        if not c.episode.show.skips(c.episode.season) and cover.why_not(c.episode) is None and not cover.hands_off(c.episode, c)
    ]


def _sent(card: Card, was: dict[int, str] | None = None) -> bool:
    status = (was or {}).get(card.id, card.status)  # waiting for Fresh TMDB stills, it goes back to that
    return card.send_again or (status == "applied" and card.applied_version_id == card.current_version_id)


def _goes_out(card: Card, was: dict[int, str]) -> bool:
    return _sent(card, was) or card.status == "applying"


def _before_fresh(db: Session) -> dict[int, str]:
    from . import fresh_stills

    return fresh_stills.was(db)


def count(db: Session, defaults: dict[str, Any]) -> dict[str, Any]:
    """What saving these defaults would lay out again, and send again, so the page can say so first. `waiting` of them are
    in the queue already, so they get the new style whether or not the rest is redone."""
    fonts = get_registry()
    new = style_mod.clean_defaults(defaults, fonts)
    cards = [] if new == user_defaults(db, fonts) else [c for c in _following(db) if c.status != "restoring"]
    was = _before_fresh(db)
    model = placement.model_status(db)
    # The same for all: none of them has a style of its own.
    ai = model["usable"] and placement.uses_ai(db, {**style_mod.BUILTIN_DEFAULTS, **new})
    return {
        "cards": len(cards),
        "waiting": sum(c.status == "queued" and c.id not in was for c in cards),
        "send": sum(_goes_out(c, was) for c in cards),
        "ai_requests": len(cards) if ai else 0,
        "model": model["model"] if ai else None,
    }


def _queue(db: Session, cards: list[Card], *, auto: bool = False) -> None:
    sent = [c.episode for c in cards if _sent(c)]
    rest = [c.episode for c in cards if not _sent(c)]
    worker.enqueue_layout(db, sent, force=True, send_again=True)
    worker.enqueue_layout(db, rest, force=True, auto=auto)


def _jobs(db: Session, card_ids: list[int]) -> dict[int, list[Job]]:
    out: dict[int, list[Job]] = {}
    for job in db.scalars(select(Job).where(Job.card_id.in_(card_ids), Job.status.in_(("queued", "running")))):
        out.setdefault(job.card_id, []).append(job)
    return out


def redo(db: Session) -> dict[str, int]:
    """Lay out again every card that follows the defaults, which have to be saved (and committed) by now. Says how many,
    and how many of them go out again. One with a job now is done after it (`card.redo_after`), except a layout that hasn't
    started: that one finds the new defaults by itself (not one for Fresh TMDB stills, which may leave the card alone)."""
    ids = [c.id for c in _following(db)]
    done = {"queued": 0, "send": 0}
    for i in range(0, len(ids), AT_ONCE):
        with session_scope() as one:
            write_alone(one)
            cards = [c for c in _following(one, ids[i : i + AT_ONCE]) if c.status != "restoring"]
            jobs = _jobs(one, [c.id for c in cards])
            done["queued"] += len(cards)
            was = _before_fresh(one)
            done["send"] += sum(_goes_out(c, was) for c in cards)
            for card in cards:
                mine = jobs.get(card.id, [])
                card.redo_after = bool(mine) and not any(j.type == "layout" and j.status == "queued" and not j.run_id for j in mine)
            _queue(one, [c for c in cards if c.id not in jobs])
    db.expire_all()
    return done


def follows(db: Session, card: Card) -> bool:
    return bool(_following(db, [card.id]))


def redo_after(job_id: int, card_id: int, *, auto: bool = False) -> bool:
    """After a job, whether it worked or not: queue the card once more if the defaults changed meanwhile. `auto`: it was a
    new episode's layout, and the next one is too."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None or not card.redo_after:
            return False
    with session_scope() as db:
        write_alone(db)
        card = db.get(Card, card_id)
        if card is None or not card.redo_after or any(j.id != job_id for j in _jobs(db, [card_id]).get(card_id, [])):
            return False  # with another job going, it's done after that one
        card.redo_after = False
        cards = _following(db, [card_id])
        _queue(db, cards, auto=auto)
        return bool(cards) and card.status == "queued"
