"""The places a title may go, and how suitable each is on a given still.

Only bottom-left, bottom-right, middle-left and middle-right are picked automatically;
bottom-centre is used when a show's style, the editor or AI placement asks for it (never the top). A spot is ruled out if a face, padded for hair and chin, falls inside it.
The rest are ranked by how calm (few edges), unremarkable (low saliency) and dark
the area is.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image

from .faces import Box
from .render import framed

ZONES = ("bottom_left", "bottom_right", "middle_left", "middle_right")  # the automatic layout picks from these
ALL_ZONES = (*ZONES, "bottom_center")  # bottom_center only when the show's style, the editor or AI placement asks for it
MARGIN_X = 0.05
MARGIN_Y = 0.05
BLOCK_W = 0.40
BLOCK_H = 0.38  # label + two title lines at ~15% height
FACE_PAD = 0.35


def zone_box(zone: str, block_w: float = BLOCK_W, block_h: float = BLOCK_H) -> Box:
    if zone.endswith("center"):
        x = 0.5 - block_w / 2
    else:
        x = MARGIN_X if zone.endswith("left") else 1.0 - MARGIN_X - block_w
    if zone.startswith("bottom"):
        y = 1.0 - MARGIN_Y - block_h
    else:
        y = 0.5 - block_h / 2 + 0.02  # a touch below centre reads more naturally
    return Box(x, y, block_w, block_h)


@dataclass
class ZoneScore:
    zone: str
    eligible: bool
    face_overlap: float  # fraction of the zone covered by (padded) faces
    busy: float  # 0 calm .. 1 lots of detail
    salient: float  # 0 .. 1 how eye-catching the area is
    brightness: float  # mean luminance
    p75: float  # 75th-percentile luminance (bright patches)
    score: float  # 0..1, higher is better

    def as_dict(self) -> dict:
        d = asdict(self)
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()}


def _saliency(gray: np.ndarray) -> np.ndarray:
    """Spectral-residual saliency (Hou & Zhang 2007), 0..1, same size as `gray`."""
    small = cv2.resize(gray, (64, 64)).astype(np.float32)
    f = np.fft.fft2(small)
    log_amp = np.log(np.abs(f) + 1e-6)
    phase = np.angle(f)
    residual = log_amp - cv2.blur(log_amp, (3, 3))
    sal = np.abs(np.fft.ifft2(np.exp(residual + 1j * phase))) ** 2
    sal = cv2.GaussianBlur(sal.astype(np.float32), (9, 9), 2.5)
    sal = cv2.resize(sal, (gray.shape[1], gray.shape[0]))
    rng = float(sal.max() - sal.min()) or 1.0
    return (sal - sal.min()) / rng


def analyse(
    img: Image.Image,
    faces: list[Box],
    allowed: tuple[str, ...] = ZONES,
    block: tuple[float, float] = (BLOCK_W, BLOCK_H),
) -> dict[str, ZoneScore]:
    """Score each allowed spot for a text block of `block` = (width, height) fractions."""
    rgb = framed(img).convert("RGB").resize((480, 270), Image.Resampling.BILINEAR)
    arr = np.asarray(rgb)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    lum = gray.astype(np.float32) / 255.0
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 60, 160) > 0
    sal = _saliency(gray)
    H, W = gray.shape
    padded = [f.padded(FACE_PAD) for f in faces]

    out: dict[str, ZoneScore] = {}
    for zone in allowed:
        box = zone_box(zone, *block)
        x0, y0 = int(box.x * W), int(box.y * H)
        x1, y1 = int(box.x1 * W), int(box.y1 * H)
        e = edges[y0:y1, x0:x1]
        busy = min(1.0, float(e.mean()) / 0.18) if e.size else 1.0
        salient = float(sal[y0:y1, x0:x1].mean()) if e.size else 1.0
        region = lum[y0:y1, x0:x1]
        bright = float(region.mean()) if region.size else 1.0
        p75 = float(np.percentile(region, 75)) if region.size else 1.0
        overlap = sum(box.overlap(f) for f in padded) / (box.w * box.h)
        bright_pen = max(0.0, p75 - 0.5) / 0.5
        score = max(0.0, 1.0 - (0.45 * busy + 0.35 * min(1.0, salient * 2.5) + 0.20 * bright_pen))
        out[zone] = ZoneScore(zone, overlap <= 0.0, overlap, busy, salient, bright, p75, score)
    return out


def best_zone(scores: dict[str, ZoneScore], avoid: set[str] | None = None) -> ZoneScore:
    """Best eligible zone; if every zone has a face, the one with the least overlap."""
    avoid = avoid or set()
    ranked = sorted(scores.values(), key=lambda z: (not z.eligible, z.zone in avoid, z.face_overlap, -z.score))
    return ranked[0]
