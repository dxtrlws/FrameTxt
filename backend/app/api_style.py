"""Title style API: see a show's style, have your AI model design one, preview it on a
few episodes (free: no AI calls), then use it for every episode."""

from __future__ import annotations

import io
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assets, events, gfonts, plex_service, settings_store, stills, worker
from . import style as style_mod
from .ai.providers import AIError
from .ai.style_ai import design_style
from .config import get_settings
from .db import get_db
from .fonts import get_registry
from .imaging import render
from .models import Asset, CardVersion, Episode, Show, Still
from .pipeline import default_model_config, rules_layout
from .plex.client import PlexError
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


def _install_fonts(raw: dict[str, Any]) -> list[str]:
    """Fetch any Google fonts the style names; returns notes for ones that failed."""
    notes = []
    for key in ("title_font", "label_font"):
        name = raw.get(key)
        if not isinstance(name, str) or not name.strip():
            continue
        try:
            raw[key] = gfonts.fetch(name)
        except gfonts.FontFetchError as exc:
            notes.append(f"{name}: {exc}")
            raw.pop(key, None)
    return notes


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


def _still_for(db: Session, ep: Episode, show: Show) -> tuple[Image.Image | None, str | None]:
    """(image, zone to reuse) for an episode: the card's still and spot if it has one."""
    if ep.card and ep.card.current_version_id:
        v = db.get(CardVersion, ep.card.current_version_id)
        if v and v.still_id:
            st = db.get(Still, v.still_id)
            if st and st.asset_id:
                return assets.open_image(db.get(Asset, st.asset_id)), (v.layers or {}).get("zone")
    have = sorted(db.scalars(select(Still).where(Still.episode_id == ep.id)), key=lambda s: -(s.quality_score or 0))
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


def _poster(db: Session, show: Show) -> Image.Image | None:
    server = plex_service.current_server(db)
    if server is None or not show.poster_path:
        return None
    try:
        img = Image.open(io.BytesIO(plex_service.client_for(db, server).image(show.poster_path, 400, 600).content))
        img.load()
        return img
    except (PlexError, OSError):
        return None


# -- endpoints ---------------------------------------------------------------------


@router.get("/fonts")
def list_fonts() -> dict[str, Any]:
    return {"fonts": get_registry().names()}


@router.get("/shows/{show_id}/style")
def get_style(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None)
    return {"style": effective_style(row, get_registry()), "presets": style_mod.LABEL_PRESETS}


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
            raise HTTPException(409, problem and f"{name} can't read images, so it can't design a style" or "Add an AI model in Settings first")
        still = next((img for _, img, _ in sample_imgs if img is not None), None)
        try:
            designed = design_style(cfg, show.title, show.genres or [], _poster(db, show), still)
        except AIError as exc:
            raise HTTPException(502, f"The AI model couldn't design a style: {exc}") from exc
        designed.pop("label_format", None)  # the AI styles the lettering; the wording stays yours
        raw = {**designed, "source": "ai"}
        events.log(db, "show", "style_designed", show.id, model=name)
    elif raw:
        raw.setdefault("source", "user")
    notes += _install_fonts(raw)

    fonts = get_registry()
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
    theme = style_mod.to_theme(style)
    out_dir = _preview_dir()
    previews = []
    for ep, img, zone in sample_imgs:
        if img is None:
            continue
        label = style_mod.format_label(style["label_format"], ep.season, ep.number)
        res = rules_layout(img, title=ep.title, label=label, theme=theme, fonts=fonts, scale=style["title_scale"], zone=zone)
        name = f"{uuid.uuid4().hex}.jpg"
        (out_dir / name).write_bytes(render.to_jpeg(render.render(res.doc, img, fonts), quality=85))
        previews.append({"episode_id": ep.id, "season": ep.season, "number": ep.number, "title": ep.title, "url": f"/api/previews/{name}", "flags": res.flags})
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


@router.put("/shows/{show_id}/style")
def put_style(show_id: int, body: SaveBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None)
    raw = dict(body.style)
    notes = _install_fonts(raw)
    fonts = get_registry()
    style = style_mod.normalize(raw, effective_style(row, fonts), fonts)
    save_style(row, style)
    events.log(db, "show", "style_saved", show.id, source=style.get("source"), font=style["title_font"], color=style["title_color"])
    queued = worker.enqueue_layout(db, list(show.episodes), force=True) if body.apply else None
    return {"style": style, "notes": notes, "queued": queued}


@router.delete("/shows/{show_id}/style")
def delete_style(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = _show_or_404(db, show_id)
    if show.theme is not None:
        reset_style(show.theme)
        events.log(db, "show", "style_reset", show.id)
    server = plex_service.current_server(db)
    row = ensure_theme(db, show, plex_service.client_for(db, server) if server else None, refresh=True)
    return {"style": effective_style(row, get_registry())}

