"""Title style API. The AI model reads the lettering off the show's poster only when you ask
here ("Read the poster"); laying out cards never does. Here you can see the style, read
the poster again, adjust it by hand, preview it on a few episodes (free: no AI calls) and use
it for every episode."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import (
    assets,
    aura,
    events,
    servers,
    settings_store,
    stills,
    style_auto,
    worker,
)
from . import style as style_mod
from .ai.providers import AIError
from .body import whole_body
from .config import get_settings
from .db import DB, write_alone_afresh
from .fonts import get_registry
from .imaging import render
from .models import Asset, CardVersion, Episode, Show, Still
from .pipeline import default_model_config, rules_layout, still_sources
from .servers.base import ServerError
from .theme import (
    effective_style,
    ensure_theme,
    poster_look,
    put_look,
    reset_style,
    save_style,
    title_scale,
)
from .titles import waiting_ids

log = logging.getLogger("frametxt.style")
router = APIRouter(prefix="/api")


def _preview_dir():
    d = get_settings().assets_dir / "previews"
    d.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - 24 * 3600
    for f in d.glob("*.jpg"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)
    return d


def _show_or_404(db: Session, show_id: int) -> Show:
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    return show


def _samples(db: Session, show: Show, count: int = 3) -> list[Episode]:
    """Episodes to preview: ones with a card first (same still and spot), then the first real titles."""
    waiting = waiting_ids(db, show.episodes)
    eps = [e for e in show.episodes if e.id not in waiting and e.season > 0]
    with_cards = [e for e in eps if e.card and e.card.current_version_id]
    picked = with_cards[:count]
    for e in eps:
        if len(picked) >= count:
            break
        if e not in picked:
            picked.append(e)
    return picked


def _other_stills(db: Session, ep: Episode, limit: int = 8) -> list[Image.Image]:
    """The episode's stills FrameTxt already has, best first (no downloads), for a preview whose
    text position has a face on the card's still."""
    have = sorted(db.scalars(select(Still).where(Still.episode_id == ep.id, Still.offered())), key=lambda s: -(s.quality_score or 0))
    return [assets.open_image(db.get(Asset, st.asset_id)) for st in have[:limit] if st.asset_id]


def _still_for(db: Session, ep: Episode, show: Show) -> tuple[Image.Image | None, str | None]:
    """(image, zone to reuse) for an episode: the card's still and spot if it has one."""
    if ep.card and ep.card.current_version_id:
        v = db.get(CardVersion, ep.card.current_version_id)
        if v and v.still_id:
            st = db.get(Still, v.still_id)
            if st and st.asset_id:
                return assets.open_image(db.get(Asset, st.asset_id)), (v.layers or {}).get("zone")
    have = sorted(db.scalars(select(Still).where(Still.episode_id == ep.id, Still.offered())), key=lambda s: -(s.quality_score or 0))
    if not have:
        # The same sources a layout uses (Settings → TMDB and stills, spoiler-safe shows), so the stills
        # fetched here are the ones the show's cards get later.
        server = servers.current_server(db)
        plex = servers.client_for(db, server) if server else None
        src = still_sources(db, show, plex, settings_store.get(db, settings_store.TMDB_KEY))
        have = sorted(stills.gather(db, ep, show, src).stills, key=lambda s: -(s.quality_score or 0))
    for st in have:
        if st.asset_id:
            return assets.open_image(db.get(Asset, st.asset_id)), None
    return None, None


# -- endpoints ---------------------------------------------------------------------


@router.get("/fonts")
def list_fonts() -> dict[str, Any]:
    return {"fonts": get_registry().names()}


@router.get("/shows/{show_id}/style")
def get_style(show_id: int, db: Session = DB) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = servers.current_server(db)
    row = ensure_theme(db, show, servers.client_for(db, server) if server else None)
    return {
        "style": effective_style(row, get_registry()),
        "presets": style_mod.LABEL_PRESETS,
        "last_attempt": (row.label_style or {}).get("style_attempt"),  # set when reading the poster failed
    }


@router.post("/shows/{show_id}/style/label-icon")
def upload_label_icon(show_id: int, data: bytes = Depends(whole_body), db: Session = DB) -> dict[str, Any]:
    """A picture to draw in place of the separator in the S/E line (the request body is the file,
    ideally a PNG with a transparent background). Returns the style fields to set; it's only used
    once the style is saved."""
    _show_or_404(db, show_id)
    if not data:
        raise HTTPException(400, "No file was sent")
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "That picture is over 10 MB.")
    try:
        png = assets.prepare_label_icon(data)
    except assets.IconRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    row = assets.save_png(db, assets.LABEL_ICON_KIND, png)
    db.commit()
    return {"label_icon": row.id, "label_icon_aspect": round(row.width / row.height, 4)}


