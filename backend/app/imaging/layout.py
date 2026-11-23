"""Turn a chosen spot + the show's theme into a layer document.

Rules (from the plan and the round 4 decisions):
- 5% margins; text block at most 40% of the width; never in the top part.
- Title ~15% of the height (13-17%), wrapped to two lines, at the same size on every
  episode of a show. A title that doesn't fit two lines in 40% may use up to 50% of the
  width at that size instead of shrinking. Only if even that fails (e.g. one long word in
  a wide poster font) does it shrink (to 9%, flagged), then go to three lines.
- Label ("S02 · E05") about 4.5% of the height, letter-spaced, above the title.
- Scrim: a soft vignette sized to the text block; a corner gradient for bright
  bottom spots. Never a big dark area.
- Title colour and font are the show's, identical on every episode. If the colour
  doesn't reach 4.5:1 contrast on a still, the scrim behind the text gets stronger
  (and a shadow is added); the colour itself never changes per episode.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from ..fonts import FontRegistry, ascent
from .color import contrast, hex_to_rgb, luminance, mix, rgb_to_hex
from .faces import Box
from .render import CANVAS, apply_scrim, cover, line_width
from .zones import MARGIN_X, MARGIN_Y

TITLE_SCALE = 0.15
MIN_TITLE_SCALE = 0.09
LABEL_SCALE = 0.045
TITLE_SCALE_MIN, TITLE_SCALE_MAX = 0.08, 0.22  # the title size you can pick in Title style
LABEL_SCALE_MIN, LABEL_SCALE_MAX = 0.025, 0.08  # the S/E line size
LABEL_TRACKING = 0.14
MAX_WIDTH = 0.40
WIDE_MAX_WIDTH = 0.50  # only for titles that don't fit two lines in 40% at the show's size
TARGET_CONTRAST = 4.5
SHADOW_BELOW = 7.0
BRIGHT_P75 = 0.60

BASE_OPACITY = {"vignette": 0.62, "gradient": 0.72, "soft": 0.62}


@dataclass
class Theme:
    title_font: str
    title_color: str
    label_font: str
    uppercase: bool | None = None  # None: follow the font's default (used when title_case is None)
    scrim_color: str = "#000000"
    title_case: str | None = None  # "upper" / "title" / "as_is"
    title_weight: int | None = None  # None: the font's usual title weight
    title_tracking: float = 0.0  # em
    label_weight: int = 600
    label_case: str = "upper"
    label_color: str | None = None  # None: the title colour, lightened
    label_tracking: float = LABEL_TRACKING
    label_position: str = "above"  # or "below"
    label_bold: str = "none"  # "season" / "episode": that number (with its S/E or word) drawn bolder
    label_icon: int | None = None  # asset id of a picture drawn in place of the S/E line's separator
    label_icon_aspect: float = 1.0  # its width / height
    label_icon_size: float = 1.0  # its height, in capital letters
    label_icon_tint: bool = True  # drawn in the S/E line's colour (else in its own colours)
    effect: str = "auto"  # auto / shadow / glow / outline / none
    effect_color: str = "#000000"
    label_scale: float = LABEL_SCALE  # S/E line text size, as a share of the card height
    max_width: float = 0.50  # the widest a long title may go before it shrinks (WIDE_MAX_WIDTH)
    scrim_style: str = "soft"  # the shadow behind the text: soft / vignette / gradient / auto / none
    scrim_opacity: float | None = None  # its strength; None: the lightest that makes the text readable


def apply_case(text: str, case: str | None) -> str:
    if case == "upper":
        return text.upper()
    if case == "title":
        return re.sub(r"(^|[\s\-])([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


GLYPH_FALLBACKS = {"▸": "›»>", "▶": "›»>", "›": ">", "»": ">", "·": "•-", "•": "·-", "—": "-", "–": "-", "★": "*"}


def _has_glyph(font, ch: str) -> bool:
    if ch.isspace() or ord(ch) < 128:
        return True
    missing = font.getmask("\ue000")  # private-use: drawn as the font's "missing" box
    mask = font.getmask(ch)
    return mask.size != missing.size or bytes(mask) != bytes(missing)


def with_glyphs(text: str, font) -> str:
    """Swap characters the font can't draw (e.g. ▸) for close ones it can."""
    out = []
    for ch in text:
        if _has_glyph(font, ch):
            out.append(ch)
            continue
        out.append(next((alt for alt in GLYPH_FALLBACKS.get(ch, "") if _has_glyph(font, alt)), "·" if _has_glyph(font, "·") else "-"))
    return "".join(out)


