"""Switching to a different media server keeps FrameTxt's work (docs/MediaServers-Plan.md §1).

Shows that have cards or a title style are found on the new server (by TMDB, TVDB or IMDb id, then by
title and year) and their episodes by season and number (then by video file name). Those shows move to
the new server with their cards, versions and title styles; their libraries are turned on. The cards
need sending again: the old server's sent state and backed-up originals are dropped. Shows that
can't be found go, with their cards, as before.

The new server is read in full first (network, outside any write), then `move` does the database work.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import events
from ..models import ArtistCard, Card, Episode, Job, Library, MediaServer, Show, Theme
from .base import EpisodeInfo, LibraryInfo, ServerClient, ShowInfo

SENT = ("applied", "stale", "taken_over", "applying", "restoring")


@dataclass
class Catalog:
    """Every TV library on the new server, with its shows and episodes."""

    libraries: list[LibraryInfo]
    shows: dict[str, list[ShowInfo]]  # library key -> shows
    episodes: dict[str, list[EpisodeInfo]]  # library key -> episodes


@dataclass
class Plan:
    shows: dict[int, tuple[str, ShowInfo]] = field(default_factory=dict)  # show id -> (library key, new show)
    episodes: dict[int, EpisodeInfo] = field(default_factory=dict)  # episode id (with a card) -> new episode
    kept_cards: int = 0
    lost_cards: int = 0
    lost_shows: list[str] = field(default_factory=list)  # shows with cards that weren't found


def worth_keeping(db: Session, server: MediaServer) -> bool:
    """Anything to look for on the new server: a card or a title style."""
    return db.scalar(select(Show.id).where(Show.id.in_(_kept_show_ids(server))).limit(1)) is not None


def read_catalog(client: ServerClient) -> Catalog:
    libs = client.tv_libraries()
    return Catalog(libs, {lib.key: list(client.shows(lib.key)) for lib in libs}, {lib.key: list(client.episodes(lib.key)) for lib in libs})


def _kept_show_ids(server: MediaServer):
    with_card = select(Episode.show_id).join(Card, Card.episode_id == Episode.id)
    return (
        select(Show.id)
        .join(Library, Library.id == Show.library_id)
        .where(Library.server_id == server.id, Show.id.in_(with_card.union(select(Theme.show_id))))
    )


def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.casefold())


def _file_name(path: str | None) -> str | None:
    if not path:
        return None
    name = PureWindowsPath(path).name if "\\" in path else PurePosixPath(path).name
    return name.casefold() or None


def _show_keys(tmdb, tvdb, imdb, title, year) -> list[tuple]:
    keys: list[tuple] = []
    if tmdb:
        keys.append(("tmdb", tmdb))
    if tvdb:
        keys.append(("tvdb", tvdb))
    if imdb:
        keys.append(("imdb", imdb.lower()))
    if title:
        if year:
            keys.append(("title", _norm(title), year))
        keys.append(("title", _norm(title)))
    return keys


class Matcher:
    """Finds FrameTxt's shows and episodes in another server's catalog (switching servers, and the other
    servers that get every card). Shows by TMDB, TVDB or IMDb id, then title (+ year); a show found once isn't
    found again. Several shows with the same id are one series the server split up (Jellyfin does this): they
    count as one and their episodes are pooled. A title two shows share isn't a match. Episodes by season and
    number, then by file name."""

    def __init__(self, catalog: Catalog) -> None:
        self.found: dict[tuple, list[tuple[str, ShowInfo]]] = defaultdict(list)
        for key, shows in catalog.shows.items():
            for info in shows:
                for k in _show_keys(info.tmdb_id, info.tvdb_id, info.imdb_id, info.title, info.year):
                    self.found[k].append((key, info))
        self.eps_by_show: dict[str, list[EpisodeInfo]] = defaultdict(list)
        for eps in catalog.episodes.values():
            for info in eps:
                self.eps_by_show[info.show_remote_id].append(info)
        self.taken: set[str] = set()
        self.parts: dict[str, list[str]] = {}  # show id -> every show id of that series (split up by the server)

    def show(self, show: Show) -> tuple[str, ShowInfo] | None:
        """(library key, show) on the other server, or None."""
        for k in _show_keys(show.tmdb_id, show.tvdb_id, show.imdb_id, show.title, show.year):
            hits = [h for h in self.found.get(k, []) if h[1].remote_id not in self.taken]
            if len(hits) == 1 or (hits and k[0] != "title"):
                ids = list(dict.fromkeys(h[1].remote_id for h in hits))
                self.taken.update(ids)
                self.parts[ids[0]] = ids
                return hits[0]
        return None

    def episodes(self, episodes: list[Episode], other_show_id: str) -> dict[int, EpisodeInfo]:
        """episode id -> the same episode on the other server, for those found."""
        new_eps = [e for part in self.parts.get(other_show_id, [other_show_id]) for e in self.eps_by_show.get(part, [])]
        by_number = {(e.season, e.number): e for e in new_eps if e.number is not None}
        by_file = {n: e for e in new_eps if (n := _file_name(e.file_path))}
        used: set[str] = set()
        out: dict[int, EpisodeInfo] = {}
        for ep in episodes:
            new = by_number.get((ep.season, ep.number)) if ep.number is not None else None
            if new is None or new.remote_id in used:
                new = by_file.get(_file_name(ep.file_path) or "")
            if new is None or new.remote_id in used:
                continue
            used.add(new.remote_id)
            out[ep.id] = new
        return out


def plan(db: Session, server: MediaServer, catalog: Catalog) -> Plan:
    """Which of the old server's shows and carded episodes are on the new server."""
    out = Plan()
    matcher = Matcher(catalog)
    kept = list(db.scalars(select(Show).where(Show.id.in_(_kept_show_ids(server))).order_by(Show.title)))
    for show in kept:
        match = matcher.show(show)
        carded = [ep for ep in show.episodes if ep.card is not None]
        if match is None:
            if carded:
                out.lost_cards += len(carded)
                out.lost_shows.append(show.title)
            continue
        out.shows[show.id] = match
        found = matcher.episodes(carded, match[1].remote_id)
        out.episodes.update(found)
        out.kept_cards += len(found)
        out.lost_cards += len(carded) - len(found)
    return out


