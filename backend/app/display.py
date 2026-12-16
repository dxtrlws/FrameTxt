"""Settings → Appearance: how dates and times are shown (time zone, date style, clock).

The browser does the formatting; the server only keeps the choices, so every browser shows the same times.
The theme (dark or light) is kept in each browser instead, so it isn't here."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from . import settings_store

TIMEZONE_KEY = "display.timezone"  # an IANA name ("Europe/London"); unset or "" follows the server
DATE_KEY = "display.date"  # "mdy" (default: Dec 15, 2026), "dmy" (15 Dec 2026) or "iso" (2026-12-15)
CLOCK_KEY = "display.clock"  # "12" (default: 4:00 PM) or "24" (16:00)

DATE_FORMATS = ("mdy", "dmy", "iso")
CLOCKS = ("12", "24")

# "UTC", "America/New_York", "America/Argentina/Buenos_Aires", "Etc/GMT+5". The browser checks it for real.
_ZONE = re.compile(r"^(UTC|[A-Za-z][A-Za-z_\-]*(/[A-Za-z0-9_+\-]+){1,2})$")


def valid_zone(name: str) -> bool:
    return len(name) <= 64 and bool(_ZONE.match(name))


def server_zone() -> str:
    """The server's own time zone: TZ if it's a zone name, else where /etc/localtime points, else UTC."""
    tz = (os.environ.get("TZ") or "").lstrip(":")
    if valid_zone(tz):
        return tz
    try:
        target = str(Path("/etc/localtime").resolve())
    except OSError:
        target = ""
    m = re.search(r"zoneinfo/(.+)$", target)
    if m and valid_zone(m.group(1)):
        return m.group(1)
    return "UTC"


def read(db: Session) -> dict[str, Any]:
    zone = settings_store.get(db, TIMEZONE_KEY) or ""
    date = settings_store.get(db, DATE_KEY) or "mdy"
    clock = settings_store.get(db, CLOCK_KEY) or "12"
    return {
        "timezone": zone if valid_zone(zone) else "",
        "server_timezone": server_zone(),
        "date": date if date in DATE_FORMATS else "mdy",
        "clock": clock if clock in CLOCKS else "12",
    }


def save(db: Session, *, timezone: str | None = None, date: str | None = None, clock: str | None = None) -> None:
    """Saves the fields given; "" for the time zone goes back to the server's. Raises ValueError on a bad value."""
    if timezone is not None:
        if timezone and not valid_zone(timezone):
            raise ValueError("That isn't a time zone name")
        settings_store.put(db, TIMEZONE_KEY, timezone or None)
    if date is not None:
        if date not in DATE_FORMATS:
            raise ValueError("Unknown date style")
        settings_store.put(db, DATE_KEY, date)
    if clock is not None:
        if clock not in CLOCKS:
            raise ValueError("Unknown clock")
        settings_store.put(db, CLOCK_KEY, clock)
