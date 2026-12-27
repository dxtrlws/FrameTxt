"""Changing a server that's already connected (Settings → Media servers → Edit), without going through setup again.

`PUT /api/servers/{id}` changes what it's called and its libraries. `PUT …/connection` can change those too, and its
address and how FrameTxt signs in: it asks for the FrameTxt password, as whoever changes the address decides where cards
come from and go to. `POST …/test` tries an address and sign-in without saving anything.

`POST …/main` makes another server the main one (servers/swap.py), once the owner agreed to what `…/main/preview` says
happens. It asks for the password too.

It has to stay the same server (`server_uid`), which is asked before any key or password is sent there. The saved key
only goes to the address it was saved for, so a new address needs a new sign-in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import addresses, crypto, events, servers, settings_store, sync, worker
from .api_auth import WithPassword, confirm_password
from .api_servers import server_out
from .config import get_settings
from .db import get_db, write_alone, write_alone_afresh
from .models import Card, Library, MediaServer
from .plex.account import PlexAccount
from .plex.client import PlexClient
from .servers import contents, emby, finish, jellyfin, links, pairs, swap, tofa
from .servers.plex import PlexServerClient

router = APIRouter(prefix="/api/servers")

METHODS = {"plex": ("plex", "key"), "jellyfin": ("quick", "password", "key"), "emby": ("password", "key"), "tofa": ("key",)}


class SignInWith(BaseModel):
    """How to sign in: the ways setup has for each kind of server."""

    method: Literal["key", "password", "quick", "plex"]
    key: str = Field(default="", max_length=200)  # an API key, or a Plex token
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=500)
    secret: str = Field(default="", max_length=200)  # Quick Connect's


class LibraryChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    enabled: bool | None = None
    spoiler_safe: bool | None = None  # the main server's
    source_id: int | None = None  # another server's: the main library it gets cards from, or null for any of them


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=200)  # empty: what the server calls itself
    libraries: list[LibraryChoice] = []
    replace: int | None = None  # how many cards there the owner agreed to replace
    checked: bool = False  # another server's mapping looks right as it is saved now
    media_path: str | None = Field(default=None, max_length=500)  # the main server's; empty takes it away


class Connection(BaseModel):
    base_url: str | None = Field(default=None, min_length=4, max_length=500)  # as the page was given it, or a new one
    sign_in: SignInWith | None = None


class EditConnection(Edit, Connection, WithPassword):
    pass


@dataclass(frozen=True)
class Saved:
    """The server as it was before it was asked anything."""

    id: int
    kind: str
    uid: str | None
    base_url: str
    token: str  # encrypted
    client_id: str
    plex_account: str | None


def _read(db: Session, server_id: int) -> Saved:
    server = _find(db, server_id)
    plex = server.kind == "plex"
    saved = Saved(
        server.id, server.kind, server.server_uid, server.base_url, server.token,
        settings_store.plex_client_identifier(db) if plex else settings_store.client_identifier(db),
        settings_store.get(db, settings_store.ACCOUNT_TOKEN_KEY) if plex else None,
    )
    db.commit()  # don't hold the database while servers answer
    return saved


def _find(db: Session, server_id: int) -> MediaServer:
    server = db.get(MediaServer, server_id)
    if server is None:
        raise HTTPException(404, "That server isn't connected any more")
    return server


def _where(saved: Saved, typed: str | None) -> tuple[str, bool]:
    """(the address, whether it's another one than the saved one)."""
    if typed is None:
        return saved.base_url, False
    base = typed.strip().rstrip("/")
    if not re.match(r"^https?://", base):
        base = "http://" + base
    try:
        base = addresses.kept(base, saved.base_url)
    except addresses.BadAddress as exc:
        raise HTTPException(422, str(exc)) from exc
    return base, base.rstrip("/") != saved.base_url.rstrip("/")


def _identity(saved: Saved, base: str) -> tuple[str, str | None]:
    """(id, version) of what's at the address, asked without signing in."""
    timeout = get_settings().plex_timeout
    if saved.kind == "plex":
        ident = PlexClient(base, "", saved.client_id, timeout=timeout).identity()
        return ident.machine_id, ident.version
    if saved.kind == "tofa":
        info = tofa.public_info(base, timeout)
    else:
        info = (jellyfin if saved.kind == "jellyfin" else emby).public_info(base, saved.client_id, timeout)
    return str(info["Id"]), info.get("Version")


def _client(saved: Saved, base: str, token: str) -> Any:
    timeout = get_settings().plex_timeout
    if saved.kind == "plex":
        return PlexServerClient(PlexClient(base, token, saved.client_id, timeout=timeout))
    if saved.kind == "tofa":
        return tofa.TofaClient(base, token, timeout=timeout)
    return (jellyfin.JellyfinClient if saved.kind == "jellyfin" else emby.EmbyClient)(base, token, saved.client_id, timeout=timeout)


def _plex_token(saved: Saved, base: str, moved: bool) -> str:
    """This server's token from the Plex account someone signed in with. It's a saved key too: it only goes to the saved
    address, and where Plex says the server is."""
    if not saved.plex_account:
        raise HTTPException(409, "Sign in with Plex first")
    here = next((s for s in PlexAccount(saved.client_id, timeout=get_settings().plex_timeout).servers(saved.plex_account)
                 if s.machine_id == saved.uid), None)
    if here is None:
        raise HTTPException(409, "This server isn't on the Plex account you signed in with")
    if moved and base.rstrip("/") not in {c.uri.rstrip("/") for c in here.connections}:
        raise HTTPException(422, "Plex doesn't list that address for this server. Use a Plex token for it instead.")
    return here.access_token or saved.plex_account


def _reach(saved: Saved, body: Connection, *, keep: bool) -> tuple[str, str | None, dict[str, Any]]:
    """Asks the server: (address, the token to save, what to tell the page). With `keep`, signs in for good; without it
    the sign-in FrameTxt is using goes on working whatever happens. Never writes."""
    base, moved = _where(saved, body.base_url)
    how = body.sign_in
    if how is None and moved:
        raise HTTPException(422, "Sign in again for a new address: the saved key only goes to the address it was saved for.")
    if how is not None and how.method not in METHODS[saved.kind]:
        raise HTTPException(422, f"{servers.label(saved.kind)} doesn't have that way to sign in")
    uid, version = _identity(saved, base)
    if saved.uid and uid != saved.uid:
        raise HTTPException(409, "That's a different server. Add it with Add a server instead.")
    said: dict[str, Any] = {"version": version, "approved": True}
    timeout = get_settings().plex_timeout

    if how is None:
        token = crypto.decrypt(saved.token)
    elif how.method == "key":
        token = how.key.strip()
        if not token:
            raise HTTPException(422, "Fill in the key")
    elif how.method == "plex":
        token = _plex_token(saved, base, moved)
    elif how.method == "password":
        product = servers.label(saved.kind)
        jellyfin.try_password(base, saved.client_id, how.username, how.password, timeout, product)
        if not keep:
            return base, None, said
        token = jellyfin.sign_in_with_password(base, saved.client_id, how.username, how.password, timeout, product).token
    else:
        said["approved"] = jellyfin.quick_connect_approved(base, saved.client_id, how.secret, timeout)
        if not keep:
            return base, None, said
        signed = jellyfin.quick_connect_finish(base, saved.client_id, how.secret, timeout) if said["approved"] else None
        if signed is None:
            raise HTTPException(409, "That code isn't approved in Jellyfin yet")
        token = signed.token
    _client(saved, base, token).tv_libraries()  # only an administrator can
    return base, token, said


@router.post("/{server_id:int}/test")
def test_connection(server_id: int, body: Connection, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Whether FrameTxt could use the server like this. `approved` is False while a Quick Connect code waits for it."""
    return _reach(_read(db, server_id), body, keep=False)[2]


def _apply(db: Session, server: MediaServer, body: Edit) -> None:
    if body.name is not None:
        servers.call_it(server, body.name)
    if server.role != "main":
        if body.media_path is not None:
            raise HTTPException(422, "Only the main server has a media folder")
        changed = _map_libraries(db, server, body)
        lost = servers.mapping_checked(db, server) if changed or body.checked else []
        if lost and body.checked:
            raise HTTPException(409, f"Choose where {' and '.join(lost)} {'gets' if len(lost) == 1 else 'get'} cards from first")
        if changed:
            _send_replacements(db, server, body, changed)
        finish.mappings(db)
        return
    if any("source_id" in lib.model_fields_set for lib in body.libraries):
        raise HTTPException(422, "The main server's libraries don't get cards from another library")
    if body.media_path is not None:
        servers.set_media_path(db, body.media_path)
    try:
        servers.choose_libraries(db, server, {lib.id: lib.model_dump(exclude={"id"}, exclude_none=True) for lib in body.libraries})
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


def _map_libraries(db: Session, server: MediaServer, body: Edit) -> set[str]:
    """Which libraries on another server get cards, and whose. Returns the ones that changed, by their ids there."""
    changed: set[str] = set()
    for choice in body.libraries:
        lib = db.get(Library, choice.id)
        if lib is None or lib.server_id != server.id:
            raise HTTPException(404, f"Library {choice.id} not found")
        before = (lib.enabled, lib.source_id, lib.source_lost)
        if choice.spoiler_safe is not None:
            raise HTTPException(422, "Spoiler-safe is chosen for the main server's libraries")
        if choice.enabled is not None:
            lib.enabled = choice.enabled
        if "source_id" in choice.model_fields_set:
            try:
                lib.source_id, lib.source_lost = servers.main_library(db, choice.source_id), False
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
        if (lib.enabled, lib.source_id, lib.source_lost) != before:
            changed.add(lib.remote_key)
            events.log(
                db, "library", "library_mapping_changed", lib.id, title=lib.title, server=server.name, enabled=lib.enabled,
                source=source.title if (source := db.get(Library, lib.source_id) if lib.source_id else None) else None,
            )
    return changed


def _send_replacements(db: Session, server: MediaServer, body: Edit, changed: set[str]) -> None:
    """Cards there that others take the place of are sent, once the owner agreed to that many."""
    replaced = links.replace_changed(db, server, changed)
    links.settle_off(db, server.id)
    if replaced and body.replace != len(replaced):
        n = len(replaced)
        raise HTTPException(409, {"message": f"This replaces {n} {'card' if n == 1 else 'cards'} on {server.name}.", "replaces": n})
    if replaced:
        episodes = {link.episode_id for link in replaced}
        worker.enqueue_server_send(db, list(db.scalars(select(Card).where(Card.episode_id.in_(episodes)))), server.id)


@router.put("/{server_id:int}")
def edit_server(server_id: int, body: Edit, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)
    server = _find(db, server_id)
    _apply(db, server, body)
    db.commit()
    if body.media_path is not None:
        finish.look_for_videos(db)
    return {"server": server_out(db, server)}


@router.put("/{server_id:int}/connection")
def edit_connection(server_id: int, body: EditConnection, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    confirm_password(request, db, body.password)
    # Signing in ends the sign-in FrameTxt is using, so whatever refuses the rest has to come first
    write_alone_afresh(db)
    _apply(db, _find(db, server_id), body)
    db.rollback()
    saved = _read(db, server_id)
    base, token, said = _reach(saved, body, keep=True)
    write_alone_afresh(db)
    server = _find(db, server_id)
    if (server.base_url, server.token) != (saved.base_url, saved.token):
        raise HTTPException(409, f"{server.name} was changed meanwhile. Look at it again before saving.")
    assert token is not None
    server.base_url, server.version = base, said["version"] or server.version
    if body.sign_in is not None:
        server.token = crypto.encrypt(token)
    _apply(db, server, body)
    events.log(db, "plex_server", "server_updated", server.id, name=server.name, url=addresses.shown(base))
    db.commit()
    if body.media_path is not None:
        finish.look_for_videos(db)
    return {"server": server_out(db, server)}


# -- Make main ------------------------------------------------------------------------------


class Agreed(BaseModel):
    """What the owner was told happens, and to which server."""

    added_at: datetime  # a server's id can be another one's once it's removed
    kept: int
    there: int
    to_send: int
    deleted: int
    left: int

    @classmethod
    def to(cls, server: MediaServer, plan: swap.Plan) -> Agreed:
        return cls(added_at=server.created_at, **{k: getattr(plan, k) for k in cls.model_fields if k != "added_at"})


class MakeMain(WithPassword):
    agreed: Agreed


def _new_main(db: Session, server_id: int) -> MediaServer:
    server = _find(db, server_id)
    if server.role == "main":
        raise HTTPException(409, f"{server.name} is your main server already")
    if server.held:
        raise HTTPException(409, f"Check {server.name}'s library mapping first")
    return server


def _same(server: MediaServer) -> tuple:
    return server.server_uid, server.base_url, server.token, server.created_at


def _plan(db: Session, server_id: int) -> tuple[MediaServer, contents.Catalog, swap.Plan]:
    """Reads everything on the server that's to be the main one, with nothing held open meanwhile, and works out what would
    happen. Leaves the database to this session alone, with only the server's libraries, and what they
    share with the main one's, brought up to date."""
    server = _new_main(db, server_id)
    asked, client = _same(server), servers.client_for(db, server)
    with swap.quiet(db):
        db.commit()
    catalog = contents.read_catalog(client)
    write_alone_afresh(db)
    server = _new_main(db, server_id)
    if _same(server) != asked:
        raise HTTPException(409, f"{server.name} was changed meanwhile. Look at it again first.")
    servers.keep_libraries(db, server, catalog.libraries, {key: len(shows) for key, shows in catalog.shows.items()})
    pairs.keep(db, server.id, pairs.find(db, catalog.libraries, catalog.shows, server.id))
    return server, catalog, swap.plan(db, server, catalog)


def _plan_out(server: MediaServer, plan: swap.Plan) -> dict[str, Any]:
    return {**plan.out(), "added_at": server.created_at.isoformat()}


@router.post("/{server_id:int}/main/preview")
def preview_main(server_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """What making this server the main one would do. Changes nothing."""
    try:
        server, _catalog, plan = _plan(db, server_id)
        out = _plan_out(server, plan)
    except swap.Busy as exc:
        raise HTTPException(409, str(exc)) from exc
    db.rollback()
    return out


@router.post("/{server_id:int}/main")
def make_main(server_id: int, body: MakeMain, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Make this the main server, and the main one another server. 409 with `plan` when it isn't what was agreed to any more."""
    confirm_password(request, db, body.password)
    try:
        server, catalog, plan = _plan(db, server_id)
        with swap.quiet(db):
            if server.created_at != body.agreed.added_at:
                raise HTTPException(409, "That isn't the server you looked at any more. Close this and look again.")
            if Agreed.to(server, plan) != body.agreed:
                raise HTTPException(409, {"message": "This changed since you looked. Check the numbers again.", "plan": _plan_out(server, plan)})
            swap.make(db, server, catalog, plan)
            db.commit()
    except swap.Busy as exc:
        raise HTTPException(409, str(exc)) from exc
    finish.look_for_videos(db)
    sync.start_sync("main server changed", again_if_running=True)
    return {"server": server_out(db, _find(db, server_id)), "plan": plan.out()}
