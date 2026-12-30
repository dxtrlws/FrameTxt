"""Settings → Storage and backups: the settings file (export and import), what changed since a backup, and the
counts behind "Restore all" and "Start over".

The settings file is JSON: FrameTxt's settings, the AI models, and every show's saved Title style. Keys and
tokens, and logins in addresses, are only in it when asked for (`with_keys`). Importing shows what will change first (`plan`) and then
changes only that (`apply`); cards are never laid out again by it. Shows are matched by TMDB id, then by
title and year, so a file from another FrameTxt with the same library works too.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import (
    __version__,
    addresses,
    aura,
    auth,
    crypto,
    notify,
    oidc,
    servers,
    settings_store,
)
from .ai.providers import normalize_base_url, same_address
from .db import write_alone_afresh
from .models import AIModel, Card, CardVersion, Setting, Show
from .models import Theme as ThemeRow
from .servers import finish

log = logging.getLogger("frametxt.data")

FORMAT = "frametxt-settings"

# Settings that are FrameTxt's own record of what happened, not choices: never exported or imported.
STATE_KEYS = {
    settings_store.CLIENT_ID_KEY,
    settings_store.QUEUE_PAUSED_KEY,
    settings_store.WEBHOOK_LAST_KEY,
    settings_store.SYNC_CHECK_KEY,
    settings_store.AURA_LAST_KEY,
    finish.KEY,
    "updates.last",
    "whats_new.seen",
}


def _left_out(key: str) -> bool:
    """Never in a settings file, whichever way: FrameTxt's own records, single sign-on, and "Skip sign-in
    at home" (importing a file must not change who gets in)."""
    return key in STATE_KEYS or key.startswith((oidc.PREFIX, auth.PREFIX)) or re.fullmatch(r"servers\.\d+\.(sync|pairs)", key) is not None


# Kept encrypted; only ever imported from the file's "secrets".
SECRET_KEYS = {
    settings_store.TMDB_KEY, settings_store.ACCOUNT_TOKEN_KEY, settings_store.WEBHOOK_CODE_KEY, settings_store.AURA_KEY, notify.TARGETS_KEY,
}

# Addresses, which may have a login in them.
ADDRESS_KEYS = {settings_store.AURA_URL_KEY, settings_store.WEBHOOK_BASE_KEY, notify.LINK_KEY}

# Plain names for the import preview. Anything else shows its key.
LABELS = {
    "tmdb.key": "TMDB key",
    "plex.account_token": "Plex sign-in",
    "media.plex_prefix": "Media folder path on the server",
    "media.save_thumbs": "Files next to the video",
    "media.frames": "Video frames",
    "stills.prefer": "Stills: try first",
    "stills.use_plex": "Stills from the media server",
    "placement.default": "Where the text goes",
    "style.defaults": "Default title style",
    "sync.auto_layout": "Lay out new episodes",
    "webhook.on": "Webhook",
    "webhook.code": "Webhook code",
    "webhook.base_url": "Webhook address",
    "updates.check": "Check for updates",
    "kometa.on": "Kometa and labels",
    "kometa.mode": "Kometa: what to do",
    "kometa.add": "Kometa: label to add",
    "kometa.remove": "Kometa: label to take off",
    "kometa.undo_on_restore": "Kometa: put labels back on Restore",
    "aura.on": "Artist cards from AURA",
    "aura.url": "AURA address",
    "aura.key": "AURA API key",
    "aura.mode": "AURA: when an artist has made a card",
    "aura.wait_days": "AURA: days to give the artist first",
    "aura.suggest_style": "AURA: suggest the artist's style",
}

SHOW_FIELDS = ("title_font", "title_color", "scrim_style")


class ImportError_(ValueError):
    """The file can't be read as a FrameTxt settings file."""


def label(key: str) -> str:
    return LABELS.get(key, key)


# -- export ---------------------------------------------------------------------------------


