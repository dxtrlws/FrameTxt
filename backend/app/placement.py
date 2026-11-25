"""AI placement (built Nov 25, 2026; see docs/FrameTxt-Plan.md "AI placement").

Optional, per show, with a global default; the built-in rules are the default. When a show uses it,
each card's still *and* spot are chosen by the AI model from the candidates the rules allow (every
still of the episode × every spot that's clear of faces and readable), drawn small in the show's
style on one numbered contact sheet: one request per card. The rules take over, flagged, when
there's nothing to choose from or the model fails.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageDraw

from . import settings_store
from .ai.layout_ai import extract_json, said
from .ai.providers import AIError, ModelConfig, ask_vision
from .fonts import get_registry

MODES = ("rules", "ai")
SHOW_MODES = ("default", *MODES)
MAX_CANDIDATES = 12  # tiles on one contact sheet (4 × 3) that a vision model still reads well
TILE = (480, 270)
COLUMNS = 4
GAP = 12

SYSTEM = (
    "You are the designer for FrameTxt, which puts the episode title on TV episode thumbnails. "
    "You are shown numbered candidate thumbnails for one episode and pick the one that works best. "
    "Reply with a single JSON object and nothing else."
)


def global_mode(db) -> str:
    mode = settings_store.get(db, settings_store.PLACEMENT_KEY, "rules")
    return mode if mode in MODES else "rules"


def show_mode(style: dict) -> str:
    """The show's own choice: default (use the global one), rules or ai."""
    mode = style.get("placement", "default")
    return mode if mode in SHOW_MODES else "default"


def effective_mode(db, style: dict) -> str:
    mode = show_mode(style)
    return global_mode(db) if mode == "default" else mode


def uses_ai(db, style: dict) -> bool:
    """Will laying out this show's cards ask the AI model? Not when the show names one spot."""
    return effective_mode(db, style) == "ai" and style.get("text_position", "auto") == "auto"


def model_status(db) -> dict:
    """The default AI model for placement: its name, and why it can't be used (or None)."""
    from .ai.default import default_model_config

    cfg, name, why_not = default_model_config(db)
    if cfg is None:
        why_not = "cannot_read_images" if why_not == "ai_model_cannot_read_images" else "no_model"
    return {"model": name, "usable": cfg is not None, "why_not": why_not if cfg is None else None}


def show_style(show) -> dict:
    """The show's saved style (without the automatic theme), enough for placement."""
    from .fonts import get_registry
    from .theme import effective_style

    row = show.theme
    if row is None:
        return {"placement": "default", "text_position": "auto"}
    return effective_style(row, get_registry())


def show_info(db, show) -> dict:
    """For the show page and the cost warnings: who picks the spot for this show's cards."""
    style = show_style(show)
    status = model_status(db)
    return {
        "mode": show_mode(style),  # the show's own choice
        "default": global_mode(db),
        "fixed": style.get("text_position", "auto") != "auto",  # a fixed spot: the AI isn't asked
        "ai": uses_ai(db, style),
        **status,
    }


@dataclass
class Option:
    """One candidate: a still and a spot, with its finished card picture."""

    key: object  # what the caller needs back (its own still/spot record)
    picture: Image.Image


def contact_sheet(options: list[Option]) -> bytes:
    """The options as one numbered JPEG, 4 across."""
    rows = (len(options) + COLUMNS - 1) // COLUMNS
    cols = min(COLUMNS, len(options))
    w, h = TILE
    sheet = Image.new("RGB", (cols * w + (cols + 1) * GAP, rows * h + (rows + 1) * GAP), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    font = get_registry().font("Inter", 30, 800)  # falls back to a bundled font
    for i, opt in enumerate(options):
        x = GAP + (i % COLUMNS) * (w + GAP)
        y = GAP + (i // COLUMNS) * (h + GAP)
        sheet.paste(opt.picture.convert("RGB").resize(TILE, Image.LANCZOS), (x, y))
        draw.rectangle([x, y, x + 54, y + 46], fill=(255, 214, 0))
        draw.text((x + 27, y + 23), str(i + 1), fill=(0, 0, 0), anchor="mm", font=font)
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def prompt(show_title: str, episode_title: str, count: int) -> str:
    return (
        f'These are {count} numbered candidate thumbnails for an episode of "{show_title}" titled "{episode_title}". '
        "Each one is a different still from the episode, or the same still with the title in a different spot. "
        "Every candidate already keeps the text off faces and readable. Pick the single best thumbnail: "
        "a clear, sharp, well-lit still that represents the episode (not blurry, not mostly dark, no on-screen text), "
        "with the title sitting on calm background, not over a person, a hand, an important object or the main "
        "subject, ideally on the side the subject faces or moves toward. "
        'Reply with JSON only, in exactly this shape: {"pick": <number>, "reason": "<one short sentence>"}'
    )


@dataclass
class Choice:
    index: int  # 0-based into the options
    reason: str
    answered_by: str | None


def ask(cfg: ModelConfig, sheet: bytes, show_title: str, episode_title: str, count: int) -> Choice:
    """Ask the model to pick. Raises AIError (kind "bad_reply") when the answer isn't a number on the sheet."""
    meta: dict = {}
    reply = ask_vision(cfg, sheet, SYSTEM, prompt(show_title, episode_title, count), meta)
    data = extract_json(reply)
    pick = data.get("pick")
    try:
        n = int(pick)
    except (TypeError, ValueError):
        raise AIError(f"The model's answer wasn't a number on the sheet ({said(reply, 80)})", "bad_reply") from None
    if not 1 <= n <= count or isinstance(pick, bool):
        raise AIError(f"The model picked {pick}, which isn't on the sheet (1–{count})", "bad_reply")
    reason = " ".join(str(data.get("reason") or "").split())[:200]
    return Choice(n - 1, reason, meta.get("model"))