_LABEL_JOINED = re.compile(r"(\D*?\d+)(\D+\d+)")
_LABEL_SEP = re.compile(r"\s+[·•▸▶›»>|/\-–—:]\s+")


def label_bold_span(text: str, which: str) -> tuple[int, int] | None:
    """Where the season or episode part of an S/E line is: "S01 · E05" -> season "S01", episode "E05";
    "SEASON TWO ▸ EPISODE ONE" -> "SEASON TWO" / "EPISODE ONE". A line with one part ("EPISODE 5")
    is the episode."""
    if which not in ("season", "episode"):
        return None
    parts, pos = [], 0
    for m in _LABEL_SEP.finditer(text):
        parts.append((pos, m.start()))
        pos = m.end()
    parts.append((pos, len(text)))
    parts = [(a, b) for a, b in parts if b > a]
    if not parts:
        return None
    if len(parts) == 1:  # no separator: "S01E05", "1x05"
        a, b = parts[0]
        m = _LABEL_JOINED.fullmatch(text, a, b)
        if m:
            parts = [(a, m.end(1)), (m.start(2), b)]
    if len(parts) == 1:
        return parts[0] if which == "episode" else None
    return parts[0] if which == "season" else parts[-1]


def label_sep_span(text: str) -> tuple[int, int] | None:
    """The first separator in an S/E line, without the spaces around it: "S01 · E05" -> the "·"."""
    m = _LABEL_SEP.search(text)
    if m is None:
        return None
    inner = m.group(0)
    return m.start() + len(inner) - len(inner.lstrip()), m.end() - (len(inner) - len(inner.rstrip()))


def _label_icon(theme: Theme, font, size: int, text: str):
    """The picture in place of the separator: (Icon for widths, the layer's "icon") or (None, None)."""
    span = label_sep_span(text) if theme.label_icon else None
    if span is None:
        return None, None
    cap = cap_height(font) / size
    h = round(cap * theme.label_icon_size, 4)
    w = round(h * theme.label_icon_aspect, 4)
    doc = {"asset_id": theme.label_icon, "start": span[0], "end": span[1], "w": w, "h": h, "mid": round(cap / 2, 4), "tint": theme.label_icon_tint}
    return (span[0], span[1], float(max(1, round(w * size)))), doc


def _label_bold(fonts: FontRegistry, theme: Theme, size: int, text: str):
    """(Bold for widths, span, the line's weight, the bold weight). Without a bold part the line
    keeps its weight; with one, the rest may be drawn lighter (see FontFamily.bold_pair)."""
    span = label_bold_span(text, theme.label_bold)
    if span is None:
        return None, None, theme.label_weight, None
    rest, weight = fonts.family(theme.label_font).bold_pair(theme.label_weight)
    return (fonts.font(theme.label_font, size, weight), *span), span, rest, weight


def title_text(title: str, theme: Theme, fam) -> tuple[str, str]:
    """(text as drawn, case used)."""
    case = theme.title_case or ("upper" if (fam.uppercase if theme.uppercase is None else theme.uppercase) else "as_is")
    return apply_case(title, case), case


