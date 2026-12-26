"""Small key-value settings stored in the `setting` table."""

from __future__ import annotations

import os
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crypto
from .models import Setting

CLIENT_ID_KEY = "plex.client_identifier"
ACCOUNT_TOKEN_KEY = "plex.account_token"
TMDB_KEY = "tmdb.key"  # secret
MEDIA_PREFIX_KEY = "media.plex_prefix"  # only until there's a main server, and in settings files: use servers.media_path
LOCAL_THUMBS_KEY = "media.save_thumbs"  # "1" or "0" (default): save each card sent to Plex next to the video
FRAMES_KEY = "media.frames"  # "1" (default) or "0": grab frames from video files
QUEUE_PAUSED_KEY = "queue.paused"  # "1" while paused
STILLS_PREFER_KEY = "stills.prefer"  # "tmdb" (default), "plex" or "frame" (video frames first)
STILLS_USE_PLEX_KEY = "stills.use_plex"  # "1" (default) or "0"
PLACEMENT_KEY = "placement.default"  # "rules" (default) or "ai": who picks each card's still and spot
STYLE_DEFAULTS_KEY = "style.defaults"  # JSON: the user's default title style for new shows (style.DEFAULT_KEYS)
AUTO_LAYOUT_KEY = "sync.auto_layout"  # "1" (default) or "0": lay out new episodes of shows that have cards
WEBHOOK_ON_KEY = "webhook.on"  # "1" or "0" (default): accept Plex webhooks
WEBHOOK_CODE_KEY = "webhook.code"  # secret; the code in the webhook address
WEBHOOK_BASE_KEY = "webhook.base_url"  # the FrameTxt address the Plex server can reach (shown in Settings)
WEBHOOK_LAST_KEY = "webhook.last"  # JSON: when the last webhook arrived and what it was about
AURA_ON_KEY = "aura.on"  # "1" or "0" (default): artists' cards from AURA come first (aura.py)
AURA_URL_KEY = "aura.url"
AURA_KEY = "aura.key"  # secret
AURA_MODE_KEY = "aura.mode"  # "wins" (default) or "ask": when an artist has made a card
AURA_WAIT_KEY = "aura.wait_days"  # 0 / 3 / 7 (default) / 14: give the artist time first
AURA_STYLE_KEY = "aura.suggest_style"  # "1" or "0" (default): offer a title style close to the artist's cards
AURA_LAST_KEY = "aura.last"  # JSON: the last check of AURA
SYNC_CHECK_KEY = "sync.last_check"  # JSON: the last check of the cards on Plex (Settings → About)


def get(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(Setting, key)
    if row is None or row.value is None:
        return default
    return crypto.decrypt(row.value) if row.encrypted else row.value


def put(db: Session, key: str, value: str | None, *, secret: bool = False) -> None:
    row = db.get(Setting, key)
    stored = crypto.encrypt(value) if (secret and value is not None) else value
    if row is None:
        db.add(Setting(key=key, value=stored, encrypted=secret))
    else:
        row.value = stored
        row.encrypted = secret
    db.flush()


def get_together(db: Session, *keys: str) -> dict[str, str | None]:
    """Settings that belong together, such as an address and its key, read at the same moment."""
    stmt = select(Setting).where(Setting.key.in_(keys)).execution_options(populate_existing=True)
    rows = {row.key: row for row in db.scalars(stmt)}
    return {key: get(db, key) if key in rows else None for key in keys}


def delete(db: Session, key: str) -> None:
    row = db.get(Setting, key)
    if row is not None:
        db.delete(row)
        db.flush()


def client_identifier(db: Session) -> str:
    """Stable ID a media server uses to recognise this FrameTxt install (shown in its device list)."""
    value = get(db, CLIENT_ID_KEY)
    if not value:
        value = f"frametxt-{uuid.uuid4()}"
        put(db, CLIENT_ID_KEY, value)
    return value


def plex_client_identifier(db: Session) -> str:
    """The same for Plex, where test copies share one (`FRAMETXT_PLEX_CLIENT_ID`, set by testenv/), so an account doesn't
    collect a device for each. Not on Jellyfin: that signs out the last one with the same ID."""
    return os.environ.get("FRAMETXT_PLEX_CLIENT_ID", "").strip() or client_identifier(db)
