"""Copies of the database in /config/backups: one before every update that changes the database, and
one a day (Settings → Storage and stats lists them, and "Back up now" makes one).

Copies use SQLite's own backup, so they are whole and consistent while FrameTxt is running.
Files are named `frametxt-<kind>-<when>[-<revision>].db`:
- `update`: made at start-up, before migrations, when the database is behind this version. The
  newest UPDATE_KEEP are kept. (v1.1.0 deleted every card while updating; this is what would have saved them.)
- `daily`: made once a day by a background thread; the newest DAILY_KEEP are kept.
- `manual`: "Back up now"; the newest MANUAL_KEEP are kept.

To restore one: stop the container, copy it over /config/frametxt.db, delete frametxt.db-wal and
frametxt.db-shm, start the container. It needs the same /config/secret.key (it's in /config too).
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import get_settings

log = logging.getLogger("frametxt.backups")

KINDS = ("update", "daily", "manual")
UPDATE_KEEP = 5
DAILY_KEEP = 7
MANUAL_KEEP = 5
KEEP = {"update": UPDATE_KEEP, "daily": DAILY_KEEP, "manual": MANUAL_KEEP}
DAILY_EVERY = timedelta(hours=24)
_NAME = re.compile(r"^frametxt-(update|daily|manual)-(\d{8}-\d{6})(?:-([0-9A-Za-z_]+))?\.db$")
_lock = threading.Lock()


@dataclass
class Backup:
    path: Path
    kind: str
    made: datetime  # UTC
    revision: str | None
    size: int

    def out(self) -> dict:
        return {
            "name": self.path.name,
            "kind": self.kind,
            "made_at": self.made.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "revision": self.revision,
            "bytes": self.size,
        }


def folder() -> Path:
    return get_settings().config_dir / "backups"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def listing() -> list[Backup]:
    """Every backup, newest first."""
    out = []
    root = folder()
    if not root.is_dir():
        return out
    for p in root.iterdir():
        m = _NAME.match(p.name)
        if not m or not p.is_file():
            continue
        try:
            size = p.stat().st_size
        except OSError:
            continue
        out.append(Backup(p, m.group(1), datetime.strptime(m.group(2), "%Y%m%d-%H%M%S"), m.group(3), size))
    return sorted(out, key=lambda b: b.made, reverse=True)


def revision(db_path: Path) -> str | None:
    """The database's migration revision, or None (no file, or no tables yet)."""
    if not db_path.is_file():
        return None
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = con.execute("select version_num from alembic_version").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def head_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def make(kind: str, *, db_path: Path | None = None) -> Backup:
    """Copy the database now. Raises OSError / sqlite3.Error if it can't."""
    assert kind in KINDS
    src = db_path or get_settings().db_path
    with _lock:
        root = folder()
        root.mkdir(parents=True, exist_ok=True)
        rev = revision(src)
        made = _now()
        name = f"frametxt-{kind}-{made:%Y%m%d-%H%M%S}" + (f"-{rev}" if rev else "") + ".db"
        dest = root / name
        tmp = root / f".{name}.tmp"
        source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            target = sqlite3.connect(tmp)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        tmp.replace(dest)
        prune()
        log.info("Database backed up to %s", dest)
        return Backup(dest, kind, made, rev, dest.stat().st_size)


def prune() -> int:
    """Keep the newest few of each kind. Returns how many were removed."""
    removed = 0
    seen: dict[str, int] = {}
    for b in listing():
        seen[b.kind] = seen.get(b.kind, 0) + 1
        if seen[b.kind] > KEEP[b.kind]:
            try:
                b.path.unlink()
                removed += 1
            except OSError:
                log.warning("Couldn't remove old backup %s", b.path)
    return removed


def before_migrations() -> Backup | None:
    """At start-up: back up the database if it's about to be changed by an update. Never raises (an
    update with nothing to keep, or a failed copy, is logged and start-up goes on)."""
    db_path = get_settings().db_path
    try:
        current = revision(db_path)
        if current is None:
            return None  # a new install: nothing to keep
        if current == head_revision():
            return None
        log.info("The database will be updated (%s -> %s); backing it up first", current, head_revision())
        return make("update", db_path=db_path)
    except Exception:  # noqa: BLE001
        log.exception("Couldn't back up the database before updating it")
        return None


def daily_due() -> bool:
    newest = next((b for b in listing() if b.kind == "daily"), None)
    return newest is None or _now() - newest.made >= DAILY_EVERY


class BackupScheduler:
    """Checks every hour whether today's backup is due."""

    def __init__(self, check_every: float = 3600) -> None:
        self.check_every = check_every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="backups", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = 60.0  # first check a minute after start-up, then every hour
        while not self._stop.wait(wait):
            wait = self.check_every
            try:
                if get_settings().db_path.is_file() and daily_due():
                    make("daily")
            except Exception:  # noqa: BLE001
                log.exception("Daily database backup failed")