@dataclass
class LayoutResult:
    doc: dict
    flags: list[str] = field(default_factory=list)
    contrast: float = 0.0
    block: Box | None = None
    still: object | None = None  # the image it was laid out on, when a preview picked another of the episode's stills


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


def _fits(lines: list[str], font, max_px: float, max_lines: int = 2, tracking_px: float = 0.0) -> bool:
    return len(lines) <= max_lines and all(line_width(font, line, tracking_px) <= max_px for line in lines)


def fit_title(
    text: str,
    family: str,
    fonts: FontRegistry,
    title_scale: float = TITLE_SCALE,
    weight: int | None = None,
    tracking: float = 0.0,
    wide: float = WIDE_MAX_WIDTH,
):
    """(lines, scale, font, flags, max_width), keeping the show's size on every episode where it can:
    1. two lines in 40% of the width;
    2. two lines in `wide` (50% unless the show's style says otherwise);
    3. only then shrink (flagged), to 9%; then three lines down to 8%; never cut short."""
    H = CANVAS[1]
    start = min(TITLE_SCALE_MAX, max(TITLE_SCALE_MIN, title_scale))
    normal = min(MAX_WIDTH, wide)
    wide_px = wide * CANVAS[0]
    size = round(start * H)
    font = fonts.font(family, size, weight)
    track = tracking * size
    lines = wrap(text, font, normal * CANVAS[0], track)
    if _fits(lines, font, normal * CANVAS[0], 2, track):
        return lines, start, font, [], normal

    for max_lines, floor in ((2, MIN_TITLE_SCALE), (3, 0.08)):
        scale = start
        while True:
            size = round(scale * H)
            font = fonts.font(family, size, weight)
            track = tracking * size
            lines = wrap(text, font, wide_px, track)
            if _fits(lines, font, wide_px, max_lines, track):
                flags = []
                if scale < start - 1e-6:
                    flags.append("title_shrunk")
                if len(lines) > 2:
                    flags.append("title_three_lines")
                return lines, scale, font, flags, wide
            if scale <= floor:
                break
            scale = round(max(floor, scale - 0.005), 4)
    return lines, scale, font, ["title_too_long"], wide


def cap_height(font) -> float:
    """Height of a capital letter above the baseline, in pixels (fonts differ a lot: Anton vs Gelasio)."""
    return float(-font.getbbox("H", anchor="ls")[1])


def art_size(
    art: Image.Image, title_scale: float = TITLE_SCALE, with_label: bool = False, wide: float = WIDE_MAX_WIDTH
) -> tuple[float, float]:
    """Pixel size of title art on the card: about as tall as the show's title (taller when the
    art is set on two lines, plus room for the S/E line when the art includes it). Same width rule
    as typed titles: art that fits 40% of the width keeps that size, wider art keeps the show's size
    in up to 50%, and only art wider than that is scaled down to 50%."""
    W, H = CANVAS
    aspect = art.width / max(1, art.height)
    if with_label:  # the title line(s) plus a small S/E line about a third as tall
        h = title_scale * H * (1.6 if aspect >= 2.0 else 2.35)
    else:
        h = title_scale * H * (1.15 if aspect >= 2.6 else 1.9)
    w = h * aspect
    if w > wide * W:
        w = wide * W
        h = w / aspect
    return w, h


def _art_max(art_w_px: float, wide: float = WIDE_MAX_WIDTH) -> float:
    """The text block's width limit for art this wide: 40%, or `wide` for art wider than 40%."""
    normal = min(MAX_WIDTH, wide)
    return normal if art_w_px <= normal * CANVAS[0] + 0.5 else wide


def art_color_of(art: Image.Image) -> tuple[int, int, int]:
    """The lettering's typical colour (median of its solid pixels), for the contrast check."""
    arr = np.asarray(art.convert("RGBA"))
    solid = arr[arr[..., 3] > 200][:, :3]
    if len(solid) == 0:
        return (255, 255, 255)
    r, g, b = (int(v) for v in np.median(solid, axis=0))
    return (r, g, b)


