"""Settings → Storage and stats: what FrameTxt keeps on disk, freeing space, and a few counts."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import storage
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
