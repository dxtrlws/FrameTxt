"""Settings → New episodes and schedules: when the sync and the daily backup run.

The sync runs every 1, 3, 6 or 12 hours, once a day at a set time, or not at all. Until it's set here it follows
FRAMETXT_SYNC_HOURS (6 by default; any number of hours). The daily backup runs at a set time (3:00 AM by default).
Times of day are in the time zone from Settings → Appearance (the server's own unless changed there).

All datetimes in and out of this module are naive UTC, like the rest of the database."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from . import display, settings_store

SYNC_KEY = "schedule.sync"  # "1", "3", "6", "12", "daily" or "off"; unset follows FRAMETXT_SYNC_HOURS
SYNC_AT_KEY = "schedule.sync_at"  # "HH:MM" for "daily"
BACKUP_AT_KEY = "schedule.backup_at"  # "HH:MM"

SYNC_CHOICES = ("1", "3", "6", "12", "daily", "off")
DEFAULT_SYNC_AT = "04:00"
DEFAULT_BACKUP_AT = "03:00"

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def valid_time(value: str) -> bool:
    return bool(_HHMM.match(value or ""))


def zone(db: Session) -> ZoneInfo:
    d = display.read(db)
    for name in (d["timezone"], d["server_timezone"]):
        if name:
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return ZoneInfo("UTC")


def _time(value: str | None, default: str) -> str:
    return value if value and valid_time(value) else default


def next_daily(at: str, tz: ZoneInfo, after: datetime) -> datetime:
    """The first time it's `at` ("HH:MM") on the clock in `tz` strictly after `after` (naive UTC in and out)."""
    h, m = (int(x) for x in at.split(":"))
    local = after.replace(tzinfo=timezone.utc).astimezone(tz)
    day: date = local.date()
    for _ in range(3):  # today, or tomorrow; a third day only if a clock change skips the time
        candidate = datetime.combine(day, time(h, m), tzinfo=tz)
        # A time skipped by a clock change (2:30 AM in spring) comes out as the hour after; that's fine.
        utc = candidate.astimezone(timezone.utc).replace(tzinfo=None)
        if utc > after:
            return utc
        day += timedelta(days=1)
    return after + timedelta(days=1)


def sync_plan(db: Session) -> dict[str, Any]:
    """`mode`: hours / daily / off. `choice` is what the page shows as picked: one of SYNC_CHOICES, or the
    hours from FRAMETXT_SYNC_HOURS ("8") when that isn't one of them and nothing was picked here."""
    from . import sync

    saved = settings_store.get(db, SYNC_KEY)
    at = _time(settings_store.get(db, SYNC_AT_KEY), DEFAULT_SYNC_AT)
    if saved in SYNC_CHOICES:
        choice, from_env = saved, False
    else:
        hours = sync.schedule_hours()
        choice, from_env = ("off" if hours <= 0 else f"{hours:g}"), True
    if choice == "off":
        return {"mode": "off", "choice": choice, "hours": 0.0, "at": at, "from_env": from_env}
    if choice == "daily":
        return {"mode": "daily", "choice": choice, "hours": 24.0, "at": at, "from_env": from_env}
    return {"mode": "hours", "choice": choice, "hours": float(choice), "at": at, "from_env": from_env}


def backup_at(db: Session) -> str:
    return _time(settings_store.get(db, BACKUP_AT_KEY), DEFAULT_BACKUP_AT)


def next_sync(db: Session, last: datetime | None, now: datetime) -> datetime | None:
    """When the scheduled sync runs next (None when it's off). Never earlier than `now`."""
    plan = sync_plan(db)
    if plan["mode"] == "off":
        return None
    if last is None:
        return now
    if plan["mode"] == "daily":
        return max(next_daily(plan["at"], zone(db), last), now)
    return max(last + timedelta(hours=plan["hours"]), now)


def sync_due(db: Session, last: datetime | None, now: datetime) -> bool:
    at = next_sync(db, last, now)
    return at is not None and at <= now


def next_backup(db: Session, last: datetime | None, now: datetime) -> datetime:
    """The daily backup runs at the set time, or as soon as FrameTxt is up if that time was missed."""
    if last is None:
        return now
    return max(next_daily(backup_at(db), zone(db), last), now)


def backup_due(db: Session, last: datetime | None, now: datetime) -> bool:
    return next_backup(db, last, now) <= now


def save(db: Session, *, sync: str | None = None, sync_at: str | None = None, backup: str | None = None) -> None:
    """Saves the fields given. Raises ValueError on a bad value."""
    if sync is not None:
        if sync not in SYNC_CHOICES:
            raise ValueError("Unknown sync choice")
        settings_store.put(db, SYNC_KEY, sync)
    if sync_at is not None:
        if not valid_time(sync_at):
            raise ValueError("That isn't a time")
        settings_store.put(db, SYNC_AT_KEY, sync_at)
    if backup is not None:
        if not valid_time(backup):
            raise ValueError("That isn't a time")
        settings_store.put(db, BACKUP_AT_KEY, backup)
