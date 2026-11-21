"""A show's look: title colour from its poster, title font from its genres.

Made once per show and kept (locked shows are never recomputed), so every
episode of a show matches.
"""

from __future__ import annotations

import io
import logging

from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import style as style_mod
from .fonts import FontRegistry, get_registry
from .imaging.color import OFF_WHITE, extract_palette, pick_title_color
from .imaging.layout import Theme
from .models import Show
from .models import Theme as ThemeRow
from .plex.client import PlexClient, PlexError

log = logging.getLogger("frametxt.theme")


def theme_from_poster(poster: Image.Image | None, genres: list[str], fonts: FontRegistry) -> dict:
    palette = extract_palette(poster) if poster is not None else []
    return {
        "palette": [c for c, _ in palette],
        "title_color": pick_title_color(palette) if palette else OFF_WHITE,
        "title_font": fonts.for_genres(genres),
        "label_style": {"font": fonts.label_family()},
    }


def ensure_theme(db: Session, show: Show, client: PlexClient | None, *, refresh: bool = False) -> ThemeRow:
    row = show.theme
    if row is not None and (row.locked or not refresh) and row.title_color:
        return row
    poster = None
    if client is not None and show.poster_path:
        try:
            resp = client.image(show.poster_path, 400, 600)
            poster = Image.open(io.BytesIO(resp.content))
            poster.load()
        except (PlexError, OSError) as exc:
            log.info("No poster for %s: %s", show.title, exc)
    values = theme_from_poster(poster, show.genres or [], get_registry())
    if row is None:
        row = ThemeRow(show_id=show.id, mood_keywords=[], scrim_style="vignette", locked=False, **values)
        try:
            with db.begin_nested():  # two workers can lay out a new show at the same moment
                db.add(row)
                db.flush()
        except IntegrityError:
            # The other worker made it first: use theirs, so every episode still matches.
            db.expire(show, ["theme"])
            existing = db.scalars(select(ThemeRow).where(ThemeRow.show_id == show.id)).first()
            if existing is None:
                raise
            return existing
        show.theme = row
    else:
        for k, v in values.items():
            setattr(row, k, v)
    db.flush()
    return row


def effective_style(row: ThemeRow, fonts: FontRegistry) -> dict:
    """The show's full title style: saved style (AI or hand-made) over the automatic one."""
    base = style_mod.defaults(row.title_font if fonts.has(row.title_font) else fonts.for_genres([]), row.title_color or OFF_WHITE, fonts)
    saved = (row.label_style or {}).get("style")
    return style_mod.normalize(saved, base, fonts) if saved else base


def title_scale(row: ThemeRow) -> float:
    saved = (row.label_style or {}).get("style") or {}
    try:
        return float(saved.get("title_scale", 0.15))
    except (TypeError, ValueError):
        return 0.15


def to_layout_theme(row: ThemeRow, fonts: FontRegistry) -> Theme:
    return style_mod.to_theme(effective_style(row, fonts))


def episode_label(row: ThemeRow, fonts: FontRegistry, season: int, number: int | None) -> str:
    return style_mod.format_label(effective_style(row, fonts)["label_format"], season, number)


def save_style(row: ThemeRow, style: dict) -> None:
    """Keep a style for the show (locks the theme so a refresh won't replace it)."""
    row.label_style = {**(row.label_style or {}), "style": style}
    row.title_font = style["title_font"]
    row.title_color = style["title_color"]
    row.locked = True


def reset_style(row: ThemeRow) -> None:
    ls = dict(row.label_style or {})
    ls.pop("style", None)
    ls.pop("style_attempt", None)
    row.label_style = ls
    row.locked = False
