"""Settings → AURA, and picking between an artist's card and FrameTxt's (aura.py)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import addresses, aura, events, servers, settings_store, storage, worker
from .db import get_db, write_alone, write_alone_afresh
from .models import Card, CardVersion, Show

router = APIRouter(prefix="/api")


def _out(db: Session) -> dict[str, Any]:
    cfg = aura.config(db)
    was = aura.last(db)
    return {
        "on": cfg.on,
        "url": addresses.shown(cfg.url),
        "has_key": cfg.has_key,
        "mode": cfg.mode,
        "wait_days": cfg.wait_days,
        "waits": list(aura.WAITS),
        "suggest_style": cfg.suggest_style,
        "checking": aura.checking(),
        "progress": aura.progress(),
        "last": {k: was.get(k) for k in ("at", "ok_at", "version", "error", "kind")} if was else None,
        "counts": aura.library_counts(db) if cfg.on and was.get("ok_at") else None,
    }


@router.get("/aura")
def get_aura(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _out(db)


class Connection(BaseModel):
    url: str = Field(default="", max_length=500)
    key: str | None = Field(default=None, max_length=500)  # None: the saved one, at its own address


class AuraBody(Connection):
    on: bool
    mode: Literal["wins", "ask"] = "wins"
    wait_days: Literal[0, 3, 7, 14] = 7
    suggest_style: bool = False


def _url(db: Session, body: Connection) -> str:
    try:
        return addresses.kept(aura.clean_url(body.url), aura.config(db).url)
    except addresses.BadAddress as exc:
        raise HTTPException(422, str(exc)) from exc


def _client(db: Session, body: Connection) -> aura.Aura:
    url = _url(db, body)
    if not url.startswith(("http://", "https://")) or len(url) < 10:
        raise HTTPException(422, "Enter AURA's address, like http://192.168.1.20:3000")
    key = body.key if body.key is not None else settings_store.get(db, settings_store.AURA_KEY)
    if body.key is None and key and url != aura.config(db).url:
        raise HTTPException(422, "Type AURA's API key again: the saved one is for another address.")
    if not (key or "").strip():
        raise HTTPException(422, "Enter AURA's API key")
    return aura.Aura(url, key)


@router.post("/aura/test")
def test_aura(body: Connection, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Try an address and key. Nothing is saved but the result, when it's the saved connection."""
    write_alone_afresh(db)  # so the address and the key it reads belong together
    client = _client(db, body)
    saved = client.url == aura.config(db).url and (body.key is None or body.key == settings_store.get(db, settings_store.AURA_KEY))
    db.commit()
    try:
        version = client.test()
    except aura.AuraError as exc:
        if saved:
            aura.note(db, error=exc)
        return {"ok": False, "error": str(exc), "kind": exc.kind, "version": None}
    return {"ok": True, "error": None, "kind": None, "version": version}


@router.put("/aura")
def put_aura(body: AuraBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Save. Turning it on, or changing where it reads from, tries the connection first and then checks AURA."""
    write_alone_afresh(db)  # so the address and the key it reads belong together
    before, saved_key = aura.config(db), settings_store.get(db, settings_store.AURA_KEY)
    url = _url(db, body)
    new_key = body.key is not None and body.key.strip() != (saved_key or "")
    moved = new_key or url != before.url
    if body.on:
        client = _client(db, body)
        if moved or not before.on:
            db.commit()
            try:
                version = client.test()
            except aura.AuraError as exc:
                raise HTTPException(409, str(exc)) from exc
            write_alone_afresh(db)
            if (aura.config(db).url, settings_store.get(db, settings_store.AURA_KEY)) != (before.url, saved_key):
                raise HTTPException(409, "AURA's settings were changed while this was tested. Try again.")
            aura.note(db, version=version)
    put = settings_store.put
    put(db, settings_store.AURA_URL_KEY, url)
    if new_key:
        put(db, settings_store.AURA_KEY, body.key.strip(), secret=True)
    elif body.key is None and moved:  # the saved one was for the old address
        settings_store.delete(db, settings_store.AURA_KEY)
    put(db, settings_store.AURA_ON_KEY, "1" if body.on else "0")
    put(db, settings_store.AURA_MODE_KEY, body.mode)
    put(db, settings_store.AURA_WAIT_KEY, str(body.wait_days))
    put(db, settings_store.AURA_STYLE_KEY, "1" if body.suggest_style else "0")
    events.log(db, "settings", "aura_saved", on=body.on, mode=body.mode, wait_days=body.wait_days, suggest_style=body.suggest_style)
    aura.settle(db)
    db.commit()
    if body.on and (moved or not before.on):
        aura.start_check()
    return _out(db)


@router.post("/aura/check")
def check_aura(db: Session = Depends(get_db)) -> dict[str, Any]:
    """"Check AURA now"."""
    if not aura.config(db).on:
        raise HTTPException(409, "Turn on artist cards from AURA first")
    db.commit()
    aura.start_check()
    return _out(db)


class ShowBody(BaseModel):
    off: bool
    put_back: bool = False  # using AURA again: also put the artist's cards back where FrameTxt's went over them


@router.put("/shows/{show_id}/aura")
def show_aura(show_id: int, body: ShowBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ignore AURA for one show (its episodes are numbered differently there), or stop ignoring it."""
    write_alone(db)  # Make main can be changing which server the cards are on
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    show.aura_off = body.off
    db.flush()
    events.log(db, "show", "aura_show_off" if body.off else "aura_show_on", show.id)
    moved = aura.settle(db, [show.id])
    queued = 0
    if body.put_back and not body.off:
        queued = worker.enqueue_apply(db, worker.over_artists(db, show), restore=True)["queued"]
    db.commit()
    return {"off": show.aura_off, "moved": moved, "queued": queued}


class PickBody(BaseModel):
    use: Literal["frametxt", "artist"]


@router.post("/cards/{card_id}/pick")
def pick_card(card_id: int, body: PickBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The artist's card or FrameTxt's, for an episode that has both. FrameTxt's is sent right away."""
    main_before, card = servers.main_id(db), db.get(Card, card_id)
    version = db.get(CardVersion, card.current_version_id) if card is not None and card.current_version_id else None
    if body.use == "frametxt" and version is not None:
        storage.render_path(db, version)  # drawn again if it was freed
    servers.hold_main(db, main_before)
    card = db.get(Card, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")
    if card.status in worker.BUSY_STATUSES:
        raise HTTPException(409, "This card is being worked on; wait for it to finish")
    queued = 0
    if body.use == "artist":
        if not aura.keep_artists(db, card):
            raise HTTPException(409, "The media server doesn't show an artist's card for this episode any more")
    else:
        version = db.get(CardVersion, card.current_version_id) if card.current_version_id else None
        if version is None:
            raise HTTPException(409, "FrameTxt has no card for this episode yet")
        aura.by_hand(db, card.episode)
        card.status = "approved"
        events.log(db, "card", "card_approved", card.id, episode_id=card.episode_id, version=version.version_no)
        queued = worker.enqueue_apply(db, [card], taken_over=True)["queued"]
    db.commit()
    return {"card": {"id": card.id, "status": card.status}, "queued": queued}
