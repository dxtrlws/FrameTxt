"""Draw a card from its layer document (background still, scrim, label, title or title art).

The same document drives the browser editor later, so everything is stored as
fractions of the canvas and this module turns it into pixels.
"""

from __future__ import annotations

import io
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..fonts import FontRegistry, advance, ascent
from .color import hex_to_rgb

CANVAS = (1920, 1080)


def cover(img: Image.Image, size: tuple[int, int] = CANVAS) -> Image.Image:
    """Scale and centre-crop to fill `size` (like CSS object-fit: cover)."""
    img = img.convert("RGB")
    W, H = size
    scale = max(W / img.width, H / img.height)
    w, h = max(W, round(img.width * scale)), max(H, round(img.height * scale))
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    left, top = (w - W) // 2, (h - H) // 2
    return img.crop((left, top, left + W, top + H))


def framed(img: Image.Image) -> Image.Image:
    """The part of the still that's on the card, at its own size: what `cover` keeps. Where a face or a calm corner is has to
    be looked for in this, or it's somewhere else on the card. A still that's (nearly) 16:9 is returned as it is."""
    w, h = img.size
    if abs(w * CANVAS[1] / (h * CANVAS[0]) - 1) < 0.01:
        return img
    keep_w, keep_h = min(w, round(h * CANVAS[0] / CANVAS[1])), min(h, round(w * CANVAS[1] / CANVAS[0]))
    left, top = (w - keep_w) // 2, (h - keep_h) // 2
    return img.crop((left, top, left + keep_w, top + keep_h))


# -- scrims ----------------------------------------------------------------------


def _corner(anchor: str) -> tuple[float, float]:
    x = 0.0 if anchor.endswith("left") else 0.5 if anchor.endswith("center") else 1.0
    y = 1.0 if anchor.startswith("bottom") else 0.5
    return x, y


def _smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _text_scrim(style: str, anchor: str, opacity: float, u: np.ndarray, v: np.ndarray, box: dict) -> np.ndarray:
    """A scrim sized to the text block, so only the area around the words darkens."""
    bx, by, bw, bh = float(box["x"]), float(box["y"]), float(box["w"]), float(box["h"])
    left = anchor.endswith("left")
    center = anchor.endswith("center")
    if style == "gradient" and anchor.startswith("bottom"):
        # Rises from the bottom edge to just above the text, and fades out sideways
        # a little past the end of the text, so it stays in its corner (or, centred,
        # spreads evenly to both sides).
        reach = (1.0 - by) + 0.03
        t = np.clip((1.0 - v) / (reach + 0.30), 0.0, 1.0)
        vert = 1.0 - _smoothstep(0.0, 1.0, t) ** 0.8  # long, even fade upward
        if center:
            dx = np.abs(u - (bx + bw / 2))
            edge = bw / 2
        else:
            dx = u if left else 1.0 - u
            edge = (bx + bw) if left else (1.0 - bx)
        side = 1.0 - _smoothstep(edge * 0.6, edge + 0.45, dx)
        return opacity * vert * side
    # Soft oval around the text, leaning toward the frame edge it sits on so it
    # reads as light falling off rather than a dark patch, with a long feathered edge.
    cx = bx + bw / 2
    if not center:
        cx = cx - (cx - 0.0) * 0.35 if left else cx + (1.0 - cx) * 0.35
    cy = by + bh / 2
    if anchor.startswith("bottom"):
        cy = cy + (1.0 - cy) * 0.35
    rx, ry = bw * 1.1 + 0.20, bh * 1.3 + 0.22
    d = np.sqrt(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2)
    # Gaussian-like falloff with a long tail: no visible edge, easy on the eyes.
    return opacity * np.exp(-2.4 * d * d) * (1.0 - _smoothstep(0.9, 1.5, d))


