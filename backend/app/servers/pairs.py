"""Which of the main server's libraries goes best with each library on another server, by the shows they share.

Shows are matched as a sync matches them (`links._Catalog`). It's only a suggestion: it's filled in while a server is being
added, and shown next to what's chosen for one that's connected. Nothing here changes a mapping.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import settings_store
from ..models import Library, Show
from . import contents, current_server
from .base import LibraryInfo, ShowInfo
from .links import LIB_4K, _Catalog, hand_matches

COVERS = 0.9  # of the shows there that the main server has too: less, and mapping it to one library leaves shows out
CLOSE = 0.1  # libraries whose scores are this close are a tie, for their names to break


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
        best = _best(there.title, len(shows.get(there.key, [])), shared, {lib.id: (lib.title, len(by_library[lib.id])) for lib in mains})
        out[there.key] = {"shares": {lib_id: len(both) for lib_id, both in shared.items()}, "suggested": best}
    return out


def _best(title: str, size: int, shared: dict[int, set[str]], mains: dict[int, tuple[str, int]]) -> int | None:
    """The main library that clearly goes with this one, or None."""
    anywhere = len(set().union(*shared.values()))
    scores = {}
    for lib_id, both in shared.items():
        n, other = len(both), mains[lib_id][1]
        if n >= COVERS * anywhere and 2 * n >= min(size, other):
            scores[lib_id] = n / max(size + other - n, 1)  # of all shows in either, how many are in both
    if not scores:
        return None
    top = max(scores.values())
    tied = [lib_id for lib_id, score in scores.items() if top - score < CLOSE]
    for alike in (_words, lambda name: bool(LIB_4K.search(name))):
        if len(tied) < 2:
            break
        named = [lib_id for lib_id in tied if alike(mains[lib_id][0]) == alike(title)]
        tied = named if len(named) == 1 else tied
    return tied[0] if len(tied) == 1 else None


def _words(name: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", name.casefold()))


def keep(db: Session, server_id: int, found: dict[str, dict]) -> None:
    settings_store.put(db, pairs_key(server_id), json.dumps(found))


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
