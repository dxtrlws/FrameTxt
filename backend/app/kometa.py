"""Settings → Media servers → Kometa and labels: change Plex labels when a card is sent (docs/Kometa-Plan.md).

Kometa decides whether it has already drawn on an item by its `Overlay` label. When a card is sent with
that label still on, Kometa can put its own picture back over the card. So, when this is on, each send
removes `Overlay` (and the other labels to remove) and adds `FrameTxt` (and the others to add). Kometa's
next run then takes the card as its starting picture and draws its badges on top, adding `Overlay` back.

- What a send actually changed is kept (`card.label_changes`, `episode_link.label_changes`), so Restore
  can undo exactly that ("Put labels back on Restore").
- A label problem never fails a send or a restore: it is logged and kept as a `labels_failed` event.
- The change check (`plex_apply.check_applied`, `links.check_links`) knows Kometa's redraw: the card's
  picture changed, but only a little, and `Overlay` is back on an episode FrameTxt took it off. The card
  stays sent instead of going back to Review.
- Only servers that can label (Plex) are touched. FrameTxt never runs, schedules or configures Kometa.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import settings_store
from .models import Card, Episode, MediaServer

log = logging.getLogger("frametxt.kometa")

ON_KEY = "kometa.on"  # "1" or "0" (default)
MODE_KEY = "kometa.mode"  # "on_top" (default): overlays go on top of the card; "skip": Kometa skips the card
ADD_KEY = "kometa.add"  # JSON list of labels to add when a card is sent
REMOVE_KEY = "kometa.remove"  # JSON list of labels to remove when a card is sent
UNDO_KEY = "kometa.undo_on_restore"  # "1" (default) or "0"

OVERLAY = "Overlay"
MODES = ("on_top", "skip")
DEFAULT_ADD = ["FrameTxt"]
DEFAULT_REMOVE = [OVERLAY]
MAX_LABELS = 10
MAX_LABEL_LEN = 64

# Kometa's badges cover a few corners of the card: the picture changes, but not much. Above this mean
# difference (0-255, like plex_apply.SAME_PICTURE) it's a different picture, not the card with badges.
KOMETA_SIMILAR = 30.0


def _labels(db: Session, key: str, default: list[str]) -> list[str]:
    raw = settings_store.get(db, key)
    if raw is None:
        return list(default)
    try:
        value = json.loads(raw)
    except ValueError:
        return list(default)
    return [str(v) for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else list(default)


def config(db: Session) -> dict[str, Any]:
    mode = settings_store.get(db, MODE_KEY, "on_top")
    return {
        "on": settings_store.get(db, ON_KEY, "0") == "1",
        "mode": mode if mode in MODES else "on_top",
        "add": _labels(db, ADD_KEY, DEFAULT_ADD),
        "remove": _labels(db, REMOVE_KEY, DEFAULT_REMOVE),
        "undo_on_restore": settings_store.get(db, UNDO_KEY, "1") == "1",
    }


def save(db: Session, *, on: bool, mode: str, add: list[str], remove: list[str], undo_on_restore: bool) -> dict[str, Any]:
    settings_store.put(db, ON_KEY, "1" if on else "0")
    settings_store.put(db, MODE_KEY, mode)
    settings_store.put(db, ADD_KEY, json.dumps(add))
    settings_store.put(db, REMOVE_KEY, json.dumps(remove))
    settings_store.put(db, UNDO_KEY, "1" if undo_on_restore else "0")
    return config(db)


def clean_labels(names: list[str]) -> list[str]:
    """Trimmed, no blanks, each once (case ignored), in the order given."""
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        name = " ".join(name.split())
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out


def plan(db: Session) -> tuple[list[str], list[str]] | None:
    """(add, remove) for each send, or None when Kometa and labels is off (or there's nothing to change)."""
    cfg = config(db)
    if not cfg["on"] or not (cfg["add"] or cfg["remove"]):
        return None
    return cfg["add"], cfg["remove"]


def undo_on_restore(db: Session) -> bool:
    return config(db)["undo_on_restore"]


def merge(old: dict[str, Any] | None, added: list[str], removed: list[str]) -> dict[str, list[str]] | None:
    """What FrameTxt changed on an episode, over every send since it was last restored. A label it added and
    later removed (or the other way round) cancels out."""
    adds = list((old or {}).get("added") or [])
    rems = list((old or {}).get("removed") or [])
    for name in added:
        if any(r.casefold() == name.casefold() for r in rems):
            rems = [r for r in rems if r.casefold() != name.casefold()]
        elif not any(a.casefold() == name.casefold() for a in adds):
            adds.append(name)
    for name in removed:
        if any(a.casefold() == name.casefold() for a in adds):
            adds = [a for a in adds if a.casefold() != name.casefold()]
        elif not any(r.casefold() == name.casefold() for r in rems):
            rems.append(name)
    return {"added": adds, "removed": rems} if adds or rems else None


def removed_overlay(changes: dict[str, Any] | None) -> bool:
    return any(r.casefold() == OVERLAY.casefold() for r in (changes or {}).get("removed") or [])


def has_overlay(labels: list[str]) -> bool:
    return any(lbl.strip().casefold() == OVERLAY.casefold() for lbl in labels)


def change(client, library_key: str | None, remote_id: str, add: list[str], remove: list[str]) -> tuple[list[str], list[str]]:
    """Change the labels on one episode (network call: no database session may be open)."""
    if not getattr(client.capabilities, "can_label", False) or not library_key:
        return [], []
    return client.change_labels(library_key, remote_id, add, remove)


def undo(client, library_key: str | None, remote_id: str, changes: dict[str, Any] | None) -> tuple[list[str], list[str]]:
    """Put back what a send changed: the removed labels are added again and the added ones removed."""
    if not changes:
        return [], []
    return change(client, library_key, remote_id, list(changes.get("removed") or []), list(changes.get("added") or []))


def after_change(client, remote_id: str, diff: float, changes: dict[str, Any] | None) -> str | None:
    """Was Kometa what changed this card's picture? Only asked when the picture is different, and only when
    FrameTxt had taken `Overlay` off the episode. "redrawn": `Overlay` is back and the picture is the card with
    a few badges (the card stays sent). "replaced": `Overlay` is back but the picture is a different one, so
    Kometa put its own picture back (the card goes back to review). None: not Kometa (or not known)."""
    if not removed_overlay(changes) or not getattr(client.capabilities, "can_label", False):
        return None
    try:
        labels = client.item_labels(remote_id)
    except Exception as exc:  # noqa: BLE001 - the normal change check goes on
        log.info("Item %s: couldn't read its labels (%s)", remote_id, exc)
        return None
    if not has_overlay(labels):
        return None
    return "redrawn" if diff < KOMETA_SIMILAR else "replaced"


# -- Settings page -----------------------------------------------------------------


def plex_servers(db: Session) -> list[MediaServer]:
    return [s for s in db.scalars(select(MediaServer)) if s.kind == "plex"]


def stats(db: Session) -> dict[str, int]:
    """The numbers on the Settings page, for the main server (its labels are read on every sync)."""
    found = sum(1 for _ in db.scalars(select(Episode.id).where(Episode.kometa_overlay.is_(True))))
    sent = on_top = waiting = labelled = with_overlay = 0
    for card, ep in db.execute(select(Card, Episode).join(Episode, Episode.id == Card.episode_id).where(Card.status == "applied")):
        sent += 1
        if ep.kometa_overlay:
            with_overlay += 1
        if card.label_changes:
            labelled += 1
        if removed_overlay(card.label_changes):
            if ep.kometa_overlay:
                on_top += 1
            else:
                waiting += 1
    return {
        "found_overlay": found,
        "sent": sent,
        "overlays_on_top": on_top,
        "waiting": waiting,
        "labelled": labelled,
        "with_overlay": with_overlay,
    }
