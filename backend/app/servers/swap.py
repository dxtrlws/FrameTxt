"""Make main: another server becomes the main one, and the main one becomes another server.

Both stay connected, and nothing is uploaded, restored or deleted on either. What FrameTxt knows about each server (sent
cards, backed-up originals, what changed there) moves with it: the main server's is on `episode` / `card`, another
server's in `episode_link`, so the two trade places here.

The new main server is read in full first (network, outside any write). `plan` then says what would happen, and `make`
does it in one transaction, so a failure changes nothing. `make` plans again: the caller compares the numbers with what the
owner agreed to.

Every item on the new main server becomes an episode of its own, with the card it gets now. When several there (a TV and a
4K copy) got the same card, each has its own copy of it from then on. FrameTxt's episodes keep their ids where they can, so
versions, title styles and hand edits stay. Cards for episodes the new main server doesn't have are deleted.
"""

from __future__ import annotations

import hashlib
import logging
from collections import Counter, defaultdict
from collections.abc import Iterator, Set
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.orm import Session

from .. import aura, events, sync
from ..models import (
    ANOTHER_CARD,
    ArtistCard,
    Card,
    CardVersion,
    Episode,
    EpisodeLink,
    Job,
    Library,
    MediaServer,
    Show,
    Still,
    Theme,
)
from . import (
    contents,
    current_server,
    extra_servers,
    finish,
    hold_sending,
    links,
    pairs,
)
from .base import EpisodeInfo

log = logging.getLogger("frametxt.servers.swap")

# What History and the change checks look up by server. Without a `server_id` an event is about the main server.
SERVER_EVENTS = (
    *links.CHANGE_ACTIONS, links.ARTIST_ACTION, "card_applied", "card_restored", "card_send_failed", "card_restore_failed", "labels_failed",
    "original_backed_up", "kometa_redrawn",
)


class Busy(Exception):
    """A sync, a send or a check is running."""


@contextmanager
def quiet(db: Session) -> Iterator[None]:
    """Nothing else reads or writes the servers' state meanwhile. `Busy` when something is at it already.
    In a transaction nobody else can write in (`db.write_alone`)."""
    if not aura._refresh_lock.acquire(blocking=False):
        raise Busy("FrameTxt is checking AURA. Try again when it's done.")
    try:
        if not links._looking.acquire(blocking=False):
            raise Busy("A sync is running. Try again when it's done.")
        try:
            if sync.busy(db):
                raise Busy("A sync is running. Try again when it's done.")
            if aura.checking():
                raise Busy("FrameTxt is checking AURA. Try again when it's done.")
            sending = select(Job.id).where(Job.type.in_(("apply", "restore")), Job.status.in_(("queued", "running")))
            if db.scalar(sending.limit(1)) is not None:
                raise Busy("Cards are being sent or restored, or wait for it. Try again when that's done, or cancel it on the Queue page.")
            if db.scalar(select(Job.id).where(Job.type == "layout", Job.status == "running").limit(1)) is not None:
                raise Busy("A card is being laid out. Try again when it's done.")
            if db.scalar(select(Job.id).where(Job.run_id.is_not(None), Job.status == "queued").limit(1)) is not None:
                raise Busy("Fresh TMDB stills are on their way. Try again when that's done, or cancel it on the Queue page.")
            yield
        finally:
            links._looking.release()
    finally:
        aura._refresh_lock.release()


@dataclass
class Item:
    """An episode on the new main server, and FrameTxt's episode whose card it gets."""

    library: str
    info: EpisodeInfo
    episode_id: int
    link: EpisodeLink | None  # what FrameTxt sent there, when it was this episode's or another copy's card


