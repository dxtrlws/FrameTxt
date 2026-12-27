"""Find the black bars around a picture (a wide or 4:3 picture inside a 16:9 frame), so they can be cut off.

Two ways, because a dark scene looks a lot like a bar:
- Several frames of one video (`of_frames`): what stays black in every frame is a bar. A dark scene, a fade or a black
  title card is outvoted by the brighter frames; when none is bright enough to show an edge, nothing is cut.
- One picture (`of_picture`): only bars with a clear, straight edge along most of the side, and the same size on both
  sides, as real ones are. In doubt nothing is cut.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image

# Picked by trying them on 583 frames of 46 real episodes, 267 saved stills, darkened copies, and copies with bars added.
BLACK = 20  # 0-255: as bright as a bar gets (some videos and pictures have dark grey ones)
NOISE = 8  # how much brighter than its outer edge a bar can get further in
EDGE = 8  # how much brighter the picture is than the bar right beside it
CLEAR = 0.6  # the share of a side where that must show
MIN_SIDE = 0.008  # smaller isn't worth a cut (9 px of 1080)
MAX_SIDE = 0.23  # a square picture has 0.22, the widest film 0.18. More is a dark scene, or a phone video that can't fill a card
UNEVEN = 0.012  # how much two opposite bars may differ
MIN_FRAMES = 3


@dataclass(frozen=True)
class Bars:
    """How much of each side is a bar, as a share of the picture's width or height."""

    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0

    def __bool__(self) -> bool:
        return any((self.left, self.top, self.right, self.bottom))


NONE = Bars()


def _light(img: Image.Image) -> np.ndarray:
    """Brightness as the brightest of red, green and blue: a dark blue night isn't black."""
    return np.asarray(img.convert("RGB")).max(axis=2)


def _side(light: np.ndarray) -> float:
    """The bar at the top of `light` as a share of its height, or 0.0."""
    height = light.shape[0]
    most = int(height * MAX_SIDE) + 1
    rows = np.percentile(light[: most + 1], 98, axis=1)
    outer = float(rows[:2].max())
    if outer > BLACK:
        return 0.0
    lit = np.nonzero(rows > outer + NOISE)[0]
    if not len(lit):
        return 0.0  # black further in than any bar goes
    size = int(lit[0])
    if size < max(2, height * MIN_SIDE):
        return 0.0
    # The first rows of the picture can be half bar (scaling, compression): look just past them.
    soft = max(2, round(height * 0.004))
    inside = light[size + 1 : size + 1 + 2 * soft].astype(np.int16).max(axis=0)
    bar = light[: size - 1].astype(np.int16).mean(axis=0)
    if float((inside - bar > EDGE).mean()) < CLEAR:
        return 0.0
    return min(size + soft / 2, most) / height


def _both(light: np.ndarray) -> tuple[float, float]:
    """The bars above and below, or none when they don't match."""
    a, b = _side(light), _side(light[::-1])
    return (a, b) if a and b and abs(a - b) <= UNEVEN else (0.0, 0.0)


def _find(light: np.ndarray) -> Bars:
    top, bottom = _both(light)
    height = light.shape[0]
    # Without the bars above and below, so a picture with bars all round shows its side edges too.
    middle = light[round(top * height) : height - round(bottom * height)]
    left, right = _both(middle.T)
    if not (top or bottom) and (left or right):  # the other way round: narrow enough to hide the top's edge
        width = light.shape[1]
        top, bottom = _both(light[:, round(left * width) : width - round(right * width)])
    return Bars(left, top, right, bottom)


def of_picture(img: Image.Image) -> Bars:
    """The bars in one picture. None unless their edges are clear and opposite ones match."""
    return _find(_light(img))


def of_frames(frames: Sequence[Image.Image]) -> Bars:
    """The bars every frame of a video has. None with fewer than MIN_FRAMES frames of the same size."""
    if len(frames) < MIN_FRAMES or len({f.size for f in frames}) > 1:
        return NONE
    light = _light(frames[0])
    for f in frames[1:]:
        light = np.maximum(light, _light(f))
    return _find(light)


def trim(img: Image.Image, bars: Bars) -> Image.Image:
    """`img` without its bars (the same picture when it has none)."""
    if not bars:
        return img
    w, h = img.size
    return img.crop((round(bars.left * w), round(bars.top * h), w - round(bars.right * w), h - round(bars.bottom * h)))


def to_jpeg(img: Image.Image, canvas: tuple[int, int] = (1920, 1080), quality: int = 95) -> bytes:
    """A trimmed picture as JPEG, no bigger than it takes to fill `canvas`."""
    img = img.convert("RGB")
    scale = max(canvas[0] / img.width, canvas[1] / img.height)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