def measure(
    title: str, label: str, theme: Theme, fonts: FontRegistry, title_scale: float = TITLE_SCALE, art: Image.Image | None = None,
    art_label: bool = False,
) -> tuple[float, float]:
    """Width and height of the text block, as fractions of the canvas."""
    W, H = CANVAS
    wide = theme.max_width
    if art is not None and art_label:
        aw, ah = art_size(art, title_scale, with_label=True, wide=wide)
        return min(_art_max(aw, wide), aw / W + 0.02), ah / H + 0.02
    if art is not None:
        aw, ah = art_size(art, title_scale, wide=wide)
        label_px = round(theme.label_scale * H)
        return min(_art_max(aw, wide), aw / W + 0.02), (label_px * 1.85 + ah) / H + 0.02
    fam = fonts.family(theme.title_font)
    text, _ = title_text(title, theme, fam)
    lines, scale, font, _, max_w = fit_title(text, fam.name, fonts, title_scale, theme.title_weight, theme.title_tracking, wide)
    title_px = round(scale * H)
    label_px = round(theme.label_scale * H)
    label_font = fonts.font(theme.label_font, label_px, theme.label_weight)
    label_text = with_glyphs(apply_case(label, theme.label_case), label_font)
    bold, _, rest_weight, _ = _label_bold(fonts, theme, label_px, label_text)
    label_font = fonts.font(theme.label_font, label_px, rest_weight)
    icon, _ = _label_icon(theme, label_font, label_px, label_text)
    track = theme.title_tracking * title_px
    w = max(line_width(label_font, label_text, theme.label_tracking * label_px, bold, icon), *(line_width(font, ln, track) for ln in lines))
    h = label_px * 1.3 + label_px * 0.55 + (len(lines) - 1) * title_px * fam.line_height + cap_height(font) * 1.25
    return min(max_w, w / W + 0.02), h / H + 0.02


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
    scrim_style: str | None = None,
    faces: list[Box] | None = None,
    art: Image.Image | None = None,
    art_asset_id: int | None = None,
    art_label: bool = False,
) -> LayoutResult:
    """`art`: the episode's title art (RGBA). When given it replaces the typed title, which
    stays in the document as a hidden layer so the card can switch back to it."""
    W, H = CANVAS
    flags: list[str] = []
    fam = fonts.family(theme.title_font)
    text, case = title_text(title, theme, fam)
    weight = theme.title_weight or fam.title_weight

    # 1. Fit the title: two lines, shrinking only if needed (then three lines, flagged).
    wide = theme.max_width
    lines, scale, font, fit_flags, title_max_w = fit_title(text, fam.name, fonts, title_scale, weight, theme.title_tracking, wide)
    flags.extend(fit_flags)

    title_px = round(scale * H)
    title_track = theme.title_tracking * title_px
    line_step = title_px * fam.line_height
    label_px = round(theme.label_scale * H)
    label_font = fonts.font(theme.label_font, label_px, theme.label_weight)
    label_track = theme.label_tracking * label_px
    label_text = with_glyphs(apply_case(label, theme.label_case), label_font)
    label_bold, bold_span, label_weight, bold_weight = _label_bold(fonts, theme, label_px, label_text)
    label_font = fonts.font(theme.label_font, label_px, label_weight)
    label_icon, icon_doc = _label_icon(theme, label_font, label_px, label_text)

    # 2. Block size and position (baselines; text is drawn from the ascender line).
    t_ascent, t_descent = ascent(font), font.getmetrics()[1]
    l_ascent = ascent(label_font)
    gap = label_px * 0.55
    block_w = max(line_width(label_font, label_text, label_track, label_bold, label_icon), *(line_width(font, ln, title_track) for ln in lines))
    cap = cap_height(font)
    label_cap = label_px * 0.75
    below = theme.label_position == "below"
    block_h = label_cap + gap + (len(lines) - 1) * line_step + cap

    art_w = art_h = 0.0
    if art is not None and art_label:  # the art carries the S/E line too
        art_w, art_h = art_size(art, title_scale, with_label=True, wide=wide)
        block_w, block_h = art_w, art_h
    elif art is not None:
        art_w, art_h = art_size(art, title_scale, wide=wide)
        block_w = max(line_width(label_font, label_text, label_track, label_bold, label_icon), art_w)
        block_h = label_cap + gap + art_h

    left = zone.endswith("left")
    center = zone.endswith("center")
    align = "left" if left else "center" if center else "right"
    x_px = MARGIN_X * W if left else W / 2 if center else W - MARGIN_X * W
    if zone.startswith("bottom"):
        bottom = H - MARGIN_Y * H  # baseline of whatever comes last
    else:
        bottom = H * 0.52 + block_h / 2
        top_limit = H * 0.30  # keep middle placements out of the top of the frame
        if bottom - block_h < top_limit:
            bottom = top_limit + block_h
    if below:
        label_baseline = bottom
        last_title_baseline = label_baseline - label_cap - gap
    else:
        last_title_baseline = bottom
    title_top_baseline = last_title_baseline - (len(lines) - 1) * line_step
    if not below:
        label_baseline = title_top_baseline - cap - gap
    title_y = title_top_baseline - t_ascent
    label_y = label_baseline - l_ascent
    block_top = (title_top_baseline - cap) if below else (label_baseline - label_cap)
    block_bottom = (label_baseline + label_px * 0.2) if below else (last_title_baseline + t_descent * 0.3)
    art_top = 0.0
    if art is not None and art_label:
        art_top = bottom - art_h
        block_top, block_bottom = art_top, bottom
    elif art is not None:
        if below:
            art_top = bottom - label_cap - gap - art_h
            block_top, block_bottom = art_top, label_baseline + label_px * 0.2
        else:
            art_top = bottom - art_h
            label_baseline = art_top - gap
            label_y = label_baseline - l_ascent
            block_top, block_bottom = label_baseline - label_cap, bottom
    block_left = x_px if left else x_px - block_w / 2 if center else x_px - block_w
    block = Box(block_left / W, block_top / H, block_w / W, (block_bottom - block_top) / H)

    for face in faces or []:
        if block.overlap(face.padded(0.15)) > 0:
            flags.append("covers_face")
            break

    # 3. Scrim: a soft shadow sized to the text block (never most of the frame).
    #    Bright bottom spots get a corner gradient instead of the oval. It is never
    #    escalated: if the text still isn't readable, the pipeline tries another spot
    #    and otherwise the card gets a letter shadow and a "low contrast" flag.
    small = cover(still, (480, 270))
    region_lum = float(np.percentile(_region(np.asarray(small.convert("L"), dtype=np.float32) / 255.0, block), 75))
    scrim_style = scrim_style or theme.scrim_style or "auto"
    if scrim_style == "auto":
        style = "gradient" if region_lum > BRIGHT_P75 and zone.startswith("bottom") else "vignette"
    else:
        style = scrim_style
    opacity = BASE_OPACITY.get(style, 0.62)
    if style in ("vignette", "soft") and region_lum > BRIGHT_P75:
        opacity = 0.74
    fixed = theme.scrim_opacity is not None and style != "none"  # a strength picked in the show's style
    if fixed:
        opacity = min(0.9, max(0.1, float(theme.scrim_opacity)))
    box = {"x": round(block.x, 4), "y": round(block.y, 4), "w": round(block.w, 4), "h": round(block.h, 4)}
    color = theme.title_color
    seen_color = rgb_to_hex(art_color_of(art)) if art is not None else color  # what the eye sees: art or text
    title_lum = luminance(hex_to_rgb(seen_color))

    def _measure(op: float) -> tuple[dict, float]:
        sc = {"style": style, "anchor": zone, "opacity": round(op, 3), "color": theme.scrim_color, "box": box}
        comp = apply_scrim(small, sc)
        return sc, contrast(title_lum, float(np.percentile(_region(_relative_luminance_map(comp), block), 90)))

    # Use only as much shadow as the text needs (aim a little above 4.5:1), up to the cap.
    scrim, ratio = _measure(opacity)
    for op in () if fixed else (0.25, 0.35, 0.45, 0.55):
        if op >= opacity:
            break
        sc, r = _measure(op)
        if r >= TARGET_CONTRAST + 0.8:
            scrim, ratio = sc, r
            break
    effect = theme.effect
    shadow = None
    stroke = None
    if effect == "glow":
        shadow = {"dx": 0.0, "dy": 0.0, "blur": 0.009, "opacity": 0.75, "color": theme.effect_color}
    elif effect == "shadow":
        shadow = {"dx": 0.0, "dy": 0.003, "blur": 0.005, "opacity": 0.6, "color": theme.effect_color}
    elif effect == "outline":
        stroke = {"width": 0.035, "color": theme.effect_color}
    if art is not None:
        shadow, stroke = None, None  # the art carries its own effects
    if ratio < TARGET_CONTRAST:
        flags.append("low_contrast")
        if shadow is None:
            shadow = {"dx": 0.0, "dy": 0.002, "blur": 0.007, "opacity": 0.8}
    elif shadow is None and stroke is None and effect == "auto" and ratio < SHADOW_BELOW and art is None:
        shadow = {"dx": 0.0, "dy": 0.002, "blur": 0.004, "opacity": 0.4}
    label_color = theme.label_color or rgb_to_hex(mix(hex_to_rgb(color), (255, 255, 255), 0.35))

    doc = {
        "canvas": {"width": W, "height": H},
        "zone": zone,
        "max_width": wide,  # the show's width limit, for the checks on hand edits
        "layers": [
            {"id": "bg", "type": "image", "fit": "cover", "locked": True},
            {"id": "scrim", "type": "scrim", **scrim},
            {
                "id": "label",
                "type": "text",
                "text": label_text,
                "lines": [label_text],
                "font": fonts.family(theme.label_font).name,
                "weight": label_weight,
                **({"bold": list(bold_span), "bold_weight": bold_weight} if bold_span else {}),
                **({"icon": icon_doc} if icon_doc else {}),
                "size": round(theme.label_scale, 4),
                "tracking": theme.label_tracking,
                "line_height": 1.0,
                "color": label_color,
                "align": align,
                "x": round(x_px / W, 5),
                "y": round(label_y / H, 5),
            },
            {
                "id": "title",
                "type": "text",
                "text": title,
                "lines": lines,
                "case": case,
                "font": fam.name,
                "weight": weight,
                "size": round(scale, 4),
                "tracking": theme.title_tracking,
                "line_height": fam.line_height,
                "color": color,
                "align": align,
                "x": round(x_px / W, 5),
                "y": round(title_y / H, 5),
                "max_width": title_max_w,
                "max_lines": 2,
                "shadow": shadow,
                "stroke": stroke,
            },
        ],
    }
    if art is not None:
        doc["layers"][3]["hidden"] = True  # kept so the card can go back to the typed title
        if art_label:
            doc["layers"][2]["hidden"] = True  # the S/E line is drawn into the art
        doc["layers"].append(
            {
                "id": "title_art",
                "type": "art",
                "asset_id": art_asset_id,
                "text": title,
                "label": label if art_label else None,  # the S/E line inside the art, if any
                "align": align,
                "x": round((x_px if left else x_px - art_w / 2 if center else x_px - art_w) / W, 5),
                "y": round(art_top / H, 5),
                "w": round(art_w / W, 5),
                "h": round(art_h / H, 5),
                "shadow": shadow,
            },
        )
    return LayoutResult(doc=doc, flags=flags, contrast=round(ratio, 2), block=block)
