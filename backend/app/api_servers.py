"""Connecting a media server other than Plex (Plex keeps its own routes in api.py).

Jellyfin (step 1b of docs/MediaServers-Plan.md): check the address, then sign in with an admin's
password, Quick Connect, or an API key. FrameTxt keeps only the token Jellyfin gives back; a password
is sent to Jellyfin once and never stored or logged.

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
from .servers import jellyfin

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


def _connect(db: Session, *, base_url: str, token: str, replace: bool) -> dict[str, Any]:
    client = jellyfin.JellyfinClient(base_url, token, settings_store.client_identifier(db), timeout=_timeout())
    ident = client.identity()  # proves the token works
    name = client.server_name()
    client.tv_libraries()  # admin only in Jellyfin: refuses (403) before anything is saved
    catalog = servers.catalog_for_switch(db, "jellyfin", ident.server_uid, client)
    _guard(db, "jellyfin", ident.server_uid, replace, catalog)
    server = servers.save_server(
        db, kind="jellyfin", name=name, base_url=base_url, token=token, server_uid=ident.server_uid, version=ident.version,
        catalog=catalog,
    )
    libs = servers.refresh_libraries(db, server, client)
    log.info("Connected to Jellyfin %s at %s (%d TV libraries)", name, base_url, len(libs))
    return {
        "server": {"kind": server.kind, "label": "Jellyfin", "name": server.name, "base_url": server.base_url, "version": server.version},
        "libraries": [_lib_out(db, lib) for lib in libs],
        "switched": server.switched,
    }


class JellyfinAddress(BaseModel):
    base_url: str = Field(min_length=4, max_length=500)


class JellyfinPassword(JellyfinAddress):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(default="", max_length=500)
    replace: bool = False


class JellyfinApiKey(JellyfinAddress):
    api_key: str = Field(min_length=8, max_length=200)
    replace: bool = False


class JellyfinQuickConnect(JellyfinAddress):
    secret: str = Field(min_length=1, max_length=200)
    replace: bool = False


@router.post("/jellyfin/check")
def jellyfin_check(body: JellyfinAddress, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Is there a Jellyfin server at this address? Its name and version, whether Quick Connect is on,
    and what connecting it would replace. Needs no sign-in."""
    base = _base_url(body.base_url)
    cid = settings_store.client_identifier(db)
    info = jellyfin.public_info(base, cid, timeout=_timeout())
    return {
        "base_url": base,
        "name": info.get("ServerName") or "Jellyfin",
        "version": info.get("Version"),
        "quick_connect": jellyfin.quick_connect_enabled(base, cid, timeout=_timeout()),
        "replacing": servers.replacing(db, "jellyfin", str(info["Id"])),
    }


@router.post("/jellyfin/password")
def jellyfin_password(body: JellyfinPassword, db: Session = Depends(get_db)) -> dict[str, Any]:
    base = _base_url(body.base_url)
    cid = settings_store.client_identifier(db)
    _guard(db, "jellyfin", str(jellyfin.public_info(base, cid, timeout=_timeout())["Id"]), body.replace)
    signed = jellyfin.sign_in_with_password(base, cid, body.username, body.password, timeout=_timeout())
    return _connect(db, base_url=base, token=signed.token, replace=body.replace)


@router.post("/jellyfin/api-key")
def jellyfin_api_key(body: JellyfinApiKey, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _connect(db, base_url=_base_url(body.base_url), token=body.api_key.strip(), replace=body.replace)


@router.post("/jellyfin/quick-connect")
def jellyfin_quick_connect(body: JellyfinAddress, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Start Quick Connect: show `code`, then call .../quick-connect/finish with `secret` until it says authorized."""
    return jellyfin.quick_connect_start(_base_url(body.base_url), settings_store.client_identifier(db), timeout=_timeout())


@router.post("/jellyfin/quick-connect/finish")
def jellyfin_quick_connect_finish(body: JellyfinQuickConnect, db: Session = Depends(get_db)) -> dict[str, Any]:
    base = _base_url(body.base_url)
    signed = jellyfin.quick_connect_finish(base, settings_store.client_identifier(db), body.secret, timeout=_timeout())
    if signed is None:
        return {"authorized": False}
    return {"authorized": True, **_connect(db, base_url=base, token=signed.token, replace=body.replace)}
