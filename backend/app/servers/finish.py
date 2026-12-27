"""What's left to do after another server was made the main one (swap.py): Settings → Media servers → "Finish switching".

- `media`: FrameTxt can read the new main server's videos. Only with a media folder. Its path is found by itself when it can be.
- `webhook`: the new main server tells FrameTxt about new episodes. Only when webhooks were on.
- `mappings`: the library mapping of every other server was checked.

Kept as one setting until all of them are done. A done one stays done, so a mapping that has to be checked again later
for another reason doesn't bring the list back.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import events, local_thumbs, media, settings_store
from ..config import get_settings
from ..db import write_alone_afresh
from ..models import Episode, MediaServer
from . import current_server, extra_servers

KEY = "servers.finish_switching"
LOOK_AT = 25  # shows, one episode of each


def start(db: Session, old: MediaServer) -> None:
    listed = ["media"] if local_thumbs.mounted() else []
    if settings_store.get(db, settings_store.WEBHOOK_ON_KEY, "0") == "1":
        listed.append("webhook")
    _save(db, {"old": old.name, "done": {**dict.fromkeys(listed, False), "mappings": False}})


def _saved(db: Session) -> dict[str, Any] | None:
    raw = settings_store.get(db, KEY)
    return json.loads(raw) if raw else None


def _save(db: Session, now: dict[str, Any]) -> None:
    settings_store.put(db, KEY, None if all(now["done"].values()) else json.dumps(now))


def left(db: Session) -> bool:
    return _saved(db) is not None


def state(db: Session) -> dict[str, Any] | None:
    """What the page shows. None: nothing is left."""
    now = _saved(db)
    if now is None:
        return None
    others = extra_servers(db)
    main = current_server(db)
    return {
        "old": now["old"],
        "items": [{"id": item, "done": done} for item, done in now["done"].items()],
        "media_path": main.media_path if main is not None else None,
        "to_check": [s.name for s in others if s.held],
        "others": len(others),
    }


def done(db: Session, item: str) -> None:
    now = _saved(db)
    if now is not None and item in now["done"]:
        now["done"][item] = True
        _save(db, now)


def mappings(db: Session) -> None:
    """After an other server's mapping was checked, or one was removed."""
    db.flush()
    if not any(s.held for s in extra_servers(db)):
        done(db, "mappings")


def look_for_videos(db: Session) -> None:
    """Whether FrameTxt can read the main server's videos. Commits: looking for files can take a while."""
    now, main = _saved(db), current_server(db)
    if now is None or main is None or now["done"].get("media", True):
        return
    of_shows = select(func.min(Episode.id)).where(Episode.file_path.is_not(None)).group_by(Episode.show_id).limit(LOOK_AT)
    paths = list(db.scalars(select(Episode.file_path).where(Episode.id.in_(of_shows))))
    server_id, path = main.id, main.media_path
    db.commit()

    root = get_settings().media_dir
    found = None if path else media.detect_prefix(paths, root)
    readable = sum(media.locate(p, path or found, root) is not None for p in paths)
    if not readable or readable * 2 < len(paths):
        return
    write_alone_afresh(db)
    main = current_server(db)
    if main is None or main.id != server_id or main.media_path != path:
        return
    if found:
        main.media_path = found
        events.log(db, "settings", "media_prefix_detected", prefix=found)
    done(db, "media")
    db.commit()
