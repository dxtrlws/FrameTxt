"""Title style API. The AI model reads the lettering off the show's poster only when you ask
here ("Read the poster now"); laying out cards never does. Here you can see the style, read
the poster again, adjust it by hand, preview it on a few episodes (free: no AI calls) and use
it for every episode."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import (
    assets,
    events,
    plex_service,
    settings_store,
    stills,
    style_auto,
    title_art,
    worker,
)
from . import style as style_mod
from .ai.providers import AIError
from .config import get_settings
from .db import get_db
from .fonts import get_registry
from .imaging import render
from .models import Asset, CardVersion, Episode, Show, Still
from .pipeline import default_model_config, existing_art, rules_layout
from .theme import effective_style, ensure_theme, reset_style, save_style, title_scale
from .titles import is_placeholder_title
from .tmdb import TMDB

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
    eps = [e for e in show.episodes if not is_placeholder_title(e.title) and e.season > 0]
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
    have = sorted(db.scalars(select(Still).where(Still.episode_id == ep.id, Still.hidden.is_(False))), key=lambda s: -(s.quality_score or 0))
    return [assets.open_image(db.get(Asset, st.asset_id)) for st in have[:limit] if st.asset_id]


def _still_for(db: Session, ep: Episode, show: Show) -> tuple[Image.Image | None, str | None]:
    """(image, zone to reuse) for an episode: the card's still and spot if it has one."""
    if ep.card and ep.card.current_version_id:
        v = db.get(CardVersion, ep.card.current_version_id)
        if v and v.still_id:
            st = db.get(Still, v.still_id)
            if st and st.asset_id:
                return assets.open_image(db.get(Asset, st.asset_id)), (v.layers or {}).get("zone")
    have = sorted(db.scalars(select(Still).where(Still.episode_id == ep.id, Still.hidden.is_(False))), key=lambda s: -(s.quality_score or 0))
    if not have:
        server = plex_service.current_server(db)
        key = settings_store.get(db, settings_store.TMDB_KEY)
        src = stills.StillSources(
            plex=plex_service.client_for(db, server) if server else None,
            tmdb=TMDB(key) if key else None,
            plex_prefix=settings_store.get(db, settings_store.MEDIA_PREFIX_KEY),
            media_root=get_settings().media_dir,
            use_plex=settings_store.get(db, settings_store.STILLS_USE_PLEX_KEY, "1") == "1",
            prefer=settings_store.get(db, settings_store.STILLS_PREFER_KEY, "tmdb") or "tmdb",
        )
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
def get_style(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None)
    return {
        "style": effective_style(row, get_registry()),
        "presets": style_mod.LABEL_PRESETS,
        "last_attempt": (row.label_style or {}).get("style_attempt"),  # set when reading the poster failed
        "art": _art_out(db, show, row),
    }


# -- title art (drawn by the image model; see title_art.py) -------------------------


def _art_out(db: Session, show: Show, row) -> dict[str, Any]:
    ls = row.label_style or {}
    art = ls.get("art") or {}
    pending = ls.get("art_pending") or {}
    cfg = title_art.image_model_config(db)
    sample_id = art.get("sample_asset_id")
    missing = 0
    if art.get("on") and sample_id:
        for ep in show.episodes:
            if is_placeholder_title(ep.title) or not ep.card or not ep.card.current_version_id:
                continue
            label = style_mod.format_label(effective_style(row, get_registry())["label_format"], ep.season, ep.number)
            if existing_art(db, ep.card, ep.title, sample_id, label) is None:
                missing += 1
    return {
        "on": bool(art.get("on")),
        "description": (pending or art).get("description"),
        "local": bool(cfg and cfg.is_local),
        "sample_url": f"/api/title-art/{sample_id}" if sample_id else None,
        "pending": {**pending, "url": f"/api/title-art/{pending['asset_id']}"} if pending.get("asset_id") else None,
        "image_model": cfg.name if cfg else None,
        "missing": missing,
    }


@router.get("/title-art/{asset_id}")
def get_title_art(asset_id: int, db: Session = Depends(get_db)):
    row = db.get(Asset, asset_id)
    if row is None or row.kind != "title_art" or not assets.abs_path(row).exists():
        raise HTTPException(404, "Title art not found")
    return FileResponse(assets.abs_path(row), media_type="image/png")


