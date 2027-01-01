"""The other servers that get every card (step 4 of docs/MediaServers-Plan.md).

The main server is the only source of shows, posters and stills; its sent state stays on `episode` / `card`.
Each other (`extra`) server is read on every sync and its episodes are matched to the main server's
(TMDB / TVDB / IMDb id, then title and year; episodes by season and number, then file name).
What FrameTxt sent there is kept per episode in `episode_link`: its own backup of the original picture,
sent state and change check, the same rules as on the main server.

Nothing here fails a sync or a send to the main server: a problem with another server is logged and kept
on the link (`state` "failed", `error`) or in the server's sync note.
"""

from __future__ import annotations

import io
import json
import logging
import threading
from collections import defaultdict
from collections.abc import Callable, Set
from dataclasses import dataclass

from PIL import Image
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from .. import addresses, assets, aura, events, kometa, settings_store, storage
from ..db import session_scope
from ..models import (
    ArtistCard,
    Asset,
    Card,
    CardVersion,
    Episode,
    EpisodeLink,
    Event,
    Job,
    Library,
    MediaServer,
    Show,
    utcnow,
)
from . import client_for, contents, current_server, extra_servers, keep_libraries
from .base import EpisodeInfo, ServerError, ShowInfo, current_picture

log = logging.getLogger("frametxt.servers.links")

SENT = ("sent", "stale", "taken_over")  # something of FrameTxt's is (or was) on that server
# "Keep theirs": the picture that replaced the card there stays. Not checked, sent or restored there any more,
# until "Send ours again" (`keep_theirs(..., keep=False)`).
KEPT = "kept"
# The server shows the artist's card from AURA. Nothing sends there or restores there, but a send of that one card by hand.
ARTIST = "artist"
ARTIST_ACTION = "artist_on_server"
_ON = EpisodeLink.off.is_(False)  # its library there gets these cards (`settle_off`)
_GETS_CARDS = and_(MediaServer.role == "extra", MediaServer.mapping_check != "needed")  # not held until its mapping is checked
CHANGE_ACTIONS = ("plex_changed", "plex_taken_over")  # same names as plex_apply's, with server_id in the details


def sync_key(server_id: int) -> str:
    return f"servers.{server_id}.sync"


def sync_note(db: Session, server_id: int) -> dict:
    """The last sync of another server: {"at", "linked", "shows", "error"}."""
    try:
        return json.loads(addresses.hide(settings_store.get(db, sync_key(server_id)) or "{}"))
    except ValueError:
        return {}


_looking = threading.Lock()  # a sync and "Check AURA now" look at the other servers one after the other


# -- matching ---------------------------------------------------------------------------


MISSING_LIMIT = 500  # shows kept in a server's missing list
# A few new episodes a sync are sent by themselves; more than this (a library added there, a big rematch) wait
# for "Send N cards" in Settings, so thousands of uploads never start unasked.
LATE_LIMIT = 50
PROGRESS_FROM = 25  # more pictures than this to look at: say how far it is, every so many


def matches_key(server_id: int) -> str:
    return f"servers.{server_id}.matches"


def missing_key(server_id: int) -> str:
    return f"servers.{server_id}.missing"


def hand_matches(db: Session, server_id: int) -> dict[int, str]:
    """Shows matched by hand on this server: FrameTxt show id -> its show id there."""
    try:
        raw = json.loads(settings_store.get(db, matches_key(server_id)) or "{}")
    except ValueError:
        return {}
    return {int(k): str(v) for k, v in raw.items() if v}


def set_hand_match(db: Session, server_id: int, show_id: int, remote_id: str | None) -> None:
    found = hand_matches(db, server_id)
    if remote_id:
        found[show_id] = remote_id
    else:
        found.pop(show_id, None)
    settings_store.put(db, matches_key(server_id), json.dumps({str(k): v for k, v in found.items()}))


def missing_list(db: Session, server_id: int) -> list[dict]:
    try:
        return json.loads(settings_store.get(db, missing_key(server_id)) or "[]")
    except ValueError:
        return []


def _one_show(hits: list[tuple[str, ShowInfo]], mapped: Set[str]) -> bool:
    """Whether shows there with the same title are one show: a single one, or one in each of several libraries the owner
    `mapped` to this show's, when no id or year says otherwise. What the libraries are called says nothing."""
    if len(hits) == 1:
        return True
    keys = {key for key, _info in hits}
    if len(keys) < len(hits) or not keys <= mapped:
        return False
    return all(len({v for _key, info in hits if (v := getattr(info, name))}) <= 1 for name in ("tmdb_id", "tvdb_id", "imdb_id", "year"))


class _Catalog:
    """Another server's catalog, looked up by id: every copy of a show there (its TV and 4K libraries) counts."""

    def __init__(self, catalog: contents.Catalog) -> None:
        self.by_key: dict[tuple, list[tuple[str, ShowInfo]]] = defaultdict(list)
        self.by_id: dict[str, tuple[str, ShowInfo]] = {}
        for key, shows in catalog.shows.items():
            for info in shows:
                self.by_id[info.remote_id] = (key, info)
                for k in contents.show_keys(info.tmdb_id, info.tvdb_id, info.imdb_id, info.title, info.year):
                    self.by_key[k].append((key, info))
        self.eps: dict[str, list[EpisodeInfo]] = defaultdict(list)
        for eps in catalog.episodes.values():
            for info in eps:
                self.eps[info.show_remote_id].append(info)

    def _copies(self, key: str, info: ShowInfo) -> list[tuple[str, ShowInfo]]:
        """This show there and every other show there with the same TMDB / TVDB / IMDb id."""
        out = {info.remote_id: (key, info)}
        for k in contents.show_keys(info.tmdb_id, info.tvdb_id, info.imdb_id, None, None):
            for hit in self.by_key.get(k, []):
                out.setdefault(hit[1].remote_id, hit)
        return list(out.values())

    def find(
        self, show: Show, by_hand: str | None, gets: Callable[[str], bool], mapped: Set[str] = frozenset(),
    ) -> tuple[list[tuple[str, ShowInfo]], str]:
        """(every copy of the show there, "") or ([], why not): "hand_gone", "title_shared", "no_match", or "elsewhere"
        when it's only in libraries that don't get this show's cards. `gets`: whether a library there does.
        `mapped`: the ones that were chosen to."""
        def usable(hits: list[tuple[str, ShowInfo]]) -> list[tuple[str, ShowInfo]]:
            return [hit for hit in hits if gets(hit[0])]

        if by_hand:
            hit = self.by_id.get(by_hand)
            if hit is None:
                return [], "hand_gone"
            out = usable(self._copies(*hit))
            return out, "" if out else "elsewhere"
        shared = elsewhere = False
        for k in contents.show_keys(show.tmdb_id, show.tvdb_id, show.imdb_id, show.title, show.year):
            hits = usable(self.by_key.get(k, []))
            if hits and (k[0] != "title" or _one_show(hits, mapped)):
                found = {}
                for hit in hits:
                    for c in usable(self._copies(*hit)):
                        found.setdefault(c[1].remote_id, c)
                return list(found.values()), ""
            shared = shared or len(hits) > 1
            elsewhere = elsewhere or (not hits and k in self.by_key)
        return [], "title_shared" if shared else "elsewhere" if elsewhere else "no_match"


def _episodes_in(episodes: list[Episode], theirs: list[EpisodeInfo]) -> dict[int, EpisodeInfo]:
    """FrameTxt episode id -> the same episode in one show there: by season and number, then file name."""
    by_number = {(e.season, e.number): e for e in theirs if e.number is not None}
    by_file = {n: e for e in theirs if (n := contents.file_name(e.file_path))}
    used: set[str] = set()
    out: dict[int, EpisodeInfo] = {}
    for ep in episodes:
        new = by_number.get((ep.season, ep.number)) if ep.number is not None else None
        if new is None or new.remote_id in used:
            new = by_file.get(contents.file_name(ep.file_path) or "")
        if new is None or new.remote_id in used:
            continue
        used.add(new.remote_id)
        out[ep.id] = new
    return out


def _code(ep: Episode) -> str:
    return f"S{ep.season:02d}E{ep.number:02d}" if ep.number is not None else f"S{ep.season:02d} · {ep.title}"


def _gets(db: Session, server_id: int) -> Callable[[str | None, int], bool]:
    """Whether a library on this server (by its id there) gets the cards of one of the main server's libraries."""
    libs = {lib.remote_key: lib for lib in db.scalars(select(Library).where(Library.server_id == server_id))}

    def gets(key: str | None, main_library: int) -> bool:
        lib = libs.get(key or "")
        return lib is None or (lib.enabled and not lib.source_lost and lib.source_id in (None, main_library))

    return gets


