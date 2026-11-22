"""Ask the AI model to read the title lettering off a show's poster (one request per show)."""

from __future__ import annotations

import io

from PIL import Image

from .layout_ai import extract_json, said
from .providers import AIError, ModelConfig, ask_vision

SYSTEM = (
    "You are the title designer for FrameTxt, which writes each episode's title on its thumbnail. "
    "Your job is to copy the lettering of the show's title exactly as it appears on its poster, so episode "
    "titles look like they belong to the show. Reply with a single JSON object and nothing else."
)

PROMPT = """The image shows the poster of the TV show "{title}" ({genres}).{which}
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

{own}Reply exactly with keys: title_font, title_weight, title_case, title_tracking, title_color, effect, effect_color,
label_font, label_weight, label_color, label_case, label_tracking, reason."""


OWN = """
Below the poster are fonts the user added to FrameTxt, each a grey name above a sample: {names}.
If one of them matches the poster's title lettering more closely than any Google Fonts family, use its exact
name as title_font. Otherwise ignore them.

"""


RETRY = """

Reply with the JSON object only: start with { and end with }, with no other text before or after it."""


def _why(reply: str, meta: dict) -> str:
    """Why the reply couldn't be used, in plain words, with what the model said."""
    if not (reply or "").strip():
        return "it sent an empty reply twice. Try another model, or one that can read images."
    if meta.get("cut_off"):
        return f"its reply was cut off before the style was complete. It said: \u201c{said(reply)}\u201d"
    return f"it didn't answer with the style, twice. It said: \u201c{said(reply)}\u201d"


def design_image(posters: list[Image.Image], samples: list[Image.Image] | None = None) -> bytes:
    """Up to two posters (2:3) side by side on a dark background, 600 px tall; under them, a
    sample of each of your own fonts (already drawn, `samples`)."""
    posters = posters[:2]
    samples = samples or []
    width = 420 * max(1, len(posters))
    if samples:
        width = max(width, 840)
    height = 600 + sum(s.height for s in samples)
    canvas = Image.new("RGB", (width, height), (16, 16, 16))
    left = (width - 420 * max(1, len(posters))) // 2
    for i, p in enumerate(posters):
        p = p.convert("RGB")
        p.thumbnail((400, 600))
        canvas.paste(p, (left + i * 420 + (410 - p.width) // 2, (600 - p.height) // 2))
    y = 600
    for s in samples:
        s = s.convert("RGB")
        if s.width > width:
            s.thumbnail((width, s.height))
        canvas.paste(s, (0, y))
        y += s.height
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def design_style(
    cfg: ModelConfig, title: str, genres: list[str], posters: list[Image.Image], own: list[tuple[str, Image.Image]] | None = None
) -> dict:
    """`own`: (name, sample) for each of your own fonts, shown under the poster so the model can
    pick one when it matches the lettering."""
    own = own or []
    names = ", ".join(f'"{n}"' for n, _ in own)
    prompt = PROMPT.format(title=title, genres=", ".join(genres) or "TV", which="", own=OWN.format(names=names) if own else "")
    image = design_image(posters, [s for _, s in own])
    meta: dict = {}
    reply = ask_vision(cfg, image, SYSTEM, prompt, meta)
    try:
        out = extract_json(reply)
    except AIError:
        # Some models describe the poster first, or get cut off: ask once more for the JSON alone.
        meta = {}
        reply = ask_vision(cfg, image, SYSTEM, prompt + RETRY, meta)
        try:
            out = extract_json(reply)
        except AIError as exc:
            raise AIError(_why(reply, meta), "bad_reply") from exc
    out["model"] = meta.get("model") or cfg.model  # shown in Title style: which model read the poster
    return out