def summary(p: Plan) -> dict:
    return {"cards": p.kept_cards, "shows": len(p.shows), "lost_cards": p.lost_cards, "lost_shows": p.lost_shows[:8], "lost_show_count": len(p.lost_shows)}


def move(db: Session, old: MediaServer, new: MediaServer, catalog: Catalog) -> dict:
    """Move the shows `plan` finds from `old` to `new` (already saved), then delete `old` and the rest."""
    p = plan(db, old, catalog)
    old_libs = {lib.id: lib for lib in db.scalars(select(Library).where(Library.server_id == old.id))}
    libs: dict[str, Library] = {}
    for info in catalog.libraries:
        lib = Library(server_id=new.id, remote_key=info.key, title=info.title, enabled=False)
        db.add(lib)
        libs[info.key] = lib
    db.flush()

    shows = {s.id: s for s in db.scalars(select(Show).where(Show.id.in_(list(p.shows))))}
    for show_id, (key, _info) in p.shows.items():
        show = shows[show_id]
        before = old_libs.get(show.library_id)
        lib = libs[key]
        if before is not None and not lib.enabled:
            lib.spoiler_safe, lib.auto_apply = before.spoiler_safe, before.auto_apply
        lib.enabled = True
        show.library_id = lib.id
        show.remote_id = f"moving:{show.id}"  # the new ids are set once the old rows are gone (ids can repeat)
    # Episodes of moved shows: those with a card found on the new server stay; the next sync brings the rest.
    moved_eps = list(db.scalars(select(Episode).where(Episode.show_id.in_(list(p.shows)))))
    gone = [ep.id for ep in moved_eps if ep.id not in p.episodes]
    for ep in moved_eps:
        if ep.id in p.episodes:
            ep.remote_id = f"moving:{ep.id}"
    db.flush()
    if gone:
        db.execute(delete(Episode).where(Episode.id.in_(gone)).execution_options(synchronize_session=False))

    # The cards go back to approved: nothing of theirs is on the new server yet.
    kept_ids = list(p.episodes)
    resent = 0
    for card in db.scalars(select(Card).where(Card.episode_id.in_(kept_ids))):
        if card.status in SENT:
            card.status = "approved"
            resent += 1
        elif card.status == "artist":
            card.status = "needs_review"  # AURA is matched to the new server at the next sync
        card.applied_version_id = None
        card.applied_at = None
        card.applied_thumb_url = None
        card.send_again = card.redo_after = False
        db.execute(
            delete(Job)
            .where(Job.card_id == card.id, Job.type.in_(("apply", "restore")), Job.status == "queued")
            .execution_options(synchronize_session=False)
        )
    db.execute(delete(ArtistCard).where(ArtistCard.episode_id.in_(kept_ids)).execution_options(synchronize_session=False))
    for ep in db.scalars(select(Episode).where(Episode.id.in_(kept_ids))):
        info = p.episodes[ep.id]
        ep.original_thumb_asset_id = ep.original_uploaded = None
        ep.thumb_locked = False
        ep.kometa_overlay = info.has_kometa_overlay
        ep.server_thumb = info.thumb_ref
        ep.file_path = info.file_path or ep.file_path
    db.flush()

    events.log(
        db, "plex_server", "server_replaced", old.id, old=old.name, new=new.name,
        kept_cards=p.kept_cards, kept_shows=len(p.shows), lost_cards=p.lost_cards, lost_shows=p.lost_shows[:20], to_send=resent,
    )
    db.delete(old)  # its libraries, and the shows and cards that weren't found, go with it
    db.flush()
    db.expire_all()

    for show_id, (_key, info) in p.shows.items():
        show = db.get(Show, show_id)
        if show is not None:
            show.remote_id = info.remote_id
    for ep_id, info in p.episodes.items():
        ep = db.get(Episode, ep_id)
        if ep is not None:
            ep.remote_id = info.remote_id
    db.flush()
    return {**summary(p), "to_send": resent}
