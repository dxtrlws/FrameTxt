"""Ask the AI model to read the title lettering off a show's poster (one request per show)."""

from __future__ import annotations

import io

from PIL import Image

from .layout_ai import extract_json
from .providers import ModelConfig, ask_vision

SYSTEM = (
    "You are the title designer for FrameTxt, which writes each episode's title on its thumbnail. "
    "Your job is to copy the lettering of the show's title exactly as it appears on its poster, so episode "
    "titles look like they belong to the show. Reply with a single JSON object and nothing else."
)

PROMPT = """The image shows the poster(s) of the TV show "{title}" ({genres}).{which}
Look closely at how the show's title is lettered on the poster and copy that lettering for the episode titles.

Report:
- title_font: the Google Fonts family that looks most like the poster's title lettering. Match its shape:
  wide geometric sans (Questrial, Lexend, Josefin Sans, Montserrat, Syncopate), condensed (Bebas Neue, Anton,
  Oswald, Fjalla One), serif (Playfair Display, Cinzel, Cormorant Garamond, DM Serif Display), brush and marker
  (Permanent Marker, Rubik Wet Paint, Kaushan Script), slab (Roboto Slab, Arvo), retro (Monoton, Righteous),
  horror (Creepster, Nosifer), typewriter (Special Elite), and so on. Use the exact family name from fonts.google.com.
- title_weight (100-900): as heavy or light as the poster's lettering.
- title_case: "upper" if the poster title is all capitals, "title" if Title Case, "as_is" if lower case.
- title_tracking: letter spacing in em (-0.02 to 0.3); widely spaced capitals are about 0.08-0.15.
- title_color: the hex colour of the poster's title lettering itself (often white, a metallic, or one bold colour).
- effect: "none", "shadow", "glow" or "outline" (only what the poster's title has) and effect_color (hex).
- label_font, label_weight, label_color, label_case, label_tracking: style for a small "S02 · E01" line that goes
  with the title (usually a clean sans or the same font, lighter and smaller).
- reason: one short sentence describing the poster lettering you copied.

Reply exactly with keys: title_font, title_weight, title_case, title_tracking, title_color, effect, effect_color,
label_font, label_weight, label_color, label_case, label_tracking, reason."""


def design_image(posters: list[Image.Image]) -> bytes:
    """Up to two posters (2:3) side by side on a dark background, 600 px tall."""
    posters = posters[:2]
    canvas = Image.new("RGB", (420 * max(1, len(posters)), 600), (16, 16, 16))
    for i, p in enumerate(posters):
        p = p.convert("RGB")
        p.thumbnail((400, 600))
        canvas.paste(p, (i * 420 + (410 - p.width) // 2, (600 - p.height) // 2))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def design_style(cfg: ModelConfig, title: str, genres: list[str], posters: list[Image.Image]) -> dict:
    which = (
        " Left: the show poster. Right: the latest season's poster; if their lettering differs, follow the season poster."
        if len(posters) > 1
        else ""
    )
    prompt = PROMPT.format(title=title, genres=", ".join(genres) or "TV", which=which)
    reply = ask_vision(cfg, design_image(posters), SYSTEM, prompt)
    return extract_json(reply)