@dataclass
class Plan:
    items: dict[str, Item] = field(default_factory=dict)  # by its id there
    options: dict[int, list[str]] = field(default_factory=dict)  # FrameTxt episode -> every item there that could be it
    settings_from: dict[str, int] = field(default_factory=dict)  # library there that's included -> the main library it's like
    alike: dict[str, dict] = field(default_factory=dict)  # library there -> what it shares with the main ones (`pairs.kept`)
    kept: int = 0
    there: int = 0
    to_send: int = 0
    deleted: int = 0
    missing: list[str] = field(default_factory=list)  # shows with cards that aren't there, or not in a library that gets cards
    fewer: list[str] = field(default_factory=list)  # shows it has fewer copies of than there are cards for
    left: int = 0  # cards in its libraries that are off: they stay there, and FrameTxt can't restore them any more
    digest: str = ""  # which cards these are, and what becomes of each: the same numbers can be about others

    def fit(self, key: str, main_library: int) -> tuple[bool, int]:
        """How well a library there goes with one of the main server's, by their shows. The lowest is best."""
        pair = self.alike.get(key, {"shares": {}, "suggested": None})
        return pair["suggested"] != main_library, -pair["shares"].get(main_library, 0)

    def out(self) -> dict[str, Any]:
        return {
            "kept": self.kept, "there": self.there, "to_send": self.to_send, "deleted": self.deleted, "left": self.left,
            "missing": self.missing, "fewer": self.fewer, "digest": self.digest,
        }


def plan(db: Session, new: MediaServer, catalog: contents.Catalog) -> Plan:
    """What `make` would do. FrameTxt has to know every library in `catalog` (`keep_libraries`)."""
    out = Plan()
    found = links.find_items(db, new, catalog)
    linked = {link.remote_id: link for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == new.id))}
    cards = {c.episode_id: c for c in db.scalars(select(Card).where(Card.current_version_id.is_not(None)))}
    added = {lib.remote_key: lib.id for lib in db.scalars(select(Library).where(Library.server_id == new.id))}
    out.alike = pairs.kept(db, new.id)
    for remote_id, choices in found.wants.items():
        _rank, ep_id, key, info = choices[0]
        out.items[remote_id] = Item(key, info, ep_id, linked.get(remote_id))
        for _r, option, _k, _i in choices:
            out.options.setdefault(option, []).append(remote_id)

    # An item FrameTxt sent a card to is that card's episode, also when its show can't be told by id or title any more, or its
    # library is to get another one's cards from now on: that one hasn't been sent, or the item would be its episode's.
    there = {info.remote_id: (key, info) for key, infos in catalog.episodes.items() for info in infos}
    on = set(db.scalars(select(Library.remote_key).where(Library.server_id == new.id, Library.enabled.is_(True))))
    for remote_id, link in linked.items():
        ep_id = link.episode_id
        if ep_id not in cards or remote_id not in there or not (links._has_ours(link) or link.state == links.KEPT):
            continue
        key, info = there[remote_id]
        if key in on:
            out.items[remote_id] = Item(key, info, ep_id, link)
            if remote_id not in out.options.setdefault(ep_id, []):
                out.options[ep_id].append(remote_id)

    # A card whose episode only has items that get another copy's card takes one of those that has several, so it's kept:
    # in the library that goes with its own, or else shares the most shows with it.
    uses = Counter(item.episode_id for item in out.items.values())
    for ep_id in sorted(cards.keys() - uses.keys()):
        mine = found.library_of.get(ep_id, 0)
        spare = [r for r in out.options.get(ep_id, []) if uses[out.items[r].episode_id] > 1]
        spare.sort(key=lambda r: (*out.fit(out.items[r].library, mine), added[out.items[r].library], r))
        if spare:
            uses[out.items[spare[0]].episode_id] -= 1
            out.items[spare[0]].episode_id = ep_id
            uses[ep_id] += 1

    # Which libraries are included: the ones with something from an included library, and any that's mapped to one. A library
    # that was off stays off, with its shows and cards out of sight as before.
    included = set(db.scalars(select(Library.id).where(Library.server_id != new.id, Library.enabled.is_(True))))
    like: dict[str, Counter[int]] = defaultdict(Counter)
    for item in out.items.values():
        if (main_library := found.library_of[item.episode_id]) in included:
            like[item.library][main_library] += 1
    out.settings_from = {key: counted.most_common(1)[0][0] for key, counted in like.items()}
    for lib in db.scalars(select(Library).where(Library.server_id == new.id, Library.enabled.is_(True), Library.source_id.is_not(None))):
        if lib.source_id in included:
            out.settings_from[lib.remote_key] = lib.source_id

    # The numbers for the question
    known = aura.known(db).keys()
    after: dict[int, set[str]] = defaultdict(set)
    said = []
    for remote_id, item in out.items.items():
        card = cards.get(item.episode_id)
        if card is not None:
            status = _on_new_main(card, item, known)["status"]
            after[item.episode_id].add(status)
            said.append(("card", remote_id, card.id, status))
    out.kept = len(after)
    out.there = sum(states == {"applied"} for states in after.values())
    out.to_send = sum("approved" in states for states in after.values())
    out.deleted = len(cards) - out.kept
    show_of = {ep: (show, title) for ep, show, title in db.execute(select(Episode.id, Show.id, Show.title).join(Show, Show.id == Episode.show_id))}
    gone = cards.keys() - after.keys()
    partly = {show_of[i][0] for i in out.options}  # the show is there, but not this episode, or not enough copies of it
    out.missing = sorted({show_of[i][1] for i in gone if show_of[i][0] not in partly}, key=str.casefold)
    out.fewer = sorted({show_of[i][1] for i in gone if show_of[i][0] in partly}, key=str.casefold)
    left = [remote_id for remote_id, link in linked.items() if remote_id not in out.items and links._has_ours(link)]
    out.left = len(left)
    said += [("deleted", cards[i].id) for i in gone] + [("left", remote_id) for remote_id in left]
    out.digest = hashlib.sha256(repr(sorted(said, key=repr)).encode()).hexdigest()
    return out


