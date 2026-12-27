"""Face detection with OpenCV's YuNet model.

The model file (about 230 KB) is downloaded while the Docker image builds. If it's
missing, face detection is off: placement then relies on the busy-area check.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .render import framed

log = logging.getLogger("frametxt.faces")

MODEL_PATH = Path(
    os.environ.get(
        "FRAMETXT_FACE_MODEL",
        str(Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet_2023mar.onnx"),
    )
)


@dataclass(frozen=True)
class Box:
    """A rectangle in fractions of the image (0..1)."""

    x: float
    y: float
    w: float
    h: float
    score: float = 1.0

    @property
    def x1(self) -> float:
        return self.x + self.w

    @property
    def y1(self) -> float:
        return self.y + self.h

    def padded(self, pad: float) -> Box:
        """Grow by `pad` × the box size on every side (hair, chin, a little air)."""
        px, py = self.w * pad, self.h * pad
        return Box(max(0.0, self.x - px), max(0.0, self.y - py), min(1.0, self.w + 2 * px), min(1.0, self.h + 2 * py), self.score)

    def overlap(self, other: Box) -> float:
        """Area of intersection, in image fractions."""
        ix = max(0.0, min(self.x1, other.x1) - max(self.x, other.x))
        iy = max(0.0, min(self.y1, other.y1) - max(self.y, other.y))
        return ix * iy

    def as_dict(self) -> dict:
        return {k: round(v, 4) for k, v in asdict(self).items()}


class FaceDetector:
    def __init__(self, model_path: Path, score_threshold: float = 0.6) -> None:
        self._net = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320), score_threshold, 0.3, 50)
        self._lock = threading.Lock()  # the OpenCV detector isn't thread-safe

    def detect(self, img: Image.Image, max_width: int = 960) -> list[Box]:
        """The faces on the part of the still the card shows, as fractions of the card."""
        rgb = framed(img).convert("RGB")
        scale = min(1.0, max_width / rgb.width)
        w, h = max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))
        bgr = cv2.cvtColor(np.asarray(rgb.resize((w, h))), cv2.COLOR_RGB2BGR)
        with self._lock:
            self._net.setInputSize((w, h))
            _, faces = self._net.detect(bgr)
        boxes = []
        for f in faces if faces is not None else []:
            x, y, bw, bh = (float(v) for v in f[:4])
            boxes.append(Box(max(0.0, x / w), max(0.0, y / h), bw / w, bh / h, float(f[-1])))
        return boxes


@lru_cache
def get_detector() -> FaceDetector | None:
    if not MODEL_PATH.exists():
        log.warning("Face model not found at %s: face detection is off", MODEL_PATH)
        return None
    try:
        return FaceDetector(MODEL_PATH)
    except cv2.error as exc:
        log.error("Couldn't load the face model: %s", exc)
        return None
