"""Episodes waiting to be laid out, for Review's "New episodes" bar, Library's "N new" and the sidebar count.

An episode needs laying out when its show already has cards (so its style is set) and the episode has none:
one a sync didn't lay out by itself (it arrived before the show was laid out, while "Lay out new episodes"
was off, or when its layout couldn't start). Left out: skipped shows and seasons, episodes still waiting for
their real title, ones with an artist's card or still waiting for one (aura.py), ones in the queue, and failed ones (Library's Failed filter has those).
New shows: never laid out, not skipped, with an episode that arrived in the last week.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import aura, servers
from .models import Card, Episode, Library, Show, utcnow
from .titles import waiting_ids
from .worker import BUSY_STATUSES

NEW_SHOW_DAYS = 7


def turned_on(db: Session) -> list[int]:
    """The libraries of the current server that are on in Settings."""
    server = servers.current_server(db)
    if server is None:
        return []
    return list(db.scalars(select(Library.id).where(Library.server_id == server.id, Library.enabled.is_(True))))


def _laid_out_show_ids(db: Session, library_ids: list[int]):
    return (
        select(Episode.show_id)
        .join(Card, Card.episode_id == Episode.id)
        .join(Show, Show.id == Episode.show_id)
        .where(Card.current_version_id.is_not(None), Show.library_id.in_(library_ids))
        .distinct()
    )


def to_lay_out(db: Session, library_ids: list[int] | None = None) -> list[Episode]:
    """Episodes of laid-out shows with no card yet (see the module note), in show and episode order."""
    libs = turned_on(db) if library_ids is None else library_ids
    if not libs:
        return []
    rows = list(
        db.scalars(
            select(Episode)
            .outerjoin(Card, Card.episode_id == Episode.id)
            .where(
                Episode.show_id.in_(_laid_out_show_ids(db, libs)),
                or_(
                    Card.id.is_(None),
                    Card.current_version_id.is_(None) & Card.status.not_in((*BUSY_STATUSES, "failed")),
                ),
            )
            .order_by(Episode.show_id, Episode.season, Episode.number)
        )
    )
    rows = [ep for ep in rows if not ep.show.skips(ep.season)]
    waiting, cover = waiting_ids(db, rows), aura.Cover.of(db, rows)
    return [ep for ep in rows if ep.id not in waiting and cover.why_not(ep) is None]


def counts_by_show(db: Session, library_ids: list[int] | None = None) -> Counter[int]:
    return Counter(ep.show_id for ep in to_lay_out(db, library_ids))


def summary(db: Session) -> dict:
    """For /api/status (the sidebar count) and Review's bar."""
    libs = turned_on(db)
    eps = to_lay_out(db, libs)
    per_show = Counter(ep.show_id for ep in eps)
    titles = {s.id: s.title for s in db.scalars(select(Show).where(Show.id.in_(list(per_show))))} if per_show else {}
    shows = sorted(
        ({"id": sid, "title": titles.get(sid, ""), "episodes": n} for sid, n in per_show.items()),
        key=lambda s: (-s["episodes"], s["title"].casefold()),
    )
    return {"episodes": len(eps), "shows": shows, "new_shows": new_shows(db, libs)}


def new_shows(db: Session, library_ids: list[int]) -> list[dict]:
    """Shows never laid out (and not skipped) with an episode that arrived in the last week, newest first."""
    if not library_ids:
        return []
    since = utcnow() - timedelta(days=NEW_SHOW_DAYS)
    laid_out = _laid_out_show_ids(db, library_ids)
    rows = db.execute(
        select(Show, Episode)
        .join(Episode, Episode.show_id == Show.id)
        .where(
            Show.library_id.in_(library_ids),
            Show.skipped.is_(False),
            Show.id.not_in(laid_out),
            Episode.first_seen_at >= since,
        )
    )
    newest: dict[int, tuple[Show, object, int]] = {}
    cover = aura.Cover(db)
    for show, ep in rows.all():
        if cover.covered(ep, show) or cover.waiting_until(ep, None, show) is not None:
            continue
        at = ep.first_seen_at
        _, best, n = newest.get(show.id, (show, at, 0))
        newest[show.id] = (show, max(best, at), n + 1)
    ordered = sorted(newest.values(), key=lambda t: t[1], reverse=True)
    return [{"id": s.id, "title": s.title, "episodes": n} for s, _, n in ordered]
