"""FrameTxt web server: the /api routes plus the built web UI."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, worker
from .api import router
from .api_cards import router as cards_router
from .api_layout import router as layout_router
from .api_plex import router as plex_router
from .api_settings import router as settings_router
from .api_storage import router as storage_router
from .api_style import router as style_router
from .api_webhook import router as webhook_router
from .config import get_settings
from .crypto import SecretUnreadable
from .db import init_engine, run_migrations
from .plex.client import PlexError
from .sync import SyncScheduler, recover_interrupted_jobs

logging.basicConfig(
    level=os.environ.get("FRAMETXT_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("frametxt")

_PLEX_STATUS = {"not_configured": 409, "not_found": 404}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    log.info("FrameTxt %s starting; config=%s assets=%s", __version__, settings.config_dir, settings.assets_dir)
    run_migrations()
    init_engine()
    recover_interrupted_jobs()
    worker.recover()
    scheduler = SyncScheduler(float(os.environ.get("FRAMETXT_SYNC_HOURS", "6")))
    scheduler.start()
    pool = worker.WorkerPool()
    pool.start()
    yield
    pool.stop()
    scheduler.stop()


app = FastAPI(title="FrameTxt", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(router)
app.include_router(settings_router)
app.include_router(layout_router)
app.include_router(style_router)
app.include_router(cards_router)
app.include_router(plex_router)
app.include_router(webhook_router)
app.include_router(storage_router)


@app.exception_handler(PlexError)
async def plex_error_handler(_request: Request, exc: PlexError) -> JSONResponse:
    return JSONResponse(status_code=_PLEX_STATUS.get(exc.kind, 502), content={"detail": str(exc), "kind": exc.kind})


@app.exception_handler(SecretUnreadable)
async def secret_error_handler(_request: Request, exc: SecretUnreadable) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "FrameTxt's secret.key changed, so saved sign-ins can't be read. Connect Plex again.", "kind": "secret_key"},
    )


def _mount_ui(application: FastAPI, static_dir: Path) -> None:
    index = static_dir / "index.html"
    if not index.exists():
        log.warning("Web UI not found in %s (API only)", static_dir)
        return
    assets = static_dir / "assets"
    if assets.is_dir():
        application.mount("/assets", StaticFiles(directory=assets), name="ui-assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_mount_ui(app, get_settings().static_dir)
