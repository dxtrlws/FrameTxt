"""Settings → Schedules: when the sync and the daily backup run (schedules.py). The update check's on/off
switch on that page uses /api/about/update-check."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import (
    about,
    backups,
    display,
    events,
    schedules,
    servers,
    settings_store,
    sync,
    updates,
)
from .db import get_db

router = APIRouter(prefix="/api")


class SchedulesBody(BaseModel):
    sync: str | None = None  # one of schedules.SYNC_CHOICES
    sync_at: str | None = None  # "HH:MM"
    backup_at: str | None = None  # "HH:MM"


def read(db: Session) -> dict[str, Any]:
    tasks = {t["key"]: t for t in about.tasks(db)}
    plan = schedules.sync_plan(db)
    server = servers.current_server(db)
    d = display.read(db)
    upd = updates.state(db)
    return {
        "zone": d["timezone"] or d["server_timezone"],
        "zone_from_server": not d["timezone"],
        "server": servers.label(server.kind) if server is not None else None,
        "sync": {
            **plan,
            "choices": list(schedules.SYNC_CHOICES),
            "env_hours": sync.schedule_hours(),
            "next_at": tasks["sync"]["next_at"],
            "last_at": tasks["sync"]["last_at"],
            "detail": tasks["sync"]["detail"],
            "state": tasks["sync"]["state"],
            "note": tasks["sync"]["note"],
        },
        "webhook_on": settings_store.get(db, settings_store.WEBHOOK_ON_KEY) == "1",
        "backup": {
            "at": schedules.backup_at(db),
            "next_at": tasks["backup"]["next_at"],
            "last_at": tasks["backup"]["last_at"],
            "keep": backups.DAILY_KEEP,
        },
        "updates": {"on": upd["on"], "locked_off": upd["locked_off"], "checked_at": upd["checked_at"]},
    }


@router.get("/settings/schedules")
def get_schedules(db: Session = Depends(get_db)) -> dict[str, Any]:
    return read(db)


@router.put("/settings/schedules")
def put_schedules(body: SchedulesBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        schedules.save(db, sync=body.sync, sync_at=body.sync_at, backup=body.backup_at)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    events.log(db, "settings", "schedules_saved", **body.model_dump(exclude_none=True))
    return read(db)