def export(db: Session, *, with_keys: bool = False) -> dict[str, Any]:
    settings: dict[str, str | None] = {}
    secrets: dict[str, str] = {}
    for row in db.scalars(select(Setting).order_by(Setting.key)):
        if _left_out(row.key):
            continue
        if row.encrypted:
            if with_keys and row.value is not None:
                try:
                    secrets[row.key] = crypto.decrypt(row.value)
                except crypto.SecretUnreadable:
                    log.warning("Left %s out of the settings file: it can't be read", row.key)
        else:
            hides = row.key in ADDRESS_KEYS and row.value and not with_keys
            settings[row.key] = addresses.shown(row.value) if hides else row.value
    settings[settings_store.MEDIA_PREFIX_KEY] = servers.media_path(db)
    models = []
    for m in db.scalars(select(AIModel).order_by(AIModel.id)):
        item: dict[str, Any] = {
            "name": m.name, "provider": m.provider, "model": m.model,
            "base_url": m.base_url if with_keys or not m.base_url else addresses.shown(m.base_url),
            "supports_vision": m.supports_vision, "is_default": m.is_default,
        }
        if with_keys and m.api_key:
            try:
                item["api_key"] = crypto.decrypt(m.api_key)
            except crypto.SecretUnreadable:
                pass
        models.append(item)
    shows = []
    for show, row in db.execute(select(Show, ThemeRow).join(ThemeRow, ThemeRow.show_id == Show.id).order_by(Show.title)):
        style = (row.label_style or {}).get("style")
        if not style:
            continue  # only shows whose Title style was saved; the rest work it out again anyway
        shows.append({
            "title": show.title, "year": show.year, "tmdb_id": show.tmdb_id, "style": style,
            **{f: getattr(row, f) for f in SHOW_FIELDS},
        })
    out: dict[str, Any] = {
        "format": FORMAT, "version": 1, "frametxt": __version__,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "with_keys": with_keys, "settings": settings, "ai_models": models, "shows": shows,
    }
    if with_keys:
        out["secrets"] = secrets
    return out


# -- import ---------------------------------------------------------------------------------


DAMAGED = "Part of that settings file is damaged."


def read(raw: bytes | str | dict) -> dict[str, Any]:
    try:
        data = raw if isinstance(raw, dict) else json.loads(raw)
    except ValueError as exc:
        raise ImportError_("That file isn't a FrameTxt settings file.") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ImportError_("That file isn't a FrameTxt settings file.")
    if not isinstance(data.get("version"), int) or data["version"] > 1:
        raise ImportError_("That settings file is from a newer version of FrameTxt. Update FrameTxt first.")
    for key, kind in (("settings", dict), ("secrets", dict), ("ai_models", list), ("shows", list)):
        if key in data and not isinstance(data[key], kind):
            raise ImportError_(DAMAGED)
    for item in data.get("ai_models") or []:
        if isinstance(item, dict) and not _readable_model(item):
            raise ImportError_(DAMAGED)
    return data


def _readable_model(item: dict) -> bool:
    if any(not isinstance(item.get(f), str | None) for f in ("name", "provider", "model", "base_url")):
        return False
    try:
        normalize_base_url(item.get("provider") or "", item.get("base_url"))
    except ValueError:
        return False
    return True


def _find_show(db: Session, item: dict) -> Show | None:
    if item.get("tmdb_id"):
        show = db.scalars(select(Show).where(Show.tmdb_id == item["tmdb_id"])).first()
        if show is not None:
            return show
    title = item.get("title")
    if not title:
        return None
    stmt = select(Show).where(func.lower(Show.title) == str(title).lower())
    if item.get("year"):
        stmt = stmt.where(Show.year == item["year"])
    return db.scalars(stmt).first()