def settle_off(db: Session, server_id: int) -> None:
    """After a library there was turned on or off, or gets another library's cards: which of its episodes FrameTxt sends
    to and checks. A card that waited in review only for one that's left alone now leaves it."""
    db.flush()
    gets = _gets(db, server_id)
    rows = db.execute(
        select(EpisodeLink, Show.library_id).join(Episode, Episode.id == EpisodeLink.episode_id).join(Show, Show.id == Episode.show_id)
        .where(EpisodeLink.server_id == server_id)
    ).all()
    left = set()
    for link, main_library in rows:
        off = not gets(link.library_key, main_library)
        if off and not link.off and link.state == "stale":
            left.add(link.episode_id)
        link.off = off
    db.flush()
    for card in db.scalars(select(Card).where(Card.episode_id.in_(left))) if left else ():
        _leave_review(db, card)
    db.flush()


def _sent_episodes(db: Session) -> set[int]:
    """Episodes whose card is on the main server as it is now, so other servers can get it."""
    return set(db.scalars(select(Card.episode_id).where(Card.status == "applied", Card.applied_version_id == Card.current_version_id)))


def _give(link: EpisodeLink, episode_id: int) -> None:
    """This item there gets another of FrameTxt's episodes' card from now on. What it shows is the card of the one it
    had, so it's sent again; the backup of the original stays, and so does "Keep theirs"."""
    if link.state != KEPT:
        link.state = "sent" if link.state in SENT else "stale" if link.state == ARTIST and link.sent_version_id is not None else ""
    link.episode_id = episode_id
    link.artist_there = link.judged_thumb = link.judged_image = None
    link.sent_version_id = None
    link.error = None


def replace_changed(db: Session, server: MediaServer, changed: set[str]) -> list[EpisodeLink]:
    """After these libraries there (by their ids) were given other cards: FrameTxt's cards in them that another
    library's card, already sent to the main server, takes the place of. They're given to it here; sending is up to the
    caller. The rest stay as they are until there is one (`update_links`)."""
    db.flush()
    gets, sent = _gets(db, server.id), _sent_episodes(db)
    carded = set(db.scalars(select(Card.episode_id)))
    shares = _shares(db, server.id)
    shows = {show.id: show for show in db.scalars(select(Show))}
    by_key: dict[tuple, set[int]] = defaultdict(set)
    for show in shows.values():
        for k in contents.show_keys(show.tmdb_id, show.tvdb_id, show.imdb_id, show.title, show.year):
            by_key[k].add(show.id)
    by_number = {(e.show_id, e.season, e.number): e for e in db.scalars(select(Episode).where(Episode.number.is_not(None)))}
    out = []
    for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server.id, EpisodeLink.library_key.in_(changed))):
        now = db.get(Episode, link.episode_id)
        if not _has_ours(link) or now.number is None:
            continue
        mine = shows[now.show_id]
        copies = set().union(*(by_key[k] for k in contents.show_keys(mine.tmdb_id, mine.tvdb_id, mine.imdb_id, mine.title, mine.year)))
        options = [
            (_rank(e.id, s, carded, shares(link.library_key), link), e.id) for sid in copies
            if gets(link.library_key, (s := shows[sid]).library_id) and (e := by_number.get((sid, now.season, now.number)))
        ]
        best = min(options)[1] if options else now.id
        if best != now.id and best in sent:
            _give(link, best)
            out.append(link)
    return out


def _shares(db: Session, server_id: int) -> Callable[[str | None], dict[int, int]]:
    """For a library on this server (by its id there): how many shows each of the main server's libraries shares with it."""
    from . import pairs

    found = pairs.kept(db, server_id)
    return lambda key: found[key]["shares"] if key in found else {}


def _rank(episode_id: int, show: Show, carded: set[int], shares: dict[int, int], link: EpisodeLink | None) -> tuple:
    """When several of FrameTxt's episodes could have the same item there, the lowest gets it: one with a card, then the one
    whose card is there already (`link`), so nothing is replaced because shows came or went, then the one whose library has
    the most shows in common with the item's (`shares`), then the library that was added first."""
    there = link is not None and link.episode_id == episode_id and (_has_ours(link) or link.state == KEPT)
    return (episode_id not in carded, not there, -shares.get(show.library_id, 0), show.library_id, show.id)


@dataclass
class Found:
    """FrameTxt's episodes on another server."""

    wants: dict[str, list[tuple[tuple, int, str, EpisodeInfo]]]  # item there -> (rank, episode id, library there, item), best first
    library_of: dict[int, int]  # each episode's library on the main server
    missing: list[dict]  # shows with cards that weren't found, and why
    shows: int  # shows with cards that were found, of `of_shows`
    of_shows: int


def find_items(db: Session, server: MediaServer, catalog: contents.Catalog) -> Found:
    """Every item there that could have a card of FrameTxt's, and whose, going by which libraries get which cards."""
    there = _Catalog(catalog)
    by_hand = hand_matches(db, server.id)
    main = current_server(db)
    libs = {lib.id: lib for lib in db.scalars(select(Library).where(Library.server_id == (main.id if main else None)).order_by(Library.title))}
    shares, gets = _shares(db, server.id), _gets(db, server.id)
    linked = {link.remote_id: link for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server.id))}
    mapped: dict[int, set[str]] = defaultdict(set)  # main library -> the libraries there mapped to it
    for lib in db.scalars(select(Library).where(Library.server_id == server.id, Library.source_id.is_not(None))):
        mapped[lib.source_id].add(lib.remote_key)
    carded = set(db.scalars(select(Episode.id).join(Card, Card.episode_id == Episode.id)))
    shows = list(db.scalars(select(Show).order_by(Show.title)))

    # Each item there -> the FrameTxt episodes that could have it, best first.
    wants: dict[str, list[tuple[tuple, int, str, EpisodeInfo]]] = defaultdict(list)
    library_of: dict[int, int] = {}  # each episode's library on the main server
    missing: list[dict] = []
    found_shows = carded_shows = 0
    for show in shows:
        episodes = list(show.episodes)
        with_card = [ep for ep in episodes if ep.id in carded]
        library_of.update({ep.id: show.library_id for ep in episodes})
        copies, why = there.find(show, by_hand.get(show.id), lambda key, lib_id=show.library_id: gets(key, lib_id), mapped[show.library_id])
        lib = libs.get(show.library_id)
        if not copies and (why == "elsewhere" or not any(gets(info.key, show.library_id) for info in catalog.libraries)):
            continue  # its cards aren't meant to go there, so it isn't missing
        if with_card:
            carded_shows += 1
            found_shows += bool(copies)
        if not copies:
            if with_card:
                missing.append({"show_id": show.id, "title": show.title, "year": show.year, "library": lib.title if lib else None,
                                "reason": why, "cards": len(with_card), "by_hand": show.id in by_hand})
            continue
        reached: set[int] = set()
        for key, info in copies:
            for ep_id, other in _episodes_in(episodes, there.eps.get(info.remote_id, [])).items():
                wants[other.remote_id].append((_rank(ep_id, show, carded, shares(key), linked.get(other.remote_id)), ep_id, key, other))
                reached.add(ep_id)
        not_there = [ep for ep in with_card if ep.id not in reached]
        if not_there:
            missing.append({"show_id": show.id, "title": show.title, "year": show.year, "library": lib.title if lib else None,
                            "reason": "episodes", "cards": len(not_there), "by_hand": show.id in by_hand,
                            "episodes": [_code(ep) for ep in sorted(not_there, key=lambda e: (e.season, e.number or 0))[:12]]})
    for options in wants.values():
        options.sort(key=lambda o: o[0])
    return Found(wants, library_of, missing, found_shows, carded_shows)