@router.get("/label-icons/{asset_id}")
def get_label_icon(
    asset_id: int, w: int | None = Query(default=None, ge=1, le=1920), h: int | None = Query(default=None, ge=1, le=1080),
    db: Session = DB,
):
    """The S/E line picture, optionally resized by Pillow to the exact size it's drawn at on the card."""
    row = db.get(Asset, asset_id)
    if row is None or row.kind != assets.LABEL_ICON_KIND or not assets.abs_path(row).exists():
        raise HTTPException(404, "Picture not found")
    cache = {"Cache-Control": "private, max-age=31536000, immutable"}
    if not (w and h):
        return FileResponse(assets.abs_path(row), media_type="image/png", headers=cache)
    dest = assets.cached(f"{row.sha256}_icon_{w}x{h}.png", lambda: assets.open_rgba(row).resize((w, h), Image.Resampling.LANCZOS), "PNG")
    return FileResponse(dest, media_type="image/png", headers=cache)


class PreviewBody(BaseModel):
    style: dict[str, Any] | None = None  # edits to try (merged over the current style)
    design: bool = False  # ask the AI model to design a style first (one request, or two when the first answer can't be read)


@router.post("/shows/{show_id}/style/preview")
def preview_style(show_id: int, body: PreviewBody, db: Session = DB) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = servers.current_server(db)
    row = ensure_theme(db, show, servers.client_for(db, server) if server else None)
    db.commit()
    samples = _samples(db, show)
    sample_imgs = [(ep, *_still_for(db, ep, show)) for ep in samples]
    db.commit()

    notes: list[str] = []
    raw = dict(body.style or {})
    if body.design:
        cfg, name, problem = default_model_config(db)
        if cfg is None:
            raise HTTPException(409, f"{name} can't read images, so it can't read the poster" if problem else "Add an AI model in Settings first")
        try:
            designed, notes = style_auto.design(db, show, row, servers.client_for(db, server) if server else None, cfg)
        except AIError as exc:
            raise HTTPException(502, f"The AI model couldn't read the poster: {exc}") from exc
        raw = designed
        events.log(db, "show", "style_designed", show.id, model=name)
    elif raw:
        raw.setdefault("source", "user")
        notes += style_auto.install_fonts(raw)

    fonts = get_registry()
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
    previews = _draw_previews(db, row, style, sample_imgs)
    if not previews:
        notes.append("No stills yet for this show's episodes. Lay out an episode first, or add a TMDB key.")
    return {"style": style, "previews": previews, "notes": notes, "title_scale": title_scale(row)}


def _draw_previews(db: Session, row, style: dict[str, Any], sample_imgs) -> list[dict[str, Any]]:
    fonts = get_registry()
    saved_position = effective_style(row, fonts).get("text_position", "auto")
    theme = style_mod.to_theme(style)
    position = style.get("text_position", "auto")
    out_dir = _preview_dir()
    previews = []
    for ep, img, zone in sample_imgs:
        if img is None:
            continue
        label = style_mod.format_label(style["label_format"], ep.season, ep.number)
        # A card's own spot is reused while the text position isn't being changed.
        keep = zone if position == saved_position and (position == "auto" or zone == position) else None
        res = rules_layout(
            img, title=ep.title, label=label, theme=theme, fonts=fonts, scale=style["title_scale"], zone=keep, position=position,
            others=lambda ep=ep: _other_stills(db, ep),
        )
        name = f"{uuid.uuid4().hex}.jpg"
        (out_dir / name).write_bytes(render.to_jpeg(render.render(res.doc, res.still or img, fonts), quality=85))
        previews.append({
            "episode_id": ep.id, "season": ep.season, "number": ep.number, "title": ep.title, "url": f"/api/previews/{name}",
            "flags": res.flags, "zone": res.doc.get("zone"),
        })
    return previews


# -- match the artist's cards (AURA) -----------------------------------------------


def _artist_info(db: Session, show: Show) -> dict[str, Any]:
    cards = aura.artist_pictures(db, show)
    if not cards:
        raise HTTPException(409, "The media server shows no artist's cards for this show yet")
    cover = aura.Cover(db, [show.id])
    return {
        "creator": aura.creator_of(cover, show, list(show.episodes)),
        "cards": [{"episode_id": e.id, "season": e.season, "number": e.number, "title": e.title, "thumb": ref} for e, ref in cards],
    }


