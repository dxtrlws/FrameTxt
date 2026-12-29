"""Settings → About: how this install is set up (folders, database, what it runs on) and when each
background task last ran and runs next. Read only; quick enough to load on every visit (no folder walks)."""

from __future__ import annotations

import json
import logging
import os
import platform
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import (
    __version__,
    addresses,
    applog,
    auth,
    backups,
    gfonts,
    schedules,
    servers,
    settings_store,
    sync,
    updates,
    worker,
)
from .config import get_settings
from .models import Event, Library, utcnow


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") + "Z" if value else None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.rstrip("Z"))
    except ValueError:
        return None


def _json(db: Session, key: str) -> dict[str, Any]:
    raw = settings_store.get(db, key)
    try:
        found = json.loads(raw) if raw else None
    except ValueError:
        found = None
    return found if isinstance(found, dict) else {}


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _revisions(db: Session) -> tuple[str | None, str | None]:
    """(the database's revision, the newest this version knows)."""
    try:
        current = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # noqa: BLE001 - no table yet
        current = None
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        head = ScriptDirectory.from_config(cfg).get_current_head()
    except Exception:  # noqa: BLE001
        head = None
    return current, head


def _writable(path: Path) -> bool:
    return path.is_dir() and os.access(path, os.W_OK)


def _font_families() -> int:
    folder = gfonts.google_dir()
    try:
        return sum(1 for p in folder.iterdir() if p.is_dir())
    except OSError:
        return 0


def _timezone() -> dict[str, str]:
    now = datetime.now().astimezone()
    offset = now.strftime("%z")
    name = os.environ.get("TZ") or (now.tzname() or "")
    return {"name": name, "offset": f"UTC{offset[:3]}:{offset[3:]}" if offset else ""}


def _in_docker() -> bool:
    return Path("/.dockerenv").exists() or "docker" in _read("/proc/1/cgroup")


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _user() -> str | None:
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    return f"{getuid()}:{getgid()}" if getuid and getgid else None


def configuration(db: Session) -> dict[str, Any]:
    s = get_settings()
    current, head = _revisions(db)
    skip_at_home, _ = auth.home_settings(db)
    plan = schedules.sync_plan(db)
    found = backups.listing()
    level = logging.getLevelName(logging.getLogger().getEffectiveLevel())
    return {
        "database": {
            "path": str(s.db_path),
            "bytes": _size(s.db_path) + _size(s.db_path.with_name(s.db_path.name + "-wal")),
            "revision": current,
            "newest": head,
            "up_to_date": current is not None and current == head,
        },
        "log": {"path": str(applog.log_path()), "level": str(level).lower(), "files": len(applog.files())},
        "backups": {"path": str(backups.folder()), "count": len(found), "keep": backups.KEEP},
        "assets": {"path": str(s.assets_dir), "writable": _writable(s.assets_dir)},
        "media": {"path": str(s.media_dir), "found": s.media_dir.is_dir(), "writable": _writable(s.media_dir)},
        "fonts": {"path": str(gfonts.google_dir()), "families": _font_families()},
        "port": s.port,
        "sign_in": {"skip_at_home": skip_at_home},
        "workers": worker.pool_size(),
        "sync_hours": plan["hours"] if plan["mode"] == "hours" else (24.0 if plan["mode"] == "daily" else 0.0),
        "sync": {"mode": plan["mode"], "hours": plan["hours"], "at": plan["at"], "from_env": plan["from_env"]},
        "timezone": _timezone(),
        "platform": {
            "docker": _in_docker(),
            "system": f"{platform.system()} {platform.release()}".strip(),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "user": _user(),
            "arch": platform.machine(),
        },
        "version": __version__,
    }


def _task(key: str, name: str, *, every: str, on: bool, last_at: str | None = None, detail: str | None = None,
          next_at: str | None = None, state: str = "ok", note: str | None = None) -> dict[str, Any]:
    """`every`: "6 hours" style text is built by the page from `hours`; here it's a kind: hours / after_sync / webhook."""
    return {"key": key, "name": name, "every": every, "on": on, "last_at": last_at, "detail": detail,
            "next_at": next_at, "state": state if on else "off", "note": note}


