"""The app log: everything FrameTxt's code logs, kept in /config/logs/frametxt.log (rotated,
2 MB x 5) as well as `docker logs`. Settings → Health and logs reads it back (`read`), newest first.

History (`events.py`) is the short, user-facing record; this is the detailed one, so it says
why something happened (e.g. why a card on Plex went back to review)."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import addresses
from .config import get_settings

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 5
LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}
# Request lines (the browser polls every few seconds) would bury everything else.
QUIET = ("uvicorn.access",)

_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) (DEBUG|INFO|WARNING|ERROR|CRITICAL) ([^:\s]+): (.*)$")


class _Formatter(logging.Formatter):
    """Another formatter's lines, without the logins in addresses."""

    def __init__(self, inner: logging.Formatter | None = None) -> None:
        super().__init__()
        self._inner = inner or logging.Formatter(FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        return addresses.hide(self._inner.format(record))


class _Quiet(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith(QUIET)


def log_path() -> Path:
    return get_settings().config_dir / "logs" / "frametxt.log"


def configure() -> None:
    """Log to the console (docker logs) at FRAMETXT_LOG_LEVEL. Safe to call more than once."""
    root = logging.getLogger()
    root.setLevel(os.environ.get("FRAMETXT_LOG_LEVEL", "INFO").upper())
    if not any(getattr(h, "_frametxt", "") == "console" for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(_Formatter())
        console._frametxt = "console"  # type: ignore[attr-defined]
        root.addHandler(console)
    for h in logging.getLogger("uvicorn").handlers:  # its own way to docker logs, tracebacks included
        if not isinstance(h.formatter, _Formatter):
            h.setFormatter(_Formatter(h.formatter))


def start_file() -> Path | None:
    """Also write the log to /config/logs (called at start-up, once the config folder is known).
    Replaces an earlier file handler, so tests with their own /config each get their own file."""
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, "_frametxt", "") == "file"]:
        root.removeHandler(h)
        h.close()
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    except OSError as exc:
        logging.getLogger("frametxt").warning("Can't write the log file %s: %s", path, exc)
        return None
    handler.setFormatter(_Formatter())
    handler.addFilter(_Quiet())
    handler._frametxt = "file"  # type: ignore[attr-defined]
    root.addHandler(handler)
    return path


def files() -> list[Path]:
    """The log files, oldest first."""
    path = log_path()
    rotated = [path.with_name(f"{path.name}.{i}") for i in range(BACKUPS, 0, -1)]
    return [p for p in [*rotated, path] if p.exists()]


def _text(path: Path) -> str:
    """Older versions wrote addresses with the login in them."""
    return addresses.hide(path.read_text(encoding="utf-8", errors="replace"))


def _iso(ts: str) -> str:
    """A log line's time ("2026-12-15 16:00:01,234", the server's local time) with its UTC offset, so the
    browser can show it in the time zone picked in Settings → Appearance."""
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S,%f").astimezone().isoformat(timespec="milliseconds")
    except ValueError:
        return ts.replace(",", ".")


def _entries(path: Path) -> list[dict]:
    out: list[dict] = []
    try:
        text = _text(path)
    except OSError:
        return out
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            ts, level, name, message = m.groups()
            out.append({"ts": _iso(ts), "level": level.lower(), "logger": name, "message": message})
        elif out and line.strip():
            out[-1]["message"] += "\n" + line  # a traceback or a multi-line message
    return out


def read(level: str = "info", q: str = "", limit: int = 500) -> dict:
    """The newest `limit` entries at `level` or above that contain `q` (any case), newest first."""
    floor = LEVELS.get(level, 20)
    needle = q.strip().lower()
    entries: list[dict] = []
    for path in files():
        entries.extend(_entries(path))
    picked = [
        e
        for e in entries
        if LEVELS.get(e["level"], 40) >= floor
        and (not needle or needle in e["message"].lower() or needle in e["logger"].lower())
    ]
    picked.reverse()
    return {"entries": picked[:limit], "total": len(picked), "more": len(picked) > limit}


def full_text() -> str:
    parts = []
    for path in files():
        try:
            parts.append(_text(path))
        except OSError:
            continue
    return "".join(parts)
