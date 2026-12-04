"""The other servers that get every card (step 4 of docs/MediaServers-Plan.md).

The main server is the only source of shows, posters and stills; its sent state stays on `episode` / `card`.
Each other (`extra`) server is read on every sync and its episodes are matched to the main server's
(`switch.Matcher`: TMDB / TVDB / IMDb id, then title and year; episodes by season and number, then file name).
What FrameTxt sent there is kept per episode in `episode_link`: its own backup of the original picture,
sent state and change check, the same rules as on the main server.

Nothing here fails a sync or a send to the main server: a problem with another server is logged and kept
on the link (`state` "failed", `error`) or in the server's sync note.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable

from PIL import Image
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import assets, events, settings_store, storage
from ..db import session_scope
from ..models import (
    Asset,
    Card,
    CardVersion,
    EpisodeLink,
    Event,
    MediaServer,
    Show,
    utcnow,
)
from . import client_for, extra_servers, switch
from .base import ServerError

log = logging.getLogger("frametxt.servers.links")

SENT = ("sent", "stale", "taken_over")  # something of FrameTxt's is (or was) on that server
CHANGE_ACTIONS = ("plex_changed", "plex_taken_over")  # same names as plex_apply's, with server_id in the details


def sync_key(server_id: int) -> str:
    return f"servers.{server_id}.sync"


def sync_note(db: Session, server_id: int) -> dict:
    """The last sync of another server: {"at", "linked", "shows", "error"}."""
    try:
        return json.loads(settings_store.get(db, sync_key(server_id)) or "{}")
    except ValueError:
        return {}


# -- matching ---------------------------------------------------------------------------


def update_links(db: Session, server: MediaServer, catalog: switch.Catalog) -> dict:
    """Match every show and episode FrameTxt has to `server`'s catalog and keep `episode_link` up to date.
    Links that weren't found again go, unless something was sent there through them."""
    stamp = utcnow()
    matcher = switch.Matcher(catalog)
    existing = {link.episode_id: link for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server.id))}
    shows = list(db.scalars(select(Show).order_by(Show.title)))
    linked = matched_shows = 0
    for show in shows:
        match = matcher.show(show)
        if match is None:
            continue
        matched_shows += 1
        key, info = match
        found = matcher.episodes(list(show.episodes), info.remote_id)
        for ep_id, other in found.items():
            link = existing.get(ep_id)
            if link is None:
                link = EpisodeLink(episode_id=ep_id, server_id=server.id, remote_id=other.remote_id)
                db.add(link)
                existing[ep_id] = link
            link.remote_id = other.remote_id
            link.library_key = key
            link.server_thumb = other.thumb_ref
            link.last_seen_at = stamp
            linked += 1
    db.flush()
    gone = [link.id for link in existing.values() if link.last_seen_at < stamp and link.state not in SENT]
    if gone:
        db.execute(delete(EpisodeLink).where(EpisodeLink.id.in_(gone)).execution_options(synchronize_session=False))
    return {"linked": linked, "shows": matched_shows, "of_shows": len(shows)}


def sync_extras(job_id: int | None = None, say: Callable[[str], None] | None = None) -> list[dict]:
    """Read each other server, match its episodes and check the cards sent there. Never raises."""
    say = say or (lambda _m: None)
    with session_scope() as db:
        extras = [(s.id, s.name) for s in extra_servers(db)]
    out = []
    for server_id, name in extras:
        say(f"Reading {name}")
        note: dict = {"at": utcnow().isoformat(timespec="seconds") + "Z"}
        try:
            with session_scope() as db:
                client = client_for(db, db.get(MediaServer, server_id))
            catalog = switch.read_catalog(client)
            with session_scope() as db:
                server = db.get(MediaServer, server_id)
                if server is None:
                    continue  # removed meanwhile
                note.update(update_links(db, server, catalog))
                server.last_sync_at = utcnow()
            note.update(check_links(server_id, client))
            log.info("Sync %s: %s has %d of FrameTxt's episodes (%d shows)", job_id, name, note["linked"], note["shows"])
        except Exception as exc:  # noqa: BLE001 - another server never fails the sync
            note["error"] = str(exc)[:300]
            if isinstance(exc, ServerError):
                log.warning("Sync %s: couldn't read %s: %s", job_id, name, exc)
            else:
                log.exception("Sync %s: reading %s crashed", job_id, name)
            with session_scope() as db:
                events.log(db, "plex_server", "server_sync_failed", server_id, name=name, error=note["error"])
        with session_scope() as db:
            if db.get(MediaServer, server_id) is not None:
                settings_store.put(db, sync_key(server_id), json.dumps(note))
        out.append({"server_id": server_id, "name": name, **note})
    return out