def _on_new_main(card: Card, item: Item, known: Set[int]) -> dict[str, Any]:
    """`_there`, and the version that counts as approved: the one it has now, when that was approved or sent before. That
    it was sent can't be told any more on a server that didn't get it."""
    out = _there(card, item, known)
    if out["status"] in ("approved", "applied", "stale", "taken_over") and card.reviewed:
        out["approved_version_id"] = card.current_version_id
    return out


def _there(card: Card, item: Item, known: Set[int]) -> dict[str, Any]:
    """The card as it is on the new main server: what was sent there, and the status that goes with it. `known`: the
    episodes AURA has an artist's card for."""
    link, was = item.link, card.status
    mine = link is not None and link.episode_id == card.episode_id
    ours = link is not None and links._has_ours(link)
    version = (link.sent_version_id if mine and link.sent_version_id is not None else ANOTHER_CARD) if ours else None
    out = {
        "applied_version_id": version,
        "applied_at": link.sent_at if ours else None,
        "applied_thumb_url": link.sent_thumb if ours else None,
        "label_changes": link.label_changes if link is not None else None,
        "status": was,
    }
    if was in ("none", "queued", "generating"):
        return out  # nothing to send yet
    state = link.state if mine else "sent" if ours else ""
    if link is not None and link.state == links.KEPT:
        out["status"] = "needs_review"  # their picture stays until someone says otherwise
    elif state == "sent" and version == card.current_version_id:
        out["status"] = "applied"
    elif was in ("needs_review", "failed"):
        return out  # it waits for the same thing as before
    elif state in ("stale", "taken_over"):
        seen = card.reviewed or version == card.current_version_id  # else nobody approved it as it is now
        out["status"] = state if seen else "needs_review"
    elif was == "artist":
        out["status"] = was  # AURA's part (aura.settle) says whether the artist's card shows on this server too
    else:
        # Ready to send, but never over an artist's card nobody picked against: only when this server shows one of
        # FrameTxt's, or the last look at its picture saw it isn't the artist's
        thumb = item.info.thumb_ref
        clear = (was in ("approved", "applied") and ours and link.sent_thumb == thumb) or (
            was == "approved" and mine and link.artist_there is False and link.judged_thumb == thumb
        )
        out["status"] = "approved" if clear or card.episode_id not in known else "needs_review"
    return out


# -- the swap ------------------------------------------------------------------------------


def _clone(db: Session, row: Any, **changes: Any) -> Any:
    kind = type(row)
    values = {c.key: getattr(row, c.key) for c in inspect(kind).column_attrs if c.key != "id"}
    copy = kind(**{**values, **changes})
    db.add(copy)
    db.flush()
    return copy