@router.get("/shows/{show_id}/style/match")
def match_info(show_id: int, db: Session = DB) -> dict[str, Any]:
    """"Match the artist's cards", before anything is asked: the cards the AI model would look at, and which
    model (one request, only when the button is pressed)."""
    show = _show_or_404(db, show_id)
    cfg, name, problem = default_model_config(db)
    return {**_artist_info(db, show), "model": name if cfg is not None else None, "problem": problem, "ai_requests": 1}


@router.post("/shows/{show_id}/style/match")
def match_artist(show_id: int, db: Session = DB) -> dict[str, Any]:
    """One AI request: the closest title style to the artist's cards, shown on episodes they haven't made. Nothing is
    saved; "Use this style" saves it with PUT /style."""
    show = _show_or_404(db, show_id)
    info = _artist_info(db, show)
    server = servers.current_server(db)
    cfg, name, problem = default_model_config(db)
    if cfg is None:
        raise HTTPException(409, f"{name} can't read images, so it can't look at the cards" if problem else "Add an AI model in Settings first")
    client = servers.client_for(db, server)
    row = ensure_theme(db, show, client)
    db.commit()
    try:
        style, notes = style_auto.match(db, show, row, [c["thumb"] for c in info["cards"]], client, cfg)
    except AIError as exc:
        raise HTTPException(502, f"The AI model couldn't match the cards: {exc}") from exc
    events.log(db, "show", "style_matched", show.id, model=name, creator=info["creator"], font=style["title_font"])
    db.commit()
    cover = aura.Cover(db, [show.id])
    samples = [e for e in _samples(db, show, len(show.episodes)) if cover.artist(e, show) is None][:3] or _samples(db, show)
    sample_imgs = [(ep, *_still_for(db, ep, show)) for ep in samples]
    db.commit()
    previews = _draw_previews(db, row, style, sample_imgs)
    if not previews:
        notes.append("No stills yet for the episodes without an artist card, so there's nothing to preview.")
    return {**info, "style": style, "previews": previews, "notes": notes, "model": name, "problem": None, "ai_requests": 1}


@router.get("/previews/{name}")
def get_preview(name: str):
    if not name.endswith(".jpg") or "/" in name or ".." in name:
        raise HTTPException(404)
    path = _preview_dir() / name
    if not path.exists():
        raise HTTPException(404, "Preview expired")
    return FileResponse(path, media_type="image/jpeg")


class SaveBody(BaseModel):
    style: dict[str, Any]
    apply: bool = True  # lay out every episode again with it


@router.put("/shows/{show_id}/style")
def put_style(show_id: int, body: SaveBody, db: Session = DB) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = servers.current_server(db)
    ensure_theme(db, show, servers.client_for(db, server) if server else None)
    db.commit()
    raw = dict(body.style)
    notes = style_auto.install_fonts(raw)  # may download them
    fonts = get_registry()
    write_alone_afresh(db)
    show = _show_or_404(db, show_id)
    row = ensure_theme(db, show, None)
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
    save_style(row, style)
    events.log(db, "show", "style_saved", show.id, source=style.get("source"), font=style["title_font"], color=style["title_color"])
    queued = worker.enqueue_layout(db, list(show.episodes), force=True) if body.apply else None
    return {"style": style, "notes": notes, "queued": queued}


@router.delete("/shows/{show_id}/style")
def delete_style(show_id: int, db: Session = DB) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = servers.current_server(db)
    before = _saved_style(show)
    try:
        look = poster_look(show, servers.client_for(db, server) if server else None)
    except ServerError as exc:  # its colours would be lost for good
        log.warning("The title style of %s wasn't reset, there's no poster: %s", show.title, exc)
        raise HTTPException(502, "The media server didn't send the show's poster, so nothing was reset. Try again in a moment") from exc
    write_alone_afresh(db)  # the media server can take a while to answer
    show = _show_or_404(db, show_id)
    if _saved_style(show) == before:  # else another one was saved after this was asked: that one stays
        if show.theme is not None:
            reset_style(show.theme)
            events.log(db, "show", "style_reset", show.id)
        put_look(db, show, look)
    return {"style": effective_style(show.theme, get_registry())}


def _saved_style(show: Show) -> dict[str, Any] | None:
    return (show.theme.label_style or {}).get("style") if show.theme is not None else None
