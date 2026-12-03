"""Connecting a media server other than Plex (Plex keeps its own routes in api.py).

Jellyfin (step 1b of docs/MediaServers-Plan.md), Emby (step 2) and Tofa (step 3): check the address, then sign
in with an admin's password, Quick Connect (Jellyfin only), or an API key (the only way for Tofa). FrameTxt keeps
only the token the server gives back; a password is sent to the server once and never stored or logged.

FrameTxt works with one server at a time. Connecting a different server than the one connected
replaces it: shows found on the new server keep their cards (servers/switch.py), the rest are deleted.
These routes refuse with 409 and say what would happen (`replacing`, with `keep` once the new server
has been read) unless the request says `replace: true`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import servers, settings_store
from .config import get_settings
from .db import get_db
from .models import Library, Show
from .servers import emby, jellyfin, tofa

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/servers")


def _base_url(raw: str) -> str:
    base = raw.strip().rstrip("/")
    if not re.match(r"^https?://", base):
        base = "http://" + base
    return base


def _timeout() -> float:
    return get_settings().plex_timeout


def _lib_out(db: Session, lib: Library) -> dict[str, Any]:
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


def _connect(db: Session, *, kind: str = "jellyfin", base_url: str, token: str, replace: bool) -> dict[str, Any]:
    client = _kind(kind)[0](base_url, token, settings_store.client_identifier(db), timeout=_timeout())
    ident = client.identity()  # proves the token works
    name = client.server_name()
    client.tv_libraries()  # admin only: refuses (403) before anything is saved
    catalog = servers.catalog_for_switch(db, kind, ident.server_uid, client)
    _guard(db, kind, ident.server_uid, replace, catalog)
    server = servers.save_server(
        db, kind=kind, name=name, base_url=base_url, token=token, server_uid=ident.server_uid, version=ident.version,
        catalog=catalog,
    )
    libs = servers.refresh_libraries(db, server, client)
    log.info("Connected to %s %s at %s (%d TV libraries)", client.label, name, base_url, len(libs))
    return {
        "server": {"kind": server.kind, "label": client.label, "name": server.name, "base_url": server.base_url, "version": server.version},
        "libraries": [_lib_out(db, lib) for lib in libs],
        "switched": server.switched,
    }


class ServerAddress(BaseModel):
    base_url: str = Field(min_length=4, max_length=500)


class ServerPassword(ServerAddress):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(default="", max_length=500)
    replace: bool = False


class ServerApiKey(ServerAddress):
    api_key: str = Field(min_length=8, max_length=200)
    replace: bool = False


class JellyfinQuickConnect(ServerAddress):
    secret: str = Field(min_length=1, max_length=200)
    replace: bool = False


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
    _guard(db, kind, str(public_info(base, cid, timeout=_timeout())["Id"]), body.replace)
    signed = sign_in(base, cid, body.username, body.password, timeout=_timeout())
    return _connect(db, kind=kind, base_url=base, token=signed.token, replace=body.replace)


@router.post("/{kind}/api-key")
def server_api_key(kind: str, body: ServerApiKey, db: Session = Depends(get_db)) -> dict[str, Any]:
    _kind(kind)
    return _connect(db, kind=kind, base_url=_base_url(body.base_url), token=body.api_key.strip(), replace=body.replace)


@router.post("/jellyfin/quick-connect")
def jellyfin_quick_connect(body: ServerAddress, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Start Quick Connect: show `code`, then call .../quick-connect/finish with `secret` until it says authorized."""
    return jellyfin.quick_connect_start(_base_url(body.base_url), settings_store.client_identifier(db), timeout=_timeout())


@router.post("/jellyfin/quick-connect/finish")
def jellyfin_quick_connect_finish(body: JellyfinQuickConnect, db: Session = Depends(get_db)) -> dict[str, Any]:
    base = _base_url(body.base_url)
    signed = jellyfin.quick_connect_finish(base, settings_store.client_identifier(db), body.secret, timeout=_timeout())
    if signed is None:
        return {"authorized": False}
    return {"authorized": True, **_connect(db, base_url=base, token=signed.token, replace=body.replace)}