def _on_old_main(db: Session, old: MediaServer) -> list[tuple[int, dict[str, Any]]]:
    """(episode id, what `episode_link` says about it) for every episode on the server that's the main one now."""
    artists = {r.episode_id: r for r in db.scalars(select(ArtistCard))}
    known = aura.known(db)
    out = []
    stmt = select(Episode, Library.remote_key, Card).join(Show, Show.id == Episode.show_id).join(Library, Library.id == Show.library_id)
    for ep, library, card in db.execute(stmt.outerjoin(Card, Card.episode_id == Episode.id).where(Library.server_id == old.id)):
        artist = artists.get(ep.id)
        sent = card is not None and card.applied_version_id is not None
        state = "sent" if sent else ""
        if artist is not None and artist.on_server and ep.id in known and not aura._ours(ep, card):
            state = links.ARTIST
        elif ep.keeps_theirs:
            state = links.KEPT
        elif sent and card.status in ("stale", "taken_over") and links._main_changed(db, card):
            state = card.status
        out.append((ep.id, {
            "server_id": old.id, "remote_id": ep.remote_id, "library_key": library, "server_thumb": ep.server_thumb,
            "original_asset_id": ep.original_thumb_asset_id, "state": state, "last_seen_at": ep.last_seen_at,
            "sent_version_id": (card.applied_version_id or None) if sent else None,
            "sent_at": card.applied_at if sent else None, "sent_thumb": card.applied_thumb_url if sent else None,
            "locked": ep.thumb_locked, "label_changes": card.label_changes if card is not None else None,
            "artist_there": artist.on_server if artist is not None else None,
            "judged_thumb": artist.judged_thumb if artist is not None else None,
            "judged_image": artist.judged_image if artist is not None else None,
            "in_original": artist.in_original if artist is not None else False,
        }))
    return out


def _swap_events(db: Session, old: MediaServer, new: MediaServer) -> None:
    """What was about the main server is about another one now, and the other way round."""
    actions = ", ".join(f"'{a}'" for a in SERVER_EVENTS)
    where = f"entity_type in ('card', 'episode') and action in ({actions})"  # noqa: S608 - only names from above
    db.execute(text(
        f"update event set details = json_set(details, '$.server_id', :id, '$.server', :name) "  # noqa: S608
        f"where {where} and json_extract(details, '$.server_id') is null"
    ), {"id": old.id, "name": old.name})
    db.execute(text(
        f"update event set details = json_remove(details, '$.server_id', '$.server') "  # noqa: S608
        f"where {where} and json_extract(details, '$.server_id') = :id"
    ), {"id": new.id})


