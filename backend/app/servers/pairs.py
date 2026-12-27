"""Which of the main server's libraries goes best with each library on another server, by the shows they share. What a library is
called says nothing: people name them all kinds of things.

Shows are matched as a sync matches them (`links._Catalog`). It's only a suggestion: it's filled in while a server is being
added, and shown next to what's chosen for one that's connected. Nothing here changes a mapping.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import settings_store
from ..models import Library, Show
from . import contents, current_server
from .base import LibraryInfo, ShowInfo
from .links import _Catalog, hand_matches, matches_key, missing_key, sync_key

COVERS = 0.9  # of the shows there that the main server has too: less, and mapping it to one library leaves shows out
CLOSE = 0.1  # libraries whose scores are this close are a tie, and neither is suggested


def pairs_key(server_id: int) -> str:
    return f"servers.{server_id}.pairs"


def find(db: Session, libraries: list[LibraryInfo], shows: dict[str, list[ShowInfo]], server_id: int | None = None) -> dict[str, dict]:
    """For each library there, by its id there: {"shares": {main library id: shows in both}, "suggested": id or None}.
    `server_id`: a connected server's, whose shows can be matched by hand."""
    main = current_server(db)
    mains = list(db.scalars(select(Library).where(Library.server_id == (main.id if main else None), Library.enabled.is_(True))))
    by_library: dict[int, list[Show]] = {lib.id: [] for lib in mains}
    for show in db.scalars(select(Show).where(Show.library_id.in_(by_library))):
        by_library[show.library_id].append(show)
    catalog = _Catalog(contents.Catalog(libraries, shows, {}))
    by_hand = hand_matches(db, server_id) if server_id is not None else {}

    out = {}
    for there in libraries:
        shared: dict[int, set[str]] = {}
        for lib in mains:
            both: set[str] = set()
            for show in by_library[lib.id]:
                hits, _why = catalog.find(show, by_hand.get(show.id), lambda key, mine=there.key: key == mine)
                both.update(info.remote_id for _key, info in hits)
            if both:
                shared[lib.id] = both
        best = _best(len(shows.get(there.key, [])), shared, {lib.id: len(by_library[lib.id]) for lib in mains})
        out[there.key] = {"shares": {lib_id: len(both) for lib_id, both in shared.items()}, "suggested": best}
    return out


def _best(size: int, shared: dict[int, set[str]], mains: dict[int, int]) -> int | None:
    """The main library that clearly goes with this one, or None. `size`, `mains`: how many shows this one and those have."""
    anywhere = len(set().union(*shared.values()))
    scores = {}
    for lib_id, both in shared.items():
        n, other = len(both), mains[lib_id]
        if n >= COVERS * anywhere and 2 * n >= min(size, other):
            scores[lib_id] = n / max(size + other - n, 1)  # of all shows in either, how many are in both
    if not scores:
        return None
    top = max(scores.values())
    tied = [lib_id for lib_id, score in scores.items() if top - score < CLOSE]
    return tied[0] if len(tied) == 1 else None


def keep(db: Session, server_id: int, found: dict[str, dict]) -> None:
    settings_store.put(db, pairs_key(server_id), json.dumps(found))


def forget(db: Session, server_id: int) -> None:
    """Everything kept in the settings about another server, which is removed or becomes the main one."""
    for key in (sync_key(server_id), missing_key(server_id), matches_key(server_id), pairs_key(server_id)):
        settings_store.delete(db, key)


def kept(db: Session, server_id: int) -> dict[str, dict]:
    """What `find` said at the last sync, for the main libraries that are still there."""
    try:
        raw = json.loads(settings_store.get(db, pairs_key(server_id)) or "{}")
    except ValueError:
        return {}
    main = current_server(db)
    there = set(db.scalars(select(Library.id).where(Library.server_id == (main.id if main else None), Library.enabled.is_(True))))
    return {
        key: {"shares": {int(i): n for i, n in pair["shares"].items() if int(i) in there},
              "suggested": pair["suggested"] if pair["suggested"] in there else None}
        for key, pair in raw.items()
    }


def out(pair: dict | None) -> dict:
    """How the API says it."""
    pair = pair or {"shares": {}, "suggested": None}
    return {"suggested_id": pair["suggested"], "matches": {str(i): n for i, n in pair["shares"].items()}}
