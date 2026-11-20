"""Turn a chosen spot + the show's theme into a layer document.

Rules (from the plan and the round 4 decisions):
- 5% margins; text block at most 40% of the width; never in the top part.
- Title ~15% of the height (13-17%), wrapped to two lines; shrinks to 9% only if
  two lines still don't fit, and gets flagged for review if even that fails.
- Label ("S02 · E05") about 4.5% of the height, letter-spaced, above the title.
- Scrim: soft vignette by default; black gradient when the area is bright.
- Title colour and font are the show's, identical on every episode. If the colour
  doesn't reach 4.5:1 contrast on a still, the scrim behind the text gets stronger
  (and a shadow is added); the colour itself never changes per episode.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from ..fonts import FontRegistry
from .color import contrast, hex_to_rgb, luminance, mix, rgb_to_hex
from .faces import Box
from .render import CANVAS, apply_scrim, cover, line_width
from .zones import MARGIN_X, MARGIN_Y

TITLE_SCALE = 0.15
MIN_TITLE_SCALE = 0.09
LABEL_SCALE = 0.045
LABEL_TRACKING = 0.14
MAX_WIDTH = 0.40
TARGET_CONTRAST = 4.5
SHADOW_BELOW = 7.0
BRIGHT_P75 = 0.60

BASE_OPACITY = {"vignette": 0.78, "gradient": 0.88, "soft": 0.55}


@dataclass
class Theme:
    title_font: str
    title_color: str
    label_font: str
    uppercase: bool | None = None  # None: follow the font's default
    scrim_color: str = "#000000"


@dataclass
class LayoutResult:
    doc: dict
    flags: list[str] = field(default_factory=list)
    contrast: float = 0.0
    block: Box | None = None


def episode_label(season: int, number: int | None) -> str:
    s = "SPECIAL" if season == 0 else f"S{season:02d}"
    return s if number is None else f"{s} · E{number:02d}"


def wrap(text: str, font, max_px: float, tracking_px: float = 0.0) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if not current or line_width(font, trial, tracking_px) <= max_px:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _fits(lines: list[str], font, max_px: float, max_lines: int = 2) -> bool:
    return len(lines) <= max_lines and all(line_width(font, line) <= max_px for line in lines)


def fit_title(text: str, family: str, fonts: FontRegistry, title_scale: float = TITLE_SCALE):
    """(lines, scale, font, flags): two lines at 13-17% if possible, shrinking to 9%;
    then three lines down to 8% (flagged); never cut short."""
    H = CANVAS[1]
    max_px = MAX_WIDTH * CANVAS[0]
    start = min(0.17, max(0.13, title_scale))
    for max_lines, floor in ((2, MIN_TITLE_SCALE), (3, 0.08)):
        scale = start
        while True:
            font = fonts.font(family, round(scale * H))
            lines = wrap(text, font, max_px)
            if _fits(lines, font, max_px, max_lines):
                flags = []
                if scale < start - 1e-6:
                    flags.append("title_shrunk")
                if len(lines) > 2:
                    flags.append("title_three_lines")
                return lines, scale, font, flags
            if scale <= floor:
                break
            scale = round(max(floor, scale - 0.005), 4)
    return lines, scale, font, ["title_too_long"]


def cap_height(font) -> float:
    """Height of a capital letter above the baseline, in pixels (fonts differ a lot: Anton vs Gelasio)."""
    return float(-font.getbbox("H", anchor="ls")[1])


def measure(title: str, label: str, theme: Theme, fonts: FontRegistry, title_scale: float = TITLE_SCALE) -> tuple[float, float]:
    """Width and height of the text block, as fractions of the canvas."""
    W, H = CANVAS
    fam = fonts.family(theme.title_font)
    upper = fam.uppercase if theme.uppercase is None else theme.uppercase
    lines, scale, font, _ = fit_title(title.upper() if upper else title, fam.name, fonts, title_scale)
    title_px = round(scale * H)
    label_px = round(LABEL_SCALE * H)
    label_font = fonts.font(theme.label_font, label_px, 600)
    w = max(line_width(label_font, label.upper(), LABEL_TRACKING * label_px), *(line_width(font, ln) for ln in lines))
    h = label_px * 1.3 + label_px * 0.55 + (len(lines) - 1) * title_px * fam.line_height + cap_height(font) * 1.25
    return min(MAX_WIDTH, w / W + 0.02), h / H + 0.02


def _relative_luminance_map(img: Image.Image) -> np.ndarray:
    a = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


def _region(arr: np.ndarray, box: Box) -> np.ndarray:
    H, W = arr.shape[:2]
    x0, y0 = int(box.x * W), int(box.y * H)
    x1, y1 = max(x0 + 1, int(box.x1 * W)), max(y0 + 1, int(box.y1 * H))
    return arr[y0:y1, x0:x1]


def build(
    still: Image.Image,
    *,
    title: str,
    label: str,
    zone: str,
    theme: Theme,
    fonts: FontRegistry,
    title_scale: float = TITLE_SCALE,
    scrim_style: str = "auto",
    faces: list[Box] | None = None,
) -> LayoutResult:
    W, H = CANVAS
    flags: list[str] = []
    fam = fonts.family(theme.title_font)
    upper = fam.uppercase if theme.uppercase is None else theme.uppercase
    text = title.upper() if upper else title

    # 1. Fit the title: two lines, shrinking only if needed (then three lines, flagged).
    lines, scale, font, fit_flags = fit_title(text, fam.name, fonts, title_scale)
    flags.extend(fit_flags)

    title_px = round(scale * H)
    line_step = title_px * fam.line_height
    label_px = round(LABEL_SCALE * H)
    label_font = fonts.font(theme.label_font, label_px, 600)
    label_track = LABEL_TRACKING * label_px
    label_text = label.upper()

    # 2. Block size and position (baselines; text is drawn from the ascender line).
    t_ascent, t_descent = font.getmetrics()
    l_ascent, _ = label_font.getmetrics()
    gap = label_px * 0.55
    block_w = max(line_width(label_font, label_text, label_track), *(line_width(font, ln) for ln in lines))
    cap = cap_height(font)
    block_h = label_px + gap + (len(lines) - 1) * line_step + cap  # label + cap-height title block

    left = zone.endswith("left")
    x_px = MARGIN_X * W if left else W - MARGIN_X * W
    if zone.startswith("bottom"):
        last_baseline = H - MARGIN_Y * H
    else:
        last_baseline = H * 0.52 + block_h / 2
        top_limit = H * 0.30  # keep middle placements out of the top of the frame
        if last_baseline - block_h - label_px * 0.75 < top_limit:
            last_baseline = top_limit + block_h + label_px * 0.75
    title_top_baseline = last_baseline - (len(lines) - 1) * line_step
    title_y = title_top_baseline - t_ascent
    label_baseline = title_top_baseline - cap - gap
    label_y = label_baseline - l_ascent
    block_top = label_baseline - label_px * 0.75
    block_left = x_px if left else x_px - block_w
    block = Box(block_left / W, block_top / H, block_w / W, (last_baseline + t_descent * 0.3 - block_top) / H)

    for face in faces or []:
        if block.overlap(face.padded(0.15)) > 0:
            flags.append("covers_face")
            break

    # 3. Scrim + colour: strengthen the scrim before touching the poster colour.
    small = cover(still, (480, 270))
    region_lum = float(np.percentile(_region(np.asarray(small.convert("L"), dtype=np.float32) / 255.0, block), 75))
    first = ("gradient" if region_lum > BRIGHT_P75 else "vignette") if scrim_style == "auto" else scrim_style
    base = BASE_OPACITY.get(first, 0.78)
    attempts = [(first, base, 1.0)]
    if first != "none":
        attempts.append((first, min(0.95, base + 0.12), 1.0))
    # Last resort: a band that is solid behind the whole text block, then fades.
    if zone.startswith("bottom"):
        reach = (1.0 - block.y) + 0.04
    else:
        reach = (block.x1 if zone.endswith("left") else 1.0 - block.x) + 0.03
    attempts += [("gradient", 0.95, 1.0), ("gradient", 0.97, 1.4), ("band", 0.9, round(min(0.7, reach), 3)), ("band", 0.97, round(min(0.7, reach), 3))]

    # The title colour is the show's colour on every episode: only the shadow behind
    # the text changes from card to card, never the colour itself.
    color = theme.title_color
    title_lum = luminance(hex_to_rgb(color))
    chosen = attempts[0]
    ratio = 0.0
    for style, opacity, extent in attempts:
        comp = apply_scrim(small, {"style": style, "anchor": zone, "opacity": opacity, "extent": extent, "color": theme.scrim_color})
        bg_lum = float(np.percentile(_region(_relative_luminance_map(comp), block), 90))
        ratio = contrast(title_lum, bg_lum)
        chosen = (style, opacity, extent)
        if ratio >= TARGET_CONTRAST:
            break
    if chosen != attempts[0]:
        flags.append("scrim_strengthened")
    if ratio < TARGET_CONTRAST:
        flags.append("low_contrast")
        shadow = {"dx": 0.0, "dy": 0.002, "blur": 0.006, "opacity": 0.75}
    elif ratio < SHADOW_BELOW:
        shadow = {"dx": 0.0, "dy": 0.002, "blur": 0.004, "opacity": 0.4}
    else:
        shadow = None
    label_color = rgb_to_hex(mix(hex_to_rgb(color), (255, 255, 255), 0.35))

    doc = {
        "canvas": {"width": W, "height": H},
        "zone": zone,
        "layers": [
            {"id": "bg", "type": "image", "fit": "cover", "locked": True},
            {
                "id": "scrim",
                "type": "scrim",
                "style": chosen[0],
                "anchor": zone,
                "opacity": round(chosen[1], 3),
                "extent": chosen[2],
                "color": theme.scrim_color,
            },
            {
                "id": "label",
                "type": "text",
                "text": label_text,
                "lines": [label_text],
                "font": fonts.family(theme.label_font).name,
                "weight": 600,
                "size": LABEL_SCALE,
                "tracking": LABEL_TRACKING,
                "line_height": 1.0,
                "color": label_color,
                "align": "left" if left else "right",
                "x": round(x_px / W, 5),
                "y": round(label_y / H, 5),
            },
            {
                "id": "title",
                "type": "text",
                "text": title,
                "lines": lines,
                "uppercase": upper,
                "font": fam.name,
                "weight": fam.title_weight,
                "size": round(scale, 4),
                "tracking": 0.0,
                "line_height": fam.line_height,
                "color": color,
                "align": "left" if left else "right",
                "x": round(x_px / W, 5),
                "y": round(title_y / H, 5),
                "max_width": MAX_WIDTH,
                "max_lines": 2,
                "shadow": shadow,
            },
        ],
    }
    return LayoutResult(doc=doc, flags=flags, contrast=round(ratio, 2), block=block)