def make(db: Session, new: MediaServer, catalog: contents.Catalog, p: Plan) -> None:
    """Swap `new` with the main server, as `p` says. In one transaction, inside `quiet`."""
    old = current_server(db)
    others = [s for s in extra_servers(db) if s.id != new.id]
    old_libraries = {lib.id: lib for lib in db.scalars(select(Library).where(Library.server_id == old.id))}
    new_libraries = {lib.remote_key: lib for lib in db.scalars(select(Library).where(Library.server_id == new.id))}
    old_shows = {s.id: s.remote_id for s in db.scalars(select(Show))}
    library_of = dict(db.execute(select(Episode.id, Show.library_id).join(Show, Show.id == Episode.show_id)).all())
    show_of = dict(db.execute(select(Episode.id, Episode.show_id)).all())
    by_hand = links.hand_matches(db, new.id)
    was_there = _on_old_main(db, old)
    goes_with = _turned_round(db, old_libraries, new_libraries, catalog, p, show_of, library_of)
    _swap_events(db, old, new)

    # Every id is another server's now. Ids can be the same on both, so the old ones make room first.
    db.execute(update(Episode).values(remote_id=text("'moving:' || id")).execution_options(synchronize_session=False))
    db.execute(update(Show).values(remote_id=text("'moving:' || id")).execution_options(synchronize_session=False))
    links_there = {remote_id: {c.key: getattr(i.link, c.key) for c in inspect(EpisodeLink).column_attrs}
                   for remote_id, i in p.items.items() if i.link is not None}
    states, known = {}, aura.known(db).keys()
    for remote_id, item in p.items.items():
        card = db.scalars(select(Card).where(Card.episode_id == item.episode_id)).first()
        states[remote_id] = _on_new_main(card, item, known) if card is not None else None
    db.flush()
    db.expire_all()

    shows, episodes, versions = _build(db, new_libraries, catalog, p, show_of, library_of, links_there, states)

    order = {remote_id: n for n, remote_id in enumerate(episodes)}
    placed: dict[int, list[str]] = defaultdict(list)
    for remote_id in episodes:
        placed[p.items[remote_id].episode_id].append(remote_id)

    def lands(episode_id: int, main_library: int | None) -> int | None:
        """FrameTxt's episode now for what was `episode_id`; of several copies, the one in this library."""
        there = placed.get(episode_id) or [r for r in p.options.get(episode_id, []) if r in order]
        if not there:
            return None
        return episodes[min(there, key=lambda r: (new_libraries[p.items[r].library].id != main_library, order[r]))]

    _others(db, others, goes_with, lands, versions)
    db.execute(delete(EpisodeLink).where(EpisodeLink.server_id == new.id).execution_options(synchronize_session=False))
    for kind in (Episode, Show):  # what the new main server doesn't have
        db.execute(delete(kind).where(kind.remote_id.like("moving:%")).execution_options(synchronize_session=False))

    # The old main server's part, as another server's
    for episode_id, there in was_there:
        now = lands(episode_id, goes_with.get(library_of[episode_id]))
        if now is None:
            continue
        if there["sent_version_id"] is not None and now != episode_id:
            there["sent_version_id"] = versions.get((now, there["sent_version_id"]))
        db.add(EpisodeLink(episode_id=now, **there))
    db.flush()

    # Their roles, libraries and mappings
    for key, lib in new_libraries.items():
        like = old_libraries.get(p.settings_from.get(key, 0))
        lib.enabled, lib.source_id, lib.source_lost = like is not None, None, False
        lib.auto_apply = like is not None and like.auto_apply
        lib.spoiler_safe = like is not None and like.spoiler_safe
    shares = _shares(old_libraries, p, show_of, library_of, new_libraries)
    for lib in old_libraries.values():
        lib.source_id, lib.source_lost = goes_with.get(lib.id), False
        lib.shows_there = len(shares["shows"].get(lib.id, ())) if lib.enabled else None
    new.role, new.mapping_check, old.role = "main", "", "extra"
    new.last_sync_at = None  # the first sync as the main server finds nothing new (`sync._run_sync`)
    db.flush()
    pairs.forget(db, new.id)
    pairs.keep(db, old.id, {
        lib.remote_key: {"shares": {i: len(both) for i, both in shares["both"].get(lib.id, {}).items()}, "suggested": goes_with.get(lib.id)}
        for lib in old_libraries.values()
    })
    for remote_id, show_id in shows.items():  # a show matched by hand has to be found the other way round too
        for was, matched in by_hand.items():
            if matched == remote_id:
                links.set_hand_match(db, old.id, show_id, old_shows[was])
    for server in (old, *others):
        hold_sending(db, server)
    links.settle_off(db, old.id)
    db.expire_all()
    links.back_to_review(db)
    aura.settle(db)
    events.log(
        db, "plex_server", "main_server_changed", new.id, old=old.name, new=new.name, kept_cards=p.kept, there=p.there, to_send=p.to_send,
        lost_cards=p.deleted, lost_shows=[*p.missing, *p.fewer][:20],
    )
    # Sends that failed there: what's still to send waits in Ready to send, and the rest isn't for this server
    db.execute(update(Job).where(Job.type == "apply", Job.status == "failed").values(status="cleared").execution_options(synchronize_session=False))
    finish.start(db, old)
    db.flush()
    log.info("%s is the main server now, and %s one of the others: %s (%d shows)", new.name, old.name, p.out(), len(shows))