@router.post("/shows/{show_id}/style/label-icon")
async def upload_label_icon(show_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """A picture to draw in place of the separator in the S/E line (the request body is the file,
    ideally a PNG with a transparent background). Returns the style fields to set; it's only used
    once the style is saved."""
    _show_or_404(db, show_id)
    data = await request.body()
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
    db: Session = Depends(get_db),
):
    """The S/E line picture, optionally resized by Pillow to the exact size it's drawn at on the card."""
    row = db.get(Asset, asset_id)
    if row is None or row.kind != assets.LABEL_ICON_KIND or not assets.abs_path(row).exists():
        raise HTTPException(404, "Picture not found")
    cache = {"Cache-Control": "private, max-age=31536000, immutable"}
    if not (w and h):
        return FileResponse(assets.abs_path(row), media_type="image/png", headers=cache)
    dest = assets.root() / "thumbs" / f"{row.sha256}_icon_{w}x{h}.png"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        assets.open_rgba(row).resize((w, h), Image.Resampling.LANCZOS).save(dest, "PNG")
    return FileResponse(dest, media_type="image/png", headers=cache)


@router.post("/shows/{show_id}/style/art/sample")
def draw_art_sample(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Draw one episode's title as art (one paid image request, two if the spelling is off)
    and show it on that episode's still. Nothing changes on the cards yet."""
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    plex = plex_service.client_for(db, server) if server else None
    row = ensure_theme(db, show, plex)
    cfg = title_art.image_model_config(db)
    if cfg is None:
        raise HTTPException(409, "Add an image model in Settings first")
    samples = _samples(db, show, 1)
    if not samples:
        raise HTTPException(409, "This show has no episodes with a real title yet")
    ep = samples[0]
    img, zone = _still_for(db, ep, show)
    fonts = get_registry()
    style = effective_style(row, fonts)
    check, _, _ = default_model_config(db)
    posters = style_auto.posters(show, plex)
    db.commit()  # nothing pending while the image model works
    label = style_mod.format_label(style["label_format"], ep.season, ep.number)
    description = None
    if not cfg.takes_references:  # local models can't see the poster: describe it in words first
        description = title_art.describe_logo(check, posters, style)
    seed = show.id * 1009 + 7
    try:
        drawn = title_art.draw(
            cfg, text=ep.title, show_title=show.title, posters=posters, check=check, title_color=style["title_color"],
            description=description, seed=seed, label=label, label_position=style["label_position"],
        )
    except title_art.TitleArtError as exc:
        events.log(db, "show", "title_art_failed", show.id, model=cfg.name, error=str(exc)[:200])
        db.commit()
        raise HTTPException(502, f"Title art failed: {exc}") from exc
    except AIError as exc:
        events.log(db, "show", "title_art_failed", show.id, model=cfg.name, error=str(exc)[:200])
        db.commit()
        raise HTTPException(502, f"The image model failed: {exc}") from exc
    asset = assets.save_png(db, "title_art", title_art.to_png(drawn.art))
    pending = {
        "asset_id": asset.id, "text": ep.title, "label": label, "episode_id": ep.id, "description": description, "seed": seed,
    }
    row.label_style = {**(row.label_style or {}), "art_pending": pending}
    events.log(db, "show", "title_art_sample", show.id, model=cfg.name, tries=drawn.tries, flags=drawn.flags)
    preview = None
    if img is not None:
        theme = style_mod.to_theme(style)
        res = rules_layout(
            img, title=ep.title, label=label, theme=theme, fonts=fonts, scale=style["title_scale"], zone=zone, art=drawn.art,
            art_label=drawn.label is not None,
        )
        name = f"{uuid.uuid4().hex}.jpg"
        jpeg = render.to_jpeg(render.render(res.doc, img, fonts, load_art=lambda _id: drawn.art), quality=85)
        (_preview_dir() / name).write_bytes(jpeg)
        preview = {"episode_id": ep.id, "season": ep.season, "number": ep.number, "title": ep.title, "url": f"/api/previews/{name}", "flags": res.flags}
    return {"art": _art_out(db, show, row), "preview": preview, "flags": drawn.flags, "tries": drawn.tries, "checked": check is not None}


class DrawBody(BaseModel):
    all: bool = False  # redraw every episode from the sample, not just the ones without art
    count_only: bool = False  # just say how many episodes would be laid out (for the AI cost warning)


@router.post("/shows/{show_id}/style/art/draw")
def draw_missing_art(show_id: int, body: DrawBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Draw title art for the episodes that don't have it yet, or for all of them (one image request each)."""
    show = _show_or_404(db, show_id)
    row = show.theme
    art = ((row.label_style or {}).get("art") or {}) if row else {}
    if not art.get("on") or not art.get("sample_asset_id"):
        raise HTTPException(409, "Turn on title art for this show first")
    if title_art.image_model_config(db) is None:
        raise HTTPException(409, "Add an image model in Settings first")
    sample_id = art["sample_asset_id"]
    count_only = body is not None and body.count_only
    if body is not None and body.all:
        if count_only:
            return {"episodes": worker.layout_count(list(show.episodes), force=True)}
        events.log(db, "show", "title_art_redraw_all", show.id)
        return worker.enqueue_layout(db, list(show.episodes), force=True, draw_art="redraw")
    fmt = effective_style(row, get_registry())["label_format"]
    eps = [
        e
        for e in show.episodes
        if not (
            e.card
            and e.card.current_version_id
            and existing_art(db, e.card, e.title, sample_id, style_mod.format_label(fmt, e.season, e.number)) is not None
        )
    ]
    if count_only:
        return {"episodes": worker.layout_count(eps, force=True)}
    return worker.enqueue_layout(db, eps, force=True, draw_art=True)


class PreviewBody(BaseModel):
    style: dict[str, Any] | None = None  # edits to try (merged over the current style)
    design: bool = False  # ask the AI model to design a style first (one request)


@router.post("/shows/{show_id}/style/preview")
def preview_style(show_id: int, body: PreviewBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None)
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
            designed, notes = style_auto.design(db, show, row, plex_service.client_for(db, server) if server else None, cfg)
        except AIError as exc:
            raise HTTPException(502, f"The AI model couldn't read the poster: {exc}") from exc
        raw = designed
        events.log(db, "show", "style_designed", show.id, model=name)
    elif raw:
        raw.setdefault("source", "user")
        notes += style_auto.install_fonts(raw)

    fonts = get_registry()
    saved_position = effective_style(row, fonts).get("text_position", "auto")
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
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
    if not previews:
        notes.append("No stills yet for this show's episodes. Lay out an episode first, or add a TMDB key.")
    return {"style": style, "previews": previews, "notes": notes, "title_scale": title_scale(row)}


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
    art: bool | None = None  # True: use title art (the sample just drawn); False: the typed title; None: unchanged


@router.put("/shows/{show_id}/style")
def put_style(show_id: int, body: SaveBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None)
    raw = dict(body.style)
    notes = style_auto.install_fonts(raw)
    fonts = get_registry()
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
    save_style(row, style)
    events.log(db, "show", "style_saved", show.id, source=style.get("source"), font=style["title_font"], color=style["title_color"])
    ls = dict(row.label_style or {})
    if body.art is True:
        if title_art.image_model_config(db) is None:
            raise HTTPException(409, "Add an image model in Settings first")
        pending = ls.pop("art_pending", None) or {}
        sample_id = pending.get("asset_id") or (ls.get("art") or {}).get("sample_asset_id")
        if not sample_id:
            raise HTTPException(409, "Make a title art sample first")
        old = ls.get("art") or {}
        ls["art"] = {
            "on": True,
            "sample_asset_id": sample_id,
            "description": pending.get("description") if pending else old.get("description"),
            "seed": pending.get("seed") if pending else old.get("seed"),
            "sample_text": pending.get("text") if pending else old.get("sample_text"),
            "sample_label": pending.get("label") if pending else old.get("sample_label"),
        }
        events.log(db, "show", "title_art_on", show.id, sample_asset_id=sample_id)
    elif body.art is False:
        ls["art"] = {**(ls.get("art") or {}), "on": False}
        ls.pop("art_pending", None)
        events.log(db, "show", "title_art_off", show.id)
    row.label_style = ls
    db.flush()
    queued = worker.enqueue_layout(db, list(show.episodes), force=True, draw_art=bool(body.art)) if body.apply else None
    return {"style": style, "notes": notes, "queued": queued, "art": _art_out(db, show, row)}


@router.delete("/shows/{show_id}/style")
def delete_style(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    if show.theme is not None:
        reset_style(show.theme)
        events.log(db, "show", "style_reset", show.id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None, refresh=True)
    return {"style": effective_style(row, get_registry())}

