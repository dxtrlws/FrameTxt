"""Settings → Health and logs: is everything FrameTxt needs working? One row per thing, a state, and a short reason.

States: `ok`, `warning` (works, but something is off), `problem` (something doesn't work), `off` (not set up and
not needed). `check()` asks the media servers and TMDB (short timeouts, at the same time, with no database
transaction open), then reads the rest locally. It never sends an AI request: those cost money, so the AI
model's own Test button in Settings → AI models does that.

The newest result is kept in memory (`last()`), for the dot next to Health in the sidebar (/api/status).
`HealthChecker` checks every half hour, so the dot is right without opening the page. FRAMETXT_HEALTH_CHECK=0
turns that thread off (tests).
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from . import (
    about,
    aura,
    backups,
    crypto,
    local_thumbs,
    notify,
    servers,
    settings_store,
    worker,
)
from .config import get_settings
from .db import session_scope
from .models import MediaServer, utcnow
from .tmdb import TMDB, TMDBError

log = logging.getLogger("frametxt.health")

TIMEOUT = 6.0
BACKUP_LATE = timedelta(days=2)
DISK_LOW = 5 * 1024**3
DISK_FULL = 1024**3
ORDER = {"problem": 0, "warning": 1, "ok": 2, "off": 3}

_last: dict[str, Any] | None = None
_lock = threading.Lock()


def _item(key: str, group: str, name: str, state: str, text: str, *, title: str | None = None,
          body: str | None = None, fix: tuple[str, str] | None = None) -> dict[str, Any]:
    """`title`/`body`: the banner at the top when this is the worst thing. `fix`: (label, Settings page slug)."""
    return {"key": key, "group": group, "name": name, "state": state, "text": text, "title": title, "body": body,
            "fix": {"label": fix[0], "page": fix[1]} if fix else None}


def _ago(when: datetime) -> str:
    secs = max(0, int((utcnow() - when).total_seconds()))
    if secs < 90:
        return "just now"
    if secs < 90 * 60:
        return f"{round(secs / 60)} minutes ago"
    if secs < 36 * 3600:
        hours = round(secs / 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = round(secs / 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


def _gb(n: int) -> str:
    if n >= 1000 * 1024**3:
        return f"{n / 1024**4:.1f} TB"
    return f"{n / 1024**3:.0f} GB" if n >= 10 * 1024**3 else f"{n / 1024**3:.1f} GB"


# -- asking other services (no database session open) -----------------------------------------


def ping_server(server: dict) -> dict:
    """{ok, seconds, error} for one media server (`server`: what `_servers()` read)."""
    started = time.monotonic()
    try:
        with session_scope() as db:
            row = db.get(MediaServer, server["id"])
            client = servers.client_for(db, row, timeout=TIMEOUT) if row else None
        if client is None:
            return {"ok": False, "seconds": None, "error": "It was removed"}
        client.identity(timeout=TIMEOUT)
        return {"ok": True, "seconds": time.monotonic() - started, "error": None}
    except crypto.SecretUnreadable:
        return {"ok": False, "seconds": None, "error": "Its sign-in can't be read (secret.key changed?)"}
    except Exception as exc:  # noqa: BLE001  (any failure is the answer)
        return {"ok": False, "seconds": None, "error": str(exc) or exc.__class__.__name__}


def ping_tmdb(key: str) -> dict:
    """{ok, refused, error}: `refused` when TMDB turned the key down."""
    try:
        TMDB(key, timeout=TIMEOUT).check()
        return {"ok": True, "refused": False, "error": None}
    except TMDBError as exc:
        return {"ok": False, "refused": exc.kind == "unauthorized", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "refused": False, "error": str(exc) or exc.__class__.__name__}


def ping_aura(client: aura.Aura) -> dict:
    """{ok, version, kind, error}"""
    client.timeout = TIMEOUT
    try:
        return {"ok": True, "version": client.test(), "kind": None, "error": None}
    except aura.AuraError as exc:
        return {"ok": False, "version": None, "kind": exc.kind, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "version": None, "kind": "error", "error": str(exc) or exc.__class__.__name__}


# -- the checks -----------------------------------------------------------------------------------


def _servers(db: Session) -> list[dict]:
    main = servers.current_server(db)
    out = [] if main is None else [{"id": main.id, "name": main.name, "label": servers.label(main.kind), "main": True}]
    out += [{"id": s.id, "name": s.name, "label": servers.label(s.kind), "main": False} for s in servers.extra_servers(db)]
    return out


def _server_items(found: list[dict], answers: list[dict]) -> list[dict]:
    if not found:
        return [_item("server", "connections", "Media server", "problem", "None connected",
                      title="No media server is connected", body="FrameTxt needs one to read episodes from and send cards to.",
                      fix=("Open Media servers", "server"))]
    items = []
    for s, a in zip(found, answers, strict=True):
        key = "server" if s["main"] else f"server-{s['id']}"
        if a["ok"]:
            items.append(_item(key, "connections", s["label"], "ok", f"{s['name']} answered in {a['seconds']:.1f} s"))
            continue
        why = a["error"] or "No answer"
        if s["main"]:
            items.append(_item(key, "connections", s["label"], "problem", f"{s['name']} didn't answer: {why}",
                               title=f"FrameTxt can't reach {s['name']}",
                               body=f"Nothing can be synced or sent until it can. {why}.",
                               fix=("Open Media servers", "server")))
        else:
            items.append(_item(key, "connections", s["label"], "warning", f"{s['name']} didn't answer: {why}",
                               title=f"FrameTxt can't reach {s['name']}",
                               body=f"Cards aren't being sent there until it can. {why}.",
                               fix=("Open Media servers", "server")))
    return items


def _tmdb_item(has_key: bool, answer: dict | None, server_label: str) -> dict:
    if not has_key:
        return _item("tmdb", "connections", "TMDB", "off", f"Not set up. Stills come from {server_label} and video frames.")
    assert answer is not None
    if answer["ok"]:
        return _item("tmdb", "connections", "TMDB", "ok", "Your key works")
    if answer["refused"]:
        return _item("tmdb", "connections", "TMDB", "problem", "TMDB turned your key down",
                     title="TMDB turned your key down", body="Stills from TMDB stop until the key is fixed. Check it, or add a new one.",
                     fix=("Open TMDB", "tmdb"))
    return _item("tmdb", "connections", "TMDB", "warning", f"Didn't answer: {answer['error']}",
                 title="TMDB didn't answer", body=f"Stills come from elsewhere until it does. {answer['error']}.")


def _aura_items(answer: dict | None) -> list[dict]:
    """Only there while AURA is on: most people don't use it."""
    if answer is None:
        return []
    if answer["ok"]:
        version = f"aura {answer['version']}" if answer["version"] else "AURA"
        return [_item("aura", "connections", "AURA", "ok", f"{version} answered")]
    refused = answer["kind"] == "unauthorized"
    return [_item("aura", "connections", "AURA", "warning", answer["error"],
                  title="AURA didn't accept the API key" if refused else "FrameTxt can't read artist cards from AURA",
                  body=f"{answer['error'].rstrip('.')}. Until it's fixed, FrameTxt goes by what it last read there.", fix=("Open AURA", "aura"))]


