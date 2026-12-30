"""FrameTxt web server: the /api routes plus the built web UI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import (
    __version__,
    applog,
    auth,
    backups,
    changelog,
    events,
    health,
    local_thumbs,
    oidc,
    stills,
    updates,
    worker,
)
from .api import router
from .api_about import router as about_router
from .api_aura import router as aura_router
from .api_auth import router as auth_router
from .api_auth import who_is_here
from .api_bulk import router as bulk_router
from .api_cards import router as cards_router
from .api_data import router as data_router
from .api_kometa import router as kometa_router
from .api_layout import router as layout_router
from .api_logs import router as logs_router
from .api_notify import router as notify_router
from .api_oidc import router as oidc_router
from .api_plex import router as plex_router
from .api_schedules import router as schedules_router
from .api_server_edit import router as server_edit_router
from .api_servers import router as servers_router
from .api_settings import router as settings_router
from .api_storage import router as storage_router
from .api_style import router as style_router
from .api_style_defaults import router as style_defaults_router
from .api_webhook import router as webhook_router
from .config import get_settings
from .crypto import SecretUnreadable
from .db import init_engine, run_migrations, session_scope
from .servers.base import ServerError
from .sync import SyncScheduler, recover_interrupted_jobs

applog.configure()
log = logging.getLogger("frametxt")

_PLEX_STATUS = {"not_configured": 409, "not_found": 404, "conflict": 409}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    applog.start_file()
    log.info("FrameTxt %s starting; config=%s assets=%s", __version__, settings.config_dir, settings.assets_dir)
    done = backups.apply_pending()  # going back to a backup, or starting over (Settings → Storage and backups)
    backups.before_migrations()  # a copy of the database before an update changes it
    run_migrations()
    init_engine()
    with session_scope() as db:
        changelog.note_fresh_install(db)
        if done and done["action"] == "restore":
            events.log(db, "settings", "database_restored", None, name=done["name"], saved=done["saved"])
    auth.docker_desktop_networks()  # remembered from here on
    recover_interrupted_jobs()
    worker.recover()
    local_thumbs.recover_interrupted()
    scheduler = SyncScheduler()
    scheduler.start()
    daily = backups.BackupScheduler()
    daily.start()
    checker = updates.UpdateChecker()
    checker.start()
    doctor = health.HealthChecker()
    doctor.start()
    pool = worker.WorkerPool()
    pool.start()
    trimmer = stills.BarTrimmer()
    trimmer.start()
    yield
    trimmer.stop()
    pool.stop()
    scheduler.stop()
    daily.stop()
    checker.stop()
    doctor.stop()


# The biggest request is a 25 MB still (fonts 20 MB). Sign-in and webhooks set lower limits on their routers.
MAX_BODY = 30 * 1024 * 1024

app = FastAPI(
    title="FrameTxt", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json",
    max_body_size=MAX_BODY,
)
app.include_router(auth_router)
app.include_router(oidc_router)
app.include_router(bulk_router)
app.include_router(router)
app.include_router(settings_router)
app.include_router(layout_router)
app.include_router(style_router)
app.include_router(style_defaults_router)
app.include_router(cards_router)
app.include_router(plex_router)
app.include_router(kometa_router)
app.include_router(aura_router)
app.include_router(servers_router)
app.include_router(server_edit_router)
app.include_router(webhook_router)
app.include_router(storage_router)
app.include_router(data_router)
app.include_router(logs_router)
app.include_router(about_router)
app.include_router(schedules_router)
app.include_router(notify_router)


# -- signing in and browser hardening --------------------------------------------------

# Open without signing in. Everything else under /api needs a signed-in browser.
OPEN = {
    "/api/health", "/api/auth/status", "/api/auth/setup", "/api/auth/login", "/api/auth/logout",
    "/api/auth/oidc/start", oidc.RETURN_PATH, "/api/plex/webhook", "/api/servers/webhook",
}
# Media servers can't add a header; webhooks have their own secret code instead.
NO_CSRF_HEADER = {"/api/plex/webhook", "/api/servers/webhook"}
SAFE = {"GET", "HEAD", "OPTIONS"}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "img-src 'self' data: blob:; font-src 'self' data: blob: https://fonts.gstatic.com; connect-src 'self'; "
        "worker-src 'self' blob:; object-src 'none'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
}


def _who(request: Request) -> auth.Visitor | None:
    with session_scope() as db:
        return who_is_here(request, db)


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if auth.ENFORCE and (path.startswith("/api/") or path == "/api"):
        if request.method not in SAFE and path not in NO_CSRF_HEADER and request.headers.get(auth.CSRF_HEADER) != "1":
            return _secure(path, JSONResponse(status_code=403, content={"detail": "This request didn't come from FrameTxt.", "kind": "csrf"}))
        if path not in OPEN:
            who = await run_in_threadpool(_who, request)
            if who is None:
                return _secure(path, JSONResponse(status_code=401, content={"detail": "Sign in first.", "kind": "auth"}))
            request.state.visitor = who
    return _secure(path, await call_next(request))


def _secure(path: str, response):
    for name, value in SECURITY_HEADERS.items():
        if name == "Content-Security-Policy" and path.startswith("/api/docs"):
            continue  # the API docs page loads its viewer from a CDN (and needs signing in)
        response.headers.setdefault(name, value)
    if response.headers.get("content-type", "").startswith("application/json"):
        response.headers.setdefault("Cache-Control", "no-store")  # account details and keys stay out of caches
    return response


@app.exception_handler(RequestValidationError)
async def bad_request_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer without `input`, which repeats what was sent: passwords and keys too."""
    errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


@app.exception_handler(ServerError)
async def server_error_handler(request: Request, exc: ServerError) -> JSONResponse:
    # The browser shows the message once; the log keeps it, so "502" in the request log has a reason next to it.
    log.warning("%s %s: media server problem (%s): %s", request.method, request.url.path, exc.kind or "error", exc)
    return JSONResponse(status_code=_PLEX_STATUS.get(exc.kind, 502), content={"detail": str(exc), "kind": exc.kind})


@app.exception_handler(SecretUnreadable)
async def secret_error_handler(_request: Request, exc: SecretUnreadable) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "FrameTxt's secret.key changed, so saved sign-ins can't be read. Connect your media server again.", "kind": "secret_key"},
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
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_mount_ui(app, get_settings().static_dir)