def update_links(db: Session, server: MediaServer, catalog: contents.Catalog) -> dict:
    """Match every show and episode FrameTxt has to `server`'s catalog and keep `episode_link` up to date.

    Every copy of a show there gets the card (Tofa's TV and 4K libraries are two shows). When FrameTxt has the
    same series twice (Plex's TV and TV 4K libraries), an episode there gets the card of one of them: one that has
    a card, then the one whose card is there already, then the library that shares the most shows with the item's, then the
    one added first (`_rank`; never by what they're called: Dexter, Dec 27, 2026). A library there that's mapped to one of the main server's only gets that one's cards (`_gets`). A link whose
    item now belongs to another of FrameTxt's episodes moves to it, keeping its backup of the original. A card there
    that the mapping rules out stays until the right one has been sent to the main server.
    Links that weren't found again go, unless something was sent there through them.

    Also keeps the server's list of shows with cards that weren't found, and why (`missing_list`)."""
    stamp = utcnow()
    # The first read of a server, or after its mapping was checked, sends nothing by itself ("Send N cards" does)
    first = server.last_sync_at is None or server.mapping_check != ""
    if server.mapping_check == "done":
        server.mapping_check = ""
    found = find_items(db, server, catalog)
    wants, library_of, missing = found.wants, found.library_of, found.missing
    gets, sent = _gets(db, server.id), _sent_episodes(db)
    carded = set(db.scalars(select(Card.episode_id)))

    existing = {link.remote_id: link for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server.id))}
    linked: set[int] = set()
    fresh: set[int] = set()  # episodes with an item there that's new since the last sync, or moved to them
    moved = 0
    for remote_id, options in wants.items():
        _, ep_id, key, other = options[0]
        link = existing.get(remote_id)
        if link is None:
            link = EpisodeLink(episode_id=ep_id, server_id=server.id, remote_id=remote_id)
            db.add(link)
            existing[remote_id] = link
            if not first:
                fresh.add(ep_id)
        elif link.episode_id != ep_id:
            # Another of FrameTxt's episodes has this item now (its TV copy got a card)
            mapped_away = link.episode_id in library_of and not gets(key, library_of[link.episode_id])
            if not (mapped_away and _has_ours(link) and ep_id not in sent):
                moved += 1
                _give(link, ep_id)
                if link.state != KEPT and not first:
                    fresh.add(ep_id)
        link.library_key = key
        link.server_thumb = other.thumb_ref
        link.last_seen_at = stamp
        linked.add(link.episode_id)
    settle_off(db, server.id)
    # Episodes that lost their item to the episode that won it (the 4K copy, when the TV copy has a card)
    covered = {ep for options in wants.values() for _r, ep, _k, _o in options} - linked
    gone = [
        link.id for link in existing.values()
        if link.last_seen_at < stamp and link.state not in (*SENT, KEPT)
        and (link.state != ARTIST or (link.sent_version_id is None and link.original_asset_id is None))  # never sent there
    ]
    if gone:
        db.execute(delete(EpisodeLink).where(EpisodeLink.id.in_(gone)).execution_options(synchronize_session=False))
    missing.sort(key=lambda m: (m["reason"] == "episodes", m["title"].casefold()))
    settings_store.put(db, missing_key(server.id), json.dumps(missing[:MISSING_LIMIT]))
    if moved:
        log.info("%s: %d items there now get the card of another copy of their episode in FrameTxt", server.name, moved)
    return {
        "linked": len(linked), "items": len(wants), "shows": found.shows, "of_shows": found.of_shows,
        "missing": len(missing), "covered": len(covered & carded), "fresh": sorted(fresh),
    }


def late_cards(db: Session, server_id: int, episode_ids: list[int]) -> list[Card]:
    """Of these episodes (new on this server since the last sync, or an item moved to them), the cards already
    sent to the main server that an item there hasn't got."""
    if not episode_ids:
        return []
    return list(
        db.scalars(
            select(Card).join(EpisodeLink, EpisodeLink.episode_id == Card.episode_id)
            .where(
                EpisodeLink.server_id == server_id, _ON, Card.status == "applied", Card.episode_id.in_(episode_ids),
                or_(EpisodeLink.state == "", and_(EpisodeLink.state == "sent", EpisodeLink.sent_version_id.is_(None))),
            )
            .distinct()
        )
    )


def send_late(server_id: int, name: str, episode_ids: list[int]) -> int:
    """Queue the cards these episodes' new items there are missing (see `late_cards`); the main server isn't sent
    them again (it already shows them)."""
    from ..worker import enqueue_apply

    with session_scope() as db:
        if (server := db.get(MediaServer, server_id)) is None or server.held:
            return 0
        cards = late_cards(db, server_id, episode_ids)
        if not cards:
            return 0
        if len(cards) > LATE_LIMIT:
            log.info("%s: %d cards could go to episodes it has now; left for Send in Settings (more than %d)", name, len(cards), LATE_LIMIT)
            return 0
        queued = enqueue_apply(db, cards)["queued"]
        if queued:
            events.log(db, "plex_server", "server_late_send", server_id, name=name, cards=queued)
    if queued:
        log.info("%s: sending %d cards already on the main server to episodes it has now", name, queued)
    return queued


def sync_extras(job_id: int | None = None, say: Callable[[str], None] | None = None) -> list[dict]:
    """Read each other server, match its episodes and check the cards sent there. Never raises."""
    with _looking:
        try:
            return _sync_extras(job_id, say or (lambda _m: None))
        finally:
            aura.show_progress(None)


def _sync_extras(job_id: int | None, say: Callable[[str], None]) -> list[dict]:
    from . import pairs

    with session_scope() as db:
        extras = [(s.id, s.name) for s in extra_servers(db)]
    out = []
    for server_id, name in extras:
        say(f"Reading {name}")
        note: dict = {"at": utcnow().isoformat(timespec="seconds") + "Z"}
        try:
            with session_scope() as db:
                client = client_for(db, db.get(MediaServer, server_id))
            catalog = contents.read_catalog(client)
            with session_scope() as db:
                server = db.get(MediaServer, server_id)
                if server is None:
                    continue  # removed meanwhile
                keep_libraries(db, server, catalog.libraries, {key: len(shows) for key, shows in catalog.shows.items()})
                pairs.keep(db, server_id, pairs.find(db, catalog.libraries, catalog.shows, server_id))
                note.update(update_links(db, server, catalog))
                server.last_sync_at = utcnow()
            fresh = note.pop("fresh", [])
            note.update(check_links(server_id, client))
            note["late"] = send_late(server_id, name, fresh)
            log.info("Sync %s: %s has %d of FrameTxt's episodes (%d shows)", job_id, name, note["linked"], note["shows"])
        except Exception as exc:  # noqa: BLE001 - another server never fails the sync
            note["error"] = str(exc)[:300]
            if isinstance(exc, ServerError):
                log.warning("Sync %s: couldn't read %s: %s", job_id, name, exc)
            else:
                log.exception("Sync %s: reading %s crashed", job_id, name)
            with session_scope() as db:
                events.log(db, "plex_server", "server_sync_failed", server_id, name=name, error=note["error"])
        with session_scope() as db:
            if db.get(MediaServer, server_id) is not None:
                settings_store.put(db, sync_key(server_id), json.dumps(note))
        out.append({"server_id": server_id, "name": name, **note})
    return out


# -- sending and restoring ----------------------------------------------------------------


def _backup(client, link_id: int, shows_artists: bool | None, ignored: bool = False) -> None:
    """Keep the other server's picture for the episode once, before anything is uploaded there. Once a card
    has been there, what it shows isn't the original any more (another app's picture after a change, or
    nothing to back up when the episode had no picture): Restore keeps what it had.

    `shows_artists` (`_artist_now`): FrameTxt's card is about to go over the artist's, by hand. That's what Restore
    should bring back, so it takes the older original's place. None: it can't be told now. It's kept when there is
    no original yet; with one, nothing is sent, as either could be the picture to lose. `ignored`: the show ignores
    AURA, so not being able to tell never stops a send. What's there may be the artist's, so it's kept in place of
    an older original that isn't."""
    with session_scope() as db:
        link = db.get(EpisodeLink, link_id)
        row = db.get(Asset, link.original_asset_id) if link.original_asset_id else None
        settled = link.state in SENT or (row is not None and assets.abs_path(row).exists())
        thumb, remote_id, has_artists = link.server_thumb, link.remote_id, link.in_original is not False
    if settled and shows_artists is None and not ignored:
        raise ServerError(f"FrameTxt couldn't check whether {client.label} shows the artist's card, so nothing was sent there")
    if settled and (shows_artists is False or (shows_artists is None and has_artists)):
        return
    if shows_artists is not False or ignored:
        thumb = client.episode_thumb(remote_id)  # the last sync's can be from before the artist's card came
    data, found = current_picture(client, remote_id, thumb)
    if data is None:
        if found:
            log.info("%s lists a picture for item %s but doesn't have it; nothing to back up", client.label, remote_id)
        return
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception as exc:  # noqa: BLE001
        raise ServerError(f"{client.label}'s current picture couldn't be read, so it wasn't backed up; nothing was sent") from exc
    if not shows_artists and _is_ours(link_id, data, closely=shows_artists is None):
        # One of this card's own versions is there already (the server was removed and added again):
        # that isn't the original, and there's none left to keep.
        log.info("%s already shows one of FrameTxt's cards for this episode; nothing to back up", client.label)
        return
    with session_scope() as db:
        row = assets.save_image(db, "original_thumb", data, max_width=4096)
        link = db.get(EpisodeLink, link_id)
        link.original_asset_id = row.id
        link.in_original = shows_artists
        events.log(db, "episode", "original_backed_up", link.episode_id, asset_id=row.id, sha256=row.sha256, server_id=link.server_id)