def _build(
    db: Session, libraries: dict[str, Library], catalog: contents.Catalog, p: Plan, show_of: dict[int, int], library_of: dict[int, int],
    links_there: dict[str, dict], states: dict[str, dict | None],
) -> tuple[dict[str, int], dict[str, int], dict[tuple[int, int], int]]:
    """FrameTxt's shows and episodes, as the new main server has them. Returns its show ids and episode ids with
    FrameTxt's for each (first the copies in the library that goes with the card's own, which keep its id), and for a copied card (episode id, version id it's a copy of) -> its own."""
    infos = {info.remote_id: (key, info) for key, there in catalog.shows.items() for info in there}
    by_show: dict[str, list[str]] = defaultdict(list)
    for remote_id, item in p.items.items():
        by_show[item.info.show_remote_id].append(remote_id)

    def first(show_there: str) -> tuple:
        key, info = infos[show_there]
        mine = Counter(library_of[p.items[r].episode_id] for r in by_show[show_there]).most_common(1)[0][0]
        return *p.fit(key, mine), libraries[key].id, info.title, show_there

    shows: dict[str, int] = {}
    episodes: dict[str, int] = {}
    versions: dict[tuple[int, int], int] = {}
    placed: set[int] = set()
    for show_there in sorted((s for s in by_show if s in infos), key=first):
        key, info = infos[show_there]
        owner = db.get(Show, Counter(show_of[p.items[r].episode_id] for r in by_show[show_there]).most_common(1)[0][0])
        details = {
            "library_id": libraries[key].id, "remote_id": info.remote_id, "poster_path": info.poster_path,
            "tmdb_id": info.tmdb_id, "tvdb_id": info.tvdb_id, "imdb_id": info.imdb_id,
        }
        if owner.id in shows.values():
            theme = db.scalars(select(Theme).where(Theme.show_id == owner.id)).first()
            owner = _clone(db, owner, **details)
            if theme is not None:
                _clone(db, theme, show_id=owner.id)
        else:
            for name, value in details.items():
                setattr(owner, name, value)
        shows[show_there] = owner.id
        for remote_id in by_show[show_there]:
            item, link = p.items[remote_id], links_there.get(remote_id, {})
            ep = db.get(Episode, item.episode_id)
            card = db.scalars(select(Card).where(Card.episode_id == ep.id)).first()
            twin = ep.id in placed
            artist = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
            if twin:
                ep, card, artist = _copy(db, ep, card, artist, versions)
            episodes[remote_id] = ep.id
            placed.add(ep.id)
            ep.show_id, ep.remote_id, ep.server_thumb = owner.id, remote_id, item.info.thumb_ref
            ep.file_path, ep.duration_ms = item.info.file_path, item.info.duration_ms
            ep.kometa_overlay = item.info.has_kometa_overlay
            ep.original_thumb_asset_id, ep.original_uploaded = link.get("original_asset_id"), None
            ep.thumb_locked, ep.keeps_theirs = bool(link.get("locked")), link.get("state") == links.KEPT
            if artist is not None:
                artist.on_server, artist.judged_thumb = link.get("artist_there"), link.get("judged_thumb")
                artist.judged_image, artist.in_original = link.get("judged_image"), bool(link.get("in_original"))
            now = states[remote_id]
            if card is not None and now is not None:
                sent = now["applied_version_id"]
                for name, value in now.items():
                    setattr(card, name, value)
                if sent and (ep.id, sent) in versions:
                    card.applied_version_id = versions[(ep.id, sent)]
                if twin:
                    card.approved_version_id = versions.get((ep.id, card.approved_version_id))
                card.send_again = card.send_again and sent is not None
                if twin and card.status in ("queued", "generating"):  # the job in the queue is for the other one
                    card.status = "needs_review" if card.current_version_id is not None else "none"
                if card.status in ("stale", "taken_over") and ep.id != item.episode_id:  # its own reason to be in Review
                    events.log(db, "card", links.CHANGE_ACTIONS[card.status == "taken_over"], card.id, episode_id=ep.id, thumb=ep.server_thumb,
                               was=card.applied_thumb_url, times=1, source="unknown", provider="")
            db.flush()
    return shows, episodes, versions


