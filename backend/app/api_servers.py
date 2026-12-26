"""Connecting a media server other than Plex (Plex keeps its own routes in api.py).

Jellyfin (step 1b of docs/MediaServers-Plan.md), Emby (step 2) and Tofa (step 3): check the address, then sign
in with an admin's password, Quick Connect (Jellyfin only), or an API key (the only way for Tofa). FrameTxt keeps
only the token the server gives back; a password is sent to the server once and never stored or logged.

One server is the main one. Connecting a different server than the main one replaces it: shows found
on the new server keep their cards (servers/switch.py), the rest are deleted. These routes refuse with
409 and say what would happen (`replacing`, with `keep` once the new server has been read) unless the
request says `replace: true`.

With `extra: true` it's to be another one that gets every card too (servers/links.py, step 4); nothing is replaced.
Signing in saves nothing yet: it answers with the server's libraries and which of the main server's each goes with
(servers/pairs.py), and `POST /api/servers/adding/{id}` adds it with what was chosen, or `DELETE` drops it.
`GET /api/servers` lists the others, `DELETE /api/servers/{id}` removes one.
`GET /api/servers/{id}/missing` lists the shows with cards that weren't found there and why (step 6);
`GET /api/servers/{id}/shows?q=` searches its shows and `PUT /api/servers/{id}/match` matches one by hand.
`POST /api/servers/{id}/keep` keeps the picture that replaced an episode's card there ("Keep theirs"), or undoes it.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import addresses, events, servers, settings_store, worker
from .config import get_settings
from .db import get_db, write_alone
from .models import Card, Episode, Library, MediaServer, Show
from .servers import emby, jellyfin, links, pairs, tofa
from .servers.base import LibraryInfo

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/servers")


def _base_url(raw: str) -> str:
    base = raw.strip().rstrip("/")
    if not re.match(r"^https?://", base):
        base = "http://" + base
    try:
        return addresses.kept(base, None)  # connecting starts afresh, so the login has to be typed
    except addresses.BadAddress as exc:
        raise HTTPException(422, str(exc)) from exc


def _timeout() -> float:
    return get_settings().plex_timeout


def _lib_out(db: Session, lib: Library, found: dict[str, dict]) -> dict[str, Any]:
    if lib.server.role != "main":  # its shows aren't kept here, only how many there are
        return {"id": lib.id, "title": lib.title, "enabled": lib.enabled, "show_count": lib.shows_there,
                "source_id": lib.source_id, "source_lost": lib.source_lost, **pairs.out(found.get(lib.remote_key))}
    count = db.scalar(select(func.count(Show.id)).where(Show.library_id == lib.id)) or 0
    return {"id": lib.id, "title": lib.title, "enabled": lib.enabled, "auto_apply": lib.auto_apply, "spoiler_safe": lib.spoiler_safe, "show_count": count}


def _guard(db: Session, kind: str, server_uid: str, replace: bool, catalog=None) -> None:
    gone = servers.replacing(db, kind, server_uid, catalog)
    if gone is not None and not replace:
        raise HTTPException(409, {"message": servers.replace_message(gone, servers.label(kind)), "replacing": gone})


def _tofa_info(base_url: str, client_id: str, timeout: float = 15.0) -> dict[str, Any]:
    return tofa.public_info(base_url, timeout)


# Each kind's client, its check (needs no sign-in) and its password sign-in (None: API key only).
_KINDS: dict[str, Any] = {
    "jellyfin": (jellyfin.JellyfinClient, jellyfin.public_info, jellyfin.sign_in_with_password),
    "emby": (emby.EmbyClient, emby.public_info, emby.sign_in_with_password),
    "tofa": (tofa.TofaClient, _tofa_info, None),
}


def _kind(kind: str):
    if kind not in _KINDS:
        raise HTTPException(404, "FrameTxt can't connect that kind of server")
    return _KINDS[kind]


def _connect(db: Session, *, kind: str = "jellyfin", base_url: str, token: str, replace: bool, extra: bool = False, signed_in: bool = False) -> dict[str, Any]:
    """`signed_in`: the token is from a sign-in made just now, not a key the owner made."""
    client = _kind(kind)[0](base_url, token, settings_store.client_identifier(db), timeout=_timeout())
    ident = client.identity()  # proves the token works
    name = client.server_name()
    if extra:
        return hold(db, client, kind=kind, name=name, base_url=base_url, token=token, server_uid=ident.server_uid, version=ident.version, signed_in=signed_in)
    client.tv_libraries()  # admin only: refuses (403) before anything is saved
    catalog = servers.catalog_for_switch(db, kind, ident.server_uid, client)
    _guard(db, kind, ident.server_uid, replace, catalog)
    server = servers.save_server(
        db, kind=kind, name=name, base_url=base_url, token=token, server_uid=ident.server_uid, version=ident.version,
        catalog=catalog,
    )
    libs = servers.refresh_libraries(db, server, client)
    log.info("Connected to %s %s at %s (%d TV libraries)", client.label, name, addresses.shown(base_url), len(libs))
    return {
        "server": {"kind": server.kind, "label": client.label, "name": server.name, "base_url": addresses.shown(server.base_url), "version": server.version},
        "libraries": [_lib_out(db, lib, {}) for lib in libs],
        "switched": server.switched,
    }


class ServerAddress(BaseModel):
    base_url: str = Field(min_length=4, max_length=500)


class ServerPassword(ServerAddress):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(default="", max_length=500)
    replace: bool = False
    extra: bool = False  # add it as another server that gets every card, instead of the main one


class ServerApiKey(ServerAddress):
    api_key: str = Field(min_length=8, max_length=200)
    replace: bool = False
    extra: bool = False


class JellyfinQuickConnect(ServerAddress):
    secret: str = Field(min_length=1, max_length=200)
    replace: bool = False
    extra: bool = False


@router.post("/{kind}/check")
def server_check(kind: str, body: ServerAddress, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Is there a Jellyfin, Emby or Tofa server at this address? Its name and version, whether Quick Connect
    is on (Jellyfin only), and what connecting it would replace. Needs no sign-in."""
    _client, public_info, _sign_in = _kind(kind)
    base = _base_url(body.base_url)
    cid = settings_store.client_identifier(db)
    info = public_info(base, cid, timeout=_timeout())
    return {
        "base_url": base,
        "name": info.get("ServerName") or servers.label(kind),
        "version": info.get("Version"),
        "quick_connect": kind == "jellyfin" and jellyfin.quick_connect_enabled(base, cid, timeout=_timeout()),
        "replacing": servers.replacing(db, kind, str(info["Id"])),
    }