# -- sending and restoring ----------------------------------------------------------------


def _backup(client, link_id: int) -> None:
    """Keep the other server's picture for the episode once, before anything is uploaded there. Once a card
    has been there, what it shows isn't the original any more (another app's picture after a change, or
    nothing to back up when the episode had no picture): Restore keeps what it had."""
    with session_scope() as db:
        link = db.get(EpisodeLink, link_id)
        if link.state in SENT:
            return
        if link.original_asset_id:
            row = db.get(Asset, link.original_asset_id)
            if row is not None and assets.abs_path(row).exists():
                return
        thumb = link.server_thumb
    if not thumb:
        return
    data = client.image(thumb).content
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception as exc:  # noqa: BLE001
        raise ServerError(f"{client.label}'s current picture couldn't be read, so it wasn't backed up; nothing was sent") from exc
    if _is_ours(link_id, data):
        # One of this card's own versions is there already (the server was removed and added again):
        # that isn't the original, and there's none left to keep.
        log.info("%s already shows one of FrameTxt's cards for this episode; nothing to back up", client.label)
        return
    with session_scope() as db:
        row = assets.save_image(db, "original_thumb", data, max_width=4096)
        link = db.get(EpisodeLink, link_id)
        link.original_asset_id = row.id
        events.log(db, "episode", "original_backed_up", link.episode_id, asset_id=row.id, sha256=row.sha256, server_id=link.server_id)


def _is_ours(link_id: int, data: bytes) -> bool:
    """Does this picture look like one of the card's own versions?"""
    from ..plex_apply import same_picture

    with session_scope() as db:
        link = db.get(EpisodeLink, link_id)
        card = db.scalars(select(Card).where(Card.episode_id == link.episode_id)).first()
        versions = list(db.scalars(select(CardVersion).where(CardVersion.card_id == card.id))) if card else []
        paths = [p for v in versions if (p := storage.render_path(db, v)) is not None]
    for path in paths:
        try:
            if same_picture(data, path.read_bytes()):
                return True
        except OSError:
            continue
    return False


def to_send(db: Session, episode_id: int, version_id: int, by_hand: bool) -> list[int]:
    """The links of an episode a card should go to: not those already showing this version, and those
    another app keeps replacing (`taken_over`) only when sent by hand."""
    ids = []
    for link in db.scalars(
        select(EpisodeLink).join(MediaServer, MediaServer.id == EpisodeLink.server_id)
        .where(EpisodeLink.episode_id == episode_id, MediaServer.role == "extra").order_by(EpisodeLink.server_id)
    ):
        if link.state == "taken_over" and not by_hand:
            continue
        if link.state == "sent" and link.sent_version_id == version_id and link.sent_thumb and link.sent_thumb == link.server_thumb:
            continue
        ids.append(link.id)
    return ids


def send(card_id: int, version_id: int, jpeg: bytes, *, by_hand: bool = False, say: Callable[[str], None] | None = None) -> dict:
    """Send the card to every other server that has the episode. Problems stay on the link."""
    say = say or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        link_ids = to_send(db, card.episode_id, version_id, by_hand)
    sent = failed = 0
    for link_id in link_ids:
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            server = link.server
            name, remote_id, section, before = server.name, link.remote_id, link.library_key, link.sent_thumb
            client = client_for(db, server, timeout=60)
        try:
            say(f"Sending to {name}")
            _backup(client, link_id)
            client.upload_thumb(remote_id, jpeg)
            locked = client.capabilities.can_lock and bool(section)
            if locked:
                client.set_thumb_lock(section, remote_id, True)
            thumb = client.episode_thumb(remote_id)
            if client.capabilities.removes_upload and before and before != thumb:
                client.remove_upload(remote_id, before)
        except Exception as exc:  # noqa: BLE001 - one server's problem never fails the send
            failed += 1
            msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
            log.warning("Card %s: couldn't send to %s item %s: %s", card_id, name, remote_id, msg)
            with session_scope() as db:
                link = db.get(EpisodeLink, link_id)
                if link is not None:
                    if link.state not in SENT:
                        link.state = "failed"
                    link.error = msg[:500]
                events.log(db, "card", "card_send_failed", card_id, server_id=link.server_id if link else None, server=name, error=msg[:300])
            continue
        sent += 1
        log.info("Card %s: on %s item %s%s; its picture is now %s", card_id, name, remote_id, " and locked" if locked else "", thumb)
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            if link is None:
                continue
            link.state = "sent"
            link.error = None
            link.sent_version_id = version_id
            link.sent_at = utcnow()
            link.sent_thumb = thumb
            link.server_thumb = thumb
            link.locked = locked
            events.log(db, "card", "card_applied", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name, locked=locked)
    return {"sent": sent, "failed": failed}