def scrim_alpha(
    style: str, anchor: str, opacity: float, size: tuple[int, int], extent: float = 1.0, box: dict | None = None
) -> np.ndarray:
    """Alpha mask (H×W, 0..1). With `box` (the text block) the scrim is sized to the
    text; without it (cards made before that change) it's sized to the frame."""
    W, H = size
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = xs / max(1, W - 1), ys / max(1, H - 1)
    if box and style in ("vignette", "gradient"):
        return _text_scrim(style, anchor, opacity, u, v, box).astype(np.float32)
    cx, cy = _corner(anchor)
    bottom = anchor.startswith("bottom")
    if style == "vignette":
        rx, ry = (0.75 * extent, 0.95 * extent) if bottom else (0.60 * extent, 0.85 * extent)
        d = np.sqrt(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2)
        a = np.interp(d, [0.0, 0.45, 0.75], [opacity, opacity * 0.49, 0.0])
    elif style == "gradient":
        t = (1.0 - v) if bottom or cx == 0.5 else (u if cx == 0.0 else 1.0 - u)
        stops = [x * extent for x in ([0.0, 0.20, 0.48] if bottom else [0.0, 0.22, 0.50])]
        a = np.interp(t, stops, [opacity, opacity * 0.625, 0.0])
    elif style == "band":
        # Solid behind the text out to `extent` (a fraction of the frame), then fades.
        t = (1.0 - v) if bottom or cx == 0.5 else (u if cx == 0.0 else 1.0 - u)
        a = np.interp(t, [0.0, extent, min(1.0, extent + 0.35)], [opacity, opacity, 0.0])
    elif style == "soft" and cx == 0.5:
        # Centred at the bottom: a low glow that rises highest behind the middle.
        t = 0.5 * np.abs(u - 0.5) + 0.8 * (1.0 - v)
        a = np.interp(t, [0.0, 0.6], [opacity, 0.0])
    elif style == "soft":
        dx = u if cx == 0.0 else 1.0 - u
        t = (dx + (1.0 - v)) / 2 if bottom else dx
        a = np.interp(t, [0.0, 0.6], [opacity, 0.0])
    else:  # "none"
        a = np.zeros_like(u)
    return a.astype(np.float32)