def _copy(
    db: Session, ep: Episode, card: Card | None, artist: ArtistCard | None, versions: dict[tuple[int, int], int],
) -> tuple[Episode, Card | None, ArtistCard | None]:
    """An episode of its own for another copy on the new main server, with its own copy of the card. The pictures are shared."""
    twin = _clone(db, ep, remote_id=f"copy:{ep.id}:{len(versions)}", local_thumb_path=None, local_thumb_sha256=None,
                  local_original_asset_id=None, local_thumb_error=None)
    twin_artist = _clone(db, artist, episode_id=twin.id) if artist is not None else None
    if card is None:
        return twin, None, twin_artist
    stills = {s.id: _clone(db, s, episode_id=twin.id).id for s in db.scalars(select(Still).where(Still.episode_id == ep.id).order_by(Still.id))}
    twin_card = _clone(db, card, episode_id=twin.id, redo_after=False)
    for v in db.scalars(select(CardVersion).where(CardVersion.card_id == card.id).order_by(CardVersion.id)):
        versions[(twin.id, v.id)] = _clone(db, v, card_id=twin_card.id, still_id=stills.get(v.still_id)).id
    twin_card.current_version_id = versions.get((twin.id, card.current_version_id))
    return twin, twin_card, twin_artist


def _others(db: Session, others: list[MediaServer], goes_with: dict[int, int | None], lands, versions: dict[tuple[int, int], int]) -> None:
    """The servers that were and stay other servers: their mappings, and which episode each of their items gets its card from.
    A library whose main library has no counterpart waits for the owner to choose one."""
    for server in others:
        by_key = {}
        for lib in db.scalars(select(Library).where(Library.server_id == server.id)):
            if lib.source_id is not None:
                lib.source_id = goes_with.get(lib.source_id)
                lib.source_lost = lib.source_id is None
            by_key[lib.remote_key] = lib.source_id
        for link in list(db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server.id))):
            was, now = link.episode_id, lands(link.episode_id, by_key.get(link.library_key or ""))
            if now is None or now == was:
                continue
            sent = versions.get((now, link.sent_version_id)) if link.sent_version_id is not None else None
            if sent is not None:  # its own copy of the same card
                link.episode_id, link.sent_version_id = now, sent
            else:
                links._give(link, now)
    db.flush()


def _shares(old: dict[int, Library], p: Plan, show_of: dict[int, int], library_of: dict[int, int],
            new: dict[str, Library]) -> dict[str, dict]:
    """`shows`: the shows in each of the old main server's libraries. `both`: how many of them each new library has too."""
    shows: dict[int, set[int]] = defaultdict(set)
    both: dict[int, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for episode_id, library_id in library_of.items():
        if library_id in old:
            shows[library_id].add(show_of[episode_id])
    for episode_id, there in p.options.items():
        for remote_id in there:
            both[library_of[episode_id]][new[p.items[remote_id].library].id].add(show_of[episode_id])
    return {"shows": shows, "both": both}


def _turned_round(
    db: Session, old: dict[int, Library], new: dict[str, Library], catalog: contents.Catalog, p: Plan, show_of: dict[int, int],
    library_of: dict[int, int],
) -> dict[int, int | None]:
    """For each library of the old main server, the new main server's it gets its cards from: the one that got its cards until
    now, or else the one it clearly goes with."""
    shares = _shares(old, p, show_of, library_of, new)
    by_id = {lib.id: lib for lib in new.values()}
    out: dict[int, int | None] = {}
    for lib in old.values():
        both = shares["both"].get(lib.id, {})
        mapped = [x for x in new.values() if x.enabled and x.source_id == lib.id]
        if mapped:
            both = {x.id: both.get(x.id, set()) for x in mapped}
        sizes = {i: len(catalog.shows.get(by_id[i].remote_key, [])) for i in both}
        best = pairs._best(len(shares["shows"].get(lib.id, ())), both, sizes) if both else None
        if best is None and mapped:
            best = min(mapped, key=lambda x: (-len(both[x.id]), x.id)).id
        out[lib.id] = best if lib.enabled else None
    return out
