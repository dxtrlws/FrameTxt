"""Files under /assets, tracked in the `asset` table (deduplicated by SHA-256)."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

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


def save_bytes(db: Session, kind: str, data: bytes, *, ext: str, subdir: str) -> Asset:
    """Store a file byte for byte (a thumbnail found next to a video, put back exactly on Restore)."""
    sha = hashlib.sha256(data).hexdigest()
    rel = Path(kind) / subdir / f"{sha}{ext}"
    existing = db.scalars(select(Asset).where(Asset.sha256 == sha, Asset.path == rel.as_posix())).first()
    if existing is not None and abs_path(existing).exists():
        return existing
    dest = root() / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.width, img.height
    except Exception:  # noqa: BLE001 - kept even if it isn't a picture Pillow reads
        width = height = None
    asset = existing or Asset(kind=kind, path=rel.as_posix(), sha256=sha)
    asset.width, asset.height, asset.bytes = width, height, len(data)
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


def cached(name: str, draw: Callable[[], Image.Image], fmt: str, **options: Any) -> Path:
    """A picture drawn once and kept in thumbs/. A page asks for the same one several times at once, so it only gets its
    name when it's whole: browsers keep what they're sent for a year, half a picture too."""
    dest = root() / "thumbs" / name
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{name}.{uuid4().hex}.tmp")
        try:
            draw().save(tmp, fmt, **options)
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
    return dest


def thumbnail_path(asset: Asset, width: int) -> Path:
    """A cached smaller copy for the web UI."""

    def draw() -> Image.Image:
        img = Image.open(abs_path(asset))
        img.thumbnail((width, width))
        return img.convert("RGB")

    return cached(f"{asset.sha256}_w{width}.jpg", draw, "JPEG", quality=85)


# -- the S/E line picture -------------------------------------------------------------

LABEL_ICON_KIND = "label_icon"
LABEL_ICON_MAX = 512  # px tall; it's drawn about as tall as a capital letter


class IconRejected(ValueError):
    """An uploaded picture that can't be used (the message is shown as is)."""


def prepare_label_icon(data: bytes) -> bytes:
    """A picture for the S/E line as a PNG: trimmed to what's drawn (by its transparency) and
    at most LABEL_ICON_MAX px tall."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:  # Pillow raises many kinds for a file it can't read
        raise IconRejected("That isn't a picture FrameTxt can read. Use a PNG.") from exc
    img = img.convert("RGBA")
    box = img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if box is None:
        raise IconRejected("That picture is empty (fully transparent).")
    img = img.crop(box)
    if img.height > LABEL_ICON_MAX:
        img = img.resize((max(1, round(img.width * LABEL_ICON_MAX / img.height)), LABEL_ICON_MAX), Image.Resampling.LANCZOS)
    if img.width > img.height * 8:
        raise IconRejected("That picture is too wide for the S/E line. Use one about as wide as it is tall.")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def label_icon(asset_id: int) -> Image.Image:
    """The S/E line picture (RGBA), for the renderer. LookupError if it's missing."""
    from .db import session_scope

    with session_scope() as db:
        row = db.get(Asset, asset_id)
        path = abs_path(row) if row is not None and row.kind == LABEL_ICON_KIND else None
    if path is None or not path.exists():
        raise LookupError("no S/E line picture")
    return _icon_file(str(path))


@lru_cache(maxsize=16)
def _icon_file(path: str) -> Image.Image:  # files are named by their SHA-256, so never change
    img = Image.open(path)
    img.load()
    return img.convert("RGBA")
