"""Small key-value settings stored in the `setting` table."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from . import crypto
from .models import Setting

CLIENT_ID_KEY = "plex.client_identifier"
ACCOUNT_TOKEN_KEY = "plex.account_token"
TMDB_KEY = "tmdb.key"  # secret
MEDIA_PREFIX_KEY = "media.plex_prefix"  # Plex-side path that maps to /media
FRAMES_KEY = "media.frames"  # "1" (default) or "0": grab frames from video files
QUEUE_PAUSED_KEY = "queue.paused"  # "1" while paused
STILLS_PREFER_KEY = "stills.prefer"  # "tmdb" (default), "plex" or "frame" (video frames first)
STILLS_USE_PLEX_KEY = "stills.use_plex"  # "1" (default) or "0"
IMAGE_PROVIDER_KEY = "image.provider"  # "openai" or "google": draws title art (off when unset)
IMAGE_MODEL_KEY = "image.model"
IMAGE_BASE_URL_KEY = "image.base_url"
IMAGE_QUALITY_KEY = "image.quality"  # OpenAI: low / medium (default) / high
IMAGE_API_KEY = "image.api_key"  # secret; blank reuses the key of a saved AI model from the same provider
PLACEMENT_KEY = "placement.default"  # "rules" (default) or "ai": who picks each card's still and spot
STYLE_DEFAULTS_KEY = "style.defaults"  # JSON: the user's default title style for new shows (style.DEFAULT_KEYS)
AUTO_LAYOUT_KEY = "sync.auto_layout"  # "1" (default) or "0": lay out new episodes of shows that have cards
WEBHOOK_ON_KEY = "webhook.on"  # "1" or "0" (default): accept Plex webhooks
WEBHOOK_CODE_KEY = "webhook.code"  # secret; the code in the webhook address
WEBHOOK_BASE_KEY = "webhook.base_url"  # the FrameTxt address the Plex server can reach (shown in Settings)
WEBHOOK_LAST_KEY = "webhook.last"  # JSON: when the last webhook arrived and what it was about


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


def delete(db: Session, key: str) -> None:
    row = db.get(Setting, key)
    if row is not None:
        db.delete(row)
        db.flush()


def client_identifier(db: Session) -> str:
    """Stable ID Plex uses to recognise this FrameTxt install (shown in Plex's device list)."""
    value = get(db, CLIENT_ID_KEY)
    if not value:
        value = f"frametxt-{uuid.uuid4()}"
        put(db, CLIENT_ID_KEY, value)
    return value
