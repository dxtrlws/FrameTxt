"""A card's layers as separate transparent images, for the ZIP and PSD exports.

Each layer is drawn on its own full-size transparent canvas with the same code the renderer
uses, so stacking them in order gives back the card (within rounding).
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from ..fonts import FontRegistry, ascent
from .color import hex_to_rgb
from .render import (
    CANVAS,
    _icon_image,
    bold_part,
    cover,
    glyph_mask,
    icon_box,
    icon_left,
    icon_part,
    letter_positions,
    scrim_alpha,
    text_px,
    to_jpeg,
)

NAMES = {"bg": "Still", "scrim": "Shadow behind the text", "label": "Season and episode", "title": "Title", "title_art": "Title art"}


@dataclass
class LayerImage:
    id: str
    name: str
    image: Image.Image  # RGBA, canvas size
    hidden: bool


def _tinted(size: tuple[int, int], color, alpha: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", size, (*color, 0))
    layer.putalpha(alpha)
    return layer


def _placed(size: tuple[int, int], mask: Image.Image, x: int, y: int) -> Image.Image:
    full = Image.new("L", size, 0)
    full.paste(mask, (x, y))
    return full


def _shadow(out: Image.Image, mask: Image.Image, shadow: dict) -> None:
    H = out.height
    blurred = mask.filter(ImageFilter.GaussianBlur(max(1.0, shadow.get("blur", 0.004) * H)))
    blurred = blurred.point(lambda p: int(p * float(shadow.get("opacity", 0.4))))
    out.alpha_composite(_tinted(out.size, hex_to_rgb(shadow.get("color", "#000000")), blurred))


def text_layer(layer: dict, fonts: FontRegistry, size: tuple[int, int] = CANVAS) -> Image.Image:
    W, H = size
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    px = text_px(layer["size"], H)
    font = fonts.font(layer.get("font"), px, layer.get("weight"))
    tracking = float(layer.get("tracking", 0.0)) * px
    step = px * float(layer.get("line_height", 1.05))
    x = float(layer["x"]) * W
    y = float(layer["y"]) * H + ascent(font)
    align = layer.get("align", "left")
    lines = layer.get("lines") or [layer.get("text", "")]
    bold = bold_part(fonts, layer, px)
    icon = icon_part(layer, px, lines[0])
    pic = None
    if icon:
        box = icon_box(layer, px, icon, icon_left(font, lines[0], x, tracking, align, bold, icon), y)
        pic = _icon_image(layer, box[2], box[3], None)
        icon = icon if pic is not None else None
    shadow = layer.get("shadow")
    if shadow:
        sx, sy = x + shadow.get("dx", 0.0) * H, y + shadow.get("dy", 0.002) * H
        found = glyph_mask(fonts, layer, px, letter_positions(font, lines, sx, sy, step, tracking, align, bold, icon))
        if found or pic is not None:
            placed = _placed(size, *found) if found else Image.new("L", size, 0)
            if pic is not None:
                bx, by, _, _ = icon_box(layer, px, icon, icon_left(font, lines[0], sx, tracking, align, bold, icon), sy)
                placed.paste(255, (bx, by, bx + pic.width, by + pic.height), pic.getchannel("A"))
            _shadow(out, placed, shadow)
    places = letter_positions(font, lines, x, y, step, tracking, align, bold, icon)
    stroke = layer.get("stroke")
    if stroke:
        found = glyph_mask(fonts, layer, px, places, max(1, round(float(stroke.get("width", 0.03)) * px)))
        if found:
            out.alpha_composite(_tinted(size, hex_to_rgb(stroke.get("color", "#000000")), _placed(size, *found)))
    found = glyph_mask(fonts, layer, px, places)
    if found:
        out.alpha_composite(_tinted(size, hex_to_rgb(layer.get("color", "#FFFFFF")), _placed(size, *found)))
    if pic is not None:
        if layer["icon"].get("tint", True):
            pic = Image.merge("RGBA", (*Image.new("RGB", pic.size, hex_to_rgb(layer.get("color", "#FFFFFF"))).split(), pic.getchannel("A")))
        out.alpha_composite(pic, (box[0], box[1]))
    return out


def scrim_layer(layer: dict, size: tuple[int, int] = CANVAS) -> Image.Image:
    a = scrim_alpha(
        layer.get("style", "vignette"), layer.get("anchor", "bottom_left"), float(layer.get("opacity", 0.78)), size,
        float(layer.get("extent", 1.0)), layer.get("box"),
    )
    alpha = Image.fromarray(np.clip(a * 255.0, 0, 255).astype(np.uint8))
    return _tinted(size, hex_to_rgb(layer.get("color", "#000000")), alpha)


def art_layer(layer: dict, art: Image.Image, size: tuple[int, int] = CANVAS) -> Image.Image:
    W, H = size
    w, h = max(1, round(float(layer["w"]) * W)), max(1, round(float(layer["h"]) * H))
    x, y = round(float(layer["x"]) * W), round(float(layer["y"]) * H)
    art = art.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    shadow = layer.get("shadow")
    if shadow:
        dx, dy = round(shadow.get("dx", 0.0) * H), round(shadow.get("dy", 0.002) * H)
        _shadow(out, _placed(size, art.getchannel("A"), x + dx, y + dy), shadow)
    top = Image.new("RGBA", size, (0, 0, 0, 0))
    top.paste(art, (x, y))
    out.alpha_composite(top)
    return out


def layer_images(doc: dict, still: Image.Image, fonts: FontRegistry, load_art=None) -> list[LayerImage]:
    """Every layer in drawing order, bottom first. Layers the card doesn't show (the typed title
    kept behind title art) are included but marked hidden, like in the editor."""
    W = int(doc.get("canvas", {}).get("width", CANVAS[0]))
    H = int(doc.get("canvas", {}).get("height", CANVAS[1]))
    size = (W, H)
    layers = doc.get("layers", [])
    art_on = next((ly for ly in layers if ly.get("type") == "art" and not ly.get("hidden")), None)
    art = None
    if art_on is not None and load_art is not None:
        try:
            art = load_art(art_on.get("asset_id"))
        except (OSError, LookupError, ValueError):
            art = None
    out: list[LayerImage] = []
    for ly in layers:
        kind, lid = ly.get("type"), ly.get("id", "")
        hidden = bool(ly.get("hidden"))
        if kind in ("text",) and hidden and lid in ("title", "label") and art_on is not None and art is None:
            hidden = False  # the art is missing, so the card shows the typed text
        name = NAMES.get(lid, lid)
        if kind == "image":
            out.append(LayerImage(lid, name, cover(still, size).convert("RGBA"), False))
        elif kind == "scrim":
            out.append(LayerImage(lid, name, scrim_layer(ly, size), hidden))
        elif kind == "text":
            out.append(LayerImage(lid, name + (" (typed)" if lid == "title" and art_on is not None else ""), text_layer(ly, fonts, size), hidden))
        elif kind == "art":
            source = art if ly is art_on else (load_art(ly.get("asset_id")) if load_art is not None else None)
            if source is not None:
                out.append(LayerImage(lid, name, art_layer(ly, source, size), ly is not art_on))
    return out


def flatten(layers: list[LayerImage]) -> Image.Image:
    base = None
    for ly in layers:
        if ly.hidden:
            continue
        base = ly.image.copy() if base is None else Image.alpha_composite(base, ly.image)
    return (base or Image.new("RGBA", CANVAS)).convert("RGB")


def zip_export(doc: dict, layers: list[LayerImage], card_jpeg: bytes, title: str) -> bytes:
    """card.jpg (what Plex gets), one PNG per layer, the layer document and a short read-me."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("card.jpg", card_jpeg)
        for i, ly in enumerate(layers, 1):
            png = io.BytesIO()
            ly.image.save(png, "PNG", optimize=False)
            suffix = " (hidden)" if ly.hidden else ""
            z.writestr(f"layers/{i:02d} {ly.name}{suffix}.png", png.getvalue())
        z.writestr("layers.json", json.dumps(doc, indent=2, ensure_ascii=False))
        z.writestr(
            "README.txt",
            f"{title}\n\ncard.jpg is the thumbnail FrameTxt sends to Plex.\n"
            "The layers folder has one full-size transparent PNG per layer, bottom first; stack them in order\n"
            "to rebuild the card. Layers marked (hidden) aren't shown on the card (for example the typed title\n"
            "kept behind title art). layers.json is the editable layer document (positions are fractions of\n"
            "the 1920x1080 canvas).\n",
        )
    return buf.getvalue()


__all__ = ["LayerImage", "flatten", "layer_images", "to_jpeg", "zip_export"]
