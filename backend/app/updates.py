"""Is there a newer FrameTxt? Asks GitHub for the latest release once a day (Settings → About can turn it
off or check now). FrameTxt never updates itself: people pull the new image when they're ready.

Only the release itself is read (its version number and the headlines of its notes); nothing about this install
is sent (the request is an anonymous GET).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta
from typing import Any

import requests
from sqlalchemy.orm import Session

from . import __version__, notify, settings_store
from .db import session_scope
from .models import utcnow

log = logging.getLogger("frametxt.updates")

RELEASES_URL = "https://api.github.com/repos/dxtrlws/FrameTxt/releases/latest"
RELEASES_PAGE = "https://github.com/dxtrlws/FrameTxt/releases"  # every release, for people to read
CHECK_KEY = "updates.check"  # "1" (default) or "0": check GitHub once a day
LAST_KEY = "updates.last"  # JSON: the last check (checked_at, latest, url, published_at, notes, error)
EVERY = timedelta(hours=24)
TIMEOUT = 10.0


def version_key(version: str | None) -> tuple[int, ...]:
    """`1.10.2` → (1, 10, 2); anything that isn't a version sorts first."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (version or "").strip())
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def is_on(db: Session) -> bool:
    if os.environ.get("FRAMETXT_UPDATE_CHECK", "1") == "0":
        return False
    return settings_store.get(db, CHECK_KEY, "1") != "0"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") + "Z" if value else None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.rstrip("Z"))
    except ValueError:
        return None


def last(db: Session) -> dict[str, Any] | None:
    raw = settings_store.get(db, LAST_KEY)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def state(db: Session) -> dict[str, Any]:
    """What the About page shows."""
    found = last(db) or {}
    latest = found.get("latest")
    checked = _parse(found.get("checked_at"))
    on = is_on(db)
    return {
        "current": __version__,
        "on": on,
        "locked_off": os.environ.get("FRAMETXT_UPDATE_CHECK", "1") == "0",
        "checked_at": found.get("checked_at"),
        "next_at": _iso(checked + EVERY) if (on and checked) else None,
        "latest": latest,
        "url": found.get("url"),
        "published_at": found.get("published_at"),
        "notes": found.get("notes") or [],
        "releases_url": RELEASES_PAGE,
        "error": found.get("error"),
        "newer": bool(latest) and version_key(latest) > version_key(__version__),
    }


# The sections the changelog uses; a release's other sections ("Things to know", "Update") stay on GitHub.
NOTE_SECTIONS = ("New", "Fixed", "Changed")
_HEADING = re.compile(r"^#{2,4}\s+(.+?)\s*#*\s*$")
_BULLET = re.compile(r"^[-*]\s+(.*)$")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HEADLINE = re.compile(r"^\*\*(.+?)\*\*")  # a note's bold start


def release_notes(body: str | None) -> list[dict[str, Any]]:
    """The New / Fixed / Changed points of a GitHub release, in the changelog's shape ([{title, items}]).

    Only top-level "- " lines count (sub-points and paragraphs stay on GitHub), a wrapped line carries on the
    point above, and links keep their text. The About page shows these for a version that isn't installed yet,
    whose changelog entry this install doesn't have."""
    sections: list[dict[str, Any]] = []
    section: dict[str, Any] | None = None
    open_item = False  # the last line was part of a point, so a wrapped line carries on
    for raw in (body or "").splitlines()[:400]:
        line = raw.rstrip()
        if m := _HEADING.match(line):
            title = next((t for t in NOTE_SECTIONS if t.lower() == m.group(1).strip().lower()), None)
            section = {"title": title, "items": []} if title else None
            if section:
                sections.append(section)
            open_item = False
        elif section is not None and (m := _BULLET.match(line)):
            section["items"].append(m.group(1).strip())
            open_item = True
        elif section is not None and open_item and line.strip() and not _BULLET.match(line.strip()):
            section["items"][-1] += " " + line.strip()
        else:
            open_item = False
    out = []
    for s in sections:
        items = [_LINK.sub(r"\1", item)[:600] for item in s["items"] if item][:12]
        if items:
            out.append({"title": s["title"], "items": items})
    return out


def fetch_latest() -> dict[str, Any]:
    """Ask GitHub for the latest release. Never raises: a problem comes back as `error`."""
    try:
        resp = requests.get(
            RELEASES_URL,
            headers={"Accept": "application/vnd.github+json", "User-Agent": f"FrameTxt/{__version__}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        return {"error": f"Can't reach GitHub ({exc.__class__.__name__})"}
    if resp.status_code == 404:
        # Also what GitHub says while the repository is private.
        return {"error": "GitHub didn't find FrameTxt's releases"}
    if resp.status_code in (403, 429):
        return {"error": "GitHub asked FrameTxt to wait; it will try again later"}
    if resp.status_code >= 400:
        return {"error": f"GitHub returned {resp.status_code}"}
    try:
        data = resp.json()
    except ValueError:
        return {"error": "GitHub sent something FrameTxt couldn't read"}
    tag = str(data.get("tag_name") or "").lstrip("v")
    if version_key(tag) == (0, 0, 0):
        return {"error": "GitHub's latest release has no version number"}
    body = data.get("body")
    return {
        "latest": tag,
        "url": data.get("html_url"),
        "published_at": data.get("published_at"),
        "notes": release_notes(body if isinstance(body, str) else None),
    }


def check_now() -> dict[str, Any]:
    """Check GitHub and remember the answer (the request runs with no database transaction open)."""
    found = fetch_latest()
    found["checked_at"] = _iso(utcnow())
    if found.get("error"):
        log.warning("Update check: %s", found["error"])
    else:
        newer = version_key(found["latest"]) > version_key(__version__)
        log.info("Update check: latest is %s, this is %s%s", found["latest"], __version__, " (newer one out)" if newer else "")
    with session_scope() as db:
        settings_store.put(db, LAST_KEY, json.dumps(found))
        tell = None
        if not found.get("error") and newer:
            sent = settings_store.get(db, notify.UPDATE_KEY)
            if not sent or version_key(found["latest"]) > version_key(sent):
                settings_store.put(db, notify.UPDATE_KEY, found["latest"])
                tell = found
        result = state(db)
    if tell:
        heads = [m.group(1).rstrip(".") for s in tell.get("notes") or [] for i in s["items"] if (m := _HEADLINE.match(i))][:4]
        body = f"You have {__version__}." + (" New: " + "; ".join(heads) + "." if heads else "")
        notify.send("update", f"FrameTxt {tell['latest']} is out", body, page="/settings/about", link_label="Open About")
    return result


def due(db: Session) -> bool:
    if not is_on(db):
        return False
    checked = _parse((last(db) or {}).get("checked_at"))
    return checked is None or utcnow() - checked >= EVERY


class UpdateChecker:
    """Checks every hour whether today's update check is due (the first one two minutes after start)."""

    def __init__(self, check_every: float = 3600) -> None:
        self.check_every = check_every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="updates", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = 120.0
        while not self._stop.wait(wait):
            wait = self.check_every
            try:
                with session_scope() as db:
                    go = due(db)
                if go:
                    check_now()
            except Exception:  # noqa: BLE001
                log.exception("Update check failed")