def _with_saved_logins(db: Session, data: dict) -> tuple[dict, list[str]]:
    """A file without keys has its logins hidden: the saved one stays at the same address, and is left out at any other.
    Also what those are called, to type it again."""
    to_type: list[str] = []

    def full(value: Any, saved: str | None, name: str) -> Any:
        if not isinstance(value, str) or f"{addresses.HIDDEN}@" not in value:
            return value
        try:
            return addresses.kept(value, saved)
        except addresses.LoginNeeded:
            to_type.append(name)
            return addresses.without_login(value)

    settings = {k: full(v, settings_store.get(db, k), label(k)) if k in ADDRESS_KEYS else v for k, v in (data.get("settings") or {}).items()}
    saved = {m.name: m.base_url for m in db.scalars(select(AIModel))}
    models = [
        {**item, "base_url": full(item["base_url"], saved.get(item["name"]), item["name"])}
        if isinstance(item, dict) and item.get("name") and "base_url" in item else item
        for item in data.get("ai_models") or []
    ]
    return {**data, "settings": settings, "ai_models": models}, to_type


def _short(value: Any) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value)
    return text if len(text) <= 60 else text[:57] + "…"


def _moves(m: AIModel, item: dict) -> bool:
    """Whether importing `item` takes a saved model, and so its key, to another address."""
    return not same_address(m.provider, m.base_url, item["provider"], item.get("base_url"))


def _moves_aura(db: Session, data: dict) -> bool:
    """Whether importing `data` takes AURA to another address without a key for it."""
    settings = data.get("settings") or {}
    url = settings.get(settings_store.AURA_URL_KEY, 0)  # neither text nor None: `plan` doesn't import it
    if not isinstance(url, str | None) or isinstance((data.get("secrets") or {}).get(settings_store.AURA_KEY), str):
        return False
    return aura.clean_url(url or "") != aura.config(db).url


def plan(db: Session, data: dict) -> dict[str, Any]:
    """What importing `data` would change, without changing anything."""
    data, logins_to_type = _with_saved_logins(db, data)
    settings = []
    for key, value in sorted((data.get("settings") or {}).items()):
        if not isinstance(key, str) or _left_out(key) or (value is not None and not isinstance(value, str)):
            continue
        row = db.get(Setting, key)
        if key in SECRET_KEYS or (row is not None and row.encrypted):
            continue  # a secret only comes in from "secrets"
        now = servers.media_path(db) if key == settings_store.MEDIA_PREFIX_KEY else row.value if row else None
        if now != value:
            if key in ADDRESS_KEYS:
                now, value = addresses.shown(now or "") or None, addresses.shown(value or "") or None
            settings.append({"key": key, "label": label(key), "from": _short(now), "to": _short(value)})
    secrets = []
    for key, value in sorted((data.get("secrets") or {}).items()):
        if key not in SECRET_KEYS or not isinstance(value, str):
            continue
        if settings_store.get(db, key) != value:
            secrets.append({"key": key, "label": label(key)})
    models_added, models_changed = [], []
    keys_to_type = []  # a saved key isn't taken along to another address: these are forgotten, unless the file has its own
    existing = {m.name: m for m in db.scalars(select(AIModel))}
    for item in data.get("ai_models") or []:
        if not isinstance(item, dict) or not item.get("name") or not item.get("provider") or not item.get("model"):
            continue
        m = existing.get(item["name"])
        if m is None:
            models_added.append(item["name"])
        elif any(item.get(f) != getattr(m, f) for f in ("provider", "base_url", "model")) or "api_key" in item:
            models_changed.append(item["name"])
            if m.api_key and not isinstance(item.get("api_key"), str) and _moves(m, item):
                keys_to_type.append(item["name"])
    if settings_store.get(db, settings_store.AURA_KEY) and _moves_aura(db, data):
        keys_to_type.append("AURA")
    shows_changed, shows_missing, shows_same = [], [], 0
    for item in data.get("shows") or []:
        if not isinstance(item, dict) or not isinstance(item.get("style"), dict):
            continue
        show = _find_show(db, item)
        if show is None:
            shows_missing.append(str(item.get("title") or "?"))
        elif show.theme is not None and (show.theme.label_style or {}).get("style") == item["style"]:
            shows_same += 1
        else:
            shows_changed.append(show.title)
    total = len(settings) + len(secrets) + len(models_added) + len(models_changed) + len(shows_changed)
    return {
        "from_version": data.get("frametxt"), "exported_at": data.get("exported_at"),
        "settings": settings, "secrets": secrets, "keys_to_type": keys_to_type, "logins_to_type": logins_to_type,
        "ai_models": {"added": models_added, "changed": models_changed},
        "shows": {"changed": shows_changed, "missing": shows_missing, "same": shows_same},
        "changes": total,
    }


