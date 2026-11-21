"""Files under /assets, tracked in the `asset` table (deduplicated by SHA-256)."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Asset


def root() -> Path:
    return get_settings().assets_dir


def abs_path(asset: Asset) -> Path:
    return root() / asset.path


MAX_WIDTH = 1920  # cards are 1920x1080; bigger stills only slow everything down


def save_image(db: Session, kind: str, data: bytes, *, subdir: str | None = None, max_width: int = MAX_WIDTH) -> Asset:
    """Store image bytes (any format Pillow reads). Big images are scaled down to
    `max_width`; JPEGs that are already small enough are kept byte-for-byte."""
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalars(select(Asset).where(Asset.sha256 == sha, Asset.kind == kind)).first()
    if existing is not None and abs_path(existing).exists():
        return existing
    img = Image.open(io.BytesIO(data))
    img.load()
    if img.width > max_width:
        img = img.convert("RGB").resize((max_width, round(img.height * max_width / img.width)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92)
        data = buf.getvalue()
    elif img.format != "JPEG":
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=92)
        data = buf.getvalue()
    rel = Path(kind) / (subdir or sha[:2]) / f"{sha}.jpg"
    dest = root() / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    asset = Asset(kind=kind, path=rel.as_posix(), sha256=sha, width=img.width, height=img.height, bytes=len(data))
    db.add(asset)
    db.flush()
    return asset


def save_png(db: Session, kind: str, data: bytes) -> Asset:
    """Store PNG bytes as they are (keeps transparency; used for title art)."""
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalars(select(Asset).where(Asset.sha256 == sha, Asset.kind == kind)).first()
    if existing is not None and abs_path(existing).exists():
        return existing
    img = Image.open(io.BytesIO(data))
    rel = Path(kind) / sha[:2] / f"{sha}.png"
    dest = root() / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    asset = Asset(kind=kind, path=rel.as_posix(), sha256=sha, width=img.width, height=img.height, bytes=len(data))
    db.add(asset)
    db.flush()
    return asset


def open_rgba(asset: Asset) -> Image.Image:
    img = Image.open(abs_path(asset))
    img.load()
    return img.convert("RGBA")


def open_image(asset: Asset) -> Image.Image:
    img = Image.open(abs_path(asset))
    img.load()
    return img.convert("RGB")


def thumbnail_path(asset: Asset, width: int) -> Path:
    """A cached smaller copy for the web UI."""
    src = abs_path(asset)
    dest = root() / "thumbs" / f"{asset.sha256}_w{width}.jpg"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(src)
        img.thumbnail((width, width))
        img.convert("RGB").save(dest, "JPEG", quality=85)
    return dest
