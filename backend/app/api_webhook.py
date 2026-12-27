"""New-episode webhooks: the media server calls FrameTxt when something is added to a library, and
FrameTxt syncs so new episodes of shows that have cards are laid out within a minute or so.

- Plex (Plex Pass) sends `multipart/form-data` with a `payload` field holding JSON (and sometimes a
  `thumb` image), to `/api/plex/webhook`.
- Jellyfin needs its Webhook plugin: a Generic destination with "Send All Properties" sends flat JSON
  (`NotificationType: ItemAdded`, …), to `/api/servers/webhook`.
- Emby's built-in webhooks send JSON (or a form with a JSON part) with `Event: library.new`.
- Tofa's notifications ("Any URL") send JSON with `event: episode.imported`, `data` and `server`, and an
  `x-tofa-event` header.

Either address takes either kind; a call from a kind of server FrameTxt isn't connected to is noted
and ignored. Webhooks carry no login, so the address has a secret code in it; Settings shows the full
address to paste into the server, and can make a new code. Setting keys keep their old `webhook.*` names.
"""

from __future__ import annotations

import email.parser
import email.policy
import json
import logging
import secrets
import threading
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import addresses, events, servers, settings_store, sync
from .api import iso
from .body import whole_body
from .db import get_db, session_scope, write_alone
from .models import Library, utcnow
from .servers import emby as emby_server
from .servers import finish
from .servers import jellyfin as jellyfin_server
from .servers import plex as plex_server
from .servers import tofa as tofa_server
from .servers.base import WebhookEvent

log = logging.getLogger("frametxt.webhook")
router = APIRouter(prefix="/api", max_body_size=10 * 1024 * 1024)  # JSON, and sometimes a small poster from Plex

# Plex often sends library.new before it has fetched the episode's title, and one season can
# arrive as many calls in a row: wait a little, then sync once.
SYNC_DELAY_SECONDS = 20.0
_timer_lock = threading.Lock()
_timer: threading.Timer | None = None


# Where each kind of server sends its calls. Plex keeps its old address so webhooks set up before Jellyfin
# support keep working; both addresses take either kind.
WEBHOOK_PATHS = {
    "plex": "/api/plex/webhook", "jellyfin": "/api/servers/webhook", "emby": "/api/servers/webhook", "tofa": "/api/servers/webhook",
}

def _code(db: Session) -> str:
    """Made the first time Settings shows it."""
    code = settings_store.get(db, settings_store.WEBHOOK_CODE_KEY)
    if not code:
        code = secrets.token_urlsafe(18)
        settings_store.put(db, settings_store.WEBHOOK_CODE_KEY, code, secret=True)
    return code


def _last(db: Session) -> dict[str, Any] | None:
    raw = settings_store.get(db, settings_store.WEBHOOK_LAST_KEY)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _state(db: Session) -> dict[str, Any]:
    server = servers.current_server(db)
    kind = server.kind if server else "plex"
    return {
        "kind": kind,
        "label": servers.label(kind),
        "path": WEBHOOK_PATHS.get(kind, WEBHOOK_PATHS["jellyfin"]),
        "on": settings_store.get(db, settings_store.WEBHOOK_ON_KEY, "0") == "1",
        "code": _code(db),
        "base_url": addresses.shown(settings_store.get(db, settings_store.WEBHOOK_BASE_KEY) or "") or None,
        "last": _last(db),
        "auto_layout": sync.auto_layout_on(db),
        **_arrival(db, server),
    }


def _arrival(db: Session, server) -> dict[str, Any]:
    """"When a new episode arrives": off (no card), review (a card waits in Review) or send (libraries ticked
    send theirs straight to the server; the rest go to Review)."""
    libs = (
        list(db.scalars(select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)).order_by(Library.title)))
        if server
        else []
    )
    on = sync.auto_layout_on(db)
    mode = "off" if not on else "send" if any(lib.auto_apply for lib in libs) else "review"
    return {"mode": mode, "libraries": [{"id": lib.id, "title": lib.title, "send": lib.auto_apply} for lib in libs]}


@router.get("/settings/plex-webhook")
def get_webhook(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _state(db)


class WebhookBody(BaseModel):
    on: bool | None = None
    base_url: str | None = Field(default=None, max_length=300)  # "" clears it
    auto_layout: bool | None = None
    mode: Literal["off", "review", "send"] | None = None
    send_libraries: list[int] | None = None  # with mode "send": the libraries that send without review


@router.put("/settings/plex-webhook")
def put_webhook(body: WebhookBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)
    if body.on is not None:
        settings_store.put(db, settings_store.WEBHOOK_ON_KEY, "1" if body.on else "0")
    if body.base_url is not None:
        url = body.base_url.strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = f"http://{url}"
        try:
            url = addresses.kept(url, settings_store.get(db, settings_store.WEBHOOK_BASE_KEY))
        except addresses.BadAddress as exc:
            raise HTTPException(422, str(exc)) from exc
        settings_store.put(db, settings_store.WEBHOOK_BASE_KEY, url or None)
    if body.auto_layout is not None:
        settings_store.put(db, settings_store.AUTO_LAYOUT_KEY, "1" if body.auto_layout else "0")
    if body.mode is not None or body.send_libraries is not None:
        _set_arrival(db, body.mode, body.send_libraries)
    return _state(db)


def _set_arrival(db: Session, mode: str | None, send: list[int] | None) -> None:
    server = servers.current_server(db)
    libs = list(db.scalars(select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)))) if server else []
    if mode is not None:
        # "Do nothing" keeps which libraries send, for when it's turned back on.
        settings_store.put(db, settings_store.AUTO_LAYOUT_KEY, "0" if mode == "off" else "1")
    if mode == "review":
        for lib in libs:
            lib.auto_apply = False
    elif mode == "send" or send is not None:
        if send is None:
            send = [lib.id for lib in libs if lib.auto_apply] or [lib.id for lib in libs]  # none picked yet: all of them
        if not send:
            raise HTTPException(422, "Pick at least one library, or choose Lay out and wait for review.")
        for lib in libs:
            lib.auto_apply = lib.id in send
    events.log(db, "settings", "new_episode_mode", None, mode=_arrival(db, server)["mode"], send=[lib.title for lib in libs if lib.auto_apply])


