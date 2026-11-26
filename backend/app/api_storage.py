"""Settings → Storage and stats: what FrameTxt keeps on disk, freeing space, and a few counts."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import backups, events, storage
from .db import get_db

router = APIRouter(prefix="/api")


@router.get("/storage")
def storage_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    return storage.measure(db)


class FreeBody(BaseModel):
    what: str


@router.post("/storage/free")
def storage_free(body: FreeBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.what not in storage.FREE_ACTIONS:
        raise HTTPException(422, "Nothing to free there")
    freed = storage.free(db, body.what)
    return {"freed": freed, **storage.measure(db)}


# -- database backups --------------------------------------------------------------------


def _backups_out() -> dict[str, Any]:
    return {
        "folder": str(backups.folder()),
        "backups": [b.out() for b in backups.listing()],
        "keep": backups.KEEP,
    }


@router.get("/storage/backups")
def list_backups() -> dict[str, Any]:
    """Copies of the database: before each update, one a day, and any made by hand."""
    return _backups_out()


@router.post("/storage/backups")
def back_up_now(db: Session = Depends(get_db)) -> dict[str, Any]:
    db.commit()  # the copy reads the database file
    try:
        made = backups.make("manual")
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, f"Couldn't back up the database: {exc}") from exc
    events.log(db, "settings", "database_backed_up", None, name=made.path.name, bytes=made.size)
    return {"made": made.out(), **_backups_out()}
