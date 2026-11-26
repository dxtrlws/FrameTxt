"""Send approved cards to Plex, put the originals back, and notice when something else changes them.

Rules (CLAUDE.md):
- Nothing goes to Plex without approval, unless auto-apply is on for that library.
- The episode's original Plex thumbnail is backed up (asset kind `original_thumb`) before the
  first upload, and that backup is saved before anything is uploaded. Restore always works.
- After each upload the episode's thumbnail field is locked, so "Refresh all metadata" and
  new-episode scans leave it alone. Restore unlocks it.
"""

from __future__ import annotations

import io
import logging

import numpy as np
from PIL import Image
from sqlalchemy import select

from . import assets, events, local_thumbs, plex_service, storage
from .db import session_scope
from .models import Asset, Card, CardVersion, Episode, Library, Show, utcnow
from .plex.client import PlexError

log = logging.getLogger("frametxt.plex_apply")


class ApplyError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def _client(db):
    server = plex_service.current_server(db)
    if server is None:
        raise ApplyError("Plex isn't connected", "plex_unauthorized")
    return plex_service.client_for(db, server, timeout=60)


def backup_original(card_id: int) -> int | None:
    """Download and keep the episode's current Plex thumbnail, once. Returns the asset id
    (None if Plex has no thumbnail for the episode). Raises if it can't be saved, so
    nothing is ever uploaded without a backup."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        if ep.original_thumb_asset_id:
            row = db.get(Asset, ep.original_thumb_asset_id)
            if row is not None and assets.abs_path(row).exists():
                return row.id
        thumb = ep.plex_thumb_url
        client = _client(db)
    if not thumb:
        return None
    data = client.image(thumb).content
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception as exc:  # noqa: BLE001
        raise ApplyError("Plex's current thumbnail couldn't be read, so it wasn't backed up; nothing was sent") from exc
    with session_scope() as db:
        row = assets.save_image(db, "original_thumb", data, max_width=4096)
        ep = db.get(Card, card_id).episode
        ep.original_thumb_asset_id = row.id
        events.log(db, "episode", "original_backed_up", ep.id, asset_id=row.id, sha256=row.sha256)
        return row.id


def apply_card(card_id: int, progress=None) -> None:
    say = progress or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            raise ApplyError("Card no longer exists", "not_found")
        version = db.get(CardVersion, card.current_version_id) if card.current_version_id else None
        render = storage.render_path(db, version)
        if render is None:
            raise ApplyError("This card has no render to send", "not_found")
        ep = card.episode
        library = db.get(Library, db.get(Show, ep.show_id).library_id)
        rating_key, section, episode_id = ep.rating_key, library.plex_key, ep.id
        version_id = version.id
        jpeg = render.read_bytes()

    say("Backing up the Plex thumbnail")
    backup_original(card_id)  # saved (or known to be absent) before anything is uploaded

    with session_scope() as db:
        client = _client(db)
    say("Uploading to Plex")
    client.upload_thumb(rating_key, jpeg)
    say("Locking the thumbnail")
    client.set_thumb_lock(section, rating_key, True)
    thumb = client.episode_thumb(rating_key)

    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        card.status = "applied"
        card.applied_version_id = version_id
        card.applied_at = utcnow()
        card.applied_thumb_url = thumb
        ep.plex_thumb_url = thumb
        ep.thumb_locked = True
        version = db.get(CardVersion, version_id)
        events.log(db, "card", "card_applied", card.id, episode_id=ep.id, version=version.version_no if version else None, locked=True)

    local_thumbs.after_apply(episode_id, jpeg, say)  # other media servers: never undoes the Plex send


def restore_card(card_id: int, progress=None) -> None:
    say = progress or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            raise ApplyError("Card no longer exists", "not_found")
        ep = card.episode
        library = db.get(Library, db.get(Show, ep.show_id).library_id)
        rating_key, section, episode_id = ep.rating_key, library.plex_key, ep.id
        row = db.get(Asset, ep.original_thumb_asset_id) if ep.original_thumb_asset_id else None
        original = assets.abs_path(row).read_bytes() if row is not None and assets.abs_path(row).exists() else None
        client = _client(db)
    if original is not None:
        say("Putting the original back")
        client.upload_thumb(rating_key, original)
    say("Unlocking the thumbnail")
    client.set_thumb_lock(section, rating_key, False)
    thumb = client.episode_thumb(rating_key)
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        card.status = "approved" if card.current_version_id else "none"
        card.applied_version_id = None
        card.applied_at = None
        card.applied_thumb_url = None
        ep.plex_thumb_url = thumb
        ep.thumb_locked = False
        events.log(db, "card", "card_restored", card.id, episode_id=ep.id, had_backup=original is not None)

    local_thumbs.after_restore(episode_id, say)


# -- noticing changes ---------------------------------------------------------------


def same_picture(a: bytes, b: bytes) -> bool:
    """True when two images look the same (Plex may re-encode or resize an upload)."""

    def small(data: bytes) -> np.ndarray:
        img = Image.open(io.BytesIO(data)).convert("L").resize((64, 36), Image.Resampling.BILINEAR)
        return np.asarray(img, dtype=np.float32)

    try:
        return float(np.abs(small(a) - small(b)).mean()) < 8.0
    except Exception:  # noqa: BLE001
        return False


def check_applied(client=None) -> dict:
    """Compare every card on Plex with what Plex shows now (uses the thumbnail paths the last
    sync read). If another app or a person replaced it, the card goes back to review as
    "stale" with a `plex_changed` event, ready to apply again."""
    changed = checked = 0
    with session_scope() as db:
        rows = [
            (c.id, e.id, e.plex_thumb_url, c.applied_thumb_url, c.applied_version_id)
            for c, e in db.execute(select(Card, Episode).join(Episode, Episode.id == Card.episode_id).where(Card.status == "applied"))
        ]
        if rows and client is None:
            client = _client(db)
    for card_id, ep_id, now, ours, version_id in rows:
        checked += 1
        if not now or now == ours:
            continue
        try:
            current = client.image(now).content
            with session_scope() as db:
                v = db.get(CardVersion, version_id) if version_id else None
                render = db.get(Asset, v.render_asset_id) if v and v.render_asset_id else None
                mine = assets.abs_path(render).read_bytes() if render is not None else None
        except (PlexError, OSError) as exc:
            log.info("Couldn't check card %s: %s", card_id, exc)
            continue
        with session_scope() as db:
            card = db.get(Card, card_id)
            if mine is not None and same_picture(current, mine):
                card.applied_thumb_url = now  # same picture under a new path: still ours
                continue
            card.status = "stale"
            changed += 1
            events.log(db, "card", "plex_changed", card_id, episode_id=ep_id, thumb=now)
    return {"checked": checked, "changed": changed}