def apply_scrim(img: Image.Image, layer: dict) -> Image.Image:
    alpha = scrim_alpha(
        layer.get("style", "vignette"),
        layer.get("anchor", "bottom_left"),
        float(layer.get("opacity", 0.78)),
        img.size,
        float(layer.get("extent", 1.0)),
        layer.get("box"),
    )
    color = np.array(hex_to_rgb(layer.get("color", "#000000")), dtype=np.float32)
    base = np.asarray(img.convert("RGB"), dtype=np.float32)
    out = base * (1.0 - alpha[..., None]) + color * alpha[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


# -- text ------------------------------------------------------------------------


# A bold part of a line: (font for those letters, first index, end index), on the first line only.
# Used for the season or episode number in the S/E line (layer "bold": [start, end], "bold_weight").
Bold = tuple[ImageFont.FreeTypeFont, int, int]


# A picture in place of some letters of the first line (the separator in the S/E line):
# (first index, end index, width in px). Layer "icon": {asset_id, start, end, w, h, mid, tint}
# with w, h and mid (the picture's centre above the baseline) as fractions of the text size.
Icon = tuple[int, int, float]


def line_width(
    font: ImageFont.FreeTypeFont, text: str, tracking_px: float = 0.0, bold: Bold | None = None, icon: Icon | None = None
) -> float:
    if icon is None:
        w = sum(advance(bold[0] if bold and bold[1] <= i < bold[2] else font, ch) for i, ch in enumerate(text))
        return w + tracking_px * max(0, len(text) - 1)
    w, n = 0.0, 0
    for i, ch in enumerate(text):
        if icon[0] < i < icon[1]:
            continue
        w += icon[2] if i == icon[0] else advance(bold[0] if bold and bold[1] <= i < bold[2] else font, ch)
        n += 1
    return w + tracking_px * max(0, n - 1)


def icon_part(layer: dict, size: int, line: str) -> Icon | None:
    """The layer's picture (`icon`), if it has one that fits its first line."""
    icon = layer.get("icon")
    if not icon or not icon.get("asset_id"):
        return None
    start, end = int(icon.get("start", -1)), int(icon.get("end", -1))
    if not 0 <= start < end <= len(line):
        return None
    return start, end, float(max(1, round(float(icon.get("w", 1.0)) * size)))


def icon_box(layer: dict, size: int, icon: Icon, left: float, baseline: float) -> tuple[int, int, int, int]:
    """Where the picture is drawn: x, y, width, height in whole pixels."""
    h = max(1, round(float(layer["icon"].get("h", 0.7)) * size))
    y = round(baseline - float(layer["icon"].get("mid", 0.35)) * size - h / 2)
    return round(left), y, int(icon[2]), h


def line_start(x: float, width: float, align: str) -> float:
    """Where a line of `width` px starts when it is aligned to `x` (left, right or centre)."""
    if align == "right":
        return x - width
    if align == "center":
        return x - width / 2
    return x


def icon_left(font, line: str, x: float, tracking_px: float, align: str, bold: Bold | None, icon: Icon) -> float:
    """x of the picture: the cursor when letter_positions() reaches it."""
    cursor = line_start(x, line_width(font, line, tracking_px, bold, icon), align) if align != "left" else x
    for j, ch in enumerate(line[: icon[0]]):
        cursor += advance(bold[0] if bold and bold[1] <= j < bold[2] else font, ch) + tracking_px
    return cursor


def bold_part(fonts: FontRegistry, layer: dict, size: int) -> Bold | None:
    """The layer's bold letters (`bold`: [start, end] in its first line) and their font, if any."""
    span = layer.get("bold")
    if not span or len(span) != 2:
        return None
    start, end = int(span[0]), int(span[1])
    if not 0 <= start < end:
        return None
    return fonts.font(layer.get("font"), size, layer.get("bold_weight") or 700), start, end


# Letters are drawn SUPERSAMPLE times larger and box-averaged down. Font hinting (FreeType)
# and the browser's anti-aliasing differ by a fraction of a pixel at the real size; at 4x
# both are negligible, so the editor preview (which does exactly the same) matches.
SUPERSAMPLE = 4


def snap(v: float) -> int:
    return math.floor(v + 0.5)


def text_px(size: float, height: int) -> int:
    return max(1, round(float(size) * height))


def letter_positions(
    font, lines: list[str], x: float, baseline: float, step: float, tracking_px: float, align: str, bold: Bold | None = None,
    icon: Icon | None = None,
):
    """(char, x, y, is_bold) on the supersampled grid: design advances, snapped to 1/SUPERSAMPLE px.
    The letters an icon replaces are left out (the icon is drawn on its own)."""
    K = SUPERSAMPLE
    out = []
    for i, line in enumerate(lines):
        b = bold if i == 0 else None
        ic = icon if i == 0 else None
        cursor = line_start(x, line_width(font, line, tracking_px, b, ic), align) if align != "left" else x
        for j, ch in enumerate(line):
            if ic and ic[0] <= j < ic[1]:
                if j == ic[0]:
                    cursor += ic[2] + tracking_px
                continue
            is_bold = bool(b and b[1] <= j < b[2])
            if not ch.isspace():
                out.append((ch, snap(cursor * K), snap((baseline + i * step) * K), is_bold))
            cursor += advance(b[0] if is_bold else font, ch) + tracking_px
    return out


def glyph_mask(fonts: FontRegistry, layer: dict, size: int, places, stroke_w: int = 0) -> tuple[Image.Image, int, int] | None:
    """Coverage of the letters (with their outline when stroke_w > 0) at 1x, and its top-left
    corner on the card. Drawn SUPERSAMPLE times larger, then box-averaged down."""
    if not places:
        return None
    K = SUPERSAMPLE
    big = fonts.font(layer.get("font"), size * K, layer.get("weight"))
    big_bold = fonts.font(layer.get("font"), size * K, layer.get("bold_weight") or 700) if any(p[3] for p in places) else big
    pad = (stroke_w + 2) * K + size * K // 2
    x0 = (min(p[1] for p in places) - pad - size * K) // K * K
    x1 = -(-(max(p[1] for p in places) + pad + size * K * 2) // K) * K
    y0 = (min(p[2] for p in places) - pad - size * K * 2) // K * K
    y1 = -(-(max(p[2] for p in places) + pad + size * K) // K) * K
    mask = Image.new("L", (x1 - x0, y1 - y0), 0)
    draw = ImageDraw.Draw(mask)
    kw = {"stroke_width": stroke_w * K, "stroke_fill": 255} if stroke_w else {}
    for ch, px, py, is_bold in places:
        draw.text((px - x0, py - y0), ch, font=big_bold if is_bold else big, fill=255, anchor="ls", **kw)
    return mask.reduce(K), x0 // K, y0 // K


def _paste_color(img: Image.Image, color, mask: Image.Image, x: int, y: int) -> None:
    img.paste(Image.new("RGB", mask.size, color), (x, y), mask)


def load_label_icon(asset_id: int) -> Image.Image:
    """The S/E line picture from the asset store (RGBA). Raises LookupError if it's gone."""
    from .. import assets

    return assets.label_icon(int(asset_id))


def _icon_image(layer: dict, w: int, h: int, load_icon) -> Image.Image | None:
    try:
        pic = (load_icon or load_label_icon)(layer["icon"]["asset_id"])
    except (OSError, LookupError, ValueError, RuntimeError):
        return None
    return pic.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)


def draw_text_layer(img: Image.Image, layer: dict, fonts: FontRegistry, load_icon=None) -> None:
    W, H = img.size
    size = text_px(layer["size"], H)
    font = fonts.font(layer.get("font"), size, layer.get("weight"))
    tracking_px = float(layer.get("tracking", 0.0)) * size
    step = size * float(layer.get("line_height", 1.05))
    x = float(layer["x"]) * W
    y = float(layer["y"]) * H + ascent(font)  # first baseline
    align = layer.get("align", "left")
    lines = layer.get("lines") or [layer.get("text", "")]
    fill = hex_to_rgb(layer.get("color", "#FFFFFF"))
    bold = bold_part(fonts, layer, size)
    icon = icon_part(layer, size, lines[0])
    pic = None
    if icon:
        box = icon_box(layer, size, icon, icon_left(font, lines[0], x, tracking_px, align, bold, icon), y)
        pic = _icon_image(layer, box[2], box[3], load_icon)
        if pic is None:
            icon = None  # can't load it: the separator letters are drawn instead

    shadow = layer.get("shadow")
    if shadow:
        sx, sy = x + shadow.get("dx", 0.0) * H, y + shadow.get("dy", 0.002) * H
        found = glyph_mask(fonts, layer, size, letter_positions(font, lines, sx, sy, step, tracking_px, align, bold, icon))
        if found or pic is not None:
            mask = Image.new("L", img.size, 0)
            if found:
                mask.paste(found[0], (found[1], found[2]))
            if pic is not None:
                bx, by, _, _ = icon_box(layer, size, icon, icon_left(font, lines[0], sx, tracking_px, align, bold, icon), sy)
                mask.paste(255, (bx, by, bx + pic.width, by + pic.height), pic.getchannel("A"))
            mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, shadow.get("blur", 0.004) * H)))
            mask = mask.point(lambda p: int(p * float(shadow.get("opacity", 0.4))))
            img.paste(Image.new("RGB", img.size, hex_to_rgb(shadow.get("color", "#000000"))), (0, 0), mask)

    places = letter_positions(font, lines, x, y, step, tracking_px, align, bold, icon)
    stroke = layer.get("stroke")
    if stroke:
        stroke_w = max(1, round(float(stroke.get("width", 0.03)) * size))
        found = glyph_mask(fonts, layer, size, places, stroke_w)
        if found:
            _paste_color(img, hex_to_rgb(stroke.get("color", "#000000")), *found)
    found = glyph_mask(fonts, layer, size, places)
    if found:
        _paste_color(img, fill, *found)
    if pic is not None:
        bx, by, _, _ = box
        tinted = Image.new("RGB", pic.size, fill) if layer["icon"].get("tint", True) else pic.convert("RGB")
        img.paste(tinted, (bx, by), pic.getchannel("A"))