@router.post("/{kind}/password")
def server_password(kind: str, body: ServerPassword, db: Session = Depends(get_db)) -> dict[str, Any]:
    _client, public_info, sign_in = _kind(kind)
    if sign_in is None:
        raise HTTPException(404, f"{servers.label(kind)} signs in with an API key")
    base = _base_url(body.base_url)
    cid = settings_store.client_identifier(db)
    uid = str(public_info(base, cid, timeout=_timeout())["Id"])
    if body.extra:
        servers.can_add(db, kind, uid)  # before signing in: a new sign-in from FrameTxt ends the one that's in use
    else:
        _guard(db, kind, uid, body.replace)
    signed = sign_in(base, cid, body.username, body.password, timeout=_timeout())
    return _connect(db, kind=kind, base_url=base, token=signed.token, replace=body.replace, extra=body.extra, signed_in=True)


@router.post("/{kind}/api-key")
def server_api_key(kind: str, body: ServerApiKey, db: Session = Depends(get_db)) -> dict[str, Any]:
    _kind(kind)
    return _connect(db, kind=kind, base_url=_base_url(body.base_url), token=body.api_key.strip(), replace=body.replace, extra=body.extra)


@router.post("/jellyfin/quick-connect")
def jellyfin_quick_connect(body: ServerAddress, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Start Quick Connect: show `code`, then call .../quick-connect/finish with `secret` until it says authorized."""
    return jellyfin.quick_connect_start(_base_url(body.base_url), settings_store.client_identifier(db), timeout=_timeout())


@router.post("/jellyfin/quick-connect/finish")
def jellyfin_quick_connect_finish(body: JellyfinQuickConnect, db: Session = Depends(get_db)) -> dict[str, Any]:
    base, cid = _base_url(body.base_url), settings_store.client_identifier(db)
    if body.extra:
        servers.can_add(db, "jellyfin", str(jellyfin.public_info(base, cid, timeout=_timeout())["Id"]))
    signed = jellyfin.quick_connect_finish(base, cid, body.secret, timeout=_timeout())
    if signed is None:
        return {"authorized": False}
    return {"authorized": True, **_connect(db, base_url=base, token=signed.token, replace=body.replace, extra=body.extra, signed_in=True)}


# -- the other servers that get every card (step 4) --------------------------------------------


def server_out(db: Session, server: MediaServer) -> dict[str, Any]:
    caps = servers.capabilities_of(server.kind)
    found = pairs.kept(db, server.id) if server.role != "main" else {}
    out: dict[str, Any] = {
        "id": server.id,
        "role": server.role,
        "kind": server.kind,
        "label": servers.label(server.kind),
        "name": server.name,
        "own_name": server.own_name or server.name,
        "base_url": addresses.shown(server.base_url),
        "version": server.version,
        "can_lock": caps.can_lock,
        "last_sync_at": server.last_sync_at.isoformat() + "Z" if server.last_sync_at else None,
        "libraries": [_lib_out(db, lib, found) for lib in db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title))],
    }
    if server.role == "main":
        out["media_path"] = server.media_path
    else:
        out["held"] = server.held
        out["counts"] = links.server_counts(db, server.id)
        out["sync"] = links.sync_note(db, server.id)
    return out


@dataclass(frozen=True)
class Held:
    """A server that was signed in to and isn't added yet. Only kept in memory."""

    kind: str
    name: str
    base_url: str
    token: str
    server_uid: str
    version: str | None
    signed_in: bool
    client_id: str
    libraries: list[LibraryInfo]
    show_counts: dict[str, int]
    pairs: dict[str, dict]
    until: float


HELD_FOR = 30 * 60  # seconds
HELD_MOST = 5
_held: dict[str, Held] = {}
_holding = threading.Lock()


def hold(
    db: Session, client: servers.ServerClient, *, kind: str, name: str, base_url: str, token: str, server_uid: str, version: str | None,
    signed_in: bool = False,
) -> dict[str, Any]:
    """Keep a sign-in to a server that's being added, and say what's on it."""
    servers.can_add(db, kind, server_uid)
    client_id = settings_store.client_identifier(db)
    db.commit()  # reading its shows can take a while
    libraries = client.tv_libraries()  # admin only: refuses (403) here
    shows = {lib.key: list(client.shows(lib.key)) for lib in libraries}
    found = pairs.find(db, libraries, shows)
    held = Held(kind, name, base_url, token, server_uid, version, signed_in, client_id, libraries,
                {key: len(there) for key, there in shows.items()}, found, time.monotonic() + HELD_FOR)
    adding = secrets.token_urlsafe(18)
    with _holding:
        late = [k for k, h in _held.items() if h.until < time.monotonic()]
        over = [k for k in _held if k not in late][: max(0, len(_held) - len(late) + 1 - HELD_MOST)]
        dropped = [_held.pop(k) for k in (*late, *over)]
        _held[adding] = held
    for old in dropped:
        _let_go(old)
    return {
        "adding": adding,
        "server": {"kind": kind, "label": servers.label(kind), "name": name, "base_url": addresses.shown(base_url), "version": version},
        "libraries": [
            {"id": i, "title": lib.title, "enabled": True, "show_count": held.show_counts[lib.key], "source_id": None, "source_lost": False,
             **pairs.out(found.get(lib.key))}
            for i, lib in enumerate(libraries)
        ],
    }


def _let_go(held: Held) -> None:
    """Leave nothing behind on a server that wasn't added. A key the owner made stays theirs. A newer sign-in from FrameTxt
    has ended this one already, so that one isn't touched."""
    if held.signed_in:
        jellyfin.sign_out(held.base_url, held.client_id, held.token, min(_timeout(), 5), servers.label(held.kind))


def _take(adding: str) -> Held:
    with _holding:
        held = _held.pop(adding, None)
    if held is None or held.until < time.monotonic():
        raise HTTPException(404, "That took too long. Connect it again.")
    return held


class AddLibrary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int  # its place in the list the sign-in answered with
    enabled: bool = True
    source_id: int | None = None  # the main library it gets cards from, or null for any of them


class Add(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libraries: list[AddLibrary] = []


@router.post("/adding/{adding}")
def add_extra(adding: str, body: Add, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Add the server that was signed in to, with what was chosen for its libraries."""
    held = _take(adding)
    try:
        write_alone(db)
        server = servers.save_extra_server(
            db, kind=held.kind, name=held.name, base_url=held.base_url, token=held.token, server_uid=held.server_uid, version=held.version
        )
        rows = {lib.remote_key: lib for lib in servers.keep_libraries(db, server, held.libraries, held.show_counts)}
        for choice in body.libraries:
            if not 0 <= choice.id < len(held.libraries):
                raise HTTPException(404, f"Library {choice.id} not found")
            lib = rows[held.libraries[choice.id].key]
            lib.enabled = choice.enabled
            lib.source_id = servers.main_library(db, choice.source_id)
        pairs.keep(db, server.id, held.pairs)
        out = {"server": server_out(db, server), "extra": True}
        db.commit()
    except Exception as exc:
        with _holding:
            _held[adding] = held  # what was wrong can be put right
        if isinstance(exc, LookupError):
            raise HTTPException(404, str(exc)) from exc
        raise
    log.info("Added %s %s at %s as another server that gets every card", servers.label(held.kind), held.name, addresses.shown(held.base_url))
    return out


@router.delete("/adding/{adding}")
def dont_add(adding: str) -> dict[str, Any]:
    """Drop a server that was signed in to and isn't going to be added."""
    with _holding:
        held = _held.pop(adding, None)
    if held is not None:
        _let_go(held)
    return {"dropped": held is not None}


@router.get("")
def list_media_servers(db: Session = Depends(get_db)) -> dict[str, Any]:
    """The main server and the other servers that get every card."""
    main = servers.current_server(db)
    return {
        "main": server_out(db, main) if main is not None else None,
        "extras": [server_out(db, s) for s in servers.extra_servers(db)],
    }


def _extra(db: Session, server_id: int) -> MediaServer:
    server = db.get(MediaServer, server_id)
    if server is None or server.role != "extra":
        raise HTTPException(404, "That server isn't one of the other servers")
    return server


@router.delete("/{server_id:int}")
def remove_extra(server_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Stop sending cards to another server. Cards already there stay there."""
    server = _extra(db, server_id)
    name, kind, counts = server.name, server.kind, links.server_counts(db, server.id)
    for key in (links.sync_key(server.id), links.missing_key(server.id), links.matches_key(server.id), pairs.pairs_key(server.id)):
        settings_store.delete(db, key)
    db.delete(server)  # its links go with it
    events.log(db, "plex_server", "server_removed", server_id, name=name, kind=kind, left_on_server=counts["sent"] + counts["stale"] + counts["taken_over"])
    log.info("Removed %s %s; cards already sent there stay there", servers.label(kind), name)
    return {"removed": True}


class SendTo(BaseModel):
    episode_id: int | None = None  # one episode's card (its pill on the show page), even where another app keeps replacing it
    show_id: int | None = None  # a show's cards this server still needs (the show page's box)


@router.post("/{server_id:int}/send")
def send_missing(server_id: int, body: SendTo | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Send the cards already on the main server that this server hasn't got (added later, or a send that failed).
    With `episode_id` or `show_id`: only that card or that show's cards, and only to this server (also the
    ones replaced there)."""
    server = _extra(db, server_id)
    if server.held:
        raise HTTPException(409, f"Check {server.name}'s library mapping first, in Settings → Media servers")
    if body is None or (body.episode_id is None and body.show_id is None):
        return worker.enqueue_apply(db, links.cards_to_send(db, server_id))
    stmt = select(Card).join(Episode, Episode.id == Card.episode_id)
    stmt = stmt.where(Card.episode_id == body.episode_id) if body.episode_id is not None else stmt.where(Episode.show_id == body.show_id)
    res = worker.enqueue_server_send(db, list(db.scalars(stmt)), server.id, by_hand=body.episode_id is not None)
    if body.episode_id is not None and not res["queued"]:
        raise HTTPException(409, f"Nothing to send to {server.name}: send it to the main server first, or it's already there")
    db.commit()
    return res


class Keep(BaseModel):
    episode_id: int
    keep: bool = True  # False: stop keeping it, so the card can be sent there again


@router.post("/{server_id:int}/keep")
def keep_theirs(server_id: int, body: Keep, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Keep the picture that replaced an episode's card on this server ("Keep theirs"), or stop keeping it."""
    server = _extra(db, server_id)
    episode = db.get(Episode, body.episode_id)
    if episode is None:
        raise HTTPException(404, "Episode not found")
    changed = links.keep_theirs(db, server.id, episode.id, body.keep)
    if not changed:
        raise HTTPException(409, f"Nothing to keep on {server.name}" if body.keep else f"{server.name}'s picture isn't being kept")
    card = db.scalars(select(Card).where(Card.episode_id == episode.id)).first()
    events.log(
        db, "card", "server_kept_theirs" if body.keep else "server_keep_undone", card.id if card else None,
        episode_id=episode.id, server_id=server.id, server=server.name, items=changed,
    )
    db.commit()
    return {"kept": body.keep, "items": changed, "card_status": card.status if card else None}


@router.get("/{server_id:int}/missing")
def missing_shows(server_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Shows with cards that weren't found on this server at the last sync (or only some of their episodes),
    each with why: no_match / title_shared / hand_gone / episodes."""
    server = _extra(db, server_id)
    return {"server": server.name, "shows": links.missing_list(db, server.id), "sync": links.sync_note(db, server.id)}


@router.get("/{server_id:int}/shows")
def search_shows(server_id: int, q: str = Query(min_length=1, max_length=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Shows on that server whose title has `q` in it, to match one by hand (reads the server now)."""
    server = _extra(db, server_id)
    client = servers.client_for(db, server)
    db.commit()  # nothing to write; don't hold the database while the server answers
    want = re.sub(r"[^a-z0-9]+", "", q.casefold())
    out: list[dict[str, Any]] = []
    try:
        for lib in client.tv_libraries():
            for info in client.shows(lib.key):
                if want and want in re.sub(r"[^a-z0-9]+", "", info.title.casefold()):
                    out.append({"id": info.remote_id, "title": info.title, "year": info.year, "library": lib.title, "tmdb_id": info.tmdb_id})
    except servers.ServerError as exc:
        raise HTTPException(502, f"Couldn't read {server.name}: {exc}") from exc
    out.sort(key=lambda r: (len(r["title"]), r["title"].casefold()))
    return {"shows": out[:25]}


class HandMatch(BaseModel):
    show_id: int
    remote_id: str | None = Field(default=None, max_length=100)  # None: forget the match


@router.put("/{server_id:int}/match")
def match_by_hand(server_id: int, body: HandMatch, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Match one of FrameTxt's shows to a show on that server (every copy of it there, TV and 4K, gets the cards),
    or forget the match. A sync starts so it's used at once."""
    from . import sync

    server = _extra(db, server_id)
    show = db.get(Show, body.show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    links.set_hand_match(db, server.id, show.id, body.remote_id)
    events.log(db, "show", "server_match_set" if body.remote_id else "server_match_cleared", show.id, server_id=server.id, server=server.name, remote_id=body.remote_id)
    log.info("%s on %s: %s", show.title, server.name, f"matched by hand to {body.remote_id}" if body.remote_id else "match by hand forgotten")
    db.commit()
    return {"matched": bool(body.remote_id), "job_id": sync.start_sync("match", again_if_running=True)}
