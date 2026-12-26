"""The connected media server: which one it is, a client for it, and its TV libraries.

FrameTxt reads its library from one main server; other servers can get its cards too (links.py).
Code outside this package talks to it through `client_for(...)`, which returns a `ServerClient`
for the server's kind, and never calls a server's API itself.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import addresses, crypto, events, settings_store
from ..config import get_settings
from ..models import Card, Episode, Library, MediaServer, Show
from . import switch
from .base import KINDS, Capabilities, LibraryInfo, ServerClient, ServerError, label

__all__ = [
    "KINDS",
    "Capabilities",
    "ServerClient",
    "ServerError",
    "call_it",
    "can_add",
    "capabilities_of",
    "catalog_for_switch",
    "choose_libraries",
    "client_for",
    "current_server",
    "extra_servers",
    "find_extra",
    "hold_sending",
    "is_switch",
    "keep_libraries",
    "label",
    "main_library",
    "mapping_checked",
    "media_path",
    "refresh_libraries",
    "replacing",
    "save_extra_server",
    "save_server",
    "set_media_path",
    "switch",
]


def current_server(db: Session) -> MediaServer | None:
    """The main server: its libraries make up the Library, and cards go to it first."""
    return db.scalars(select(MediaServer).where(MediaServer.role == "main").order_by(MediaServer.id)).first()


def media_path(db: Session) -> str | None:
    """Where the main server has the folder that's mounted at /media here. Kept as a setting until there is one."""
    main = current_server(db)
    return main.media_path if main is not None else settings_store.get(db, settings_store.MEDIA_PREFIX_KEY)


def set_media_path(db: Session, path: str | None) -> None:
    path, main = (path or "").strip() or None, current_server(db)
    if main is None:
        settings_store.put(db, settings_store.MEDIA_PREFIX_KEY, path)
        return
    main.media_path = path
    db.flush()


def extra_servers(db: Session) -> list[MediaServer]:
    """The other servers that get every card too (step 4 of docs/MediaServers-Plan.md)."""
    return list(db.scalars(select(MediaServer).where(MediaServer.role == "extra").order_by(MediaServer.id)))


def find_extra(db: Session, kind: str, server_uid: str) -> MediaServer | None:
    return db.scalars(
        select(MediaServer).where(MediaServer.role == "extra", MediaServer.kind == kind, MediaServer.server_uid == server_uid)
    ).first()


def save_extra_server(
    db: Session, *, kind: str, name: str, base_url: str, token: str, server_uid: str, version: str | None
) -> MediaServer:
    """Add a server that gets every card too."""
    can_add(db, kind, server_uid)
    server = MediaServer(kind=kind, role="extra", name=name, base_url=base_url, token=crypto.encrypt(token), server_uid=server_uid, version=version)
    db.add(server)
    db.flush()
    events.log(db, "plex_server", "server_added", server.id, name=name, kind=kind, url=addresses.shown(base_url))
    return server


def can_add(db: Session, kind: str, server_uid: str) -> None:
    """Refuses a server that's connected already: its address and sign-in are changed with Edit, which asks for the
    FrameTxt password."""
    main = current_server(db)
    if main is None:
        raise ServerError("Connect your main media server first", kind="not_configured")
    if main.kind == kind and main.server_uid == server_uid:
        raise ServerError(f"That's your main server ({main.name}); it already gets every card", kind="conflict")
    there = find_extra(db, kind, server_uid)
    if there is not None:
        raise ServerError(f"{there.name} is connected already. Press Edit next to it to change it.", kind="conflict")


def call_it(server: MediaServer, name: str) -> None:
    """The owner's name for a server. An empty one goes back to what it calls itself."""
    own = server.own_name or server.name
    name = name.strip()
    server.name, server.own_name = (name, own) if name and name != own else (own, None)


def _calls_itself(server: MediaServer, name: str) -> None:
    """What the server just said it's called: the owner's own name for it stays."""
    if server.own_name is None:
        server.name = name
    else:
        server.own_name = name


def client_for(db: Session, server: MediaServer, timeout: float | None = None) -> ServerClient:
    timeout = timeout or get_settings().plex_timeout
    if server.kind == "plex":
        from ..plex.client import PlexClient
        from .plex import PlexServerClient

        return PlexServerClient(
            PlexClient(server.base_url, crypto.decrypt(server.token), settings_store.plex_client_identifier(db), timeout=timeout)
        )
    if server.kind == "jellyfin":
        from .jellyfin import JellyfinClient

        return JellyfinClient(server.base_url, crypto.decrypt(server.token), settings_store.client_identifier(db), timeout=timeout)
    if server.kind == "emby":
        from .emby import EmbyClient

        return EmbyClient(server.base_url, crypto.decrypt(server.token), settings_store.client_identifier(db), timeout=timeout)
    if server.kind == "tofa":
        from .tofa import TofaClient

        return TofaClient(server.base_url, crypto.decrypt(server.token), timeout=timeout)
    raise ServerError(f"FrameTxt can't talk to {label(server.kind)} servers yet", kind="unsupported")