def _is_ours(link_id: int, data: bytes, closely: bool = False) -> bool:
    """Does this picture look like one of the versions of that episode's card?"""
    with session_scope() as db:
        link = db.get(EpisodeLink, link_id)
        card_id = db.scalar(select(Card.id).where(Card.episode_id == link.episode_id))
    return card_id is not None and is_a_version(card_id, data, closely)


def is_a_version(card_id: int, data: bytes, closely: bool = False) -> bool:
    """Does this picture look like one of the card's own versions? `closely`: compared part by part, as an artist's
    card made from the same still looks alike as a whole."""
    from ..plex_apply import SAME_PARTS, part_diff, same_picture

    with session_scope() as db:
        versions = list(db.scalars(select(CardVersion).where(CardVersion.card_id == card_id)))
        paths = [p for v in versions if (p := storage.render_path(db, v)) is not None]
    for path in paths:
        try:
            mine = path.read_bytes()
        except OSError:
            continue
        if closely:
            diff = part_diff(data, mine)
            if diff is not None and diff < SAME_PARTS:
                return True
        elif same_picture(data, mine):
            return True
    return False


def to_send(db: Session, episode_id: int, version_id: int, by_hand: bool, server_id: int | None = None) -> list[int]:
    """The links of an episode a card should go to: not those already showing this version, and those
    another app keeps replacing (`taken_over`) or that show the artist's card only when sent by hand, and never
    those whose picture is kept.
    `server_id`: only that server's (a send to one server, from its pill on the show page)."""
    ids = []
    stmt = (
        select(EpisodeLink).join(MediaServer, MediaServer.id == EpisodeLink.server_id)
        .where(EpisodeLink.episode_id == episode_id, _GETS_CARDS, _ON).order_by(EpisodeLink.server_id)
    )
    if server_id is not None:
        stmt = stmt.where(EpisodeLink.server_id == server_id)
    for link in db.scalars(stmt):
        if link.state == KEPT or (link.state in ("taken_over", ARTIST) and not by_hand):
            continue
        if link.state == "sent" and link.sent_version_id == version_id and link.sent_thumb and link.sent_thumb == link.server_thumb:
            continue
        ids.append(link.id)
    return ids


def send(
    card_id: int, version_id: int, jpeg: bytes, *, by_hand: bool = False, server_id: int | None = None,
    say: Callable[[str], None] | None = None,
) -> dict:
    """Send the card to every other server that has the episode (`server_id`: only to that one).
    Problems stay on the link."""
    from ..plex_apply import labels_on_send

    say = say or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        link_ids = to_send(db, card.episode_id, version_id, by_hand, server_id)
        label_plan = kometa.plan(db)
        pictures = aura.Pictures(db)
    sent = failed = 0
    for link_id in link_ids:
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            server = link.server
            name, remote_id, section, before = server.name, link.remote_id, link.library_key, link.sent_thumb
            ignored = db.get(Episode, link.episode_id).show.aura_off
            client = client_for(db, server, timeout=60)
        uploaded = False
        try:
            shows_artists = _artist_now(client, link_id, pictures)
            if not by_hand and shows_artists is not False:
                log.info("Card %s: not sent to %s item %s, which may show an artist's card", card_id, name, remote_id)
                continue
            say(f"Sending to {name}")
            if ignored:  # FrameTxt's goes there all the same, but Restore should bring the artist's back
                shows_artists = _artist_now(client, link_id, pictures, ignored=True)
            _backup(client, link_id, shows_artists, ignored)
            client.upload_thumb(remote_id, jpeg)
            uploaded = True
            locked = client.capabilities.can_lock and bool(section)
            if locked:
                client.set_thumb_lock(section, remote_id, True)
            thumb = client.episode_thumb(remote_id)
            if client.capabilities.removes_upload and before and before != thumb:
                client.remove_upload(remote_id, before)
        except Exception as exc:  # noqa: BLE001 - one server's problem never fails the send
            failed += 1
            msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
            log.warning("Card %s: couldn't send to %s item %s: %s", card_id, name, remote_id, msg)
            thumb = _uploaded_thumb(client, remote_id, before) if uploaded else None
            with session_scope() as db:
                link = db.get(EpisodeLink, link_id)
                if link is not None:
                    if link.state not in SENT:
                        link.state = "failed"
                    link.error = msg[:500]
                    if uploaded:  # the card is there all the same: Restore has to know
                        link.sent_version_id = version_id
                        link.artist_there = link.judged_thumb = link.judged_image = None
                        if thumb:
                            link.sent_thumb = link.server_thumb = thumb
                events.log(db, "card", "card_send_failed", card_id, server_id=link.server_id if link else None, server=name, error=msg[:300])
            continue
        sent += 1
        log.info("Card %s: on %s item %s%s; its picture is now %s", card_id, name, remote_id, " and locked" if locked else "", thumb)
        added, removed, label_error = labels_on_send(client, section, remote_id, label_plan, say, card_id)
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            if link is None:
                continue
            link.state = "sent"
            link.error = None
            link.sent_version_id = version_id
            link.sent_at = utcnow()
            link.sent_thumb = thumb
            link.server_thumb = thumb
            link.locked = locked
            labels = {}
            if added or removed:
                link.label_changes = kometa.merge(link.label_changes, added, removed)
                labels = {"labels_added": added, "labels_removed": removed}
            events.log(
                db, "card", "card_applied", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name, locked=locked, **labels
            )
            if label_error:
                events.log(
                    db, "card", "labels_failed", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name,
                    when="send", error=label_error[:300],
                )
    return {"sent": sent, "failed": failed}


def _uploaded_thumb(client, remote_id: str, before: str | None) -> str | None:
    """The picture there after an upload whose send failed later on, or None when that can't be read either."""
    try:
        thumb = client.episode_thumb(remote_id)
        if client.capabilities.removes_upload and before and before != thumb:
            client.remove_upload(remote_id, before)
        return thumb
    except Exception as exc:  # noqa: BLE001 - the send's own problem is the one to show
        log.info("%s item %s: couldn't read its picture after the upload (%s)", client.label, remote_id, exc)
        return None


def _remove_ours(client, link_id: int, remote_id: str, sent: str | None) -> None:
    """Tofa: delete the card's upload, also one from a send that failed before its reference was kept."""
    shown = client.episode_thumb(remote_id)
    if shown and shown != sent and _is_ours(link_id, client.image(shown).content, closely=True):
        client.remove_upload(remote_id, shown)
    if sent:
        client.remove_upload(remote_id, sent)


def clear_card(client, remote_id: str, card_id: int, sent: str | None, lost: bool) -> str:
    """Restore with no original to put back: leave the episode without a picture, as it was. Returns what was done.

    On Plex only the card itself is cleared. A picture someone chose since stays, and so does the card when there
    was an original but its file is gone (`lost`): an empty episode would be worse."""
    if client.kind != "plex":
        client.clear_thumb(remote_id)
        return "no picture before"
    if lost:
        return "the original's file is gone; left alone"
    data, now = current_picture(client, remote_id, client.episode_thumb(remote_id))
    if data is not None and now != sent and not is_a_version(card_id, data, closely=True):
        return "no picture before; another picture is there now, left alone"
    if now:
        client.clear_thumb(remote_id)
    return "no picture before"


def _has_ours(link: EpisodeLink) -> bool:
    """FrameTxt's card is (or was) on that server, also after a send that failed once it was uploaded."""
    return link.state in SENT or (link.state == "failed" and link.sent_version_id is not None)


