"""Card editor and review API: drafts, rule checks, saved versions, approval, the review list,
and the files the browser preview needs (fonts, stills at card size, title art on older cards)."""

from __future__ import annotations

import copy
import dataclasses
import io
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import (
    assets,
    aura,
    events,
    media,
    pipeline,
    servers,
    settings_store,
    stills,
    storage,
    worker,
)
from . import style as style_mod
from .api_layout import card_detail
from .body import whole_body
from .db import get_db, session_scope, write_alone_afresh
from .fonts import get_registry
from .imaging import check, export, layout, render, zones
from .imaging.faces import Box, get_detector
from .models import Asset, Card, CardVersion, Episode, Show, Still, Theme
from .servers.base import ServerError
from .style import format_label
from .theme import (
    OVERRIDE_KEYS,
    clean_overrides,
    effective_style,
    ensure_theme,
    layout_theme_for,
    save_style,
)
from .tmdb import TMDBError

router = APIRouter(prefix="/api")

BUSY = ("queued", "generating", "applying", "restoring")
# Flags that describe where the text sits; they're worked out again for an edited card.
PLACEMENT_FLAGS = {"low_contrast", "covers_face", "moved_for_readability", "ai_choice_overridden", "faces_everywhere", "pick_a_still"}


# -- files for the browser preview -------------------------------------------------


@router.get("/fonts/faces")
def font_faces() -> dict[str, Any]:
    return {"faces": get_registry().faces()}


@router.get("/fonts/library")
def font_library() -> dict[str, Any]:
    """Every title font FrameTxt can use: bundled, fetched from Google Fonts for a show's style, or your own."""
    from .fonts import FONTS_DIR

    reg = get_registry()
    genres: dict[str, list[str]] = {}
    for genre, names in reg.genres.items():
        for name in names:
            genres.setdefault(name, []).append(genre)
    used = _fonts_in_use()
    out = []
    for fam in reg.families.values():
        path = str(next(iter(fam.files.values())))
        source = "bundled" if path.startswith(str(FONTS_DIR)) else ("google" if "google" in path.replace("\\", "/").split("/") else "yours")
        out.append({
            "name": fam.name,
            "source": source,
            "variable": "var" in fam.files,
            "weights": sorted(int(k) for k in fam.files if k != "var"),
            "title_weight": fam.title_weight,
            "uppercase": fam.uppercase,
            "genres": genres.get(fam.name, []),
            "label": fam.name in reg.label_prefs,
            "used_by": used.get(fam.name, []) if source == "yours" else [],
        })
    out.sort(key=lambda f: ({"bundled": 0, "google": 1, "yours": 2}[f["source"]], f["name"].casefold()))
    return {"families": out, "folder": "/config/fonts", "max_mb": 20}


@router.post("/fonts/upload")
def upload_font(
    data: bytes = Depends(whole_body), name: str = Query("", max_length=200), family: str = Query("", max_length=200)
) -> dict[str, Any]:
    """Add your own font (the .ttf/.otf file is the request body; `name` is the file's name,
    `family` the name you give it, else the one inside the font). It's saved in
    /config/fonts/uploads and can be used straight away."""
    from .fonts import MAX_FONT_BYTES, FontRejected, install_upload

    if not data:
        raise HTTPException(400, "No file was sent")
    if len(data) > MAX_FONT_BYTES:
        raise HTTPException(413, "That file is over 20 MB.")
    try:
        got = install_upload(data, name, family or None)
    except FontRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    with session_scope() as db:
        events.log(db, "font", "font_uploaded", None, family=got.family, weight=got.weight, file=name or None)
    return {"family": got.family, "weight": got.weight, "replaced": got.replaced}


@router.delete("/fonts")
def delete_font(family: str = Query(max_length=200)) -> dict[str, Any]:
    """Delete one of your own fonts. Shows that used it go back to their automatic font on the
    next layout; cards already made keep their picture until then."""
    from .fonts import FontRejected, remove_own

    shows = _fonts_in_use().get(family, [])
    try:
        removed = remove_own(family)
    except FontRejected as exc:
        raise HTTPException(404, str(exc)) from exc
    with session_scope() as db:
        events.log(db, "font", "font_deleted", None, family=family, files=removed, shows=len(shows))
    return {"family": family, "files": removed, "shows": shows}


def _fonts_in_use() -> dict[str, list[str]]:
    """Font name -> the shows whose title style uses it (title or S/E line)."""
    out: dict[str, set[str]] = {}
    with session_scope() as db:
        for title, label_style in db.execute(select(Show.title, Theme.label_style).join(Theme, Theme.show_id == Show.id)):
            style = (label_style or {}).get("style") or {}
            for key in ("title_font", "label_font"):
                if style.get(key):
                    out.setdefault(style[key], set()).add(title)
    return {k: sorted(v, key=str.casefold) for k, v in out.items()}


