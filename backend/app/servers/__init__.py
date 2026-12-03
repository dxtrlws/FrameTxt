"""The connected media server: which one it is, a client for it, and its TV libraries.

FrameTxt works with one media server at a time (decided Dec 2, 2026; see docs/MediaServers-Plan.md).
Code outside this package talks to it through `client_for(...)`, which returns a `ServerClient`
for the server's kind, and never calls a server's API itself.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import crypto, events, settings_store
from ..config import get_settings
from ..models import Card, Episode, Library, MediaServer, Show
from .base import KINDS, Capabilities, ServerClient, ServerError, label

__all__ = [
    "KINDS",
    "Capabilities",
    "ServerClient",
    "ServerError",
    "capabilities_of",
    "client_for",
    "current_server",
    "label",
    "refresh_libraries",
    "replacing",
    "save_server",
]


def current_server(db: Session) -> MediaServer | None:
    return db.scalars(select(MediaServer).order_by(MediaServer.id)).first()


def client_for(db: Session, server: MediaServer, timeout: float | None = None) -> ServerClient:
    timeout = timeout or get_settings().plex_timeout
    if server.kind == "plex":
        from ..plex.client import PlexClient
        from .plex import PlexServerClient

        return PlexServerClient(
            PlexClient(server.base_url, crypto.decrypt(server.token), settings_store.client_identifier(db), timeout=timeout)
        )
    if server.kind == "jellyfin":
        from .jellyfin import JellyfinClient

        return JellyfinClient(server.base_url, crypto.decrypt(server.token), settings_store.client_identifier(db), timeout=timeout)
    raise ServerError(f"FrameTxt can't talk to {label(server.kind)} servers yet", kind="unsupported")


def capabilities_of(kind: str) -> Capabilities:
    """What a kind of server can do, without connecting to one."""
    if kind == "jellyfin":
        from .jellyfin import JellyfinClient

        return JellyfinClient.capabilities
    from .plex import PlexServerClient

    return PlexServerClient.capabilities


def replacing(db: Session, kind: str, server_uid: str) -> dict | None:
    """What connecting this server would replace: None when nothing is connected or it's the same
    server again; otherwise the connected server and how many cards go with it (they're deleted)."""
    existing = current_server(db)
    if existing is None or (existing.kind == kind and existing.server_uid == server_uid):
        return None
    in_server = (
        select(Card.id).join(Episode, Episode.id == Card.episode_id).join(Show, Show.id == Episode.show_id)
        .join(Library, Library.id == Show.library_id).where(Library.server_id == existing.id)
    )
    cards = db.scalar(select(func.count()).select_from(in_server.subquery())) or 0
    sent = db.scalar(select(func.count()).select_from(in_server.where(Card.status.in_(("applied", "taken_over"))).subquery())) or 0
    return {"name": existing.name, "kind": existing.kind, "label": label(existing.kind), "cards": cards, "sent": sent}


def save_server(
    db: Session, *, kind: str, name: str, base_url: str, token: str, server_uid: str, version: str | None
) -> MediaServer:
    """FrameTxt works with one media server. Connecting the same server again updates its
    address and token; connecting a different one replaces the old one and its data."""
    existing = current_server(db)
    if existing is not None and (existing.kind != kind or existing.server_uid != server_uid):
        events.log(db, "plex_server", "server_replaced", existing.id, old=existing.name, new=name)
        db.delete(existing)
        db.flush()
        existing = None
    if existing is None:
        server = MediaServer(
            kind=kind, name=name, base_url=base_url, token=crypto.encrypt(token), server_uid=server_uid, version=version
        )
        db.add(server)
        db.flush()
        events.log(db, "plex_server", "server_connected", server.id, name=name, url=base_url)
        return server
    existing.name = name
    existing.base_url = base_url
    existing.token = crypto.encrypt(token)
    existing.version = version
    db.flush()
    events.log(db, "plex_server", "server_updated", existing.id, name=name, url=base_url)
    return existing


def refresh_libraries(db: Session, server: MediaServer, client: ServerClient) -> list[Library]:
    """Match FrameTxt's library list to the server's TV libraries. New ones start switched off."""
    found = {lib.key: lib for lib in client.tv_libraries()}
    existing = {lib.remote_key: lib for lib in db.scalars(select(Library).where(Library.server_id == server.id))}
    for key, lib in existing.items():
        if key not in found:
            events.log(db, "library", "library_removed_in_plex", lib.id, title=lib.title)
            db.delete(lib)
    for key, info in found.items():
        lib = existing.get(key)
        if lib is None:
            db.add(Library(server_id=server.id, remote_key=key, title=info.title, enabled=False))
        else:
            lib.title = info.title
    db.flush()
    return list(db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title)))