def restore(card_id: int, say: Callable[[str], None] | None = None) -> dict:
    """Put the original picture back on every other server the card was sent to (not where their picture is kept,
    or where the artist's card shows). When FrameTxt's card went over the artist's, that is the original."""
    from ..plex_apply import labels_on_restore

    say = say or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        link_ids = [
            link.id for link in db.scalars(select(EpisodeLink).where(EpisodeLink.episode_id == card.episode_id))
            if link.state not in (KEPT, ARTIST) and (_has_ours(link) or link.sent_thumb)
        ]
        undo_labels = kometa.undo_on_restore(db)
        pictures = aura.Pictures(db)
    done = failed = 0
    for link_id in link_ids:
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            server = link.server
            name, remote_id, section, sent = server.name, link.remote_id, link.library_key, link.sent_thumb
            row = db.get(Asset, link.original_asset_id) if link.original_asset_id else None
            original = assets.abs_path(row).read_bytes() if row is not None and assets.abs_path(row).exists() else None
            lost = original is None and link.original_asset_id is not None
            original_is_artists = link.in_original if original is not None else False
            label_changes = link.label_changes
            client = client_for(db, server, timeout=60)
        try:
            now = _artist_now(client, link_id, pictures)
            if now:
                log.info("Card %s: %s item %s shows the artist's card; left alone", card_id, name, remote_id)
                continue
            if now is None:
                raise ServerError("FrameTxt couldn't check whether this is the artist's card, so the picture there was left alone")
            say(f"Putting the original back on {name}")
            if client.capabilities.removes_upload:
                _remove_ours(client, link_id, remote_id, sent)
                put_upload_back(client, remote_id, original, original_is_artists is not False)
            elif original is not None:
                client.upload_thumb(remote_id, original)
            else:
                how = clear_card(client, remote_id, card_id, sent, lost)
                log.info("Card %s: %s item %s: %s", card_id, name, remote_id, how)
            if client.capabilities.can_lock and section:
                client.set_thumb_lock(section, remote_id, False)
            thumb = client.episode_thumb(remote_id)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
            log.warning("Card %s: couldn't restore on %s item %s: %s", card_id, name, remote_id, msg)
            with session_scope() as db:
                link = db.get(EpisodeLink, link_id)
                if link is not None:
                    link.error = msg[:500]
                events.log(db, "card", "card_restore_failed", card_id, server_id=link.server_id if link else None, server=name, error=msg[:300])
            continue
        done += 1
        put_back, label_error = labels_on_restore(client, section, remote_id, label_changes, undo_labels, say, card_id)
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            if link is None:
                continue
            link.state = ""
            if original_is_artists:
                theirs = aura.known(db, link.episode_id).get(link.episode_id)
                link.artist_there, link.judged_thumb = True, thumb
                link.judged_image = theirs.key if theirs is not None else link.judged_image
                if theirs is not None:  # else AURA is off, or has no card for it any more
                    link.state = ARTIST
            link.error = None
            link.sent_version_id = None
            link.sent_at = None
            link.sent_thumb = None
            link.server_thumb = thumb
            link.locked = False
            labels = {}
            if label_error is None:
                link.label_changes = None
                if put_back:
                    labels = {"labels_added": put_back[0], "labels_removed": put_back[1]}
            events.log(
                db, "card", "card_restored", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name,
                had_backup=original is not None, **labels,
            )
            if label_error:
                events.log(
                    db, "card", "labels_failed", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name,
                    when="restore", error=label_error[:300],
                )
    return {"restored": done, "failed": failed}


def put_upload_back(client, remote_id: str, original: bytes | None, was_upload: bool) -> None:
    """Tofa, once FrameTxt's upload is gone: it shows its own picture then, never someone's upload (an artist's card,
    another app's), so an original that was one is uploaded again. Also on the main server (plex_apply)."""
    if original is None or _shows(client, remote_id, original):
        return
    if was_upload or _was_uploaded(client, remote_id, original):
        client.upload_thumb(remote_id, original)


def _shows(client, remote_id: str, picture: bytes) -> bool:
    """Whether the server shows this picture now. Compared part by part, as two cards can be made from the same still."""
    from ..plex_apply import SAME_PARTS, part_diff

    thumb = client.episode_thumb(remote_id)
    diff = part_diff(client.image(thumb).content, picture) if thumb else None
    return diff is not None and diff < SAME_PARTS


def _was_uploaded(client, remote_id: str, picture: bytes) -> bool:
    """Whether this picture is one of the uploads the server still has for the episode, not its own picture."""
    from ..plex_apply import SAME_PARTS, part_diff

    for choice in client.thumb_choices(remote_id):
        if not choice["uploaded"]:
            continue
        diff = part_diff(client.image(choice["url"]).content, picture)
        if diff is not None and diff < SAME_PARTS:
            return True
    return False


# -- noticing changes ----------------------------------------------------------------------


def earlier_changes(db: Session, card_id: int, server_id: int | None) -> int:
    """How many times something replaced this card on one server (None: the main server). For another server,
    only since it was added: a server removed and added again (ids can repeat) starts afresh. An artist's card there
    starts afresh too: AURA put it there, and older versions of FrameTxt counted that as a change."""
    stmt = (
        select(Event.action, Event.details)
        .where(Event.entity_type == "card", Event.entity_id == card_id, Event.action.in_((*CHANGE_ACTIONS, ARTIST_ACTION)))
        .order_by(Event.id)
    )
    server = db.get(MediaServer, server_id) if server_id is not None else None
    if server is not None:
        stmt = stmt.where(Event.ts >= server.created_at)
    times = 0
    for action, details in db.execute(stmt):
        if (details or {}).get("server_id") == server_id:
            times = 0 if action == ARTIST_ACTION else times + 1
    return times


# -- the artist's card (AURA) --------------------------------------------------------------


def _version_bytes(db: Session, version_id: int | None) -> bytes | None:
    render = storage.render_path(db, db.get(CardVersion, version_id) if version_id else None)
    try:
        return render.read_bytes() if render is not None else None
    except OSError:
        return None


def _mine(db: Session, episode_id: int, version_id: int | None) -> bytes | None:
    """FrameTxt's card to compare a server's picture with: the version sent there, or else the current one."""
    if version_id is None:
        version_id = db.scalar(select(Card.current_version_id).where(Card.episode_id == episode_id))
    return _version_bytes(db, version_id)


def _is_artists(client, remote_id: str, current: bytes, theirs: bytes, mine: bytes | None) -> bool | None:
    """Whether `current`, the picture a server shows, is the artist's card. AURA doesn't say which other servers it
    put a card on, and its dates don't change when it does, so the pictures are compared: with the artist's image
    and FrameTxt's card, as both can be made from the same still. None: a picture couldn't be read."""
    from ..plex_apply import SAME_PARTS, part_diff, picture_diff

    diff = part_diff(current, theirs)
    if diff is None:
        return None
    ours = part_diff(current, mine) if mine is not None else None
    log.debug("%s item %s: difference from the artist's card %.1f, from FrameTxt's %s", client.label, remote_id, diff, ours)
    if ours is not None and ours <= diff:
        return False
    if diff < SAME_PARTS:
        return True
    # Kometa's badges on the artist's card fill some parts, but leave most of it as it was.
    if not getattr(client.capabilities, "can_label", False):
        return False
    whole, whole_ours = picture_diff(current, theirs), picture_diff(current, mine) if mine is not None else None
    if whole is None or whole >= kometa.KOMETA_SIMILAR or (whole_ours is not None and whole_ours <= whole):
        return False
    try:
        return kometa.has_overlay(client.item_labels(remote_id))
    except ServerError as exc:
        log.info("Item %s: couldn't read its labels (%s)", remote_id, exc)
        return None


def shows_artists_card(client, remote_id: str, episode_id: int, current: bytes, theirs: bytes, sent: int | None) -> bool | None:
    """The same for the main server, which was sent version `sent` (None: nothing)."""
    with session_scope() as db:
        mine = _mine(db, episode_id, sent)
    return _is_artists(client, remote_id, current, theirs, mine)


def _judged(link: EpisodeLink, thumb: str, theirs: aura.Theirs, there: bool) -> None:
    link.artist_there, link.judged_thumb, link.judged_image = there, thumb, theirs.key


def _shows_artists(db: Session, link: EpisodeLink, thumb: str, theirs: aura.Theirs) -> None:
    """This server shows the artist's card. It never sends a card to review, and takes it out when this was why."""
    was, link.state = link.state, ARTIST
    link.server_thumb, link.error = thumb, None
    _judged(link, thumb, theirs, True)
    card = db.scalars(select(Card).where(Card.episode_id == link.episode_id)).first()
    if card is None or was in (ARTIST, ""):  # "": FrameTxt's card isn't there, so nothing happened to it
        return
    log.info("Card %s: %s shows the artist's card by %s", card.id, link.server.name, theirs.creator)
    events.log(
        db, "card", ARTIST_ACTION, card.id, episode_id=link.episode_id, server_id=link.server_id, server=link.server.name,
        creator=theirs.creator, was=was,
    )
    db.flush()
    _leave_review(db, card)