def draw_art_layer(img: Image.Image, layer: dict, art: Image.Image) -> Image.Image:
    """Title art (RGBA) scaled into its box, with an optional soft shadow from its shape."""
    W, H = img.size
    w = max(1, round(float(layer["w"]) * W))
    h = max(1, round(float(layer["h"]) * H))
    x = round(float(layer["x"]) * W)
    y = round(float(layer["y"]) * H)
    art = art.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    out = img.convert("RGBA")
    shadow = layer.get("shadow")
    if shadow:
        mask = Image.new("L", img.size, 0)
        mask.paste(art.getchannel("A"), (x + round(shadow.get("dx", 0.0) * H), y + round(shadow.get("dy", 0.002) * H)))
        mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, shadow.get("blur", 0.004) * H)))
        mask = mask.point(lambda p: int(p * float(shadow.get("opacity", 0.4))))
        out.paste(Image.new("RGBA", img.size, (*hex_to_rgb(shadow.get("color", "#000000")), 255)), (0, 0), mask)
    out.alpha_composite(art, (x, y))
    return out.convert("RGB")


def render(doc: dict, background: Image.Image, fonts: FontRegistry, load_art=None, load_icon=None) -> Image.Image:
    """`load_art(asset_id) -> RGBA image` draws title-art layers; without it (or if the art
    can't be loaded) the card falls back to its typed title. `load_icon` loads the S/E line
    picture (default: from the asset store)."""
    W = int(doc.get("canvas", {}).get("width", CANVAS[0]))
    H = int(doc.get("canvas", {}).get("height", CANVAS[1]))
    img = cover(background, (W, H))
    layers = doc.get("layers", [])
    art_layer = next((ly for ly in layers if ly.get("type") == "art" and not ly.get("hidden")), None)
    art = None
    if art_layer is not None and load_art is not None:
        try:
            art = load_art(art_layer.get("asset_id"))
        except (OSError, LookupError, ValueError):
            art = None
    for layer in layers:
        kind = layer.get("type")
        if kind == "art":
            if art is not None and layer is art_layer:
                img = draw_art_layer(img, layer, art)
            continue
        # Layers hidden behind the art (typed title, S/E line) come back if the art can't be drawn.
        if layer.get("hidden") and not (layer.get("id") in ("title", "label") and art_layer is not None and art is None):
            continue
        if kind == "scrim":
            img = apply_scrim(img, layer)
        elif kind == "text":
            draw_text_layer(img, layer, fonts, load_icon)
    return img


def to_jpeg(img: Image.Image, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()
