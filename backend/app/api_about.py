"""Settings → About (how FrameTxt is set up, update check) and the "What's new" window."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import about, changelog, diagnostics, events, settings_store, updates
from .db import get_db

router = APIRouter(prefix="/api")


@router.get("/about")
def get_about(db: Session = Depends(get_db)) -> dict[str, Any]:
    return about.info(db)


@router.get("/about/diagnostics")
def get_diagnostics(db: Session = Depends(get_db)) -> Response:
    """A zip to attach to a bug report, with keys and tokens taken out (diagnostics.py)."""
    name = f"frametxt-diagnostics-{datetime.now():%Y%m%d-%H%M}.zip"
    return Response(
        diagnostics.build(db),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


@router.post("/about/check-updates")
def check_updates() -> dict[str, Any]:
    # No database session held open across the GitHub request.
    return updates.check_now()


class UpdateCheckIn(BaseModel):
    on: bool


@router.put("/about/update-check")
def set_update_check(body: UpdateCheckIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    settings_store.put(db, updates.CHECK_KEY, "1" if body.on else "0")
    events.log(db, "settings", "update_check_changed", on=body.on)
    return updates.state(db)


@router.get("/changelog")
def get_changelog() -> dict[str, Any]:
    return {"entries": changelog.released()}


@router.get("/whats-new")
def get_whats_new(db: Session = Depends(get_db)) -> dict[str, Any]:
    return changelog.whats_new(db)


@router.post("/whats-new/seen")
def whats_new_seen(db: Session = Depends(get_db)) -> dict[str, bool]:
    changelog.mark_seen(db)
    return {"ok": True}
