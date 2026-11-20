"""Colour helpers: palettes from posters, the title colour, contrast maths."""

from __future__ import annotations

import colorsys

import cv2
import numpy as np
from PIL import Image

OFF_WHITE = "#F2EEE6"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def rgb_to_hex(rgb) -> str:
    r, g, b = (int(round(max(0, min(255, c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _channel(c: float) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb) -> float:
    """WCAG relative luminance (0 black .. 1 white)."""
    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def mix(rgb_a, rgb_b, t: float) -> tuple[int, int, int]:
    return tuple(int(round(a * (1 - t) + b * t)) for a, b in zip(rgb_a, rgb_b, strict=True))  # type: ignore[return-value]


def extract_palette(img: Image.Image, k: int = 6) -> list[tuple[str, float]]:
    """Main colours of an image as (hex, share), most common first."""
    small = img.convert("RGB").copy()
    small.thumbnail((120, 120))
    px = np.asarray(small, dtype=np.float32).reshape(-1, 3)
    k = max(1, min(k, len(px)))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    cv2.setRNGSeed(7)
    _, labels, centers = cv2.kmeans(px, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k).astype(float)
    order = np.argsort(-counts)
    total = counts.sum() or 1.0
    return [(rgb_to_hex(centers[i]), float(counts[i] / total)) for i in order if counts[i] > 0]


def pick_title_color(palette: list[tuple[str, float]]) -> str:
    """The poster's most distinctive colour that will read on a dark scrim.

    Prefers saturated, reasonably bright colours that cover a real part of the
    poster. Mostly grey or black-and-white posters get off-white.
    """
    best, best_score = None, 0.0
    for hexcolor, share in palette:
        r, g, b = (c / 255 for c in hex_to_rgb(hexcolor))
        _, s, v = colorsys.rgb_to_hsv(r, g, b)
        if share < 0.03 or s < 0.30 or v < 0.40:
            continue
        score = s * 0.55 + v * 0.35 + min(share, 0.25) * 0.4
        if score > best_score:
            best, best_score = hexcolor, score
    return best or OFF_WHITE


def lift_for_contrast(color: str, background_lum: float, target: float = 4.5, max_steps: int = 10) -> tuple[str, float]:
    """Mix the colour toward white until it reaches the target contrast (last resort)."""
    rgb = hex_to_rgb(color)
    current = rgb
    ratio = contrast(luminance(current), background_lum)
    step = 0
    while ratio < target and step < max_steps:
        step += 1
        current = mix(rgb, (255, 255, 255), step / max_steps)
        ratio = contrast(luminance(current), background_lum)
    return rgb_to_hex(current), ratio


def readable_on_dark(color: str, target: float = 4.5, scrim_lum: float = 0.01) -> str:
    """The show's title colour, lifted toward white once (for the whole show) if it
    could never reach `target` contrast even on a nearly black scrim. Very dark
    poster colours (navy, maroon) would otherwise vanish on every card."""
    if contrast(luminance(hex_to_rgb(color)), scrim_lum) >= target:
        return color.upper()
    lifted, _ = lift_for_contrast(color, scrim_lum, target, max_steps=20)
    return lifted
