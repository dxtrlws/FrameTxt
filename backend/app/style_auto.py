"""Read a show's title style off its poster with the AI model.

Only runs when you ask for it in the show's Title style window ("Read the poster").
Laying out cards never calls this, so a layout without a saved style uses the poster
colour and the genre font."""

from __future__ import annotations

import io
import logging

from PIL import Image, ImageDraw
from sqlalchemy.orm import Session

from . import gfonts
from . import style as style_mod
from .ai.providers import AIError, ModelConfig
from .ai.style_ai import design_style, match_style
from .fonts import get_registry, own_families
from .models import Show
from .models import Theme as ThemeRow
from .servers.base import ServerClient, ServerError
from .theme import effective_style

log = logging.getLogger("frametxt.style")


def posters(show: Show, client: ServerClient | None) -> list[Image.Image]:
    """The show's own poster, so a show's title style is the same in every season.
    Only if the show has no poster is the latest season's poster used instead."""
    if client is None:
        return []
    paths = [show.poster_path] if show.poster_path else []
    if not paths:
        try:
            seasons = client.season_posters(show.remote_id)
            latest = max((n for n in seasons if n > 0), default=None)
            if latest is not None:
                paths.append(seasons[latest])
        except ServerError as exc:
            log.info("No season posters for %s: %s", show.title, exc)
    out = []
    for path in paths:
        try:
            img = Image.open(io.BytesIO(client.image(path, 600, 900).content))
            img.load()
            out.append(img)
        except (ServerError, OSError):
            continue
    return out


MAX_OWN_FONTS = 12  # keeps the request small


def own_font_samples(text: str) -> list[tuple[str, Image.Image]]:
    """(name, picture) for each of your own fonts: its name in small grey letters above the show's
    title drawn in it, for the AI to compare with the poster."""
    reg = get_registry()
    label = reg.font(reg.label_family(), 16, 500)
    out = []
    for fam in own_families(reg)[:MAX_OWN_FONTS]:
        try:
            font = reg.font(fam.name, 44, fam.title_weight)
        except OSError:
            continue
        sample = text or fam.name
        w = int(min(1600, max(label.getlength(fam.name), font.getlength(sample)) + 24))
        img = Image.new("RGB", (max(w, 200), 104), (16, 16, 16))
        draw = ImageDraw.Draw(img)
        draw.text((12, 4), fam.name, font=label, fill=(150, 150, 150))
        draw.text((12, 26), sample, font=font, fill=(240, 240, 240))
        out.append((fam.name, img))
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


def design(db: Session, show: Show, row: ThemeRow, client: ServerClient | None, cfg: ModelConfig) -> tuple[dict, list[str]]:
    """One AI request, or two when the first answer can't be read: the poster's lettering as a style (not saved). Raises AIError."""
    imgs = posters(show, client)
    if not imgs:
        raise AIError("No poster to read the lettering from", kind="no_poster")
    raw = design_style(cfg, show.title, show.genres or [], imgs, own_font_samples(show.title))
    raw.pop("label_format", None)  # the AI styles the lettering; the S/E wording stays
    raw["source"] = "ai"
    notes = install_fonts(raw)
    fonts = get_registry()
    return style_mod.normalize(raw, effective_style(row, fonts), fonts), notes


def match(
    db: Session, show: Show, row: ThemeRow, refs: list[str], client: ServerClient, cfg: ModelConfig
) -> tuple[dict, list[str]]:
    """One AI request: the title style closest to an artist's cards (their pictures on the media server, `refs`).
    Not saved. The label's wording comes along here, unlike `design`: matching it is the point, and nothing changes
    until "Use this style"."""
    base = effective_style(row, get_registry())
    title, own = show.title, own_font_samples(show.title)
    db.commit()  # no open transaction while the server and the model answer
    cards = []
    for ref in refs:
        try:
            img = Image.open(io.BytesIO(client.image(ref, 960, 540).content))
            img.load()
            cards.append(img)
        except (ServerError, OSError) as exc:
            log.info("%s: couldn't read an artist's card (%s)", title, exc)
    if not cards:
        raise AIError("The artist's cards couldn't be read from the media server", kind="no_cards")
    positions = [p for p in style_mod.TEXT_POSITIONS if p != "auto"]
    labels = {k: style_mod.format_label(v, 3, 6) for k, v in style_mod.LABEL_PRESETS.items()}
    raw = match_style(cfg, title, cards, positions, labels, own)
    raw["label_format"] = style_mod.LABEL_PRESETS.get(str(raw.pop("label", "")), base["label_format"])
    raw["scrim_style"] = raw.pop("shading", None)
    raw["scrim_strength"] = None
    raw["source"] = "ai"
    notes = install_fonts(raw)
    fonts = get_registry()
    return style_mod.normalize(raw, base, fonts), notes