def _leave_review(db: Session, card: Card) -> None:
    """Out of review, when no server shows something else in the card's place any more."""
    from .. import fresh_stills

    if fresh_stills.status(db, card) != "stale":
        return
    others = db.scalar(select(EpisodeLink.id).where(EpisodeLink.episode_id == card.episode_id, EpisodeLink.state == "stale", _ON).limit(1))
    if others is None and not _main_changed(db, card):
        fresh_stills.set_status(db, card, "applied")


def back_to_review(db: Session) -> None:
    """After another server became the main one: a card that's on it, and was replaced on another server, stays in Review."""
    replaced = select(EpisodeLink.episode_id).where(EpisodeLink.state == "stale", _ON)
    for card in db.scalars(select(Card).where(Card.status == "applied", Card.episode_id.in_(replaced))):
        card.status = "stale"
    db.flush()


def _artist_now(client, link_id: int, pictures: aura.Pictures, *, ignored: bool = False) -> bool | None:
    """Right before something is put on this server: does it show the artist's card now? The last sync can be hours
    old. None: AURA or the picture couldn't be read, so it isn't known. Asks nothing for an episode AURA has no card for.
    `ignored`: also for a show that ignores AURA. The answer is kept, but its badge stays as it is."""
    with session_scope() as db:
        link = db.get(EpisodeLink, link_id)
        theirs = aura.known(db, link.episode_id, ignored=ignored).get(link.episode_id)
        if theirs is None:
            return False
        ep_id, remote_id, sent_thumb, version_id = link.episode_id, link.remote_id, link.sent_thumb, link.sent_version_id
        there, judged = link.artist_there, (link.judged_thumb, link.judged_image)
    thumb = client.episode_thumb(remote_id)
    if not thumb or thumb == sent_thumb:
        return False
    if there and judged[0] == thumb and judged[1] is not None:
        out: bool | None = True
    elif there is False and judged == (thumb, theirs.key):
        return False
    else:
        image = pictures.get(theirs)
        if image is None:
            return None
        current = client.image(thumb).content
        with session_scope() as db:
            mine = _mine(db, ep_id, version_id)
        out = _is_artists(client, remote_id, current, image, mine)
    if out is not None:
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            if out and not ignored:
                _shows_artists(db, link, thumb, theirs)
            else:
                _judged(link, thumb, theirs, out)
    return out


def settle_artists(db: Session, show_ids: list[int] | None = None) -> None:
    """After AURA was switched on or off (for a show, or altogether), or no longer has a card: what was already
    worked out about the other servers' pictures counts again, or doesn't."""
    from .. import fresh_stills

    known = aura.known(db)
    stmt = select(EpisodeLink).where(
        or_(
            EpisodeLink.state == ARTIST,
            and_(
                EpisodeLink.state.in_(("stale", "taken_over", "", "failed")), EpisodeLink.artist_there.is_(True),
                EpisodeLink.judged_thumb == EpisodeLink.server_thumb,
            ),
        )
    )
    if show_ids is not None:
        stmt = stmt.join(Episode, Episode.id == EpisodeLink.episode_id).where(Episode.show_id.in_(show_ids))
    for link in list(db.scalars(stmt)):
        theirs = known.get(link.episode_id)
        if link.state != ARTIST:
            if theirs is not None:
                sure = link.judged_image is not None
                _shows_artists(db, link, link.judged_thumb, theirs)
                if not sure:
                    link.judged_image = None  # it still has to be looked at
        elif theirs is None:
            link.state = "stale" if link.sent_version_id is not None else ""
            card = db.scalars(select(Card).where(Card.episode_id == link.episode_id)).first()
            if link.state and card is not None and fresh_stills.status(db, card) == "applied":
                fresh_stills.set_status(db, card, "stale")
    db.flush()


def check_artists() -> None:
    """"Check AURA now", for the other servers: read what each shows now for the episodes AURA has a card for, then
    the change check. A problem with one server, or one picture, is logged."""
    with session_scope() as db:
        extras = [(s.id, s.name) for s in extra_servers(db)]
        episodes = set(aura.known(db))
    with _looking:
        try:
            _check_artists(extras, episodes)
        finally:
            aura.show_progress(None)


def _went_away(client, exc: ServerError) -> bool:
    """Whether a picture couldn't be read because its server doesn't answer any more, not because of that one picture."""
    if exc.kind not in ("unreachable", "unauthorized"):
        return False
    try:
        client.identity(timeout=10)
        return False
    except ServerError:
        return True


def _check_artists(extras: list[tuple[int, str]], episodes: set[int]) -> None:
    for server_id, name in extras:
        try:
            with session_scope() as db:
                client = client_for(db, db.get(MediaServer, server_id))
                rows = [
                    (link.id, link.remote_id)
                    for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server_id, _ON, EpisodeLink.state.in_((*SENT, ARTIST, "", "failed"))))
                    if link.episode_id in episodes
                ]
            for i, (link_id, remote_id) in enumerate(rows):
                if len(rows) > PROGRESS_FROM and i % PROGRESS_FROM == 0:
                    aura.show_progress(f"Reading {name}'s pictures ({i} of {len(rows)})")
                try:
                    thumb = client.episode_thumb(remote_id)
                except ServerError as exc:
                    if _went_away(client, exc):
                        raise
                    log.info("%s item %s: couldn't read which picture it shows (%s)", name, remote_id, exc)
                    continue
                with session_scope() as db:
                    link = db.get(EpisodeLink, link_id)
                    if link is not None and thumb and link.server_thumb != thumb:
                        link.server_thumb = thumb
            check_links(server_id, client)
        except Exception as exc:  # noqa: BLE001 - another server never fails the check
            if isinstance(exc, ServerError):
                log.warning("Couldn't check %s for artists' cards: %s", name, exc)
            else:
                log.exception("Checking %s for artists' cards crashed", name)


