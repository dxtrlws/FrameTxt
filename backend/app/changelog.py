"""The changelog that ships with FrameTxt (`changelog.md`) and the "What's new" window: after an update,
the first visit lists what changed since the version this install last showed."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import __version__, settings_store
from .models import Card, MediaServer
from .updates import version_key

PATH = Path(__file__).with_name("changelog.md")
SEEN_KEY = "whats_new.seen"  # the newest version whose changes this install has shown

_VERSION = re.compile(r"^##\s+v?(\d+\.\d+\.\d+)\s*(?:·\s*(.+?))?\s*$")
_SECTION = re.compile(r"^###\s+(.+?)\s*$")


def parse(text: str) -> list[dict[str, Any]]:
    """Entries newest first: {version, date, sections: [{title, items: [str]}]}."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    entries: list[dict[str, Any]] = []
    entry: dict[str, Any] | None = None
    section: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if m := _VERSION.match(line):
            entry = {"version": m.group(1), "date": m.group(2), "sections": []}
            entries.append(entry)
            section = None
        elif entry is None:
            continue
        elif m := _SECTION.match(line):
            section = {"title": m.group(1), "items": []}
            entry["sections"].append(section)
        elif line.lstrip().startswith(("- ", "* ")):
            if section is None:
                section = {"title": "", "items": []}
                entry["sections"].append(section)
            section["items"].append(line.lstrip()[2:].strip())
        elif line.strip() and section is not None and section["items"]:
            section["items"][-1] += " " + line.strip()
    entries.sort(key=lambda e: version_key(e["version"]), reverse=True)
    return entries


@lru_cache
def entries() -> tuple[dict[str, Any], ...]:
    try:
        return tuple(parse(PATH.read_text(encoding="utf-8")))
    except OSError:
        return ()


def released() -> list[dict[str, Any]]:
    """Entries up to this version (a newer entry written ahead of a release stays hidden)."""
    now = version_key(__version__)
    return [e for e in entries() if version_key(e["version"]) <= now]


def note_fresh_install(db: Session) -> None:
    """At start-up: a new install has nothing to catch up on, so it starts at this version. An install
    that already has a Plex server or cards (updated from before "What's new" existed) is left alone."""
    if settings_store.get(db, SEEN_KEY) is not None:
        return
    used = db.scalar(select(func.count(MediaServer.id))) or db.scalar(select(func.count(Card.id)))
    if not used:
        settings_store.put(db, SEEN_KEY, __version__)


def whats_new(db: Session) -> dict[str, Any]:
    seen = settings_store.get(db, SEEN_KEY)
    shown = released()
    if seen is None:
        # Updated from a version before this existed: show this version's changes only.
        new = [e for e in shown if e["version"] == __version__]
    else:
        new = [e for e in shown if version_key(e["version"]) > version_key(seen)]
    return {"version": __version__, "since": seen, "show": bool(new), "entries": new}


def mark_seen(db: Session) -> None:
    seen = settings_store.get(db, SEEN_KEY)
    if seen is None or version_key(__version__) > version_key(seen):
        settings_store.put(db, SEEN_KEY, __version__)