def capabilities_of(kind: str) -> Capabilities:
    """What a kind of server can do, without connecting to one."""
    if kind == "jellyfin":
        from .jellyfin import JellyfinClient

        return JellyfinClient.capabilities
    if kind == "emby":
        from .emby import EmbyClient

        return EmbyClient.capabilities
    if kind == "tofa":
        from .tofa import TofaClient

        return TofaClient.capabilities
    from .plex import PlexServerClient

    return PlexServerClient.capabilities


def _not_extra(db: Session, kind: str, server_uid: str) -> None:
    extra = find_extra(db, kind, server_uid)
    if extra is not None:
        raise ServerError(
            f"{extra.name} already gets every card as another server. Remove it under Settings → Media servers first.",
            kind="conflict",
        )


def is_switch(db: Session, kind: str, server_uid: str) -> MediaServer | None:
    """The connected server, when connecting this one would replace it."""
    existing = current_server(db)
    if existing is None or (existing.kind == kind and existing.server_uid == server_uid):
        return None
    return existing


def catalog_for_switch(db: Session, kind: str, server_uid: str, client: ServerClient) -> switch.Catalog | None:
    """Read the new server in full when switching to it would keep anything (network: no writes before this)."""
    _not_extra(db, kind, server_uid)
    existing = is_switch(db, kind, server_uid)
    if existing is None or not switch.worth_keeping(db, existing):
        return None
    db.commit()  # keep write transactions short: reading a whole server takes a while
    return switch.read_catalog(client)


def replacing(db: Session, kind: str, server_uid: str, catalog: switch.Catalog | None = None) -> dict | None:
    """What connecting this server would replace: None when nothing is connected or it's the same
    server again; otherwise the connected server, how many cards it has, and (with the new server's
    `catalog`) how many of them are kept: `keep`. Without a catalog nothing is known to be kept."""
    existing = is_switch(db, kind, server_uid)
    if existing is None:
        return None
    in_server = (
        select(Card.id).join(Episode, Episode.id == Card.episode_id).join(Show, Show.id == Episode.show_id)
        .join(Library, Library.id == Show.library_id).where(Library.server_id == existing.id)
    )
    cards = db.scalar(select(func.count()).select_from(in_server.subquery())) or 0
    sent = db.scalar(select(func.count()).select_from(in_server.where(Card.status.in_(("applied", "taken_over"))).subquery())) or 0
    out = {"name": existing.name, "kind": existing.kind, "label": label(existing.kind), "cards": cards, "sent": sent}
    if catalog is not None:
        out["keep"] = switch.summary(switch.plan(db, existing, catalog))
    return out


def save_server(
    db: Session,
    *,
    kind: str,
    name: str,
    base_url: str,
    token: str,
    server_uid: str,
    version: str | None,
    catalog: switch.Catalog | None = None,
) -> MediaServer:
    """FrameTxt works with one media server. Connecting the same server again updates its
    address and token; connecting a different one replaces the old one. With the new server's
    `catalog`, the shows found on it keep their cards and title styles (`switch.move`); the rest go.
    What was kept is on `server.switched` (None when nothing was)."""
    _not_extra(db, kind, server_uid)
    existing = current_server(db)
    old, path = None, media_path(db)
    if existing is not None and (existing.kind != kind or existing.server_uid != server_uid):
        old, existing = existing, None
        _lose_sources(db, list(db.scalars(select(Library.id).where(Library.server_id == old.id))))
        if catalog is None:
            events.log(db, "plex_server", "server_replaced", old.id, old=old.name, new=name)
            db.delete(old)
            db.flush()
            old = None
    if existing is None:
        server = MediaServer(
            kind=kind, name=name, base_url=base_url, token=crypto.encrypt(token), server_uid=server_uid, version=version, media_path=path
        )
        settings_store.delete(db, settings_store.MEDIA_PREFIX_KEY)
        db.add(server)
        db.flush()
        server.switched = switch.move(db, old, server, catalog) if old is not None and catalog is not None else None
        events.log(db, "plex_server", "server_connected", server.id, name=name, url=addresses.shown(base_url))
        return server
    _calls_itself(existing, name)
    existing.base_url = base_url
    existing.token = crypto.encrypt(token)
    existing.version = version
    existing.switched = None
    db.flush()
    events.log(db, "plex_server", "server_updated", existing.id, name=existing.name, url=addresses.shown(base_url))
    return existing