def apply(db: Session, data: dict) -> dict[str, Any]:
    """Import `data`: the changes `plan` lists, nothing else. Cards aren't laid out again."""
    write_alone_afresh(db)
    data, _ = _with_saved_logins(db, data)
    todo = plan(db, data)
    if _moves_aura(db, data):
        settings_store.delete(db, settings_store.AURA_KEY)
    for s in todo["settings"]:
        value = data["settings"][s["key"]]
        if s["key"] == settings_store.MEDIA_PREFIX_KEY:
            servers.set_media_path(db, value)
        else:
            settings_store.put(db, s["key"], value)
    for s in todo["secrets"]:
        settings_store.put(db, s["key"], data["secrets"][s["key"]], secret=True)
    existing = {m.name: m for m in db.scalars(select(AIModel))}
    names = set(todo["ai_models"]["added"]) | set(todo["ai_models"]["changed"])
    for item in data.get("ai_models") or []:
        if not isinstance(item, dict) or item.get("name") not in names:
            continue
        m = existing.get(item["name"])
        if m is None:
            m = AIModel(name=item["name"], provider=item["provider"], model=item["model"])
            db.add(m)
        elif _moves(m, item):
            m.api_key = None
        m.provider, m.model, m.base_url = item["provider"], item["model"], item.get("base_url")
        m.supports_vision = bool(item.get("supports_vision", m.supports_vision))
        if isinstance(item.get("api_key"), str):
            m.api_key = crypto.encrypt(item["api_key"])
    default = next((i["name"] for i in data.get("ai_models") or [] if isinstance(i, dict) and i.get("is_default") and i.get("name") in names), None)
    if default:
        db.flush()
        for m in db.scalars(select(AIModel)):
            m.is_default = m.name == default
    changed = set(todo["shows"]["changed"])
    for item in data.get("shows") or []:
        if not isinstance(item, dict) or not isinstance(item.get("style"), dict):
            continue
        show = _find_show(db, item)
        if show is None or show.title not in changed:
            continue
        row = show.theme
        style = item["style"]
        if row is None:
            row = ThemeRow(show_id=show.id, palette=[], mood_keywords=[], label_style={}, scrim_style="vignette", locked=True)
            db.add(row)
            show.theme = row
        row.label_style = {**(row.label_style or {}), "style": style}
        row.title_font = item.get("title_font") or style.get("title_font") or row.title_font
        row.title_color = item.get("title_color") or style.get("title_color") or row.title_color
        if isinstance(item.get("scrim_style"), str):
            row.scrim_style = item["scrim_style"]
        row.locked = True
    db.flush()
    return todo


# -- counts for the page ----------------------------------------------------------------------


def since(db: Session, made: datetime) -> dict[str, int]:
    """What changed after a backup was made (UTC), for "Go back to …?"."""
    cards_changed = db.scalar(select(func.count(func.distinct(CardVersion.card_id))).where(CardVersion.created_at > made)) or 0
    cards_sent = db.scalar(select(func.count(Card.id)).where(Card.applied_at > made)) or 0
    settings_changed = db.scalar(
        select(func.count(Setting.key)).where(Setting.updated_at > made, Setting.key.not_in(STATE_KEYS))
    ) or 0
    return {"cards_changed": cards_changed, "cards_sent": cards_sent, "settings_changed": settings_changed}


def sent_count(db: Session) -> int:
    """Cards FrameTxt put on the media server (what "Restore all" would put back)."""
    return db.scalar(select(func.count(Card.id)).where(Card.applied_version_id.is_not(None))) or 0
