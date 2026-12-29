"""Append-only activity log (the History screen reads from here). Each event is also written to
the app log (Settings → Health and logs) with all its details."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from .models import Event

_log = logging.getLogger("frametxt.events")


def log(db: Session, entity_type: str, action: str, entity_id: int | None = None, **details: Any) -> Event:
    ev = Event(entity_type=entity_type, entity_id=entity_id, action=action, details=details)
    db.add(ev)
    db.flush()
    if _log.isEnabledFor(logging.INFO):
        extra = " ".join(f"{k}={v!r}" for k, v in details.items())
        who = f"{entity_type} {entity_id}" if entity_id is not None else entity_type
        _log.info("%s: %s%s", action, who, f" ({extra})" if extra else "")
    return ev
