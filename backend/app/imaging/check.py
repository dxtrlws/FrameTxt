"""The rules the automatic layout follows, checked on a hand-edited card, and how readable it is.

The editor in the browser lets you drag the text anywhere. The server checks every edit
against the same rules and shows what it breaks, but a hand edit is always saved
(changed Nov 21, 2026: it used to be refused). The rules:
- 5% margins on the left, right and bottom; never in the top part of the card;
- the text block at most 40% of the width (50% for a title that doesn't fit two lines in 40%
  at the show's size, so it keeps that size instead of shrinking);
- no text over a detected face.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from PIL import Image

from ..fonts import FontRegistry, ascent
from .color import contrast, hex_to_rgb, luminance, rgb_to_hex
from .faces import Box
from .layout import (
    TARGET_CONTRAST,
    WIDE_MAX_WIDTH,
    _region,
    _relative_luminance_map,
    art_color_of,
    cap_height,
)
from .render import (
    CANVAS,
    apply_scrim,
    bold_part,
    cover,
    icon_part,
    line_start,
    line_width,
    text_px,
)

MARGIN = 0.05
TOP_LIMIT = 0.30  # nothing above this line (middle placements start lower than this)
SLACK = 0.006  # rounding room so an untouched automatic layout always passes


def visible_layers(doc: dict, art_ok: bool = True) -> list[dict]:
    """The layers that get drawn, with the same fallback as the renderer: when the title
    art can't be drawn, the typed title and S/E line hidden behind it come back."""
    layers = doc.get("layers", [])
    art = next((ly for ly in layers if ly.get("type") == "art" and not ly.get("hidden")), None)
    out = []
    for ly in layers:
        if ly.get("type") == "art":
            if ly is art and art_ok:
                out.append(ly)
            continue
        if ly.get("hidden") and not (ly.get("id") in ("title", "label") and art is not None and not art_ok):
            continue
        out.append(ly)
    return out


def layer_box(layer: dict, fonts: FontRegistry, size: tuple[int, int] = CANVAS) -> Box | None:
    """Where a text or art layer sits, as fractions: from the top of its capitals to its last baseline."""
    W, H = size
    if layer.get("type") == "art":
        return Box(float(layer["x"]), float(layer["y"]), float(layer["w"]), float(layer["h"]))
    if layer.get("type") != "text":
        return None
    px = text_px(layer["size"], H)
    font = fonts.font(layer.get("font"), px, layer.get("weight"))
    lines = layer.get("lines") or [layer.get("text", "")]
    tracking = float(layer.get("tracking", 0.0)) * px
    bold = bold_part(fonts, layer, px)
    icon = icon_part(layer, px, lines[0])
    width = max(line_width(font, ln, tracking, *((bold, icon) if i == 0 else (None, None))) for i, ln in enumerate(lines))
    first = float(layer["y"]) * H + ascent(font)
    last = first + (len(lines) - 1) * px * float(layer.get("line_height", 1.05))
    x = float(layer["x"]) * W
    left = line_start(x, width, layer.get("align", "left"))
    top = first - cap_height(font)
    return Box(left / W, top / H, width / W, (last - top) / H)


def text_block(doc: dict, fonts: FontRegistry, art_ok: bool = True) -> Box | None:
    boxes = [b for ly in visible_layers(doc, art_ok) if (b := layer_box(ly, fonts)) is not None]
    if not boxes:
        return None
    x0, y0 = min(b.x for b in boxes), min(b.y for b in boxes)
    x1, y1 = max(b.x1 for b in boxes), max(b.y1 for b in boxes)
    return Box(x0, y0, x1 - x0, y1 - y0)


def covers_face(block: Box, faces: list[Box] | None) -> bool:
    return any(block.overlap(f.padded(0.15)) > 0 for f in faces or [])


def problems(block: Box | None, faces: list[Box] | None = None, max_width: float | None = None) -> list[str]:
    """Plain-English rules the card doesn't follow (empty when it's fine)."""
    if block is None:
        return ["The card has no title."]
    out = []
    if block.x < MARGIN - SLACK:
        out.append("The text is too close to the left edge.")
    if block.x1 > 1 - MARGIN + SLACK:
        out.append("The text is too close to the right edge.")
    if block.y1 > 1 - MARGIN + SLACK:
        out.append("The text is too close to the bottom edge.")
    if block.y < TOP_LIMIT - SLACK:
        out.append("Text can't go in the top part of the card.")
    # The block's width comes from the title fit, not from dragging: 40%, or up to 50% for a
    # title that only fits at the show's size that way.
    wide = max_width or WIDE_MAX_WIDTH
    if block.w > wide + SLACK:
        out.append("The text is wider than half the card." if wide == WIDE_MAX_WIDTH else f"The text is wider than {round(wide * 100)}% of the card.")
    if covers_face(block, faces):
        out.append("The text covers a face.")
    return out


CENTER_SLACK = 0.03  # a bottom block whose middle is this close to the card's middle is "bottom centre"


def zone_of(block: Box) -> str:
    mid = block.x + block.w / 2
    bottom = block.y1 > 0.8
    if bottom and abs(mid - 0.5) <= CENTER_SLACK:
        return "bottom_center"
    side = "left" if mid < 0.5 else "right"
    return f"{'bottom' if bottom else 'middle'}_{side}"


def readability(doc: dict, still: Image.Image, block: Box, load_art: Callable[[int], Image.Image] | None = None) -> float:
    """Contrast of the title (or the title art's colour) against the card behind it, after the scrim."""
    layers = doc.get("layers", [])
    art_layer = next((ly for ly in layers if ly.get("type") == "art" and not ly.get("hidden")), None)
    color = None
    if art_layer is not None and load_art is not None:
        try:
            color = rgb_to_hex(art_color_of(load_art(art_layer.get("asset_id"))))
        except (OSError, LookupError, ValueError):
            color = None
    if color is None:
        title = next((ly for ly in layers if ly.get("id") == "title"), None)
        color = (title or {}).get("color", "#FFFFFF")
    small = cover(still, (480, 270))
    scrim = next((ly for ly in layers if ly.get("type") == "scrim" and not ly.get("hidden")), None)
    if scrim is not None:
        small = apply_scrim(small, scrim)
    lum = float(np.percentile(_region(_relative_luminance_map(small), block), 90))
    return round(contrast(luminance(hex_to_rgb(color)), lum), 2)


def is_readable(ratio: float) -> bool:
    return ratio >= TARGET_CONTRAST
