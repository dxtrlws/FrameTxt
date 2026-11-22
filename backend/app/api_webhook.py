"""Plex webhook (Plex Pass): Plex calls FrameTxt when something is added to a library, and
FrameTxt syncs so new episodes of shows that have cards are laid out within a minute or so.

Plex sends `multipart/form-data` with a `payload` field holding JSON (and sometimes a
`thumb` image). Plex webhooks carry no login, so the address has a secret code in it;
Settings shows the full address to paste into Plex, and can make a new code.
"""

from __future__ import annotations

import email.parser
import email.policy
import json
import logging
import secrets
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import events, settings_store, sync
from .api import iso
from .db import get_db, session_scope
from .models import utcnow

log = logging.getLogger("frametxt.webhook")
router = APIRouter(prefix="/api")

# Plex often sends library.new before it has fetched the episode's title, and one season can
# arrive as many calls in a row: wait a little, then sync once.
SYNC_DELAY_SECONDS = 20.0
_timer_lock = threading.Lock()
_timer: threading.Timer | None = None

ADDED_EVENTS = ("library.new",)
ADDED_TYPES = ("episode", "season", "show")


def _code(db: Session) -> str:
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
    return {
        "on": settings_store.get(db, settings_store.WEBHOOK_ON_KEY, "0") == "1",
        "code": _code(db),
        "base_url": settings_store.get(db, settings_store.WEBHOOK_BASE_KEY),
        "last": _last(db),
        "auto_layout": sync.auto_layout_on(db),
    }


@router.get("/settings/plex-webhook")
def get_webhook(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _state(db)


class WebhookBody(BaseModel):
    on: bool | None = None
    base_url: str | None = Field(default=None, max_length=300)  # "" clears it
    auto_layout: bool | None = None


@router.put("/settings/plex-webhook")
def put_webhook(body: WebhookBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.on is not None:
        settings_store.put(db, settings_store.WEBHOOK_ON_KEY, "1" if body.on else "0")
    if body.base_url is not None:
        url = body.base_url.strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = f"http://{url}"
        settings_store.put(db, settings_store.WEBHOOK_BASE_KEY, url or None)
    if body.auto_layout is not None:
        settings_store.put(db, settings_store.AUTO_LAYOUT_KEY, "1" if body.auto_layout else "0")
    return _state(db)


@router.post("/settings/plex-webhook/new-code")
def new_code(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings_store.put(db, settings_store.WEBHOOK_CODE_KEY, secrets.token_urlsafe(18), secret=True)
    events.log(db, "settings", "webhook_code_changed", None)
    return _state(db)


def _payload(body: bytes, content_type: str) -> dict[str, Any]:
    """The JSON Plex sends: the `payload` part of a multipart form (or a plain JSON body)."""
    if content_type.startswith("multipart/"):
        head = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
        for part in msg.iter_parts():
            if part.get_param("name", header="content-disposition") == "payload":
                raw = part.get_payload(decode=True) or b""
                return json.loads(raw.decode("utf-8", "replace"))
        raise ValueError("no payload part")
    return json.loads(body.decode("utf-8", "replace") or "{}")


def _about(meta: dict[str, Any]) -> str:
    kind = meta.get("type") or "item"
    if kind == "episode":
        se = ""
        if meta.get("parentIndex") is not None and meta.get("index") is not None:
            se = f" S{int(meta['parentIndex']):02d} · E{int(meta['index']):02d}"
        return f"{meta.get('grandparentTitle') or ''}{se} {meta.get('title') or ''}".strip()
    if kind == "season":
        return f"{meta.get('parentTitle') or ''} {meta.get('title') or ''}".strip()
    return str(meta.get("title") or kind)


def _sync_soon() -> None:
    global _timer
    with _timer_lock:
        if _timer is not None and _timer.is_alive():
            return  # one sync is already on its way
        if SYNC_DELAY_SECONDS <= 0:
            _timer = None
            sync.start_sync("plex webhook", again_if_running=True)
            return
        _timer = threading.Timer(SYNC_DELAY_SECONDS, lambda: sync.start_sync("plex webhook", again_if_running=True))
        _timer.daemon = True
        _timer.start()


@router.post("/plex/webhook")
async def plex_webhook(request: Request, code: str = Query(default="")) -> dict[str, Any]:
    """Called by Plex. Always answers quickly; the sync runs in the background."""
    with session_scope() as db:
        if not secrets.compare_digest(code, _code(db)):
            raise HTTPException(403, "Wrong webhook code")
        on = settings_store.get(db, settings_store.WEBHOOK_ON_KEY, "0") == "1"
    body = await request.body()
    try:
        data = _payload(body, request.headers.get("content-type", ""))
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, f"Couldn't read what Plex sent ({exc})") from exc

    event = str(data.get("event") or "")
    meta = data.get("Metadata") or {}
    added = event in ADDED_EVENTS and meta.get("type") in ADDED_TYPES
    action = "sync" if (on and added) else ("off" if not on else "ignored")
    with session_scope() as db:
        last = {"at": iso(utcnow()), "event": event, "about": _about(meta), "action": action}
        settings_store.put(db, settings_store.WEBHOOK_LAST_KEY, json.dumps(last))
        if action == "sync":
            events.log(db, "job", "plex_webhook", None, event=event, about=last["about"])
    if action == "sync":
        _sync_soon()
    return {"ok": True, "action": action}