def _ai_item(db: Session) -> dict:
    from .api_settings import capabilities

    caps = capabilities(db)
    if caps["ai_model_problem"]:
        return _item("ai", "connections", "AI model", "warning", caps["ai_model_problem"],
                     title="Your AI model can't read images", body=caps["ai_model_problem"] + ".", fix=("Open AI models", "ai"))
    if caps["ai_model"]:
        return _item("ai", "connections", "AI model", "ok", f"{caps['ai_model']} is set up. Not tested here: a test is a paid request.")
    return _item("ai", "connections", "AI model", "off", "Not set up. Optional.")


def _media_item(db: Session) -> dict:
    s = get_settings()
    found = local_thumbs.mounted(s.media_dir)
    frames = settings_store.get(db, settings_store.FRAMES_KEY, "1") == "1"
    save = local_thumbs.enabled(db)
    folder = str(s.media_dir)
    if not found:
        if save:
            return _item("media", "server", "Media folder", "warning", f"Not found at {folder}, so files next to the video can't be saved",
                         title="FrameTxt can't find your media folder",
                         body=f"Files next to the video is on, but nothing is mounted at {folder}. {server_label(db)} still gets every card.",
                         fix=("Open Files next to the video", "server#files"))
        return _item("media", "server", "Media folder", "off",
                     f"Not mounted. Optional: {'video frames need it' if frames else 'only needed for video frames'}.")
    if save and not local_thumbs.writable(s.media_dir):
        problems = local_thumbs.counts(db)["problems"]
        missed = f"so {problems} card{'s' if problems != 1 else ''} weren't saved next to their videos. " if problems else ""
        return _item("media", "server", "Media folder", "warning", "Read-only, so files next to the video can't be saved",
                     title="FrameTxt can't write to your media folder",
                     body=f"Files next to the video is on, but {folder} is mounted read-only, {missed}{server_label(db)} got them as usual.",
                     fix=("Open Files next to the video", "server#files"))
    from . import media

    if frames and not media.tools_available():
        return _item("media", "server", "Media folder", "warning", "Found, but ffmpeg is missing, so no video frames")
    return _item("media", "server", "Media folder", "ok", "Found and writable" if save else "Found")