def check_links(server_id: int, client) -> dict:
    """Compare every card sent to this server with what it shows now (like `plex_apply.check_applied`), and look for
    the artist's card where none was sent, or a send failed, for the episodes AURA has a card for.
    Replaced → the link is "stale" and the card goes back to review; replaced again after being sent
    again → "taken_over" (only sent there by hand). The same picture under a new reference stays sent.

    When it's the artist's card from AURA, nothing is wrong: the link is "artist", and the card isn't sent back to
    review. Cards already marked as replaced are looked at again for that. If the artist's image can't be read,
    everything stays as it was until the next check."""
    from .. import fresh_stills
    from ..plex_apply import SAME_PICTURE, picture_diff, what_replaced

    changed = checked = taken = by_artist = 0
    with session_scope() as db:
        name = db.get(MediaServer, server_id).name
        known, pictures = aura.known(db), aura.Pictures(db)
        wanted = EpisodeLink.state.in_((*SENT, ARTIST))
        if known:
            wanted = or_(wanted, and_(EpisodeLink.state.in_(("", "failed")), EpisodeLink.episode_id.in_(select(ArtistCard.episode_id))))
        rows = [
            (
                link.id, link.episode_id, link.remote_id, link.server_thumb, link.sent_thumb, link.sent_version_id, link.label_changes,
                link.state, (link.judged_thumb, link.judged_image),
            )
            for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server_id, _ON, wanted).order_by(EpisodeLink.state == "", EpisodeLink.id))
        ]
    new = sum(was == "" and ep_id in known and judged != (now, known[ep_id].key) for _, ep_id, _, now, _, _, _, was, judged in rows)
    looked = 0
    for link_id, ep_id, remote_id, now, ours, version_id, label_changes, was, judged in rows:
        theirs = known.get(ep_id)
        if was == "sent":
            checked += 1
            if now == ours or version_id is None:  # None: another episode's card, being replaced
                continue
        elif theirs is None or (judged[0] == now and judged[1] is not None if was == ARTIST else judged == (now, theirs.key)):
            continue  # nothing new to tell the artist's card by
        if was == "":
            if new > PROGRESS_FROM and looked % PROGRESS_FROM == 0:
                aura.show_progress(f"Checking artists' cards on {name} ({looked} of {new})")
            looked += 1
        if not now or (was in ("", "failed") and pictures.get(theirs) is None):
            continue  # nothing to compare with now, so its picture isn't downloaded for nothing
        try:
            current = client.image(now).content
        except ServerError as exc:
            log.warning("%s item %s: couldn't download its picture %s (%s); left as it was", name, remote_id, now, exc)
            if was == "" and _went_away(client, exc):
                break  # only pictures never looked at are left (they come last): the next check goes on from here
            continue
        with session_scope() as db:
            mine = _mine(db, ep_id, version_id) if theirs is not None else _version_bytes(db, version_id)
        if theirs is not None:
            image = pictures.get(theirs)
            there = _is_artists(client, remote_id, current, image, mine) if image is not None else None
            if there is None:
                log.info("%s item %s: couldn't tell whether it shows the artist's card; left as it was", name, remote_id)
                continue
            with session_scope() as db:
                link = db.get(EpisodeLink, link_id)
                if link is None or link.state != was:
                    continue
                if there:
                    _shows_artists(db, link, now, theirs)
                    by_artist += 1
                    continue
                if was in ("stale", "taken_over", "", "failed"):
                    _judged(link, now, theirs, False)
                    continue
                if was == ARTIST and (mine is None or version_id is None):  # FrameTxt's card was never there, or can't be compared
                    _judged(link, now, theirs, False)
                    link.state = "" if version_id is None else "stale"
                    continue
        diff = picture_diff(current, mine) if mine is not None else None
        if diff is None:
            log.warning("%s item %s: pictures couldn't be compared; left as sent", name, remote_id)
            continue
        by_kometa = kometa.after_change(client, remote_id, diff, label_changes) if diff >= SAME_PICTURE else None
        replaced = what_replaced(client, remote_id) if diff >= SAME_PICTURE and by_kometa is None else None
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            card = db.scalars(select(Card).where(Card.episode_id == ep_id)).first()
            if link is None or link.state != was or card is None:
                continue
            if diff < SAME_PICTURE:
                link.state, link.sent_thumb = "sent", now
                continue
            if by_kometa == "redrawn":
                link.state = "sent"
                link.sent_thumb = now  # the card with Kometa's badges on top: still ours
                log.info("Card %s: Kometa drew its overlays on the card on %s (difference %.1f); still sent", card.id, name, diff)
                events.log(
                    db, "card", "kometa_redrawn", card.id, episode_id=ep_id, server_id=server_id, server=name, thumb=now, was=ours,
                    difference=round(diff, 1),
                )
                continue
            changed += 1
            earlier = earlier_changes(db, card.id, server_id)
            who = {"source": "kometa", "provider": ""} if by_kometa == "replaced" else (replaced or {"source": "unknown", "provider": ""})
            details = dict(
                episode_id=ep_id, server_id=server_id, server=name, thumb=now, was=ours,
                difference=round(diff, 1), times=earlier + 1, **who,
            )
            if earlier:
                link.state = "taken_over"
                taken += 1
                log.warning("Card %s: replaced on %s again (%d times); not sent there in bulk any more", card.id, name, earlier + 1)
                events.log(db, "card", "plex_taken_over", card.id, **details)
            else:
                link.state = "stale"
                if fresh_stills.status(db, card) == "applied":
                    fresh_stills.set_status(db, card, "stale")
                log.warning("Card %s: %s now shows a different picture (difference %.1f); back to review", card.id, name, diff)
                events.log(db, "card", "plex_changed", card.id, **details)
    return {"checked": checked, "changed": changed, "taken_over": taken, "artist": by_artist}


def _main_changed(db: Session, card: Card) -> bool:
    """Something replaced the card on the main server since it was last sent there (also the artist's card, waiting
    for a pick: that isn't logged as a change)."""
    ep = card.episode
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    if row is not None and row.on_server and row.judged_thumb == ep.server_thumb and ep.id in aura.known(db, ep.id):
        return True
    ev = next(
        (
            e for e in db.scalars(
                select(Event)
                .where(Event.entity_type == "card", Event.entity_id == card.id, Event.action.in_(CHANGE_ACTIONS))
                .order_by(Event.id.desc())
            )
            if not (e.details or {}).get("server_id")
        ),
        None,
    )
    return ev is not None and (card.applied_at is None or ev.ts >= card.applied_at)


def keep_theirs(db: Session, server_id: int, episode_id: int, keep: bool = True) -> int:
    """"Keep theirs": this episode's items on that server whose card something replaced ("stale" / "taken_over")
    become "kept": their picture stays, and they aren't checked, sent or restored there any more. The card leaves
    review when that server was the only reason it was there. `keep=False` ("Send ours again") makes them "stale"
    again, so the next send puts the card back. Returns how many items changed (TV and 4K copies are two)."""
    links = list(db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server_id, EpisodeLink.episode_id == episode_id)))
    mine = [x for x in links if x.state in (("stale", "taken_over") if keep else (KEPT,))]
    for link in mine:
        link.state = KEPT if keep else "stale"
        link.error = None
    card = db.scalars(select(Card).where(Card.episode_id == episode_id)).first()
    if keep and mine and card is not None:
        db.flush()
        _leave_review(db, card)
    return len(mine)


def settled_status(db: Session, card: Card, was: str) -> str:
    """A card's status after it was sent to one other server only: a card back in review ("stale" /
    "taken_over") stays there while the main server or another server still shows something else."""
    if was not in ("stale", "taken_over"):
        return "applied"
    others = db.scalar(
        select(EpisodeLink.id).where(EpisodeLink.episode_id == card.episode_id, EpisodeLink.state.in_(("stale", "taken_over")), _ON).limit(1)
    )
    return was if others is not None or _main_changed(db, card) else "applied"


# -- for the app ---------------------------------------------------------------------------


# It has a card there, but not the one that's on the main server now: another copy's, or an older version
_BEHIND = and_(EpisodeLink.state == "sent", or_(EpisodeLink.sent_version_id.is_(None), EpisodeLink.sent_version_id != Card.applied_version_id))
# For cards that are on the main server ("applied"). One that was replaced there is only out of Review ("stale") when the
# card was sent from there while the server was held.
_NEEDS = and_(_ON, or_(EpisodeLink.state.in_(("", "failed", "stale")), _BEHIND))
_WORST = {"failed": 0, "taken_over": 1, "stale": 2, "": 3, KEPT: 4, ARTIST: 4, "sent": 5}


def _covered(db: Session, show: Show, server_id: int, ep: Episode | None = None) -> dict[tuple[int, int], str]:
    """Episodes of this show (season, number) that another copy of the show in FrameTxt sends its card to on
    that server instead (the TV library's, when this is the 4K copy): that copy's library title. `ep`: only it."""
    same = [c for c, v in ((Show.tmdb_id, show.tmdb_id), (Show.tvdb_id, show.tvdb_id), (Show.imdb_id, show.imdb_id)) if v]
    if not same:
        return {}
    stmt = (
        select(Episode.season, Episode.number, Library.title)
        .select_from(EpisodeLink)
        .join(Episode, Episode.id == EpisodeLink.episode_id)
        .join(Show, Show.id == Episode.show_id)
        .join(Library, Library.id == Show.library_id)
        .where(EpisodeLink.server_id == server_id, Show.id != show.id, Episode.number.is_not(None), or_(*[c == getattr(show, c.key) for c in same]))
    )
    if ep is not None:
        stmt = stmt.where(Episode.season == ep.season, Episode.number == ep.number)
    out: dict[tuple[int, int], str] = {}
    for season, number, title in db.execute(stmt):
        out.setdefault((season, number), title)
    return out


def _covered_by(db: Session, episode_id: int, server_id: int) -> str | None:
    """The library of another copy of this episode in FrameTxt whose card goes to that item instead, or None."""
    ep = db.get(Episode, episode_id)
    if ep is None or ep.show is None or ep.number is None:
        return None
    return _covered(db, ep.show, server_id, ep).get((ep.season, ep.number))


def _state_row(server: MediaServer, mine: list[EpisodeLink], covered_by: str | None) -> dict:
    """What one other server has of an episode's card. With several items there (its TV and 4K copies), the one
    that needs looking at most speaks for them."""
    off = bool(mine) and all(x.off for x in mine)
    mine = mine if off else [x for x in mine if not x.off]
    link = min(mine, key=lambda x: (_WORST.get(x.state, 3), x.sent_version_id is not None)) if mine else None
    return {
        "server_id": server.id,
        "name": server.name,
        "kind": server.kind,
        "found": link is not None,
        "held": server.held,  # nothing is sent there until its library mapping is checked
        "copies": len(mine),
        "off": off,  # a card stayed there, but its library doesn't get this one's cards (any more)
        "covered_by": None if mine else covered_by,
        "state": link.state if link is not None else "",
        "artist_copies": sum(x.state == ARTIST for x in mine),
        # Whether it shows the artist's card (None: not looked at yet, it couldn't be told, or AURA has none)
        "artist_there": link.artist_there if link is not None and link.judged_thumb and link.judged_thumb == link.server_thumb else None,
        "sent_version_id": link.sent_version_id if link is not None else None,
        "sent_at": link.sent_at.isoformat() + "Z" if link is not None and link.sent_at else None,
        "error": addresses.hide(link.error) if link is not None and link.error else None,
    }


