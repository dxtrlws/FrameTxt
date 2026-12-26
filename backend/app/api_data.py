"""Settings → Backups and data: going back to a backup, the settings file, Restore all and Start over."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import backups, data_io, events, worker
from .api_auth import WithPassword, confirm_password
from .db import get_db
from .models import Card

router = APIRouter(prefix="/api")

MAX_SETTINGS_FILE = 5 * 1024 * 1024


@router.get("/data")
def data_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """The numbers the page shows: cards on the media server (Restore all)."""
    return {"sent": data_io.sent_count(db)}


# -- going back to a backup ---------------------------------------------------------------


def _backup(name: str) -> backups.Backup:
    try:
        b = backups.find(name)
        backups.check_restorable(b)
    except backups.RestoreError as exc:
        raise HTTPException(409, str(exc)) from exc
    return b


@router.get("/data/backups/{name}")
def restore_preview(name: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """What going back to this backup would undo."""
    b = _backup(name)
    return {"backup": b.out(), **data_io.since(db, b.made)}


@router.post("/data/backups/{name}/restore")
def restore_backup(name: str, body: WithPassword, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Go back to a backup: FrameTxt restarts and puts it in place at start-up (backups.apply_pending). The password,
    signed-in browsers and single sign-on go back too, so it asks for the password."""
    b = _backup(name)
    confirm_password(request, db, body.password)
    events.log(db, "settings", "database_restore_asked", None, name=b.path.name)
    db.commit()
    try:
        backups.ask("restore", b.path.name)
    except (backups.RestoreError, OSError) as exc:
        raise HTTPException(500, f"Couldn't start going back: {exc}") from exc
    backups.restart_soon()
    return {"restarting": True}


# -- the settings file ----------------------------------------------------------------------


def _settings_file(db: Session, *, with_keys: bool) -> Response:
    body = json.dumps(data_io.export(db, with_keys=with_keys), indent=2, ensure_ascii=False)
    name = f"frametxt-settings-{datetime.now():%Y%m%d}.json"
    events.log(db, "settings", "settings_exported", None, with_keys=with_keys)
    db.commit()  # before the file goes out: a slow download would keep everyone else from writing
    return Response(body, media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/data/export")
def export_settings(db: Session = Depends(get_db)) -> Response:
    """The settings file, never with keys: a link can't ask for the password."""
    return _settings_file(db, with_keys=False)


@router.post("/data/export")
def export_with_keys(body: WithPassword, request: Request, db: Session = Depends(get_db)) -> Response:
    """The settings file with the keys and tokens in it, readable, so it asks for the password."""
    confirm_password(request, db, body.password)
    return _settings_file(db, with_keys=True)


async def _read_file(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > MAX_SETTINGS_FILE:
        raise HTTPException(413, "That file is too big to be a FrameTxt settings file.")
    try:
        return data_io.read(raw)
    except data_io.ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/data/import/preview")
async def import_preview(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """What importing this file (the request body) would change. Nothing is changed."""
    return data_io.plan(db, await _read_file(request))


@router.post("/data/import")
async def import_settings(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    data = await _read_file(request)

    def run() -> dict[str, Any]:
        done = data_io.apply(db, data)
        events.log(db, "settings", "settings_imported", None, changes=done["changes"])
        db.commit()
        return done

    return await run_in_threadpool(run)  # it may have to wait for another save, which mustn't stop everything else


# -- Restore all and Start over -------------------------------------------------------------


@router.post("/data/restore-all")
def restore_all(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Put the original picture back for every card FrameTxt sent."""
    cards = list(db.scalars(select(Card).where(Card.applied_version_id.is_not(None) | (Card.status == "artist"))))
    res = worker.enqueue_apply(db, cards, restore=True)
    events.log(db, "settings", "restore_all", None, queued=res["queued"])
    return res


class StartOver(WithPassword):
    confirm: str


@router.post("/data/start-over")
def start_over(body: StartOver, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete the database and start setup again (a backup is made first, at start-up). Whoever does setup next is
    the owner, so it asks for the password."""
    if body.confirm.strip().lower() != "start over":
        raise HTTPException(400, 'Type "start over" to confirm.')
    confirm_password(request, db, body.password)
    db.commit()
    try:
        backups.ask("reset")
    except OSError as exc:
        raise HTTPException(500, f"Couldn't start over: {exc}") from exc
    backups.restart_soon()
    return {"restarting": True}
