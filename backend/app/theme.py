"""A show's look: title colour from its poster, title font from its genres.

Made once per show and kept (only resetting the title style makes it again), so
every episode of a show matches. One episode can still change its own title style by
hand in the editor (Card.style_overrides); see card_style().
"""

from __future__ import annotations

import dataclasses
import io
import json
import logging

from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from . import settings_store
from . import style as style_mod
from .fonts import FontRegistry, get_registry
from .imaging.color import OFF_WHITE, extract_palette, pick_title_color
from .imaging.layout import Theme
from .models import Show
from .models import Theme as ThemeRow
from .servers.base import ServerClient, ServerError

log = logging.getLogger("frametxt.theme")


def theme_from_poster(poster: Image.Image | None, genres: list[str], fonts: FontRegistry) -> dict:
    palette = extract_palette(poster) if poster is not None else []
    return {
        "palette": [c for c, _ in palette],
        "title_color": pick_title_color(palette) if palette else OFF_WHITE,
        "title_font": fonts.for_genres(genres),
        "label_style": {"font": fonts.label_family()},
    }


def poster_look(show: Show, client: ServerClient | None) -> dict:
    """The automatic look for a show. Asks the media server for the poster, so call it with nothing written yet. Raises
    ServerError when it didn't answer, which isn't the same as having no poster (404: a sync may never change that)."""
    poster = None
    if client is not None and show.poster_path:
        try:
            resp = client.image(show.poster_path, 400, 600)
            poster = Image.open(io.BytesIO(resp.content))
            poster.load()
        except ServerError as exc:
            if exc.kind != "not_found":
                raise
            log.info("No poster for %s: %s", show.title, exc)
        except OSError as exc:
            log.info("The poster for %s can't be read: %s", show.title, exc)
    return theme_from_poster(poster, show.genres or [], get_registry())


def ensure_theme(db: Session, show: Show, client: ServerClient | None) -> ThemeRow:
    row = show.theme
    if row is not None and row.title_color:
        return row
    try:
        look = poster_look(show, client)
    except ServerError as exc:
        log.info("No poster for %s: %s", show.title, exc)
        look = poster_look(show, None)
    return put_look(db, show, look)


def put_look(db: Session, show: Show, values: dict) -> ThemeRow:
    """Keep an automatic look (`poster_look`) as the show's."""
    row = show.theme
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


def user_defaults(db: Session | None, fonts: FontRegistry) -> dict:
    """The user's default title style (Settings -> Title style and fonts): only the fields that differ
    from the built-in ones (style.DEFAULT_KEYS). Empty when none are set."""
    if db is None:
        return {}
    raw = settings_store.get(db, settings_store.STYLE_DEFAULTS_KEY)
    if not raw:
        return {}
    try:
        return style_mod.clean_defaults(json.loads(raw), fonts)
    except (ValueError, TypeError, AttributeError):
        return {}


def put_user_defaults(db: Session, values: dict, fonts: FontRegistry) -> dict:
    clean = style_mod.clean_defaults(values, fonts)
    if clean:
        settings_store.put(db, settings_store.STYLE_DEFAULTS_KEY, json.dumps(clean))
    else:
        settings_store.delete(db, settings_store.STYLE_DEFAULTS_KEY)
    return clean


def effective_style(row: ThemeRow, fonts: FontRegistry) -> dict:
    """The show's full title style: saved style (AI or hand-made) over the automatic one. The
    automatic one is the built-in style with the user's defaults on top (Settings -> Title style
    and fonts), so a show with no saved style of its own follows them; a saved style keeps its own values."""
    user = user_defaults(object_session(row), fonts)
    base = style_mod.defaults(row.title_font if fonts.has(row.title_font) else fonts.for_genres([]), row.title_color or OFF_WHITE, fonts, user)
    saved = (row.label_style or {}).get("style")
    return style_mod.normalize(saved, base, fonts) if saved else base


# Style settings one episode may change by hand in the editor (Card.style_overrides).
# Everything else (label wording format, where the style came from) stays show-wide.
OVERRIDE_KEYS = (
    "title_font", "title_weight", "title_case", "title_color", "title_tracking", "title_scale", "label_scale",
    "label_font", "label_weight", "label_case", "label_color", "label_tracking", "label_position", "label_bold",
    "effect", "effect_color",
)


def clean_overrides(raw: dict | None, show_style: dict, fonts: FontRegistry) -> dict:
    """Keep only valid overrides that actually differ from the show's style."""
    raw = {k: v for k, v in (raw or {}).items() if k in OVERRIDE_KEYS and v is not None}
    if not raw:
        return {}
    merged = style_mod.normalize(raw, show_style, fonts)
    return {k: merged[k] for k in OVERRIDE_KEYS if k in raw and merged[k] != show_style[k]}


def card_style(row: ThemeRow, fonts: FontRegistry, overrides: dict | None = None) -> dict:
    """One episode's style: the show's style with that episode's own overrides on top."""
    show_style = effective_style(row, fonts)
    extra = clean_overrides(overrides, show_style, fonts)
    return {**show_style, **extra} if extra else show_style


def layout_theme_for(style: dict, overrides: dict | None = None) -> Theme:
    theme = style_mod.to_theme(style)
    if overrides and "title_color" in overrides:
        # A colour picked by hand for this episode is used exactly, like a hand-made show style.
        theme = dataclasses.replace(theme, title_color=style["title_color"])
    return theme


def title_scale(row: ThemeRow) -> float:
    return effective_style(row, get_registry())["title_scale"]


def to_layout_theme(row: ThemeRow, fonts: FontRegistry) -> Theme:
    return style_mod.to_theme(effective_style(row, fonts))


def episode_label(row: ThemeRow, fonts: FontRegistry, season: int, number: int | None) -> str:
    return style_mod.format_label(effective_style(row, fonts)["label_format"], season, number)


def save_style(row: ThemeRow, style: dict) -> None:
    """Keep a style for the show (`locked` says it has one of its own)."""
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
