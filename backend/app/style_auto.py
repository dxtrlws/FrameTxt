"""Read a show's title style off its poster with the AI model.

Only runs when you ask for it in the show's Title style window ("Read the poster now").
Laying out cards never calls this, so a layout without a saved style uses the poster
colour and the genre font."""

from __future__ import annotations

import io
import logging

from PIL import Image
from sqlalchemy.orm import Session

from . import gfonts
from . import style as style_mod
from .ai.providers import AIError, ModelConfig
from .ai.style_ai import design_style
from .fonts import get_registry
from .models import Show
from .models import Theme as ThemeRow
from .plex.client import PlexClient, PlexError
from .theme import effective_style

log = logging.getLogger("frametxt.style")


def posters(show: Show, client: PlexClient | None) -> list[Image.Image]:
    """The show's own poster, so a show's title style and title art are the same in every season.
    Only if the show has no poster is the latest season's poster used instead."""
    if client is None:
        return []
    paths = [show.poster_path] if show.poster_path else []
    if not paths:
        try:
            seasons = client.season_posters(show.rating_key)
            latest = max((n for n in seasons if n > 0), default=None)
            if latest is not None:
                paths.append(seasons[latest])
        except PlexError as exc:
            log.info("No season posters for %s: %s", show.title, exc)
    out = []
    for path in paths:
        try:
            img = Image.open(io.BytesIO(client.image(path, 600, 900).content))
            img.load()
            out.append(img)
        except (PlexError, OSError):
            continue
    return out


def install_fonts(raw: dict) -> list[str]:
    """Fetch the Google fonts a style names; drop (and report) ones that fail."""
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


def design(db: Session, show: Show, row: ThemeRow, client: PlexClient | None, cfg: ModelConfig) -> tuple[dict, list[str]]:
    """One AI request: the poster's lettering as a style (not saved). Raises AIError."""
    imgs = posters(show, client)
    if not imgs:
        raise AIError("No poster to read the lettering from", kind="no_poster")
    raw = design_style(cfg, show.title, show.genres or [], imgs)
    raw.pop("label_format", None)  # the AI styles the lettering; the S/E wording stays
    raw["source"] = "ai"
    notes = install_fonts(raw)
    fonts = get_registry()
    return style_mod.normalize(raw, effective_style(row, fonts), fonts), notes

