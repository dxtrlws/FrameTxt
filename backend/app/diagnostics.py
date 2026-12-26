"""Settings → About → Diagnostics file: one zip to attach to a bug report.

It holds what Settings → About shows, the settings (secret ones left out), the media servers and AI models without
their tokens and keys, and the app log. Every secret FrameTxt keeps (TMDB key, Plex tokens, AI keys, the webhook
code) is also taken out of any text where it turns up, and so is a login or anything that looks like a token in a web address.
Nothing is sent anywhere: the zip is downloaded by the person, who decides what to do with it."""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import (
    __version__,
    about,
    addresses,
    applog,
    crypto,
    data_io,
    notify,
    settings_store,
)
from .models import AIModel, MediaServer, Setting

log = logging.getLogger("frametxt")

HIDDEN = "(hidden)"
MIN_SECRET = 6  # shorter values would hide ordinary words

# Tokens that turn up in web addresses and headers, whatever their value.
_PATTERNS = [
    (re.compile(r"(?i)\b(x-plex-token|access_token|api_key|apikey|token|password)=([^&\s\"'<>]+)"), rf"\1={HIDDEN}"),
    (re.compile(r"(?i)\b(x-plex-token|x-api-key|x-goog-api-key|authorization)(\"?\s*:\s*\"?)(bearer\s+)?([^\s\"',}&]+)"),
     rf"\1\2\3{HIDDEN}"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), f"Bearer {HIDDEN}"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), HIDDEN),
]

README = """FrameTxt {version} diagnostics, made {made}.

about.json      what Settings → About shows: folders, database, what it runs on, scheduled tasks
settings.json   your settings; secret ones (keys, tokens, the webhook code) show as {hidden}
servers.json    media servers and AI models, without their tokens and keys
frametxt.log    the app log (up to 12 MB, oldest first)

Keys, tokens and passwords were taken out of every file. Look through it before you share it.
"""


def _plain(stored: str | None) -> str | None:
    if not stored:
        return None
    try:
        return crypto.decrypt(stored)
    except Exception:  # an unreadable secret can't turn up in the log either
        return None


def secrets(db: Session) -> list[str]:
    """Every secret FrameTxt keeps, longest first (so one that contains another is hidden whole)."""
    found: set[str] = set()
    for row in db.scalars(select(Setting).where(Setting.encrypted.is_(True))):
        found.add(_plain(row.value) or "")
    try:
        found |= notify.secrets(db)
    except crypto.SecretUnreadable:
        pass
    for server in db.scalars(select(MediaServer)):
        found |= {_plain(server.token) or "", *addresses.passwords(server.base_url)}
    for model in db.scalars(select(AIModel)):
        found |= {_plain(model.api_key) or "", *addresses.passwords(model.base_url or "")}
    for key in data_io.ADDRESS_KEYS:
        found |= addresses.passwords(settings_store.get(db, key) or "")
    return sorted((s for s in found if len(s) >= MIN_SECRET), key=len, reverse=True)


def redact(text: str, values: list[str]) -> str:
    for value in values:
        text = text.replace(value, HIDDEN)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return addresses.hide(text)


def _settings(db: Session) -> dict[str, Any]:
    def out(row: Setting) -> str | None:
        if row.encrypted:
            return HIDDEN
        return addresses.shown(row.value) if row.value and row.key in data_io.ADDRESS_KEYS else row.value

    return {row.key: out(row) for row in db.scalars(select(Setting).order_by(Setting.key))}


def _servers(db: Session) -> dict[str, Any]:
    return {
        "media_servers": [
            {"kind": s.kind, "role": s.role, "name": s.name, "base_url": addresses.shown(s.base_url), "version": s.version}
            for s in db.scalars(select(MediaServer).order_by(MediaServer.id))
        ],
        "ai_models": [
            {"name": m.name, "provider": m.provider, "base_url": addresses.shown(m.base_url or "") or None, "model": m.model,
             "supports_vision": m.supports_vision, "is_default": m.is_default, "has_key": bool(m.api_key)}
            for m in db.scalars(select(AIModel).order_by(AIModel.id))
        ],
    }


def build(db: Session) -> bytes:
    """The zip, in memory (the log is capped at 12 MB, so this stays small)."""
    values = secrets(db)
    dump = lambda data: redact(json.dumps(data, indent=2, default=str, ensure_ascii=False), values)  # noqa: E731
    files = {
        "README.txt": README.format(version=__version__, made=datetime.now().strftime("%Y-%m-%d %H:%M"), hidden=HIDDEN),
        "about.json": dump(about.info(db)),
        "settings.json": dump(_settings(db)),
        "servers.json": dump(_servers(db)),
        "frametxt.log": redact(applog.full_text(), values),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
    log.info("Diagnostics file made (%d secrets taken out)", len(values))
    return out.getvalue()