@router.get("/fonts/file")
def font_file(family: str = Query(max_length=200), key: str = Query(max_length=20)):
    path = get_registry().face_path(family, key)
    if path is None or not path.exists():
        raise HTTPException(404, "Font not found")
    kind = "font/otf" if path.suffix.lower() == ".otf" else "font/ttf"
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})


def _still_asset(db: Session, still_id: int) -> Asset:
    still = db.get(Still, still_id)
    asset = db.get(Asset, still.asset_id) if still and still.asset_id else None
    if asset is None or not assets.abs_path(asset).exists():
        raise HTTPException(404, "Still file is missing")
    return asset


@router.get("/stills/{still_id}/canvas")
def still_canvas(still_id: int, db: Session = Depends(get_db)):
    """The still cropped and scaled to the 1920×1080 card exactly as the server renderer does it."""
    asset = _still_asset(db, still_id)
    dest = assets.root() / "thumbs" / f"{asset.sha256}_canvas.jpg"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        render.cover(assets.open_image(asset)).save(dest, "JPEG", quality=95)
    return FileResponse(dest, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/art/{asset_id}")
def art_file(asset_id: int, w: int | None = Query(default=None, ge=1, le=1920), h: int | None = Query(default=None, ge=1, le=1080), db: Session = Depends(get_db)):
    """Title art, optionally resized by Pillow to the exact pixel size it's drawn at on the card."""
    asset = db.get(Asset, asset_id)
    if asset is None or asset.kind != "title_art" or not assets.abs_path(asset).exists():
        raise HTTPException(404, "Title art not found")
    if not (w and h):
        return FileResponse(assets.abs_path(asset), media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})
    dest = assets.root() / "thumbs" / f"{asset.sha256}_art_{w}x{h}.png"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        assets.open_rgba(asset).resize((w, h), Image.Resampling.LANCZOS).save(dest, "PNG")
    return FileResponse(dest, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


# -- helpers -----------------------------------------------------------------------


def _card(db: Session, card_id: int) -> Card:
    card = db.get(Card, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")
    return card


def _current(db: Session, card: Card) -> CardVersion | None:
    return db.get(CardVersion, card.current_version_id) if card.current_version_id else None


def _art_loader(db: Session):
    def load(asset_id: int) -> Image.Image:
        row = db.get(Asset, asset_id) if asset_id else None
        if row is None or row.kind != "title_art" or not assets.abs_path(row).exists():
            raise LookupError("no title art")
        return assets.open_rgba(row)

    return load


def _art_ok(db: Session, doc: dict) -> bool:
    art = next((ly for ly in doc.get("layers", []) if ly.get("type") == "art" and not ly.get("hidden")), None)
    if art is None:
        return True
    row = db.get(Asset, art.get("asset_id")) if art.get("asset_id") else None
    return row is not None and row.kind == "title_art" and assets.abs_path(row).exists()


@lru_cache(maxsize=64)
def _faces_for(sha256: str, path: str) -> tuple[Box, ...]:
    detector = get_detector()
    if detector is None:
        return ()
    img = Image.open(path)
    img.load()
    return tuple(detector.detect(img.convert("RGB")))


def _still_of(db: Session, card: Card, doc: dict) -> tuple[int, Asset]:
    bg = next((ly for ly in doc.get("layers", []) if ly.get("type") == "image"), None)
    still_id = (bg or {}).get("still_id")
    still = db.get(Still, still_id) if still_id else None
    if still is None or still.episode_id != card.episode_id:
        raise HTTPException(422, "The card's still doesn't belong to this episode")
    return still.id, _still_asset(db, still.id)


def _check(db: Session, card: Card, doc: dict) -> dict[str, Any]:
    if not isinstance(doc, dict) or not isinstance(doc.get("layers"), list):
        raise HTTPException(422, "Not a card layer document")
    fonts = get_registry()
    _, asset = _still_of(db, card, doc)
    art_ok = _art_ok(db, doc)
    try:
        block = check.text_block(doc, fonts, art_ok)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, f"The card's layers are incomplete ({exc})") from exc
    faces = list(_faces_for(asset.sha256, str(assets.abs_path(asset))))
    mw = doc.get("max_width")
    warnings = check.problems(block, faces, float(mw) if isinstance(mw, (int, float)) else None)
    ratio = None
    if block is not None:
        ratio = check.readability(doc, assets.open_image(asset), block, _art_loader(db) if art_ok else None)
    return {
        # Rules the hand edit doesn't follow. Shown, never blocking: only the automatic layout follows them.
        "warnings": warnings,
        "contrast": ratio,
        "readable": ratio is not None and check.is_readable(ratio),
        "zone": check.zone_of(block) if block else None,
        "block": block.as_dict() if block else None,
        "faces": [f.as_dict() for f in faces],
        "art_missing": not art_ok,
        "covers_face": block is not None and check.covers_face(block, faces),
    }


# -- drafts and checks -------------------------------------------------------------


class DraftBody(BaseModel):
    still_id: int | None = None  # default: the current version's still
    zone: str | None = None  # default: the current spot; "auto" lets the rules choose
    title: str | None = Field(default=None, max_length=300)  # default: the episode title
    label: str | None = Field(default=None, max_length=60)  # default: the show's "S01 · E01" format
    scrim: str | None = None  # vignette / gradient / soft / none; default: automatic
    # This episode's own title style changes (theme.OVERRIDE_KEYS); default: the ones saved on the card.
    # {} = back to the show's style.
    style: dict[str, Any] | None = None


@router.post("/cards/{card_id}/draft")
def draft(card_id: int, body: DraftBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Lay the card out again with the built-in rules (no AI call, nothing saved), for the
    editor's placement buttons, still strip and text fields."""
    if body.zone not in (None, "auto", *zones.ALL_ZONES):
        raise HTTPException(422, "Text only goes bottom left, bottom right, middle left or middle right")
    if body.scrim not in (None, "auto", "vignette", "gradient", "soft", "none"):
        raise HTTPException(422, "Unknown shadow style")
    card = _card(db, card_id)
    ep = card.episode
    current = _current(db, card)
    cur_doc = (current.layers if current else None) or {}
    still_id = body.still_id or (current.still_id if current else None)
    if still_id is None:
        raise HTTPException(409, "This card has no still yet: lay it out first")
    still = db.get(Still, still_id)
    if still is None or still.episode_id != ep.id or (still.hidden and still_id == body.still_id):
        raise HTTPException(404, "That still doesn't belong to this episode")
    if current is None or still.id != current.still_id:  # the card's own stays as it is until another is picked
        still = stills.in_choices(db, still)
        if still is None:
            raise HTTPException(404, "That still isn't available any more")
    asset = _still_asset(db, still.id)

    fonts = get_registry()
    theme_row = ensure_theme(db, ep.show, None)
    show_style = effective_style(theme_row, fonts)
    overrides = clean_overrides(body.style if body.style is not None else card.style_overrides, show_style, fonts)
    style = {**show_style, **overrides}
    theme = layout_theme_for(style, overrides)
    scale = style["title_scale"]
    label = body.label if body.label is not None else format_label(style["label_format"], ep.season, ep.number)
    title = (body.title if body.title is not None else ep.title or "").strip()
    if not title:
        raise HTTPException(422, "The title can't be empty")

    img = assets.open_image(asset)
    faces = list(_faces_for(asset.sha256, str(assets.abs_path(asset))))
    zone = body.zone or cur_doc.get("zone") or "auto"
    common = {
        "title": title, "label": label, "theme": theme, "fonts": fonts, "title_scale": scale, "faces": faces,
        "scrim_style": body.scrim or None,
    }
    if zone == "auto":
        block = layout.measure(title, label, theme, fonts, scale)
        scores = zones.analyse(img, faces, block=block)
        top = zones.best_zone(scores)
        trial = {z: layout.build(img, zone=z, **common) for z, sc in scores.items() if sc.eligible or not top.eligible}
        zone = sorted(trial, key=lambda z: (not scores[z].eligible, trial[z].contrast < layout.TARGET_CONTRAST, -scores[z].score))[0]
        result = trial[zone]
    else:
        result = layout.build(img, zone=zone, **common)
    doc = result.doc
    doc["layers"][0]["still_id"] = still.id
    return {"doc": doc, "still_id": still.id, "flags": result.flags, "check": _check(db, card, doc), "style_overrides": overrides}


class DocBody(BaseModel):
    doc: dict[str, Any]


class SaveVersionBody(DocBody):
    # This episode's own title style changes, kept on the card (None: leave them as they are).
    style_overrides: dict[str, Any] | None = None


@router.post("/cards/{card_id}/check")
def check_doc(card_id: int, body: DocBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _check(db, _card(db, card_id), body.doc)


# -- versions ----------------------------------------------------------------------


def _still_free(db: Session, card_id: int) -> Card:
    """The card, right before a version is saved on it. Drawing takes a while, and something may have been started meanwhile
    that would go over the edit, or miss it. Nobody else writes until this is committed."""
    write_alone_afresh(db)
    card = _card(db, card_id)
    if card.status in BUSY:
        raise HTTPException(409, "This card became busy, so nothing was saved. Wait for it to finish and try again")
    return card


@router.post("/cards/{card_id}/versions")
def save_version(card_id: int, body: SaveVersionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Save an edited layer document as a new version and render its JPG (nothing goes to Plex)."""
    card = _card(db, card_id)
    if card.status in BUSY:
        raise HTTPException(409, "This card is being laid out again; wait for it to finish")
    doc = copy.deepcopy(body.doc)
    result = _check(db, card, doc)
    if result["block"] is None:
        raise HTTPException(422, "The card has no title.")
    still_id, asset = _still_of(db, card, doc)
    doc["zone"] = result["zone"]
    doc["layout_source"] = "user"
    fonts = get_registry()
    jpeg = render.to_jpeg(render.render(doc, assets.open_image(asset), fonts, load_art=_art_loader(db)))

    card = _still_free(db, card_id)
    if body.style_overrides is not None:
        show_style = effective_style(ensure_theme(db, card.episode.show, None), fonts)
        new = clean_overrides(body.style_overrides, show_style, fonts)
        if new != (card.style_overrides or {}):
            card.style_overrides = new
            events.log(db, "card", "card_style_changed", card.id, episode_id=card.episode_id, overrides=new)
    base = _current(db, card)
    flags = [f for f in (base.flags if base else []) if f not in PLACEMENT_FLAGS]
    if not result["readable"]:
        flags.append("low_contrast")
    if result["covers_face"]:
        flags.append("covers_face")  # saved anyway (a hand edit); flagged so it stands out in review
    if result["art_missing"]:
        flags.append("title_art_missing")
    render_asset = assets.save_image(db, "render", jpeg)
    version_no = (db.scalar(select(func.max(CardVersion.version_no)).where(CardVersion.card_id == card.id)) or 0) + 1
    analysis = dict(base.safe_zones or {}) if base and base.still_id == still_id else {}
    analysis.update({"faces": result["faces"], "text_box": result["block"], "contrast": result["contrast"]})
    version = CardVersion(
        card_id=card.id,
        version_no=version_no,
        still_id=still_id,
        layers=doc,
        safe_zones=analysis,
        layout_source="user",
        model_used=None,
        reason="Edited by hand.",
        flags=sorted(set(flags)),
        render_asset_id=render_asset.id,
    )
    db.add(version)
    db.flush()
    for s in db.scalars(select(Still).where(Still.episode_id == card.episode_id)):
        s.chosen = s.id == still_id
    card.current_version_id = version.id
    aura.by_hand(db, card.episode, picked=False)
    card.status = "needs_review"
    card.send_again = False
    events.log(db, "card", "card_edited", card.id, episode_id=card.episode_id, version=version_no, zone=doc["zone"], flags=version.flags)
    db.commit()
    return card_detail(card.id, db)


class VersionBody(BaseModel):
    version_id: int


@router.post("/cards/{card_id}/current")
def use_version(card_id: int, body: VersionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Go back to an earlier version (it becomes the current one and needs review again)."""
    card = _card(db, card_id)
    if card.status in BUSY:
        raise HTTPException(409, "This card is being laid out again; wait for it to finish")
    version = db.get(CardVersion, body.version_id)
    if version is None or version.card_id != card.id:
        raise HTTPException(404, "Version not found")
    storage.render_path(db, version)  # drawn again if it was freed, so it can be sent to Plex
    db.commit()
    card = _still_free(db, card_id)
    card.current_version_id = version.id
    aura.by_hand(db, card.episode, picked=False)
    card.status = "needs_review"
    card.send_again = False
    events.log(db, "card", "card_version_restored", card.id, episode_id=card.episode_id, version=version.version_no)
    db.commit()
    return card_detail(card.id, db)


@router.post("/cards/{card_id}/approve")
def approve(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark the current version approved. Uploading to Plex is a separate step."""
    servers.hold_main(db, servers.main_id(db))
    card = _card(db, card_id)
    if card.status in BUSY:
        raise HTTPException(409, "This card is being laid out again; wait for it to finish")
    version = _current(db, card)
    if version is None:
        raise HTTPException(409, "This card has nothing to approve yet")
    if card.status != "applied" and aura.Cover(db, [card.episode.show_id]).showing(card.episode, card):
        raise HTTPException(409, "The media server shows an artist's card for this episode. Pick which one to use")
    aura.by_hand(db, card.episode)
    if card.status != "applied":
        card.approve()
    events.log(db, "card", "card_approved", card.id, episode_id=card.episode_id, version=version.version_no)
    db.commit()
    return {"card": {"id": card.id, "status": card.status, "current_version_id": card.current_version_id}}


@router.post("/cards/{card_id}/unapprove")
def unapprove(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    card = _card(db, card_id)
    if card.status == "approved":
        card.status = "needs_review"
        card.send_again = False
        events.log(db, "card", "card_unapproved", card.id, episode_id=card.episode_id)
        db.commit()
    return {"card": {"id": card.id, "status": card.status, "current_version_id": card.current_version_id}}


# -- this episode's title style -----------------------------------------------------


class PromoteBody(BaseModel):
    keys: list[str] | None = None  # which of this episode's changes; default: all of them
    apply: bool = True  # lay out every episode of the show again with the new style


@router.post("/cards/{card_id}/style/promote")
def promote_style(card_id: int, body: PromoteBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """"Use for whole show": move this episode's title style changes into the show's style."""
    card = _card(db, card_id)
    show = card.episode.show
    fonts = get_registry()
    row = ensure_theme(db, show, None)
    show_style = effective_style(row, fonts)
    overrides = clean_overrides(card.style_overrides, show_style, fonts)
    keys = [k for k in (body.keys if body.keys is not None else OVERRIDE_KEYS) if k in overrides]
    if not keys:
        raise HTTPException(409, "This episode has no style changes to use for the whole show")
    picked = {k: overrides[k] for k in keys}
    # A colour picked by hand is used exactly, as in the Title style window.
    source = "user" if "title_color" in picked else show_style.get("source", "auto")
    new_style = style_mod.normalize({**show_style, **picked, "source": source}, show_style, fonts)
    save_style(row, new_style)
    card.style_overrides = {k: v for k, v in overrides.items() if k not in picked}
    events.log(db, "show", "style_promoted", show.id, card_id=card.id, episode_id=card.episode_id, keys=keys)
    db.flush()
    queued = worker.enqueue_layout(db, list(show.episodes), force=True) if body.apply else None
    db.commit()
    return {"style": new_style, "style_overrides": card.style_overrides, "queued": queued}


# -- export ------------------------------------------------------------------------


def _export_layers(db: Session, card: Card):
    version = _current(db, card)
    if version is None:
        raise HTTPException(409, "This card has no layout yet")
    doc = version.layers
    _, asset = _still_of(db, card, doc)
    layers = export.layer_images(doc, assets.open_image(asset), get_registry(), load_art=_art_loader(db))
    return version, doc, layers


def _export_name(card: Card) -> str:
    ep = card.episode
    label = f"S{ep.season:02d}E{(ep.number or 0):02d}"
    safe = "".join(ch for ch in f"{ep.show.title} {label} {ep.title}" if ch.isalnum() or ch in " -_'").strip()
    return safe or f"card-{card.id}"


@router.get("/cards/{card_id}/export.zip")
def export_zip(card_id: int, db: Session = Depends(get_db)):
    """The card as layers: card.jpg, one transparent PNG per layer, and the layer document."""
    card = _card(db, card_id)
    version, doc, layers = _export_layers(db, card)
    render_file = storage.render_path(db, version)
    jpeg = render_file.read_bytes() if render_file is not None else render.to_jpeg(export.flatten(layers))
    name = _export_name(card)
    data = export.zip_export(doc, layers, jpeg, name)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@router.get("/cards/{card_id}/export/layers")
def export_layers(card_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The layer list for the browser's PSD export (each image from /export/layer/{n}.png)."""
    card = _card(db, card_id)
    version, _, layers = _export_layers(db, card)
    return {
        "name": _export_name(card),
        "version_id": version.id,
        "layers": [{"index": i, "id": ly.id, "name": ly.name, "hidden": ly.hidden} for i, ly in enumerate(layers)],
    }


@router.get("/cards/{card_id}/export/layer/{index}.png")
def export_layer(card_id: int, index: int, db: Session = Depends(get_db)):
    card = _card(db, card_id)
    _, _, layers = _export_layers(db, card)
    if not 0 <= index < len(layers):
        raise HTTPException(404, "No such layer")
    buf = io.BytesIO()
    layers[index].image.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


# -- stills ------------------------------------------------------------------------


def _stills_out(db: Session, episode_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(select(Still).where(Still.episode_id == episode_id, Still.offered()).order_by(Still.quality_score.desc()))
    return [
        {"id": s.id, "source": s.source, "width": s.width, "height": s.height, "quality": s.quality_score, "chosen": s.chosen}
        for s in rows
    ]


_TMDB_WHY = {
    "no_tmdb_key": "Add a TMDB key in Settings first.",
    "tmdb_show_not_found": "TMDB doesn't know this show (no TMDB match in Plex).",
}


def _tmdb_reason(db: Session, ep: Episode, notes: list[str]) -> str:
    """Why TMDB gave no still to use, in plain words."""
    for note in notes:
        if note in _TMDB_WHY:
            return _TMDB_WHY[note]
        if note.startswith("tmdb: "):
            return f"TMDB didn't answer: {note[6:]}"
    deleted = db.scalars(select(Still).where(Still.episode_id == ep.id, Still.source == "tmdb", Still.hidden.is_(True))).first()
    if deleted is not None:
        return "TMDB's still for this episode is one you deleted earlier."
    return f"TMDB has no still for S{ep.season:02d} · E{(ep.number or 0):02d} yet."


@router.post("/episodes/{episode_id}/stills/tmdb")
def fresh_tmdb_stills(episode_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Download the episode's stills from TMDB again (no layout, no AI). Returns the new ones
    (`added`), every TMDB still it has (`tmdb`, so the editor can swap the card's still for
    one even when it was downloaded before), and why there's none (`reason`).
    Stills you deleted aren't brought back."""
    ep = db.get(Episode, episode_id)
    if ep is None:
        raise HTTPException(404, "Episode not found")
    key = settings_store.get(db, settings_store.TMDB_KEY)
    if not key:
        raise HTTPException(409, "Add a TMDB key in Settings first")
    stills.trim_saved(db, ep.id)  # first, so a trimmed copy of an old still doesn't count as new
    before = {s["id"] for s in _stills_out(db, ep.id)}
    src = dataclasses.replace(pipeline.still_sources(db, ep.show, None, key), frames_enabled=False)
    db.commit()  # short write transactions: downloads follow
    try:
        got = stills.gather(db, ep, ep.show, src, refresh={"tmdb"})
    except TMDBError as exc:
        raise HTTPException(502, f"TMDB: {exc}") from exc
    added = [s.id for s in got.stills if s.id not in before and s.source == "tmdb"]
    tmdb = [s.id for s in got.stills if s.source == "tmdb" and not s.hidden]
    events.log(db, "episode", "stills_fetched", ep.id, source="tmdb", added=len(added))
    reason = None if tmdb else _tmdb_reason(db, ep, got.notes)
    db.commit()
    return {"added": added, "tmdb": tmdb, "reason": reason, "stills": _stills_out(db, ep.id)}


@router.post("/episodes/{episode_id}/stills/plex")
def plex_stills(episode_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Download every thumbnail Plex offers for the episode (its metadata agents' and the media
    folder's, not ones an app uploaded, which carry text). Returns the new ones (`added`), all of
    Plex's (`plex`), and why there's none (`reason`). Stills you deleted aren't brought back."""
    ep = db.get(Episode, episode_id)
    if ep is None:
        raise HTTPException(404, "Episode not found")
    server = servers.current_server(db)
    if server is None:
        raise HTTPException(409, "Connect a media server in Settings first")
    who = servers.label(server.kind)
    src = pipeline.still_sources(db, ep.show, None, None)
    if src.spoiler_safe:
        raise HTTPException(409, f"This show is spoiler-safe, so {who}'s thumbnails aren't used (they can show any moment).")
    client = servers.client_for(db, server)
    stills.trim_saved(db, ep.id)  # first, so a trimmed copy of an old still doesn't count as new
    before = {s["id"] for s in _stills_out(db, ep.id)}
    try:
        got, uploaded = stills.fetch_plex_choices(db, ep, client, src.prefer)
    except ServerError as exc:
        raise HTTPException(502, f"{who}: {exc}") from exc
    added = [s.id for s in got if s.id not in before]
    plex_ids = [s.id for s in got if not s.hidden]
    reason = None
    if not plex_ids:
        reason = (
            f"{who} only has thumbnails that apps uploaded ({uploaded}), and those carry text."
            if uploaded
            else f"{who} has no other thumbnails for this episode."
        )
    events.log(db, "episode", "stills_fetched", ep.id, source="plex", added=len(added), skipped_uploads=uploaded)
    db.commit()
    return {"added": added, "plex": plex_ids, "reason": reason, "stills": _stills_out(db, ep.id)}


@router.post("/episodes/{episode_id}/stills/frames")
def frame_stills(episode_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Grab frames from the episode's video file under /media (asked for by hand, so it works even
    with frame grabs switched off). Returns the new ones (`added`), all the episode's frames
    (`frames`), and why there's none (`reason`)."""
    ep = db.get(Episode, episode_id)
    if ep is None:
        raise HTTPException(404, "Episode not found")
    src = pipeline.still_sources(db, ep.show, None, None)
    db.commit()  # short write transactions: ffmpeg can take a while
    stills.trim_saved(db, ep.id)  # first, so a trimmed copy of an old still doesn't count as new
    before = {s["id"] for s in _stills_out(db, ep.id)}
    got = stills.grab_frames(db, ep, src)
    reason = _frame_reason(db, ep, src, got.problem, got.detail)
    if not reason and not got.added:
        reason = "The frames from those moments are too dark or too flat to use, or you deleted them before."
    added = [s.id for s in got.added if s.id not in before]
    events.log(db, "episode", "stills_fetched", ep.id, source="frame", added=len(added), problem=got.problem)
    db.commit()
    return {"added": added, "frames": [s.id for s in got.stills], "reason": reason if not added else None, "stills": _stills_out(db, ep.id)}


def _frame_reason(db: Session, ep: Episode, src: stills.StillSources, problem: str | None, detail: str | None = None) -> str | None:
    """Why frames can't come from this episode's video file, in plain words (None: they can)."""
    root = src.media_root
    current = servers.current_server(db)
    who = servers.label(current.kind) if current else "The media server"
    return {
        None: None,
        "no_path": f"{who} didn't say where this episode's video file is. Sync and try again.",
        "not_mounted": f"Nothing is mounted at {root}. Add your media folder as a volume in docker-compose.yml.",
        "not_found": f"FrameTxt can't find the video file. {who} has it at {ep.file_path}, and it isn't under {root}. "
        "Check the media volume in docker-compose.yml, or the server's folder in Settings → Stills.",
        "ffmpeg_missing": "ffmpeg isn't in the container, so frames can't be grabbed.",
        "ffmpeg": f"ffmpeg couldn't read the video file ({detail}).",
    }[problem]


def _video(episode_id: int) -> tuple[Path, float, bool]:
    """Pick a frame: the episode's video file, its length in seconds and whether the show is spoiler-safe.
    Read in a short session of its own, so no database session is held while ffmpeg runs."""
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None:
            raise HTTPException(404, "Episode not found")
        src = pipeline.still_sources(db, ep.show, None, None)
        path, problem = stills.locate_video(ep, src)
        if path is None:
            raise HTTPException(409, _frame_reason(db, ep, src, problem))
        duration, spoiler = (ep.duration_ms or 0) / 1000, src.spoiler_safe
    if not duration:
        try:
            duration = media.probe_duration(path)
        except media.MediaError as exc:
            raise HTTPException(409, f"ffmpeg couldn't read the video file ({exc}).") from exc
    return path, duration, spoiler


@router.get("/episodes/{episode_id}/video")
def video_info(episode_id: int) -> dict[str, Any]:
    """Pick a frame: how long the episode is and whether only its first third is spoiler-safe.
    409 with the reason in plain words when frames can't come from its video file."""
    _, duration, spoiler = _video(episode_id)
    return {"duration": round(duration, 2), "spoiler_safe": spoiler}


@router.get("/episodes/{episode_id}/video/frame")
def video_frame(
    episode_id: int,
    t: float = Query(ge=0),
    w: int = Query(default=960, ge=120, le=1280),
) -> Response:
    """A preview of one moment of the episode (JPEG, `w` wide, black bars cut off) while picking a frame. Nothing is saved."""
    path, duration, _ = _video(episode_id)
    try:
        shape = media.video_shape(path, duration)
        data = media.grab_preview(path, min(t, max(0.0, duration - 0.5)), shape, w)
    except media.MediaError as exc:
        raise HTTPException(409, f"ffmpeg couldn't read the video file ({exc}).") from exc
    # Not kept when the video couldn't be looked at for black bars: this one may still have them.
    cache = "private, max-age=86400" if shape else "no-store"
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": cache})


class PickFrameBody(BaseModel):
    t: float = Field(ge=0)


@router.post("/episodes/{episode_id}/stills/frame")
def pick_frame(episode_id: int, body: PickFrameBody) -> dict[str, Any]:
    """Keep the frame at `t` seconds as a still of the episode (full size), like an upload: picked by hand,
    so it's kept even when it was deleted before. Nothing on the card changes until it's picked there."""
    path, duration, _ = _video(episode_id)
    try:
        frame = media.grab_still(path, min(body.t, max(0.0, duration - 0.5)), media.video_shape(path, duration))
    except media.MediaError as exc:
        raise HTTPException(409, f"ffmpeg couldn't read the video file ({exc}).") from exc
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None:
            raise HTTPException(404, "Episode not found")
        try:
            still = stills.store_upload(db, ep, frame.whole, source="frame", cut=frame.cut, checked=frame.checked)
        except stills.StillRejected as exc:
            raise HTTPException(422, _REJECTED.get(exc.reason, f"That frame can't be used ({exc.reason}).").replace("image", "frame")) from exc
        events.log(db, "episode", "frame_picked", ep.id, still_id=still.id, seconds=round(body.t, 1))
        return {"still_id": still.id, "stills": _stills_out(db, ep.id)}


MAX_UPLOAD = 25 * 1024 * 1024
_REJECTED = {
    "not_an_image": "That file isn't an image FrameTxt can read (use JPG, PNG or WebP).",
    "too_small": "That image is too small for a card. Use one at least 640 pixels wide (1920 is best).",
    "black": "That image is almost all black.",
    "flat": "That image is almost one flat colour.",
}


@router.post("/episodes/{episode_id}/stills/upload")
def upload_still(episode_id: int, data: bytes = Depends(whole_body)) -> dict[str, Any]:
    """Add your own still to the episode (the file is the request body). Nothing on the card
    changes until you pick it, and it's preferred when the card is laid out again."""
    if not data:
        raise HTTPException(400, "No file was sent")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is over 25 MB")
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None:
            raise HTTPException(404, "Episode not found")
        try:
            still = stills.store_upload(db, ep, data)
        except stills.StillRejected as exc:
            raise HTTPException(422, _REJECTED.get(exc.reason, f"That image can't be used ({exc.reason}).")) from exc
        events.log(db, "episode", "still_uploaded", ep.id, still_id=still.id, width=still.width)
        return {"still_id": still.id, "stills": _stills_out(db, ep.id)}


@router.delete("/stills/{still_id}")
def delete_still(still_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Hide a still from this episode for good (it isn't downloaded or offered again)."""
    still = db.get(Still, still_id)
    if still is None or still.hidden or still.replaced:
        raise HTTPException(404, "Still not found")
    card = db.scalars(select(Card).where(Card.episode_id == still.episode_id)).first()
    current = _current(db, card) if card else None
    if current is not None and current.still_id == still.id:
        raise HTTPException(409, "This still is on the card now. Pick another still first.")
    still.hidden = True
    still.chosen = False
    events.log(db, "episode", "still_deleted", still.episode_id, still_id=still.id, source=still.source)
    db.commit()
    return {"stills": _stills_out(db, still.episode_id)}


# -- approve a whole show ----------------------------------------------------------


class ApproveShowBody(BaseModel):
    season: int | None = None
    card_ids: list[int] | None = Field(default=None, max_length=5000)  # only these (the ones ticked in a grid)


@router.post("/shows/{show_id}/approve")
def approve_show(show_id: int, body: ApproveShowBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Approve every card of the show (or one season, or the cards ticked) that's waiting for review.
    Nothing goes to Plex."""
    servers.hold_main(db, servers.main_id(db))
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    stmt = (
        select(Card, Episode)
        .join(Episode, Episode.id == Card.episode_id)
        .where(Episode.show_id == show.id, Card.status.in_(("needs_review", "stale")), Card.current_version_id.is_not(None))
    )
    if body.season is not None:
        stmt = stmt.where(Episode.season == body.season)
    if body.card_ids is not None:
        stmt = stmt.where(Card.id.in_(body.card_ids))
    approved = 0
    cover = aura.Cover(db, [show.id])
    for card, ep in db.execute(stmt).all():
        if cover.hands_off(ep, card, show):
            continue  # an artist's card is there: picked one by one
        card.approve()
        approved += 1
        events.log(db, "card", "card_approved", card.id, episode_id=ep.id, bulk=True)
    events.log(db, "show", "show_approved", show.id, season=body.season, cards=approved, ticked=body.card_ids is not None)
    db.commit()
    return {"approved": approved}


# -- review list -------------------------------------------------------------------


@router.get("/review")
def review_list(show_id: int | None = None, season: int | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cards waiting for review, show by show, in episode order."""
    stmt = (
        select(Card, Episode, Show, CardVersion)
        .join(Episode, Episode.id == Card.episode_id)
        .join(Show, Show.id == Episode.show_id)
        .outerjoin(CardVersion, CardVersion.id == Card.current_version_id)
        .where(Card.status.in_(("needs_review", "stale")), Card.current_version_id.is_not(None))
    )
    if show_id is not None:
        stmt = stmt.where(Show.id == show_id)
    if season is not None:
        stmt = stmt.where(Episode.season == season)
    rows = list(db.execute(stmt))
    cover = aura.Cover(db)
    rows.sort(key=lambda r: ((r[2].sort_title or r[2].title).casefold(), r[2].id, r[1].season == 0, r[1].season, r[1].number or 0))
    items = [
        {
            "card_id": card.id,
            "version_id": card.current_version_id,
            "status": card.status,
            "episode": {"id": ep.id, "title": ep.title, "season": ep.season, "number": ep.number, "thumb": ep.server_thumb},
            "show": {"id": show.id, "title": show.title, "year": show.year, "poster": show.poster_path},
            "flags": v.flags if v else [],
            "layout_source": v.layout_source if v else None,
            "custom_style": bool(card.style_overrides),
            "artist": row.creator if (row := cover.artist(ep, show)) is not None else None,
            "artist_pick": cover.to_pick(ep, card, show),
        }
        for card, ep, show, v in rows
    ]
    return {"items": items, "count": len(items)}

