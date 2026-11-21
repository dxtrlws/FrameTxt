"""Read a show's title style off its poster with the AI model, automatically, once per show.

Runs the first time a show is laid out (and again if the default model changes after a
failure). Hand-made styles are never replaced."""

from __future__ import annotations

import io
import logging
import threading
from datetime import UTC, datetime

from PIL import Image
from sqlalchemy.orm import Session

from . import events, gfonts
from . import style as style_mod
from .ai.default import default_model_config
from .ai.providers import AIError, ModelConfig
from .ai.style_ai import design_style
from .fonts import get_registry
from .models import Show
from .models import Theme as ThemeRow
from .plex.client import PlexClient, PlexError
from .theme import effective_style, save_style

log = logging.getLogger("frametxt.style")
_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(show_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(show_id, threading.Lock())


def posters(show: Show, client: PlexClient | None) -> list[Image.Image]:
    """The show poster and, if Plex has one, the latest season's poster."""
    if client is None:
        return []
    paths = [show.poster_path] if show.poster_path else []
    try:
        seasons = client.season_posters(show.rating_key)
        latest = max((n for n in seasons if n > 0), default=None)
        if latest is not None and seasons[latest] not in paths:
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


def ensure_style(db: Session, show: Show, row: ThemeRow, client: PlexClient | None) -> None:
    """Give the show a poster-matched style if it has none yet and an AI model can read images."""
    saved = (row.label_style or {}).get("style")
    if saved:
        return
    cfg, name, _ = default_model_config(db)
    if cfg is None:
        return
    tried = (row.label_style or {}).get("style_attempt") or {}
    if tried.get("model") == name:
        return  # already failed with this model; the show page can retry
    with _lock(show.id):
        db.refresh(row)
        if (row.label_style or {}).get("style"):
            return  # another worker just did it
        try:
            style, notes = design(db, show, row, client, cfg)
        except AIError as exc:
            log.warning("Couldn't read the title style for %s: %s", show.title, exc)
            row.label_style = {**(row.label_style or {}), "style_attempt": {"model": name, "error": str(exc)[:200], "at": datetime.now(UTC).isoformat()}}
            events.log(db, "show", "style_failed", show.id, model=name, error=str(exc)[:200])
            db.commit()
            return
        save_style(row, style)
        events.log(db, "show", "style_designed", show.id, model=name, font=style["title_font"], color=style["title_color"], notes=notes)
        db.commit()
