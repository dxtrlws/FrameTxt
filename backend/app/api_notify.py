"""Settings → Notifications: the services messages go to, which events send one, and test messages (notify.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import addresses, crypto, events, notify, settings_store
from .db import get_db

router = APIRouter(prefix="/api/settings/notifications")


class ServiceBody(BaseModel):
    kind: str = Field(max_length=40)
    name: str = Field(default="", max_length=60)
    fields: dict[str, str] = Field(default_factory=dict)


class TestBody(ServiceBody):
    id: str | None = Field(default=None, max_length=40)  # editing a saved one: blank secrets come from it


class ChangesBody(BaseModel):
    events: dict[str, bool] | None = None
    link: str | None = Field(default=None, max_length=300)


def _fields(body: ServiceBody) -> dict[str, str]:
    if len(body.fields) > 12 or any(len(v) > 2000 for v in body.fields.values()):
        raise HTTPException(400, "That's too long.")
    return body.fields


def read(db: Session, request: Request) -> dict[str, Any]:
    try:
        items = notify.targets(db)
        unreadable = False
    except crypto.SecretUnreadable:
        items, unreadable = [], True
    status = notify.statuses(db)
    return {
        "kinds": notify.kinds_public(),
        "services": [notify.public(t, status.get(t["id"])) for t in items],
        "events": notify.events_on(db),
        "link": notify.link(db),
        "link_suggested": str(request.base_url).rstrip("/"),
        "unreadable": unreadable,
    }


@router.get("")
def get_notifications(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return read(db, request)


@router.put("")
def change(body: ChangesBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.events is not None:
        notify.set_events(db, body.events)
    if body.link is not None:
        value = body.link.strip().rstrip("/")
        if value and not value.startswith(("http://", "https://")):
            raise HTTPException(400, "The address should start with http:// or https://.")
        try:
            value = addresses.without_login(addresses.kept(value, None))
        except addresses.BadAddress as exc:
            raise HTTPException(400, str(exc)) from exc
        settings_store.put(db, notify.LINK_KEY, value or None)
    db.commit()
    return read(db, request)


@router.post("/services")
def add_service(body: ServiceBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        item = notify.add_target(db, body.kind, body.name, _fields(body))
    except notify.BadService as exc:
        raise HTTPException(400, str(exc)) from exc
    if not notify.link(db):
        # Links in messages open the address this page was opened at, until it's changed.
        settings_store.put(db, notify.LINK_KEY, str(request.base_url).rstrip("/"))
    events.log(db, "setting", "notify_added", None, kind=item["kind"], name=item["name"])
    db.commit()
    return read(db, request)


@router.put("/services/{service_id}")
def edit_service(service_id: str, body: ServiceBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        notify.update_target(db, service_id, body.name, _fields(body))
    except KeyError as exc:
        raise HTTPException(404, "That service isn't there any more.") from exc
    except notify.BadService as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return read(db, request)


@router.delete("/services/{service_id}")
def remove_service(service_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not notify.remove_target(db, service_id):
        raise HTTPException(404, "That service isn't there any more.")
    events.log(db, "setting", "notify_removed", None)
    db.commit()
    return read(db, request)


@router.post("/test")
def send_test(body: TestBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """A test message, from the form (not saved yet) or for a saved service (`id`, fields may be blank)."""
    old = None
    kind = body.kind
    if body.id:
        saved = next((t for t in notify.targets(db) if t["id"] == body.id), None)
        if saved is None:
            raise HTTPException(404, "That service isn't there any more.")
        old, kind = saved["fields"], saved["kind"]
    if kind not in notify.KINDS:
        raise HTTPException(400, "Pick a service.")
    try:
        fields = notify.merge_fields(kind, _fields(body), old)
        error = notify.test(kind, fields, db)
    except notify.BadService as exc:
        raise HTTPException(400, str(exc)) from exc
    if body.id:
        notify._record(body.id, "FrameTxt test", error)
    return {"ok": error is None, "error": error}