def server_label(db: Session) -> str:
    main = servers.current_server(db)
    return servers.label(main.kind) if main else "The media server"


def _database_item(db: Session) -> dict:
    cfg = about.configuration(db)["database"]
    newest = next(iter(backups.listing()), None)
    if not cfg["up_to_date"]:
        return _item("database", "server", "Database", "problem", "Not up to date with this version",
                     title="The database isn't up to date", body="Restart FrameTxt. If this stays, look at Settings → Health and logs.",
                     fix=("Open Logs", "health/logs"))
    if newest is None:
        return _item("database", "server", "Database", "warning", "Up to date, but never backed up",
                     title="The database has no backup yet", body="FrameTxt makes one a day; you can make one now.",
                     fix=("Open Backups", "storage#backups"))
    made = newest.made
    if utcnow() - made > BACKUP_LATE:
        return _item("database", "server", "Database", "warning", f"Up to date, but last backed up {_ago(made)}",
                     title="The daily backup isn't happening", body=f"The newest backup is from {_ago(made)}. Look at Settings → Health and logs for why.",
                     fix=("Open Backups", "storage#backups"))
    return _item("database", "server", "Database", "ok", f"Up to date, last backed up {_ago(made)}")


def _disk_item() -> dict:
    s = get_settings()
    path = s.assets_dir if s.assets_dir.is_dir() else s.config_dir
    try:
        free = shutil.disk_usage(path).free
    except OSError as exc:
        return _item("disk", "server", "Disk space", "warning", f"Couldn't measure: {exc}")
    text = f"{_gb(free)} free where FrameTxt keeps its pictures"
    if free < DISK_FULL:
        return _item("disk", "server", "Disk space", "problem", text, title="The disk is almost full",
                     body=f"Only {_gb(free)} is left where FrameTxt keeps its pictures. Free some space, or new cards can't be saved.",
                     fix=("Open Storage and backups", "storage"))
    if free < DISK_LOW:
        return _item("disk", "server", "Disk space", "warning", text, title="Disk space is getting low",
                     body=f"{_gb(free)} is left where FrameTxt keeps its pictures.", fix=("Open Storage and backups", "storage"))
    return _item("disk", "server", "Disk space", "ok", text)


