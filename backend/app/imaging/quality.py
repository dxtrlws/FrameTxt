"""How good is a still as a thumbnail background? (sharpness, exposure, detail)"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class StillQuality:
    width: int
    height: int
    sharpness: float  # 0..1
    brightness: float  # mean luminance 0..1
    spread: float  # luminance std-dev 0..1
    score: float  # 0..1 overall
    reject: str | None = None  # why it can't be used at all


def to_gray_small(img: Image.Image, width: int = 640) -> np.ndarray:
    rgb = img.convert("RGB")
    h = max(1, round(rgb.height * width / max(1, rgb.width)))
    small = rgb.resize((width, h), Image.Resampling.BILINEAR)
    return cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)


def assess(img: Image.Image, whole: tuple[int, int] | None = None) -> StillQuality:
    """`whole` is the picture's size before its black bars were cut off: cutting them off costs no detail, so it's what
    counts for how big the picture is."""
    gray = to_gray_small(img)
    lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharp = min(1.0, math.log10(lap + 1.0) / 3.0)
    g = gray.astype(np.float32) / 255.0
    bright = float(g.mean())
    spread = float(g.std())
    width, height = whole or img.size
    res = min(1.0, width / 1920)
    exposure = max(0.0, 1.0 - abs(bright - 0.42) * 1.8)
    score = 0.30 * res + 0.35 * sharp + 0.20 * exposure + 0.15 * min(1.0, spread / 0.25)

    reject = None
    if width < 640 or height < 300:
        reject = "too_small"
    elif spread < 0.035:
        reject = "flat"  # blank, title card or fade
    elif bright < 0.05:
        reject = "black"
    elif bright > 0.95:
        reject = "white"
    return StillQuality(img.width, img.height, round(sharp, 3), round(bright, 3), round(spread, 3), round(score, 3), reject)
