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
    log.info("Card %s: uploading version %s to Plex item %s (%d bytes)", card_id, version_id, rating_key, len(jpeg))
    client.upload_thumb(rating_key, jpeg)
    say("Locking the thumbnail")
    client.set_thumb_lock(section, rating_key, True)
    thumb = client.episode_thumb(rating_key)
    log.info("Card %s: on Plex and locked; Plex's thumbnail path is now %s", card_id, thumb)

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
    log.info("Card %s: Plex item %s restored (%s) and unlocked; thumbnail path %s", card_id, rating_key, "original put back" if original else "no backup", thumb)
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


SAME_PICTURE = 8.0  # mean difference (0-255, small greyscale copies) below which two images match


def picture_diff(a: bytes, b: bytes) -> float | None:
    """How different two images look (0 = identical; Plex may re-encode or resize an upload).
    None if either can't be read."""

    def small(data: bytes) -> np.ndarray:
        img = Image.open(io.BytesIO(data)).convert("L").resize((64, 36), Image.Resampling.BILINEAR)
        return np.asarray(img, dtype=np.float32)

    try:
        return float(np.abs(small(a) - small(b)).mean())
    except Exception:  # noqa: BLE001
        return None


def same_picture(a: bytes, b: bytes) -> bool:
    """True when two images look the same (Plex may re-encode or resize an upload)."""
    diff = picture_diff(a, b)
    return diff is not None and diff < SAME_PICTURE


def check_applied(client=None) -> dict:
    """Compare every card on Plex with what Plex shows now (uses the thumbnail paths the last
    sync read). If another app or a person replaced it, the card goes back to review as
    "stale" with a `plex_changed` event, ready to apply again.

    A card is only sent back when FrameTxt could compare both pictures and they differ: if
    its own picture or Plex's can't be read, the card stays on Plex and the log says why."""
    changed = checked = moved = skipped = 0
    with session_scope() as db:
        rows = [
            (c.id, e.id, e.rating_key, e.plex_thumb_url, c.applied_thumb_url, c.applied_version_id)
            for c, e in db.execute(select(Card, Episode).join(Episode, Episode.id == Card.episode_id).where(Card.status == "applied"))
        ]
        if rows and client is None:
            client = _client(db)
    log.info("Checking %d cards on Plex for changes", len(rows))
    for card_id, ep_id, rating_key, now, ours, version_id in rows:
        checked += 1
        if not now:
            log.info("Card %s (Plex item %s): Plex has no thumbnail path for it; left as sent", card_id, rating_key)
            skipped += 1
            continue
        if now == ours:
            log.debug("Card %s (Plex item %s): thumbnail path unchanged (%s)", card_id, rating_key, now)
            continue
        log.info("Card %s (Plex item %s): thumbnail path changed from %s to %s; comparing pictures", card_id, rating_key, ours, now)
        try:
            current = client.image(now).content
        except PlexError as exc:
            log.warning("Card %s: couldn't download Plex's thumbnail %s (%s); left as sent", card_id, now, exc)
            skipped += 1
            continue
        try:
            with session_scope() as db:
                render = storage.render_path(db, db.get(CardVersion, version_id) if version_id else None)
                mine = render.read_bytes() if render is not None else None
        except OSError as exc:
            log.warning("Card %s: couldn't read FrameTxt's own picture (%s); left as sent", card_id, exc)
            skipped += 1
            continue
        if mine is None:
            log.warning("Card %s: the version sent to Plex (%s) has no picture to compare with; left as sent", card_id, version_id)
            skipped += 1
            continue
        diff = picture_diff(current, mine)
        with session_scope() as db:
            card = db.get(Card, card_id)
            if card is None or card.status != "applied":
                continue  # changed while we were downloading
            if diff is None:
                log.warning("Card %s: Plex's thumbnail %s couldn't be read as a picture; left as sent", card_id, now)
                skipped += 1
                continue
            if diff < SAME_PICTURE:
                card.applied_thumb_url = now  # same picture under a new path: still ours
                moved += 1
                log.info("Card %s: same picture under a new path (difference %.1f, limit %.1f); still on Plex", card_id, diff, SAME_PICTURE)
                continue
            card.status = "stale"
            changed += 1
            log.warning(
                "Card %s (Plex item %s): Plex now shows a different picture (difference %.1f, limit %.1f); back to review",
                card_id, rating_key, diff, SAME_PICTURE,
            )
            events.log(db, "card", "plex_changed", card_id, episode_id=ep_id, thumb=now, was=ours, difference=round(diff, 1))
    log.info("Plex check done: %d checked, %d changed, %d same picture under a new path, %d couldn't be checked", checked, changed, moved, skipped)
    return {"checked": checked, "changed": changed}
