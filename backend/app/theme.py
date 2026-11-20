"""A show's look: title colour from its poster, title font from its genres.

Made once per show and kept (locked shows are never recomputed), so every
episode of a show matches.
"""

from __future__ import annotations

import io
import logging

from PIL import Image
from sqlalchemy.orm import Session

from .fonts import FontRegistry, get_registry
from .imaging.color import OFF_WHITE, extract_palette, pick_title_color, readable_on_dark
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
        db.add(row)
        show.theme = row
    else:
        for k, v in values.items():
            setattr(row, k, v)
    db.flush()
    return row


TITLE_SCALE_DEFAULT = 0.15


def title_scale(row: ThemeRow) -> float:
    """One title size per show, so every episode matches (long titles may still shrink to fit)."""
    try:
        return float((row.label_style or {}).get("title_scale", TITLE_SCALE_DEFAULT))
    except (TypeError, ValueError):
        return TITLE_SCALE_DEFAULT


def to_layout_theme(row: ThemeRow, fonts: FontRegistry) -> Theme:
    label_font = (row.label_style or {}).get("font") or fonts.label_family()
    return Theme(
        title_font=row.title_font if fonts.has(row.title_font) else fonts.for_genres([]),
        title_color=readable_on_dark(row.title_color or OFF_WHITE),
        label_font=label_font if fonts.has(label_font) else fonts.label_family(),
    )
