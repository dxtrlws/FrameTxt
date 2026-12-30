"""Settings → Health and logs → Logs: read back the app log (signed in only)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from . import applog

router = APIRouter(prefix="/api")


@router.get("/logs")
def get_logs(
    level: str = Query("info", pattern="^(debug|info|warning|error)$"),
    q: str = Query("", max_length=200),
    limit: int = Query(500, ge=1, le=5000),
) -> dict:
    return applog.read(level, q, limit)


@router.get("/logs/download")
def download_logs() -> PlainTextResponse:
    name = f"frametxt-{datetime.now():%Y%m%d-%H%M}.log"
    return PlainTextResponse(
        applog.full_text(),
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )
