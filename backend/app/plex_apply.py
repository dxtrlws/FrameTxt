"""Send approved cards to Plex, put the originals back, and notice when something else changes them.

Rules:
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

from . import assets, aura, events, kometa, local_thumbs, notify, servers, storage
from .db import session_scope
from .models import Asset, Card, CardVersion, Episode, Event, Library, Show, utcnow
from .servers import links
from .servers.base import ServerError, current_picture

log = logging.getLogger("frametxt.plex_apply")


class ApplyError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def _client(db):
    server = servers.current_server(db)
    if server is None:
        raise ApplyError("No media server is connected", "plex_unauthorized")
    return servers.client_for(db, server, timeout=60)


def backup_original(card_id: int) -> int | None:
    """Download and keep the episode's current Plex thumbnail, once. Returns the asset id
    (None if Plex has no thumbnail for the episode). Raises if it can't be saved, so
    nothing is ever uploaded without a backup.

    A card sent again without one had no original: what shows now is the card (or what replaced it), never that."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        over_artists = aura.over_artists(db, ep)
        row = db.get(Asset, ep.original_thumb_asset_id) if ep.original_thumb_asset_id else None
        have = row.id if row is not None and assets.abs_path(row).exists() else None
        if have is not None and not over_artists:
            return have
        if card.applied_version_id is not None and not over_artists:
            return None
        thumb, remote_id = ep.server_thumb, ep.remote_id
        client = _client(db)
    data, found = current_picture(client, remote_id, thumb)
    if data is None:
        if found:
            log.info("Card %s: %s lists a picture for item %s but doesn't have it; nothing to back up", card_id, client.label, remote_id)
        return have
    if found != thumb:
        if links.is_a_version(card_id, data, closely=True):
            # An earlier try got as far as the upload: that's the card, not the original
            log.info("Card %s: %s item %s shows this card already; nothing to back up", card_id, client.label, remote_id)
            return have
        if over_artists:
            raise ApplyError(f"The picture on {client.label} changed since the last sync, so nothing was sent. Sync, then pick again")
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception as exc:  # noqa: BLE001
        raise ApplyError(f"{client.label}'s current thumbnail couldn't be read, so it wasn't backed up; nothing was sent") from exc
    source = what_replaced(client, remote_id)["source"]
    with session_scope() as db:
        row = assets.save_image(db, "original_thumb", data, max_width=4096)
        ep = db.get(Card, card_id).episode
        ep.original_thumb_asset_id = row.id
        ep.original_uploaded = None if source == "unknown" else source == "another_app"
        aura.after_backup(db, ep, over_artists)
        events.log(db, "episode", "original_backed_up", ep.id, asset_id=row.id, sha256=row.sha256)
        return row.id


def apply_card(card_id: int, progress=None, by_hand: bool = False, server_id: int | None = None, was: str = "applied") -> None:
    """Send the card to the main server, then to every other server that has the episode. The main
    server is skipped when it already shows this version (only another server needed it).
    `server_id`: send it to that other server only (the card is already on the main server); `was` is the
    card's status before, so a card still changed somewhere else stays in review.
    Nothing is sent when nobody approved the card as it is now."""
    say = progress or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            raise ApplyError("Card no longer exists", "not_found")
        if card.current_version_id is not None and not card.reviewed:
            log.info("Card %s: it was made anew after it was approved; not sent", card_id)
            if card.status == "applying":
                card.status = "needs_review"
            return
        if not by_hand and server_id is None and aura.back_to_review(aura.Cover(db, [card.episode.show_id]), card):
            # Queued before the artist's card came: only a pick on the episode itself goes over that
            log.info("Card %s: an artist's card is on the main server now; not sent", card_id)
            aura.settle(db, [card.episode.show_id])
            return
        version = db.get(CardVersion, card.current_version_id) if card.current_version_id else None
        render = storage.render_path(db, version)
        if render is None:
            raise ApplyError("This card has no render to send", "not_found")
        ep = card.episode
        library = db.get(Library, db.get(Show, ep.show_id).library_id)
        remote_id, section, episode_id = ep.remote_id, library.remote_key, ep.id
        version_id = version.id
        jpeg = render.read_bytes()
        sent_before = card.applied_thumb_url  # the card's earlier upload, when it's sent again
        up_to_date = card.applied_version_id == version_id and bool(sent_before) and ep.server_thumb == sent_before

    if server_id is not None:
        log.info("Card %s: sending version %s to server %s only", card_id, version_id, server_id)
        links.send(card_id, version_id, jpeg, by_hand=by_hand, server_id=server_id, say=say)  # problems stay on the link
        with session_scope() as db:
            card = db.get(Card, card_id)
            card.status = links.settled_status(db, card, was) if card.current_version_id == version_id else "needs_review"
        return

    if up_to_date:
        log.info("Card %s: version %s is already on the main server; sending it to the other servers only", card_id, version_id)
        with session_scope() as db:
            card = db.get(Card, card_id)
            card.status, card.send_again = "applied" if card.current_version_id == version_id else "needs_review", False
        links.send(card_id, version_id, jpeg, by_hand=by_hand, say=say)
        return

    say("Backing up the original thumbnail")
    backup_original(card_id)  # saved (or known to be absent) before anything is uploaded

    with session_scope() as db:
        client = _client(db)
        label_plan = kometa.plan(db)
    say(f"Uploading to {client.label}")
    log.info("Card %s: uploading version %s to %s item %s (%d bytes)", card_id, version_id, client.label, remote_id, len(jpeg))
    client.upload_thumb(remote_id, jpeg)
    locked = client.capabilities.can_lock  # Jellyfin can't lock just the picture; the change check covers it
    if locked:
        say("Locking the thumbnail")
        client.set_thumb_lock(section, remote_id, True)
    thumb = client.episode_thumb(remote_id)
    if client.capabilities.removes_upload and sent_before and sent_before != thumb:
        client.remove_upload(remote_id, sent_before)  # Tofa keeps every upload; don't pile up old versions
    log.info("Card %s: on %s%s; its thumbnail path is now %s", card_id, client.label, " and locked" if locked else " (not locked)", thumb)
    added, removed, label_error = labels_on_send(client, section, remote_id, label_plan, say, card_id)

    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        card.status = "applied" if card.current_version_id == version_id else "needs_review"
        card.send_again = False
        card.applied_version_id = version_id
        card.applied_at = utcnow()
        card.applied_thumb_url = thumb
        ep.server_thumb = thumb
        ep.thumb_locked, ep.keeps_theirs = locked, False
        aura.after_send(db, ep)
        labels = {}
        if added or removed:
            card.label_changes = kometa.merge(card.label_changes, added, removed)
            labels = {"labels_added": added, "labels_removed": removed}
            if kometa.has_overlay(removed):
                ep.kometa_overlay = False
        version = db.get(CardVersion, version_id)
        events.log(
            db, "card", "card_applied", card.id, episode_id=ep.id, version=version.version_no if version else None, locked=locked, **labels
        )
        if label_error:
            events.log(db, "card", "labels_failed", card.id, episode_id=ep.id, when="send", error=label_error[:300])

    local_thumbs.after_apply(episode_id, jpeg, say)  # other media servers: never undoes the Plex send
    links.send(card_id, version_id, jpeg, by_hand=by_hand, say=say)  # problems stay on each server's link


def restore_card(card_id: int, progress=None) -> None:
    """The card can be sent again after this when it was approved as it is now. Otherwise it waits in Review."""
    say = progress or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            raise ApplyError("Card no longer exists", "not_found")
        ep = card.episode
        aside = ep.id if card.applied_version_id is None else None
        cover = aura.Cover(db, [ep.show_id])
        if aside is None and cover.showing(ep, card):
            # The artist's came back over it: the original mustn't go over that
            aura.keep(db, card, cover.artist(ep))
            card.status = "restoring"
            aside = ep.id
    if aside is not None:
        # It stepped aside for an artist's card, which stays on the main server, or the main server has its original
        # back already: only the other places are cleared.
        local_thumbs.after_restore(aside, say)
        links.restore(card_id, say)
        with session_scope() as db:
            card = db.get(Card, card_id)
            artist = aura.Cover(db, [card.episode.show_id]).artist(card.episode)
            card.status = "artist" if artist is not None else card.off_server()
        return
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        library = db.get(Library, db.get(Show, ep.show_id).library_id)
        remote_id, section, episode_id = ep.remote_id, library.remote_key, ep.id
        row = db.get(Asset, ep.original_thumb_asset_id) if ep.original_thumb_asset_id else None
        original = assets.abs_path(row).read_bytes() if row is not None and assets.abs_path(row).exists() else None
        lost = original is None and ep.original_thumb_asset_id is not None
        # An upload (the artist's card, another app's) doesn't come back by itself on Tofa
        was_upload = bool(ep.original_uploaded) or aura.original_is_artists(db, ep)
        sent = card.applied_thumb_url
        label_changes = card.label_changes
        undo_labels = kometa.undo_on_restore(db)
        client = _client(db)
    if client.capabilities.removes_upload:
        # Tofa: delete the card's upload and Tofa shows what it would by itself
        say("Removing the card")
        client.remove_upload(remote_id, sent)
        links.put_upload_back(client, remote_id, original, was_upload)
        how = "card's upload removed"
    elif original is not None:
        say("Putting the original back")
        client.upload_thumb(remote_id, original)
        how = "original put back"
    else:
        how = links.clear_card(client, remote_id, card_id, sent, lost=lost)
    if client.capabilities.can_lock:
        say("Unlocking the thumbnail")
        client.set_thumb_lock(section, remote_id, False)
    thumb = client.episode_thumb(remote_id)
    log.info("Card %s: %s item %s restored (%s); thumbnail path %s", card_id, client.label, remote_id, how, thumb)
    put_back, label_error = labels_on_restore(client, section, remote_id, label_changes, undo_labels, say, card_id)
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        card.status = card.off_server()
        card.send_again = False
        card.applied_version_id = None
        card.applied_at = None
        card.applied_thumb_url = None
        ep.server_thumb = thumb
        ep.thumb_locked = False
        aura.after_restore(db, ep, original is not None)
        if card.current_version_id and aura.Cover(db, [ep.show_id]).covered(ep):
            card.status = "artist"  # the original was the artist's card: nothing to send or review
        labels = {}
        if label_error is None:
            card.label_changes = None  # put back (or, with "Put labels back on Restore" off, left as they are)
            if put_back:
                labels = {"labels_added": put_back[0], "labels_removed": put_back[1]}
                if kometa.has_overlay(put_back[0]):
                    ep.kometa_overlay = True
        events.log(db, "card", "card_restored", card.id, episode_id=ep.id, had_backup=original is not None, **labels)
        if label_error:
            events.log(db, "card", "labels_failed", card.id, episode_id=ep.id, when="restore", error=label_error[:300])

    local_thumbs.after_restore(episode_id, say)
    links.restore(card_id, say)


def labels_on_send(client, section, remote_id, plan, say, card_id) -> tuple[list[str], list[str], str | None]:
    """Kometa and labels: change the episode's labels after the upload. Never fails the send: returns
    (added, removed, error)."""
    if plan is None or not client.capabilities.can_label:
        return [], [], None
    say("Changing labels")
    try:
        added, removed = kometa.change(client, section, remote_id, *plan)
    except Exception as exc:  # noqa: BLE001 - the card is on the server; only the labels are missing
        msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
        log.warning("Card %s: sent to %s, but its labels couldn't be changed: %s", card_id, client.label, msg)
        return [], [], msg
    if added or removed:
        log.info("Card %s: %s item %s labels: added %s, removed %s", card_id, client.label, remote_id, added, removed)
    return added, removed, None


def labels_on_restore(client, section, remote_id, changes, undo, say, card_id) -> tuple[tuple[list[str], list[str]] | None, str | None]:
    """Put back the labels sending the card changed (when "Put labels back on Restore" is on). Never fails
    the restore: returns ((added, removed) or None, error)."""
    if not changes or not undo or not client.capabilities.can_label:
        return None, None
    say("Putting the labels back")
    try:
        added, removed = kometa.undo(client, section, remote_id, changes)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
        log.warning("Card %s: restored on %s, but its labels couldn't be put back: %s", card_id, client.label, msg)
        return None, msg
    log.info("Card %s: %s item %s labels put back: added %s, removed %s", card_id, client.label, remote_id, added, removed)
    return (added, removed), None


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


# The most any part of two copies of the same picture differs (0-255) after re-encoding and resizing.
SAME_PARTS = 14.0


def part_diff(a: bytes, b: bytes) -> float | None:
    """How different two images are where they differ most (0 = identical): the largest mean difference of any of
    16 × 9 parts. Lettering on the same still barely moves `picture_diff`'s average, but fills some of the parts.
    None if either can't be read."""

    def grey(data: bytes) -> np.ndarray:
        img = Image.open(io.BytesIO(data)).convert("L").resize((160, 90), Image.Resampling.BOX)
        return np.asarray(img, dtype=np.float32)

    try:
        return float(np.abs(grey(a) - grey(b)).reshape(9, 10, 16, 10).mean(axis=(1, 3)).max())
    except Exception:  # noqa: BLE001
        return None


CHANGE_ACTIONS = ("plex_changed", "plex_taken_over")


def what_replaced(client, remote_id: str) -> dict:
    """Which of Plex's pictures for the episode is selected now, as {"source", "provider"}:
    `another_app` (an upload, e.g. Kometa or another card maker), `media_folder` (a picture
    next to the video), `plex_agent` (Plex's metadata agent), or `unknown`."""
    try:
        selected = next((c for c in client.thumb_choices(remote_id) if c["selected"]), None)
    except ServerError as exc:
        log.info("Plex item %s: couldn't read its picture list (%s)", remote_id, exc)
        return {"source": "unknown", "provider": ""}
    if selected is None:
        return {"source": "unknown", "provider": ""}
    provider = selected.get("provider") or ""
    if selected["uploaded"]:
        source = "another_app"
    elif "local" in provider or selected["url"].startswith(("file://", "media://")):
        source = "media_folder"
    elif provider:
        source = "plex_agent"
    else:
        source = "unknown"
    return {"source": source, "provider": provider}


def last_change(db, card_id: int) -> dict | None:
    """The latest time something else replaced this card on the main server (for the editor)."""
    ev = next(
        (
            e for e in db.scalars(
                select(Event)
                .where(Event.entity_type == "card", Event.entity_id == card_id, Event.action.in_(CHANGE_ACTIONS))
                .order_by(Event.id.desc())
            )
            if not (e.details or {}).get("server_id")
        ),
        None,
    )
    if ev is None:
        return None
    d = ev.details or {}
    return {"source": d.get("source", "unknown"), "provider": d.get("provider", ""), "times": d.get("times", 1)}


def check_applied(client=None) -> dict:
    """Compare every card on Plex with what Plex shows now (uses the thumbnail paths the last
    sync read). If another app or a person replaced it, the card goes back to review as
    "stale" with a `plex_changed` event, ready to apply again.

    If it is replaced again after being sent again, something keeps replacing it (another app
    that makes episode thumbnails): the card becomes "taken_over" (`plex_taken_over` event),
    which stays out of Review and isn't checked or sent in bulk again, so the two apps don't
    take turns forever. Sending that one card by hand still works.

    When it was replaced by an artist's card from AURA (aura.py), nothing is wrong: the card steps aside
    ("artist"), or goes to Review for a pick when Settings says to ask.

    A card is only sent back when FrameTxt could compare both pictures and they differ: if
    its own picture or Plex's can't be read, the card stays on Plex and the log says why."""
    changed = checked = moved = skipped = taken = redrawn = by_artist = 0
    replaced_eps: list[tuple[str, int | None, int | None]] = []  # for the "replaced on your server" message
    with session_scope() as db:
        rows = [
            (c.id, e.id, e.remote_id, e.server_thumb, c.applied_thumb_url, c.applied_version_id, c.label_changes)
            for c, e in db.execute(select(Card, Episode).join(Episode, Episode.id == Card.episode_id).where(Card.status == "applied"))
        ]
        if rows and client is None:
            client = _client(db)
        pictures = aura.Pictures(db)
    log.info("Checking %d cards on Plex for changes", len(rows))
    for card_id, ep_id, remote_id, now, ours, version_id, label_changes in rows:
        checked += 1
        if not now:
            log.info("Card %s (Plex item %s): Plex has no thumbnail path for it; left as sent", card_id, remote_id)
            skipped += 1
            continue
        if now == ours:
            log.debug("Card %s (Plex item %s): thumbnail path unchanged (%s)", card_id, remote_id, now)
            continue
        log.info("Card %s (Plex item %s): thumbnail path changed from %s to %s; comparing pictures", card_id, remote_id, ours, now)
        try:
            current = client.image(now).content
        except ServerError as exc:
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
        different = diff is not None and diff >= SAME_PICTURE
        by_kometa = kometa.after_change(client, remote_id, diff, label_changes) if different else None
        replaced = what_replaced(client, remote_id) if different and by_kometa is None else None
        source = aura.seen(client, remote_id, ep_id, now, replaced["source"], pictures) if replaced is not None else None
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
            if by_kometa == "redrawn":
                card.applied_thumb_url = now  # the card with Kometa's badges on top: still ours
                card.episode.kometa_overlay = True
                redrawn += 1
                log.info(
                    "Card %s (Plex item %s): Kometa drew its overlays on the card (Overlay label is back, difference %.1f, "
                    "limit %.1f); still sent", card_id, remote_id, diff, kometa.KOMETA_SIMILAR,
                )
                events.log(db, "card", "kometa_redrawn", card_id, episode_id=ep_id, thumb=now, was=ours, difference=round(diff, 1))
                continue
            who = {"source": "kometa", "provider": ""} if by_kometa == "replaced" else (replaced or {"source": "unknown", "provider": ""})
            # Kometa's badges on a picture that isn't ours: whoever uploaded that picture, it was another app
            artist = aura.replaced(db, card, now, "another_app" if by_kometa == "replaced" else source or "unknown")
            if artist == "aside":
                by_artist += 1
                log.info("Card %s (Plex item %s): an artist's card from AURA took over (difference %.1f)", card_id, remote_id, diff)
                continue
            changed += 1
            replaced_eps.append((card.episode.show.title, card.episode.season, card.episode.number))
            if artist == "ask":
                log.info("Card %s (Plex item %s): an artist's card from AURA replaced it; in Review for a pick", card_id, remote_id)
                continue
            earlier = links.earlier_changes(db, card_id, None)  # on the main server only
            details = dict(episode_id=ep_id, thumb=now, was=ours, difference=round(diff, 1), times=earlier + 1, **who)
            if earlier:
                card.status = "taken_over"
                taken += 1
                log.warning(
                    "Card %s (Plex item %s): replaced on Plex again (%d times; selected picture: %s %s, difference %.1f). "
                    "Something keeps replacing it, so FrameTxt stops sending it back to review",
                    card_id, remote_id, earlier + 1, who["source"], who["provider"], diff,
                )
                events.log(db, "card", "plex_taken_over", card_id, **details)
            else:
                card.status = "stale"
                log.warning(
                    "Card %s (Plex item %s): Plex now shows a different picture "
                    "(selected picture: %s %s, difference %.1f, limit %.1f); back to review",
                    card_id, remote_id, who["source"], who["provider"], diff, SAME_PICTURE,
                )
                events.log(db, "card", "plex_changed", card_id, **details)
    log.info(
        "Plex check done: %d checked, %d changed (%d taken over by another app), %d same picture under a new path, "
        "%d redrawn by Kometa, %d replaced by an artist's card, %d couldn't be checked",
        checked, changed, taken, moved, redrawn, by_artist, skipped,
    )
    if replaced_eps:
        n = len(replaced_eps)
        notify.send(
            "replaced", f"{n} sent card{'s were' if n != 1 else ' was'} replaced",
            f"{notify.describe_episodes(replaced_eps)} {'now show' if n != 1 else 'now shows'} a different picture on your server.",
            page="/review", link_label="Open Review",
        )
    return {"checked": checked, "changed": changed, "taken_over": taken, "kometa_redrawn": redrawn, "artist": by_artist}
