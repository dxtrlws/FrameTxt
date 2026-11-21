"""Title art: the episode title drawn by an image model in the lettering style of the show's
logo on its poster (like a designer would in Photoshop), cut out onto a transparent background.

- Only runs when asked from a show's Title style window (a sample, or "Use for all episodes" /
  "Draw title art"). Laying out cards on its own never calls the image model.
- After the show's sample is approved, every episode is drawn with the poster and the
  sample as references, so the lettering stays the same across the show.
- The AI model (if one reads images) reads the art back; a misspelt title is drawn once more,
  and if it is still wrong the card keeps the font title and is flagged `title_art_failed`.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crypto, settings_store
from .ai.image_gen import (
    DEFAULT_IMAGE_MODELS,
    IMAGE_PROVIDERS,
    LOCAL_PROVIDERS,
    ImageModelConfig,
    generate_image,
)
from .ai.layout_ai import extract_json
from .ai.providers import AIError, ModelConfig, ask_vision
from .models import AIModel

log = logging.getLogger("frametxt.title_art")

MAX_ART_WIDTH = 1600


class TitleArtError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


# -- settings ----------------------------------------------------------------------


def image_model_config(db: Session) -> ImageModelConfig | None:
    """The saved image model, or None when title art is off."""
    provider = settings_store.get(db, settings_store.IMAGE_PROVIDER_KEY)
    if provider not in IMAGE_PROVIDERS:
        return None
    model = settings_store.get(db, settings_store.IMAGE_MODEL_KEY) or DEFAULT_IMAGE_MODELS[provider]
    if not model:
        return None
    key = settings_store.get(db, settings_store.IMAGE_API_KEY) or reuse_key(db, provider)
    return ImageModelConfig(
        provider=provider,
        model=model,
        api_key=key,
        base_url=settings_store.get(db, settings_store.IMAGE_BASE_URL_KEY),
        quality=settings_store.get(db, settings_store.IMAGE_QUALITY_KEY) or "medium",
        timeout=600.0 if provider in LOCAL_PROVIDERS else 180.0,  # local GPUs can be slow
    )


def reuse_key(db: Session, provider: str) -> str | None:
    """The API key of a saved AI model from the same company (so it needn't be typed twice)."""
    for m in db.scalars(select(AIModel).order_by(AIModel.is_default.desc(), AIModel.id)):
        if not m.api_key:
            continue
        if provider in LOCAL_PROVIDERS:
            return None
        if provider == "google" and m.provider == "google":
            return crypto.decrypt(m.api_key)
        if provider == "openai" and m.provider == "openai_compatible" and (not m.base_url or "api.openai.com" in m.base_url):
            return crypto.decrypt(m.api_key)
    return None


# -- prompt ------------------------------------------------------------------------


def _spelled(text: str) -> str:
    return " ".join("[space]" if ch == " " else ch for ch in text)


def _posters_line(n_posters: int) -> str:
    return "it shows the show's poster." if n_posters else ""


def _lines_hint(text: str) -> str:
    return " Set the title on two lines, balanced, centred." if len(text) > 14 else " Set the title on one line."


def _label_part(label: str | None, position: str) -> str:
    """The season/episode line ("S01 · E01") is drawn in the same artwork so it matches the title."""
    if not label:
        return ""
    where = "below" if position == "below" else "above"
    return (
        f'\nAlso set the small season/episode line "{label}" {where} the title, centred on it, about one third of the '
        "title's letter height, in the same style family as the logo (the same colours, material and effects, a little "
        f"simpler, with slightly wider letter spacing). Spell it exactly: {_spelled(label)} (keep the dot)."
    )


def _words(text: str, label: str | None) -> str:
    return f'"{label}" and "{text}"' if label else f'"{text}"'


def build_prompt(
    text: str,
    show_title: str,
    has_sample: bool,
    transparent: bool,
    key_hex: str,
    sample_text: str | None = None,
    n_posters: int = 1,
    label: str | None = None,
    label_position: str = "above",
    sample_label: str | None = None,
) -> str:
    """Cloud image models. Without a sample: copy the logo off the poster. With the show's approved
    sample: edit the sample, swapping only the words, so every episode looks the same."""
    background = (
        "Transparent background: only the lettering is visible."
        if transparent
        else f"Flat, solid {key_hex} background everywhere around the lettering (no gradient, no shadow on it, no texture)."
    )
    only = f"Only these words ({_words(text, label)}): no other text, no show name, no people, no scenery, no frame, no border."
    if has_sample:
        reads = " / ".join(x for x in (sample_label, sample_text) if x)
        was = f' (it reads "{reads}")' if reads else ""
        posters = f"\nImage 2 is only for reference if a letter isn't in image 1: {_posters_line(n_posters)}" if n_posters else ""
        new = f'the season/episode line "{label}" and the episode title "{text}"' if label else f'the episode title "{text}"'
        small = ", and the same size and position of the small season/episode line" if label else ""
        return (
            f"Image 1 is the approved title art for the TV show \"{show_title}\"{was}. Edit it: replace its words with "
            f"{new}. Keep the design identical to image 1: the same letter shapes, stroke weight, letter height, letter "
            f"spacing, capitalisation, fill, colours, texture, outline, bevel, glow and lighting{small}, as if the same "
            "designer set both in the same Photoshop file with the same layer styles. "
            f"Change only which letters appear.{posters}\n"
            f"Spell the title exactly, letter by letter: {_spelled(text)}\n"
            f"{only}{_lines_hint(text)} {background}"
        )
    return (
        f"The image: {_posters_line(n_posters)}\nDesign the episode title \"{text}\" for the TV show \"{show_title}\" as a "
        "title graphic in exactly the same graphic style as the show's title logo on the poster: the same letter shapes "
        "and proportions, the same material and fill (for example metal, gradient, texture, paint), the same outline, "
        "bevel, glow, lighting and capitalisation. It must look like a designer made it in Photoshop to match the logo."
        f"{_label_part(label, label_position)}\n"
        f"Spell the title exactly, letter by letter: {_spelled(text)}\n"
        f"{only}{_lines_hint(text)} The title fills most of the width. {background}"
    )


def build_local_prompt(
    text: str, description: str, key_hex: str, has_sample: bool = False, label: str | None = None, label_position: str = "above"
) -> str:
    """For local models, which can't see the poster: a short, concrete prompt. With the show's
    approved sample attached (servers that take an input image), it asks for an edit of it."""
    lines = "two lines" if len(text) > 14 else "one line"
    keep = (
        "Edit the input image: keep its lettering design identical (letter shapes, weight, height, spacing, "
        "fill, colours, outline, glow, and the small season/episode line) and change only the words. "
        if has_sample
        else ""
    )
    small = ""
    if label:
        where = "below" if label_position == "below" else "above"
        small = f'With the small line "{label}" {where} it, one third of the height, same style, spelled exactly {_spelled(label)}. '
    return (
        f'{keep}Title graphic of the words "{text}" ({lines}, centred, filling most of the width), '
        f"lettered like this TV show logo: {description.strip()} {small}"
        f"Only the words {_words(text, label)}, title spelled exactly {_spelled(text)}. No other text, no people, no scenery, "
        f"no frame. Flat solid {key_hex} background, no gradient, no shadow on the background. Sharp, clean, high detail."
    )


LOGO_SYSTEM = (
    "You describe lettering for a graphic designer. Reply with plain text only: one paragraph, at most 70 words."
)
LOGO_PROMPT = (
    "The image shows a TV show's poster. Describe only how the show's TITLE LOGO is lettered, so an image "
    "model that can't see the poster can draw other words in the same style: letter shapes (serif, sans, "
    "condensed, script, hand-drawn), weight, capitals or not, letter spacing, fill (flat colour, gradient, metal, "
    "texture) with colours as names and hex codes, outline, bevel, glow, shadow, and any distinctive details. "
    "Don't mention the words of the title, the people or the background."
)


def describe_logo(check: ModelConfig | None, posters: list[Image.Image], style: dict | None = None) -> str:
    """Words describing the logo's lettering, for local image models (one AI request per show).
    Without an AI model that reads images, falls back to the show's saved title style."""
    if check is not None and posters:
        buf = io.BytesIO()
        Image.open(io.BytesIO(references(posters))).convert("RGB").save(buf, "JPEG", quality=90)
        try:
            text = ask_vision(check, buf.getvalue(), LOGO_SYSTEM, LOGO_PROMPT).strip()
            if len(text) > 20:
                return text[:700]
        except AIError as exc:
            log.info("Couldn't describe the logo: %s", exc)
    s = style or {}
    case = {"upper": "all capital letters", "title": "title case"}.get(s.get("title_case", ""), "")
    effect = {"glow": "with a soft glow", "shadow": "with a drop shadow", "outline": "with an outline"}.get(s.get("effect", ""), "")
    parts = [f"{s.get('title_font', 'bold sans-serif')} style letters", case, f"colour {s.get('title_color', '#FFFFFF')}", effect]
    return ", ".join(p for p in parts if p) + "."


# -- cutting out -------------------------------------------------------------------


def _key_color(arr: np.ndarray) -> np.ndarray:
    """The background colour: the median of the four corner patches."""
    h, w = arr.shape[:2]
    p = max(4, min(h, w) // 40)
    corners = np.concatenate([arr[:p, :p], arr[:p, -p:], arr[-p:, :p], arr[-p:, -p:]]).reshape(-1, 3)
    return np.median(corners, axis=0)


def pick_key_hex(title_color: str | None) -> str:
    """A background colour far from the lettering: green unless the lettering is greenish."""
    if title_color and re.fullmatch(r"#[0-9A-Fa-f]{6}", title_color):
        r, g, b = (int(title_color[i : i + 2], 16) for i in (1, 3, 5))
        if g > 120 and g > r + 30 and g > b + 30:
            return "#FF00FF"
    return "#00FF00"


def cut_out(data: bytes) -> Image.Image:
    """RGBA art trimmed to the lettering. Uses the image's own transparency if it has any,
    otherwise keys out the flat background colour (with soft, de-spilled edges)."""
    img = Image.open(io.BytesIO(data))
    img.load()
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    alpha = arr[..., 3] / 255.0
    if (alpha < 0.5).mean() < 0.05:  # no real transparency: key out the background
        rgb = arr[..., :3]
        key = _key_color(rgb)
        dist = np.sqrt(((rgb - key) ** 2).sum(axis=-1))
        alpha = np.clip((dist - 40.0) / 90.0, 0.0, 1.0)
        a = np.maximum(alpha, 1e-3)[..., None]
        rgb = np.clip((rgb - (1.0 - a) * key) / a, 0, 255)  # remove the background tint from soft edges
        arr = np.dstack([rgb, alpha * 255.0])
    out = Image.fromarray(arr.astype(np.uint8), "RGBA")
    a8 = np.asarray(out)[..., 3]
    ys, xs = np.nonzero(a8 > 12)
    if len(xs) == 0:
        raise TitleArtError("The image model drew nothing usable", "art_empty")
    if (a8 > 12).mean() > 0.85:
        raise TitleArtError("The image model didn't leave a clean background around the lettering", "art_background")
    pad = 6
    box = (max(0, xs.min() - pad), max(0, ys.min() - pad), min(out.width, xs.max() + pad + 1), min(out.height, ys.max() + pad + 1))
    out = out.crop(box)
    if out.width > MAX_ART_WIDTH:
        out = out.resize((MAX_ART_WIDTH, round(out.height * MAX_ART_WIDTH / out.width)), Image.Resampling.LANCZOS)
    return out


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _on_grey(art: Image.Image) -> bytes:
    bg = Image.new("RGBA", (art.width + 40, art.height + 40), (110, 110, 110, 255))
    bg.alpha_composite(art, (20, 20))
    buf = io.BytesIO()
    bg.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


# -- spelling check ----------------------------------------------------------------


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def spelled_right(seen: str, text: str, label: str | None) -> bool:
    """The art reads as the title (and the S/E line, above or below it); punctuation ignored."""
    n, t = _norm(seen), _norm(text)
    if not label:
        return n == t
    lab = _norm(label)
    return n in (lab + t, t + lab)


def reads_as(check: ModelConfig, art: Image.Image) -> str:
    reply = ask_vision(
        check,
        _on_grey(art),
        "You read text in images exactly as written. Reply with a single JSON object and nothing else.",
        'What words are written in this image? Copy them letter by letter. Reply {"text": "..."}.',
    )
    try:
        return str(extract_json(reply).get("text", ""))
    except AIError:
        return reply


# -- drawing -----------------------------------------------------------------------


@dataclass
class Drawn:
    art: Image.Image
    flags: list[str] = field(default_factory=list)
    tries: int = 1
    read_back: str | None = None
    label: str | None = None  # the S/E line drawn into the art (None: the card types it)


def references(posters: list[Image.Image]) -> bytes:
    """The posters side by side (PNG) as one reference image."""
    posters = posters[:2]
    canvas = Image.new("RGB", (700 * max(1, len(posters)), 1050), (16, 16, 16))
    for i, p in enumerate(posters):
        p = p.convert("RGB")
        p.thumbnail((680, 1050))
        canvas.paste(p, (i * 700 + (690 - p.width) // 2, (1050 - p.height) // 2))
    return to_png(canvas)


def draw(
    cfg: ImageModelConfig,
    *,
    text: str,
    show_title: str,
    posters: list[Image.Image],
    sample: Image.Image | None = None,
    check: ModelConfig | None = None,
    title_color: str | None = None,
    description: str | None = None,
    seed: int | None = None,
    sample_text: str | None = None,
    label: str | None = None,
    label_position: str = "above",
    sample_label: str | None = None,
) -> Drawn:
    """Draw `text` as title art. Raises TitleArtError (or AIError from the image model).

    Cloud models get the poster (and the show's sample) as references. Local models only take
    text, so they get `description` (from describe_logo) and a fixed per-show `seed`."""
    key_hex = pick_key_hex(title_color)
    transparent = cfg.provider == "openai"
    if cfg.takes_references:
        if not posters and sample is None:
            raise TitleArtError("No poster to copy the lettering from", "no_poster")
        # With a sample, it goes first: the model edits it rather than redesigning from the poster.
        refs = [to_png(sample)] if sample is not None else []
        if posters:
            refs.append(references(posters))
        prompt = build_prompt(
            text, show_title, sample is not None, transparent, key_hex, sample_text=sample_text, n_posters=min(1, len(posters)),
            label=label, label_position=label_position, sample_label=sample_label,
        )
    else:
        if not description:
            raise TitleArtError("No description of the logo for the local image model", "no_description")
        # Same description and seed for every episode; the sample is attached too, for servers
        # that take an input image (others ignore it or are asked again without it).
        refs = [to_png(sample)] if sample is not None else []
        prompt = build_local_prompt(text, description, key_hex, has_sample=sample is not None, label=label, label_position=label_position)
    last: Drawn | None = None
    for attempt in (1, 2):
        try_seed = None if seed is None else seed + attempt - 1
        art = cut_out(generate_image(cfg, prompt, refs, transparent=transparent, seed=try_seed))
        if check is None:
            return Drawn(art, ["title_art_unchecked"], attempt, label=label)
        try:
            seen = reads_as(check, art)
        except AIError as exc:
            log.info("Couldn't check the title art spelling: %s", exc)
            return Drawn(art, ["title_art_unchecked"], attempt, label=label)
        if spelled_right(seen, text, label):
            return Drawn(art, [], attempt, seen, label=label)
        log.info("Title art for %r read as %r (try %d)", text, seen, attempt)
        last = Drawn(art, ["title_art_misspelt"], attempt, seen, label=label)
    assert last is not None
    raise TitleArtError(f'The image model spelt it "{last.read_back}" twice', "misspelt")