def card_states(db: Session, episode_id: int) -> list[dict]:
    """Each other server and what it has of this episode's card (the editor)."""
    links: dict[int, list[EpisodeLink]] = defaultdict(list)
    for link in db.scalars(select(EpisodeLink).where(EpisodeLink.episode_id == episode_id).order_by(EpisodeLink.id)):
        links[link.server_id].append(link)
    return [
        _state_row(server, links.get(server.id, []), None if links.get(server.id) else _covered_by(db, episode_id, server.id))
        for server in extra_servers(db)
    ]


def show_states(db: Session, show: Show, episodes: list[Episode]) -> tuple[list[dict], dict[int, list[dict]]]:
    """`card_states` for every episode of a show at once (the show page), in a few queries: the other servers
    (each with whether any of the show's episodes was found there) and, by episode id, what each has."""
    servers = extra_servers(db)
    if not servers or not episodes:
        return [], {}
    ids = [e.id for e in episodes]
    links: dict[tuple[int, int], list[EpisodeLink]] = defaultdict(list)
    for link in db.scalars(
        select(EpisodeLink).join(Episode, Episode.id == EpisodeLink.episode_id).where(Episode.show_id == show.id).order_by(EpisodeLink.id)
    ):
        links[(link.episode_id, link.server_id)].append(link)
    found = {sid for _, sid in links}
    covered = {
        s.id: _covered(db, show, s.id) if any(not links.get((i, s.id)) for i in ids) else {} for s in servers
    }
    by_ep = {
        ep.id: [
            _state_row(s, links.get((ep.id, s.id), []), covered[s.id].get((ep.season, ep.number)) if ep.number is not None else None)
            for s in servers
        ]
        for ep in episodes
    }
    return [{"server_id": s.id, "name": s.name, "kind": s.kind, "held": s.held, "show_found": s.id in found} for s in servers], by_ep


def main_states(db: Session, cards: list[Card], cover: aura.Cover) -> dict[int, dict]:
    """What the main server has of each card (the show page's first pill), by card id:
    state "none" (nothing to send yet) / unsent / old (an older version) / sent / stale / taken_over (something
    replaced it there) / artist (an artist's card shows there) / failed (the last send to it didn't work; `error` says why) / busy."""
    ids = [c.id for c in cards]
    if not ids:
        return {}
    changed: dict[int, Event] = {}
    review = [c.id for c in cards if c.status in ("stale", "taken_over")]
    if review:
        for ev in db.scalars(
            select(Event).where(Event.entity_type == "card", Event.entity_id.in_(review), Event.action.in_(CHANGE_ACTIONS)).order_by(Event.id)
        ):
            if not (ev.details or {}).get("server_id"):
                changed[ev.entity_id] = ev  # the latest one on the main server
    failed: dict[int, str] = {}
    for card_id, error in db.execute(
        select(Job.card_id, Job.error).where(Job.card_id.in_(ids), Job.type == "apply", Job.status == "failed").order_by(Job.id)
    ):
        failed[card_id] = addresses.hide(error or "")
    out: dict[int, dict] = {}
    for c in cards:
        ev = changed.get(c.id)
        main_changed = ev is not None and (c.applied_at is None or ev.ts >= c.applied_at)
        if c.current_version_id is None or c.status in ("none", "queued", "generating"):
            state = "none"
        elif c.status in ("applying", "restoring"):
            state = "busy"
        elif c.status == "artist" or cover.to_pick(c.episode, c):
            state = "artist"  # an artist's card from AURA shows there; FrameTxt's is kept, or waits for a pick
        elif main_changed and c.applied_version_id is not None:
            state = c.status
        elif c.applied_version_id is not None and c.applied_version_id == c.current_version_id:
            state = "sent"
        elif c.id in failed:
            state = "failed"
        else:
            state = "unsent" if c.applied_version_id is None else "old"
        out[c.id] = {"state": state, "error": failed.get(c.id) if state == "failed" else None}
    return out


def main_artist_state(cover: aura.Cover, ep: Episode, card: Card | None, show: Show) -> dict | None:
    """The main server's pill for an episode with an artist's card in AURA and no card from FrameTxt: state "artist"
    (it shows the artist's), "no_artist" or "unchecked". None for any other episode."""
    row = cover.rows.get(ep.id)
    if row is None or not row.image_id or show.aura_off or (card is not None and card.current_version_id is not None):
        return None
    return {"state": "artist" if row.on_server else "unchecked" if row.on_server is None else "no_artist", "error": None}


def server_counts(db: Session, server_id: int) -> dict:
    """Cards on another server, by episode (an episode's TV and 4K copies there count once): sent, replaced,
    failed, and cards on the main server not sent there yet."""
    by_state = dict(
        db.execute(
            select(EpisodeLink.state, func.count(func.distinct(EpisodeLink.episode_id)))
            .where(EpisodeLink.server_id == server_id, or_(_ON, EpisodeLink.state == "sent")).group_by(EpisodeLink.state)
        ).all()
    )
    unsent = db.scalar(
        select(func.count(func.distinct(Card.id)))
        .join(EpisodeLink, EpisodeLink.episode_id == Card.episode_id)
        .where(EpisodeLink.server_id == server_id, _NEEDS, Card.status == "applied")
    ) or 0
    linked = db.scalar(select(func.count(func.distinct(EpisodeLink.episode_id))).where(EpisodeLink.server_id == server_id)) or 0
    # Why sends failed there: the most common reason (usually one reason for all of them)
    why = db.execute(
        select(EpisodeLink.error).where(EpisodeLink.server_id == server_id, EpisodeLink.state == "failed", EpisodeLink.error.is_not(None))
        .group_by(EpisodeLink.error).order_by(func.count(EpisodeLink.id).desc()).limit(1)
    ).scalar()
    return {
        "episodes": linked,
        "sent": by_state.get("sent", 0),
        "stale": by_state.get("stale", 0),
        "taken_over": by_state.get("taken_over", 0),
        "kept": by_state.get(KEPT, 0),
        "artist": by_state.get(ARTIST, 0),
        "failed": by_state.get("failed", 0),
        "failed_why": addresses.hide(why) if why else why,
        "to_send": unsent,
    }


def cards_to_send(db: Session, server_id: int) -> list[Card]:
    """Cards on the main server that an item on this server hasn't got yet (added later, a send that failed,
    or an item that now gets another copy's card)."""
    return list(
        db.scalars(
            select(Card).join(EpisodeLink, EpisodeLink.episode_id == Card.episode_id)
            .where(EpisodeLink.server_id == server_id, _NEEDS, Card.status == "applied")
            .distinct()
        )
    )


def with_ours(db: Session, show_id: int | None = None) -> dict[int, list[EpisodeLink]]:
    """Episodes with FrameTxt's card on another server, and where (`show_id`: only that show's)."""
    stmt = select(EpisodeLink).where(EpisodeLink.state.in_((*SENT, "failed")))
    if show_id is not None:
        stmt = stmt.join(Episode, Episode.id == EpisodeLink.episode_id).where(Episode.show_id == show_id)
    out: dict[int, list[EpisodeLink]] = defaultdict(list)
    for link in db.scalars(stmt):
        if _has_ours(link):
            out[link.episode_id].append(link)
    return out


def has_unsent(db: Session, episode_id: int, by_hand: bool) -> bool:
    """Another server still needs this episode's card (so an applied card can be sent again)."""
    states = ("", "failed", "stale", "taken_over", ARTIST) if by_hand else ("", "failed", "stale")
    return db.scalar(
        select(EpisodeLink.id).join(MediaServer, MediaServer.id == EpisodeLink.server_id)
        .join(Card, Card.episode_id == EpisodeLink.episode_id)
        .where(
            EpisodeLink.episode_id == episode_id, _GETS_CARDS, _ON, or_(EpisodeLink.state.in_(states), _BEHIND),
        ).limit(1)
    ) is not None


__all__ = [
    "card_states",
    "cards_to_send",
    "check_artists",
    "check_links",
    "earlier_changes",
    "has_unsent",
    "hand_matches",
    "keep_theirs",
    "late_cards",
    "main_artist_state",
    "main_states",
    "settle_off",
    "settled_status",
    "show_states",
    "missing_list",
    "send_late",
    "set_hand_match",
    "settle_artists",
    "replace_changed",
    "restore",
    "put_upload_back",
    "send",
    "server_counts",
    "sync_extras",
    "sync_note",
    "update_links",
    "with_ours",
]