def tasks(db: Session) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    server = servers.current_server(db)
    plan = schedules.sync_plan(db)
    libraries_on = server is not None and db.scalars(
        select(Library.id).where(Library.server_id == server.id, Library.enabled.is_(True))
    ).first() is not None

    # Sync with Plex
    job = sync.latest_job(db)
    sync_state, sync_detail, sync_last = "ok", None, None
    if job is not None:
        sync_last = _iso(job.finished_at or job.started_at or job.created_at)
        if job.status == "failed":
            sync_state, sync_detail = "failed", addresses.hide(job.error or "Failed")
        elif job.status in ("queued", "running"):
            sync_state, sync_detail = "running", "Running now"
        else:
            sync_detail = job.message
    next_sync = None
    if plan["mode"] != "off" and libraries_on:
        found = schedules.next_sync(db, server.last_sync_at if server else None, utcnow())
        if found and job is not None and job.status == "failed" and job.finished_at:
            found = max(found, job.finished_at + timedelta(minutes=15))  # the scheduler waits after a failure
        next_sync = _iso(found) if found else None
    who = servers.label(server.kind) if server is not None else "the media server"
    sync_every = f"daily:{plan['at']}" if plan["mode"] == "daily" else f"hours:{plan['hours']:g}"
    note = None if server is not None else "No media server yet"
    if server is not None and not libraries_on:
        note = "No libraries turned on"
    out.append(_task("sync", f"Sync with {who}", every=sync_every, on=plan["mode"] != "off", last_at=sync_last,
                     detail=sync_detail, next_at=next_sync, state=sync_state, note=note))

    # Check the cards on Plex (after every sync)
    check = _json(db, settings_store.SYNC_CHECK_KEY)
    check_detail = None
    if check:
        check_detail = f"{check.get('checked', 0)} checked"
        if check.get("changed"):
            check_detail += f" · {check['changed']} changed in {who}"
    out.append(_task("check", "Check sent cards", every="after_sync", on=True, last_at=check.get("at"),
                     detail=check_detail, state="warning" if check.get("changed") else "ok"))

    # Lay out new episodes (after every sync)
    auto_on = sync.auto_layout_on(db)
    auto = db.scalars(select(Event).where(Event.action == "auto_layout").order_by(Event.ts.desc()).limit(1)).first()
    out.append(_task("auto_layout", "Lay out new episodes", every="after_sync", on=auto_on,
                     last_at=_iso(auto.ts) if auto else None,
                     detail=f"{auto.details.get('episodes', 0)} queued" if auto else None))

    # Daily database backup
    daily = next((b for b in backups.listing() if b.kind == "daily"), None)
    out.append(_task("backup", "Back up the database", every=f"daily:{schedules.backup_at(db)}", on=True,
                     last_at=_iso(daily.made.replace(tzinfo=None)) if daily else None,
                     detail=_human(daily.size) if daily else None,
                     # The first one is made a minute after start-up; then at the time set in New episodes and schedules.
                     next_at=_iso(schedules.next_backup(db, daily.made if daily else None, utcnow()))))

    # Plex webhook (Plex Pass)
    hook_on = settings_store.get(db, settings_store.WEBHOOK_ON_KEY) == "1"
    hook = _json(db, settings_store.WEBHOOK_LAST_KEY)
    out.append(_task("webhook", f"{who} webhook", every="webhook", on=hook_on, last_at=hook.get("at"),
                     detail=hook.get("about"), state="listening"))

    # Update check
    upd = updates.state(db)
    out.append(_task("updates", "Check for updates", every="hours:24", on=upd["on"], last_at=upd["checked_at"],
                     detail=upd["error"] or (f"Latest is {upd['latest']}" if upd["latest"] else None),
                     # Never checked yet: the first check is two minutes after start-up.
                     next_at=upd["next_at"] or (_iso(utcnow()) if upd["on"] else None),
                     state="failed" if upd["error"] else "ok"))
    return out


def info(db: Session) -> dict[str, Any]:
    return {"version": __version__, "update": updates.state(db), "config": configuration(db), "tasks": tasks(db)}


def _human(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" or size >= 100 else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"
