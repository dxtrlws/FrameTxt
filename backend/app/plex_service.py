"""The connected Plex server: saving it, building a client, refreshing its TV libraries."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crypto, events, settings_store
from .config import get_settings
from .models import Library, PlexServer
from .plex.client import PlexClient


def current_server(db: Session) -> PlexServer | None:
    return db.scalars(select(PlexServer).order_by(PlexServer.id)).first()


def client_for(db: Session, server: PlexServer, timeout: float | None = None) -> PlexClient:
    return PlexClient(
        server.base_url,
        crypto.decrypt(server.token),
        settings_store.client_identifier(db),
        timeout=timeout or get_settings().plex_timeout,
    )


def save_server(
    db: Session, *, name: str, base_url: str, token: str, machine_id: str, version: str | None
) -> PlexServer:
    """FrameTxt works with one Plex server. Connecting the same server again updates its
    address and token; connecting a different one replaces the old one and its data."""
    existing = current_server(db)
    if existing is not None and existing.machine_id != machine_id:
        events.log(db, "plex_server", "server_replaced", existing.id, old=existing.name, new=name)
        db.delete(existing)
        db.flush()
        existing = None
    if existing is None:
        server = PlexServer(name=name, base_url=base_url, token=crypto.encrypt(token), machine_id=machine_id, version=version)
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


def refresh_libraries(db: Session, server: PlexServer, client: PlexClient) -> list[Library]:
    """Match FrameTxt's library list to Plex's TV libraries. New ones start switched off."""
    sections = {s.key: s for s in client.tv_sections()}
    existing = {lib.plex_key: lib for lib in db.scalars(select(Library).where(Library.server_id == server.id))}
    for key, lib in existing.items():
        if key not in sections:
            events.log(db, "library", "library_removed_in_plex", lib.id, title=lib.title)
            db.delete(lib)
    for key, sec in sections.items():
        lib = existing.get(key)
        if lib is None:
            db.add(Library(server_id=server.id, plex_key=key, title=sec.title, enabled=False))
        else:
            lib.title = sec.title
    db.flush()
    return list(db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title)))