@router.post("/settings/plex-webhook/new-code")
def new_code(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings_store.put(db, settings_store.WEBHOOK_CODE_KEY, secrets.token_urlsafe(18), secret=True)
    events.log(db, "settings", "webhook_code_changed", None)
    return _state(db)


def _payload(body: bytes, content_type: str) -> dict[str, Any]:
    """The JSON sent: the `payload` part of a multipart form (Plex), the JSON part of Emby's form (its
    "multipart/form-data" choice), or a plain JSON body (Jellyfin, Emby)."""
    if content_type.startswith("multipart/"):
        head = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
        parts = list(msg.iter_parts())
        named = [p for p in parts if p.get_param("name", header="content-disposition") in ("payload", "data")]
        as_json = [p for p in parts if p.get_content_type() == "application/json"]
        for part in named or as_json:
            raw = part.get_payload(decode=True) or b""
            return json.loads(raw.decode("utf-8", "replace"))
        raise ValueError("no payload part")
    return json.loads(body.decode("utf-8", "replace") or "{}")


def _parse(data: Any, headers: dict[str, str] | None = None) -> WebhookEvent:
    """Which kind of server sent this, by its shape: Jellyfin's plugin sends `NotificationType`, Emby sends
    `Event`, Tofa an `x-tofa-event` header and a `server` block (Plex's has lower-case `event` too)."""
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    if tofa_server.is_webhook(data, headers):
        return tofa_server.parse_webhook(data)
    if "NotificationType" in data:
        return jellyfin_server.parse_webhook(data)
    if "Event" in data:
        return emby_server.parse_webhook(data)
    return plex_server.parse_webhook(data)


def _sync_soon(reason: str) -> None:
    global _timer
    with _timer_lock:
        if _timer is not None and _timer.is_alive():
            return  # one sync is already on its way
        if SYNC_DELAY_SECONDS <= 0:
            _timer = None
            sync.start_sync(reason, again_if_running=True)
            return
        _timer = threading.Timer(SYNC_DELAY_SECONDS, lambda: sync.start_sync(reason, again_if_running=True))
        _timer.daemon = True
        _timer.start()


def _right_code(code: str = Query(default="")) -> None:
    """Comes first in both routes, so a caller without the code is turned away before its body is read."""
    with session_scope() as db:
        right = settings_store.get(db, settings_store.WEBHOOK_CODE_KEY)
        # Bytes, not text: compare_digest raises TypeError on non-ASCII text (a 500 instead of a 403).
        if not right or not secrets.compare_digest(code.encode("utf-8", "replace"), right.encode("utf-8", "replace")):
            raise HTTPException(403, "Wrong webhook code")


def _receive(request: Request, body: bytes) -> dict[str, Any]:
    """Always answers quickly; the sync runs in the background."""
    try:
        hook = _parse(_payload(body, request.headers.get("content-type", "")), dict(request.headers))
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, f"Couldn't read what the server sent ({exc})") from exc

    with session_scope() as db:
        write_alone(db)  # calls come several at once, and Make main can be changing which server is the main one
        on = settings_store.get(db, settings_store.WEBHOOK_ON_KEY, "0") == "1"
        server = servers.current_server(db)
        connected, uid = (server.kind, server.server_uid) if server else (None, None)
        if not on:
            action = "off"
        elif hook.kind != connected:
            action = "other_server"  # e.g. Plex still calling after switching to Jellyfin
        else:
            action = "sync" if hook.added else "ignored"
        last = {"at": iso(utcnow()), "kind": hook.kind, "event": hook.event, "about": hook.about, "action": action}
        settings_store.put(db, settings_store.WEBHOOK_LAST_KEY, json.dumps(last))
        if on and hook.kind == connected and hook.server_uid in (None, uid):
            finish.done(db, "webhook")
        if action == "sync":
            events.log(db, "job", "plex_webhook", None, event=hook.event, about=hook.about, server=hook.kind)
    if action == "sync":
        _sync_soon(f"{servers.label(hook.kind)} webhook")
    return {"ok": True, "action": action}


@router.post("/plex/webhook", dependencies=[Depends(_right_code)])
def plex_webhook(request: Request, body: bytes = Depends(whole_body)) -> dict[str, Any]:
    """Plex's address (kept from before Jellyfin support); takes a Jellyfin call too."""
    return _receive(request, body)


@router.post("/servers/webhook", dependencies=[Depends(_right_code)])
def server_webhook(request: Request, body: bytes = Depends(whole_body)) -> dict[str, Any]:
    """Jellyfin, Emby and Tofa's address; takes a Plex call too."""
    return _receive(request, body)
