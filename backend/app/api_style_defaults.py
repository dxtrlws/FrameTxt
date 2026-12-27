"""Settings -> Default title style: the title style a new show starts with.

Only the fields in style.DEFAULT_KEYS (where the text goes, sizes, the shadow, the S/E line) are
covered; the title font and colour still come from each show's poster and genres. A show with no
saved style of its own follows these (theme.effective_style); a saved show style and an episode's
hand edits still win. Saving them can lay out again the cards that follow them (`redo`, follow_style.py);
the page asks first, with the numbers from /cards.

The sample card is laid out here with the built-in rules (no AI request) on a made-up picture or
a still you already have, and drawn by the browser renderer."""

from __future__ import annotations

import random
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw, ImageFilter
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assets, events, follow_style, stills
from . import style as style_mod
from .db import get_db
from .fonts import get_registry
from .imaging.color import OFF_WHITE
from .models import Asset, Card, CardVersion, Still
from .pipeline import rules_layout
from .theme import put_user_defaults, user_defaults

router = APIRouter(prefix="/api")

SAMPLE_TITLE = "The Long Way Home"
SAMPLE_SEASON, SAMPLE_EPISODE = 2, 1
SAMPLE_VERSION = 1  # bump when the made-up picture changes
MAX_STILLS = 6


def _out(db: Session) -> dict[str, Any]:
    fonts = get_registry()
    mine = user_defaults(db, fonts)
    return {
        "defaults": {**style_mod.BUILTIN_DEFAULTS, **mine},
        "builtin": style_mod.BUILTIN_DEFAULTS,
        "changed": sorted(mine),
        "presets": style_mod.LABEL_PRESETS,
        "stills": _recent_stills(db),
        "sample_title": SAMPLE_TITLE,
    }


def _recent_stills(db: Session) -> list[int]:
    """Stills of your latest cards, for the sample card's "Another picture" button (newest first)."""
    rows = db.execute(
        select(CardVersion.still_id)
        .join(Card, Card.current_version_id == CardVersion.id)
        .join(Still, Still.id == CardVersion.still_id)
        .where(CardVersion.still_id.is_not(None), Still.hidden.is_(False), Still.asset_id.is_not(None))
        .order_by(CardVersion.created_at.desc())
        .limit(MAX_STILLS * 3)
    ).all()
    out: list[int] = []
    for (still_id,) in rows:
        still = stills.in_choices(db, db.get(Still, still_id))  # one with black bars: the copy without, as on a new card
        if still is not None and still.id not in out:
            out.append(still.id)
    return out[:MAX_STILLS]


def sample_picture() -> Image.Image:
    """A made-up 1920x1080 still (a dusk sky over dark hills), so the sample card needs no library."""
    W, H = 1920, 1080
    sky = Image.new("RGB", (1, H))
    top, mid, low = (22, 30, 62), (92, 70, 112), (236, 142, 84)
    for y in range(H):
        t = y / (H * 0.72)
        if t < 0.6:
            a, b, f = top, mid, t / 0.6
        else:
            a, b, f = mid, low, min(1.0, (t - 0.6) / 0.4)
        sky.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3)))
    img = sky.resize((W, H))
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((1180, 520, 1500, 840), fill=255)
    img.paste((255, 214, 150), mask=glow.filter(ImageFilter.GaussianBlur(90)))
    draw = ImageDraw.Draw(img)
    rnd = random.Random(7)
    for depth, (color, base, amp) in enumerate([((58, 44, 70), 760, 90), ((34, 26, 44), 860, 70), ((16, 12, 22), 960, 50)]):
        pts = [(0, H)]
        for x in range(0, W + 80, 80):
            pts.append((x, base - amp * (0.5 + 0.5 * rnd.random()) - 30 * depth * (x / W)))
        pts.append((W, H))
        draw.polygon(pts, fill=color)
    return img.filter(ImageFilter.GaussianBlur(1.2))


def _sample_path():
    path = assets.root() / "thumbs" / f"style_sample_v{SAMPLE_VERSION}.jpg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        sample_picture().save(path, "JPEG", quality=92)
    return path


class CountBody(BaseModel):
    defaults: dict[str, Any]


class DefaultsBody(CountBody):
    redo: bool = False  # also lay out again the cards that follow them


@router.get("/settings/title-style")
def get_defaults(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _out(db)


@router.post("/settings/title-style/cards")
def count_cards(body: CountBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """How many cards saving these defaults with `redo` would lay out again, send again, and ask the AI about."""
    return follow_style.count(db, body.defaults)


def _save(db: Session, values: dict[str, Any], action: str, redo: bool) -> dict[str, Any]:
    fonts = get_registry()
    before = user_defaults(db, fonts)
    clean = put_user_defaults(db, values, fonts)
    db.commit()  # follow_style.redo needs them saved
    done = follow_style.redo(db) if redo and clean != before else {"queued": 0, "send": 0}
    events.log(db, "settings", action, None, changed=sorted(clean), cards=done["queued"])
    return {**_out(db), **done}


@router.put("/settings/title-style")
def put_defaults(body: DefaultsBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Save the defaults. Without `redo`, shows without a style of their own use them from their next layout on."""
    return _save(db, body.defaults, "style_defaults_saved", body.redo)


@router.delete("/settings/title-style")
def reset_defaults(redo: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _save(db, {}, "style_defaults_reset", redo)


@router.get("/settings/title-style/sample.jpg")
def sample_jpg():
    return FileResponse(_sample_path(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class SampleBody(BaseModel):
    defaults: dict[str, Any] | None = None  # unsaved values to try (merged over the built-in ones)
    title: str | None = None
    still_id: int | None = None  # one of your stills; none: the made-up picture


@router.post("/settings/title-style/sample")
def sample_card(body: SampleBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Lay out the sample card with these defaults (built-in rules, no AI request, nothing saved)."""
    fonts = get_registry()
    values = body.defaults if body.defaults is not None else user_defaults(db, fonts)
    style = style_mod.defaults(fonts.for_genres([]), OFF_WHITE, fonts, style_mod.clean_defaults(values, fonts))
    title = (body.title or "").strip()[:120] or SAMPLE_TITLE
    if body.still_id is not None:
        still = db.get(Still, body.still_id)
        asset = db.get(Asset, still.asset_id) if still and still.asset_id else None
        if asset is None or not assets.abs_path(asset).exists():
            raise HTTPException(404, "That still is missing")
        img = assets.open_image(asset)
        background = f"/api/stills/{still.id}/canvas"
    else:
        img = Image.open(_sample_path())
        img.load()
        background = "/api/settings/title-style/sample.jpg"
    db.commit()  # nothing pending while the picture is laid out
    label = style_mod.format_label(style["label_format"], SAMPLE_SEASON, SAMPLE_EPISODE)
    res = rules_layout(
        img, title=title, label=label, theme=style_mod.to_theme(style), fonts=fonts, scale=style["title_scale"],
        position=style["text_position"],
    )
    return {"doc": res.doc, "flags": res.flags, "background": background, "style": style}