def _tasks_item(db: Session) -> dict:
    failed = [t for t in about.tasks(db) if t["state"] == "failed"]
    if failed:
        t = failed[0]
        more = f" (and {len(failed) - 1} more)" if len(failed) > 1 else ""
        return _item("tasks", "server", "Background tasks", "warning", f"{t['name']} failed{more}: {t['detail'] or 'see the log'}",
                     title=f"{t['name']} failed", body=f"{t['detail'] or 'See Settings → Health and logs.'}", fix=("Open About", "about"))
    stuck = worker.summary(db)["failed"]
    if stuck:
        return _item("tasks", "server", "Background tasks", "warning", f"{stuck} card job{'s' if stuck != 1 else ''} failed",
                     title=f"{stuck} card job{'s' if stuck != 1 else ''} failed", body="Try them again, or clear them, in Activity.")
    return _item("tasks", "server", "Background tasks", "ok", "Sync, backups and the change check all ran on time")


def check() -> dict[str, Any]:
    """Check everything now. Keeps the result for `last()`."""
    with session_scope() as db:
        found = _servers(db)
        key = settings_store.get(db, settings_store.TMDB_KEY) if _readable(db) else None
        label = server_label(db)
        artists = aura.client(db) if aura.config(db).on and _readable(db, settings_store.AURA_KEY) else None
    # Network checks at the same time, with no transaction open.
    with ThreadPoolExecutor(max_workers=max(2, len(found) + 2)) as pool:
        server_answers = [pool.submit(ping_server, s) for s in found]
        tmdb_answer = pool.submit(ping_tmdb, key) if key else None
        aura_answer = pool.submit(ping_aura, artists) if artists else None
        answers = [f.result() for f in server_answers]
        tmdb = tmdb_answer.result() if tmdb_answer else None
        aura_result = aura_answer.result() if aura_answer else None
    with session_scope() as db:
        items = [
            *_server_items(found, answers),
            _tmdb_item(bool(key), tmdb, label),
            _ai_item(db),
            *_aura_items(aura_result),
            _media_item(db),
            _database_item(db),
            _disk_item(),
            _tasks_item(db),
        ]
    result = summarize(items)
    global _last
    with _lock:
        _last = result
    try:
        notify.health_changed(items)
    except Exception:  # noqa: BLE001 - a message never fails the check
        log.exception("Couldn't send the Health messages")
    if result["state"] in ("warning", "problem"):
        log.info("Health: %s", "; ".join(f"{i['name']}: {i['text']}" for i in items if i["state"] in ("warning", "problem")))
    return result


def _readable(db: Session, key: str = settings_store.TMDB_KEY) -> bool:
    try:
        settings_store.get(db, key)
        return True
    except crypto.SecretUnreadable:
        return False


def summarize(items: list[dict]) -> dict[str, Any]:
    worst = min(items, key=lambda i: ORDER[i["state"]]) if items else None
    state = worst["state"] if worst and worst["state"] in ("problem", "warning") else "ok"
    issues = sorted((i for i in items if i["state"] in ("problem", "warning")), key=lambda i: ORDER[i["state"]])
    return {
        "checked_at": utcnow().isoformat(timespec="seconds") + "Z",
        "state": state,
        "issues": len(issues),
        "top": issues[0] if issues else None,
        "items": items,
    }


def last() -> dict[str, Any] | None:
    with _lock:
        return _last


def dot() -> dict[str, Any] | None:
    """For /api/status: the sidebar dot. None until the first check."""
    r = last()
    return None if r is None else {"state": r["state"], "issues": r["issues"], "checked_at": r["checked_at"]}


class HealthChecker:
    """Checks a minute after start-up, then every half hour."""

    def __init__(self, check_every: float = 1800) -> None:
        self.check_every = check_every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if os.environ.get("FRAMETXT_HEALTH_CHECK") == "0":
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="health", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = 60.0
        while not self._stop.wait(wait):
            wait = self.check_every
            try:
                check()
            except Exception:  # noqa: BLE001
                log.exception("Health check failed")
