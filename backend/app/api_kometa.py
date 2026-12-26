"""Settings → Media servers → Kometa and labels (docs/Kometa-Plan.md)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import events, kometa
from .db import get_db
from .servers import current_server

router = APIRouter(prefix="/api")


class KometaBody(BaseModel):
    on: bool
    mode: str = "on_top"
    add: list[str] = []
    remove: list[str] = []
    undo_on_restore: bool = True


def _out(db: Session) -> dict[str, Any]:
    main = current_server(db)
    return {
        **kometa.config(db),
        "available": bool(kometa.plex_servers(db)),
        "main_is_plex": bool(main and main.kind == "plex"),
        "max_labels": kometa.MAX_LABELS,
        "stats": kometa.stats(db),
    }


@router.get("/kometa")
def get_kometa(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _out(db)


@router.put("/kometa")
def put_kometa(body: KometaBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.mode not in kometa.MODES:
        raise HTTPException(422, "Pick how Kometa should treat a sent card")
    add, remove = kometa.clean_labels(body.add), kometa.clean_labels(body.remove)
    for names in (add, remove):
        if len(names) > kometa.MAX_LABELS:
            raise HTTPException(422, f"Up to {kometa.MAX_LABELS} labels each")
        if any(len(n) > kometa.MAX_LABEL_LEN for n in names):
            raise HTTPException(422, f"A label can be up to {kometa.MAX_LABEL_LEN} letters")
    both = {n.casefold() for n in add} & {n.casefold() for n in remove}
    if both:
        name = next(n for n in add if n.casefold() in both)
        raise HTTPException(422, f"“{name}” can't be added and removed")
    if body.on and not kometa.plex_servers(db):
        raise HTTPException(409, "Kometa and labels needs a Plex server")
    kometa.save(db, on=body.on, mode=body.mode, add=add, remove=remove, undo_on_restore=body.undo_on_restore)
    events.log(db, "settings", "kometa_saved", on=body.on, mode=body.mode, add=add, remove=remove, undo_on_restore=body.undo_on_restore)
    return _out(db)
