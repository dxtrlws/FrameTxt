"""Ask the AI model to design a show's title style from its poster (one request per design)."""

from __future__ import annotations

import io

from PIL import Image

from ..imaging.render import cover
from .layout_ai import extract_json
from .providers import ModelConfig, ask_vision

SYSTEM = (
    "You are the title designer for FrameTxt, which writes each episode's title on its thumbnail. "
    "You design one lettering style per TV show that echoes the show's own logo and artwork, "
    "using fonts from Google Fonts. Reply with a single JSON object and nothing else."
)

PROMPT = """The image shows the poster of the TV show "{title}" ({genres}) on the left and an episode still on the right.
Design the episode-title lettering so it feels like it belongs to this show, the way the show's own logo is lettered on the poster.

Choose:
- title_font: the Google Fonts family closest to the logo lettering. Think broadly: brush and marker
  (Permanent Marker, Rubik Wet Paint, Rock Salt, Kaushan Script), condensed and bold (Bebas Neue, Anton, Oswald,
  Fjalla One), elegant serif (Playfair Display, Cinzel, Cormorant Garamond, DM Serif Display), retro (Monoton,
  Righteous, Bungee), horror (Creepster, Nosifer, Butcherman), typewriter (Special Elite), modern sans (Inter Tight,
  Montserrat, Space Grotesk). Use the exact family name as on fonts.google.com.
- title_weight (100-900), title_case ("upper", "title" or "as_is"), title_tracking (letter spacing in em, -0.02 to 0.2).
- title_color: a hex colour taken from the logo or poster that stays readable on a darkened photo.
- The small season/episode line (it reads like "S02 · E01"; keep its wording, just style it): label_font (Google Fonts
  family, usually a clean sans), label_weight, label_color (hex), label_case, label_tracking (0 to 0.3),
  label_position ("above" or "below" the title).
- effect: "none", "shadow", "glow" or "outline", and effect_color (hex) — subtle, only if the logo has one.
- reason: one short sentence on what you matched.

Reply exactly with keys: title_font, title_weight, title_case, title_tracking, title_color, label_font,
label_weight, label_color, label_case, label_tracking, label_position, effect, effect_color, reason."""


def design_image(poster: Image.Image | None, still: Image.Image | None) -> bytes:
    """Poster (2:3) and still (16:9) side by side, 1600x600."""
    canvas = Image.new("RGB", (1600, 600), (16, 16, 16))
    if poster is not None:
        p = poster.convert("RGB")
        p.thumbnail((400, 600))
        canvas.paste(p, ((400 - p.width) // 2, (600 - p.height) // 2))
    if still is not None:
        canvas.paste(cover(still, (1160, 600)), (430, 0))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def design_style(cfg: ModelConfig, title: str, genres: list[str], poster: Image.Image | None, still: Image.Image | None) -> dict:
    prompt = PROMPT.format(title=title, genres=", ".join(genres) or "TV")
    reply = ask_vision(cfg, design_image(poster, still), SYSTEM, prompt)
    return extract_json(reply)