def restore(card_id: int, say: Callable[[str], None] | None = None) -> dict:
    """Put the original picture back on every other server the card was sent to."""
    say = say or (lambda _m: None)
    with session_scope() as db:
        card = db.get(Card, card_id)
        link_ids = [
            link.id for link in db.scalars(select(EpisodeLink).where(EpisodeLink.episode_id == card.episode_id))
            if link.state in SENT or link.sent_thumb
        ]
    done = failed = 0
    for link_id in link_ids:
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            server = link.server
            name, remote_id, section, sent = server.name, link.remote_id, link.library_key, link.sent_thumb
            row = db.get(Asset, link.original_asset_id) if link.original_asset_id else None
            original = assets.abs_path(row).read_bytes() if row is not None and assets.abs_path(row).exists() else None
            client = client_for(db, server, timeout=60)
        try:
            say(f"Putting the original back on {name}")
            if client.capabilities.removes_upload:
                if sent:
                    client.remove_upload(remote_id, sent)
            elif original is not None:
                client.upload_thumb(remote_id, original)
            else:
                client.clear_thumb(remote_id)
            if client.capabilities.can_lock and section:
                client.set_thumb_lock(section, remote_id, False)
            thumb = client.episode_thumb(remote_id)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            msg = str(exc) if isinstance(exc, ServerError) else f"Unexpected error: {exc.__class__.__name__}: {exc}"
            log.warning("Card %s: couldn't restore on %s item %s: %s", card_id, name, remote_id, msg)
            with session_scope() as db:
                link = db.get(EpisodeLink, link_id)
                if link is not None:
                    link.error = msg[:500]
                events.log(db, "card", "card_restore_failed", card_id, server_id=link.server_id if link else None, server=name, error=msg[:300])
            continue
        done += 1
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            if link is None:
                continue
            link.state = ""
            link.error = None
            link.sent_version_id = None
            link.sent_at = None
            link.sent_thumb = None
            link.server_thumb = thumb
            link.locked = False
            events.log(db, "card", "card_restored", card_id, episode_id=link.episode_id, server_id=link.server_id, server=name, had_backup=original is not None)
    return {"restored": done, "failed": failed}


# -- noticing changes ----------------------------------------------------------------------


def earlier_changes(db: Session, card_id: int, server_id: int | None) -> int:
    """How many times something replaced this card on one server (None: the main server). For another server,
    only since it was added: a server removed and added again (ids can repeat) starts afresh."""
    stmt = select(Event.details).where(Event.entity_type == "card", Event.entity_id == card_id, Event.action.in_(CHANGE_ACTIONS))
    server = db.get(MediaServer, server_id) if server_id is not None else None
    if server is not None:
        stmt = stmt.where(Event.ts >= server.created_at)
    rows = db.scalars(stmt)
    return sum(1 for d in rows if (d or {}).get("server_id") == server_id)


def check_links(server_id: int, client) -> dict:
    """Compare every card sent to this server with what it shows now (like `plex_apply.check_applied`).
    Replaced → the link is "stale" and the card goes back to review; replaced again after being sent
    again → "taken_over" (only sent there by hand). The same picture under a new reference stays sent."""
    from ..plex_apply import SAME_PICTURE, picture_diff, what_replaced

    changed = checked = taken = 0
    with session_scope() as db:
        name = db.get(MediaServer, server_id).name
        rows = [
            (link.id, link.episode_id, link.remote_id, link.server_thumb, link.sent_thumb, link.sent_version_id)
            for link in db.scalars(select(EpisodeLink).where(EpisodeLink.server_id == server_id, EpisodeLink.state == "sent"))
        ]
    for link_id, ep_id, remote_id, now, ours, version_id in rows:
        checked += 1
        if not now or now == ours:
            continue
        try:
            current = client.image(now).content
        except ServerError as exc:
            log.warning("%s item %s: couldn't download its picture %s (%s); left as sent", name, remote_id, now, exc)
            continue
        with session_scope() as db:
            render = storage.render_path(db, db.get(CardVersion, version_id) if version_id else None)
            try:
                mine = render.read_bytes() if render is not None else None
            except OSError:
                mine = None
        diff = picture_diff(current, mine) if mine is not None else None
        if diff is None:
            log.warning("%s item %s: pictures couldn't be compared; left as sent", name, remote_id)
            continue
        replaced = what_replaced(client, remote_id) if diff >= SAME_PICTURE else None
        with session_scope() as db:
            link = db.get(EpisodeLink, link_id)
            card = db.scalars(select(Card).where(Card.episode_id == ep_id)).first()
            if link is None or link.state != "sent" or card is None:
                continue
            if diff < SAME_PICTURE:
                link.sent_thumb = now
                continue
            changed += 1
            earlier = earlier_changes(db, card.id, server_id)
            who = replaced or {"source": "unknown", "provider": ""}
            details = dict(
                episode_id=ep_id, server_id=server_id, server=name, thumb=now, was=ours,
                difference=round(diff, 1), times=earlier + 1, **who,
            )
            if earlier:
                link.state = "taken_over"
                taken += 1
                log.warning("Card %s: replaced on %s again (%d times); not sent there in bulk any more", card.id, name, earlier + 1)
                events.log(db, "card", "plex_taken_over", card.id, **details)
            else:
                link.state = "stale"
                if card.status == "applied":
                    card.status = "stale"
                log.warning("Card %s: %s now shows a different picture (difference %.1f); back to review", card.id, name, diff)
                events.log(db, "card", "plex_changed", card.id, **details)
    return {"checked": checked, "changed": changed, "taken_over": taken}


# -- for the app ---------------------------------------------------------------------------


def card_states(db: Session, episode_id: int) -> list[dict]:
    """Each other server and what it has of this episode's card (the editor)."""
    links = {link.server_id: link for link in db.scalars(select(EpisodeLink).where(EpisodeLink.episode_id == episode_id))}
    out = []
    for server in extra_servers(db):
        link = links.get(server.id)
        out.append({
            "server_id": server.id,
            "name": server.name,
            "kind": server.kind,
            "found": link is not None,
            "state": link.state if link is not None else "",
            "sent_version_id": link.sent_version_id if link is not None else None,
            "sent_at": link.sent_at.isoformat() + "Z" if link is not None and link.sent_at else None,
            "error": link.error if link is not None else None,
        })
    return out


def server_counts(db: Session, server_id: int) -> dict:
    """Cards on another server: sent, replaced, failed, and laid-out cards not sent there yet."""
    by_state = dict(
        db.execute(
            select(EpisodeLink.state, func.count(EpisodeLink.id)).where(EpisodeLink.server_id == server_id).group_by(EpisodeLink.state)
        ).all()
    )
    unsent = db.scalar(
        select(func.count(Card.id))
        .join(EpisodeLink, EpisodeLink.episode_id == Card.episode_id)
        .where(EpisodeLink.server_id == server_id, EpisodeLink.state.in_(("", "failed")), Card.status == "applied")
    ) or 0
    linked = db.scalar(select(func.count(EpisodeLink.id)).where(EpisodeLink.server_id == server_id)) or 0
    # Why sends failed there: the most common reason (usually one reason for all of them)
    why = db.execute(
        select(EpisodeLink.error).where(EpisodeLink.server_id == server_id, EpisodeLink.state == "failed", EpisodeLink.error.is_not(None))
        .group_by(EpisodeLink.error).order_by(func.count(EpisodeLink.id).desc()).limit(1)
    ).scalar()
    return {
        "episodes": linked,
        "sent": by_state.get("sent", 0),
        "stale": by_state.get("stale", 0),
        "taken_over": by_state.get("taken_over", 0),
        "failed": by_state.get("failed", 0),
        "failed_why": why,
        "to_send": unsent,
    }


def cards_to_send(db: Session, server_id: int) -> list[Card]:
    """Cards on the main server that this server hasn't got yet (added later, or a send that failed)."""
    return list(
        db.scalars(
            select(Card).join(EpisodeLink, EpisodeLink.episode_id == Card.episode_id)
            .where(EpisodeLink.server_id == server_id, EpisodeLink.state.in_(("", "failed")), Card.status == "applied")
        )
    )


def has_unsent(db: Session, episode_id: int, by_hand: bool) -> bool:
    """Another server still needs this episode's card (so an applied card can be sent again)."""
    states = ("", "failed", "stale", "taken_over") if by_hand else ("", "failed", "stale")
    return db.scalar(
        select(EpisodeLink.id).join(MediaServer, MediaServer.id == EpisodeLink.server_id)
        .where(EpisodeLink.episode_id == episode_id, MediaServer.role == "extra", EpisodeLink.state.in_(states)).limit(1)
    ) is not None


__all__ = [
    "card_states",
    "cards_to_send",
    "check_links",
    "earlier_changes",
    "has_unsent",
    "restore",
    "send",
    "server_counts",
    "sync_extras",
    "sync_note",
    "update_links",
]

