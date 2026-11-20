"""Append-only activity log (the History screen reads from here)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import Event


def log(db: Session, entity_type: str, action: str, entity_id: int | None = None, **details: Any) -> Event:
    ev = Event(entity_type=entity_type, entity_id=entity_id, action=action, details=details)
    db.add(ev)
    db.flush()
    return ev