def refresh_libraries(db: Session, server: MediaServer, client: ServerClient) -> list[Library]:
    """Match FrameTxt's library list to the server's TV libraries. New ones start switched off."""
    return keep_libraries(db, server, client.tv_libraries())


def keep_libraries(db: Session, server: MediaServer, there: list[LibraryInfo], shows: dict[str, int] | None = None) -> list[Library]:
    """Match FrameTxt's library list to these, just read from the server. A new one on the main server starts off, as
    its shows would fill the Library; one on another server starts on, as every card goes there. `shows`: how many
    shows each has there, by key."""
    found = {lib.key: lib for lib in there}
    existing = {lib.remote_key: lib for lib in db.scalars(select(Library).where(Library.server_id == server.id))}
    for key, lib in existing.items():
        if key not in found:
            events.log(db, "library", "library_removed_in_plex", lib.id, title=lib.title)
            _lose_sources(db, [lib.id])
            db.delete(lib)
    for key, info in found.items():
        lib = existing.get(key)
        if lib is None:
            lib = Library(server_id=server.id, remote_key=key, enabled=server.role != "main")
            db.add(lib)
        lib.title = info.title
        if shows is not None:
            lib.shows_there = shows.get(key, 0)
    db.flush()
    return list(db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title)))


def choose_libraries(db: Session, server: MediaServer, choices: dict[int, dict[str, bool]]) -> None:
    """The main server's libraries: which are included, spoiler-safe and sent without review, by library id.
    LookupError when one isn't on this server."""
    for lib_id, wanted in choices.items():
        lib = db.get(Library, lib_id)
        if lib is None or lib.server_id != server.id:
            raise LookupError(f"Library {lib_id} not found")
        changes = {field: on for field, on in wanted.items() if on != getattr(lib, field)}
        for field, on in changes.items():
            setattr(lib, field, on)
        if changes:
            events.log(db, "library", "library_settings_changed", lib.id, title=lib.title, **changes)
    db.flush()


def main_library(db: Session, library_id: int | None) -> int | None:
    """A library of the main server that another server's is to get cards from. LookupError when it isn't one."""
    main, lib = current_server(db), db.get(Library, library_id) if library_id is not None else None
    if library_id is not None and (lib is None or main is None or lib.server_id != main.id):
        raise LookupError("That library isn't on the main server any more")
    return library_id


def _lose_sources(db: Session, main_libraries: list[int]) -> None:
    """These libraries of the main server are about to go: what's mapped to them waits for the owner to choose again,
    and never falls back to any library by itself."""
    for lib in db.scalars(select(Library).where(Library.source_id.in_(main_libraries))):
        lib.source_id, lib.source_lost = None, True
        if lib.enabled:
            hold_sending(db, lib.server)
    db.flush()


def hold_sending(db: Session, server: MediaServer) -> None:
    """Nothing is sent to this other server until its library mapping is checked."""
    if not server.held:
        server.mapping_check = "needed"
        events.log(db, "plex_server", "server_mapping_needs_check", server.id, name=server.name)


def mapping_checked(db: Session, server: MediaServer) -> list[str]:
    """The owner looked at the mapping: cards can go there again. The ones that waited are for Send in Settings, so the next
    sync sends none by itself. Not while a library that's on has lost its main library: returns those."""
    lost = list(db.scalars(select(Library.title).where(Library.server_id == server.id, Library.enabled.is_(True), Library.source_lost.is_(True))))
    if server.held and not lost:
        server.mapping_check = "done"
        events.log(db, "plex_server", "server_mapping_checked", server.id, name=server.name)
    return lost


def replace_message(gone: dict, new_label: str) -> str:
    """The 409 message when connecting would replace the connected server (the app shows its own dialog)."""
    head = f"FrameTxt is connected to {gone['label']} ({gone['name']}). Connecting {new_label} replaces it."
    keep = gone.get("keep")
    if keep is None:
        return f"{head} Cards for shows found on {new_label} are kept and need sending again; the rest are deleted."
    tail = f" {keep['lost_cards']} cards for shows not found on {new_label} are deleted." if keep["lost_cards"] else ""
    return f"{head} {keep['cards']} cards are kept and need sending again.{tail}"
