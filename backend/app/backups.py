"""Copies of the database in /config/backups: one before every update that changes the database, and
one a day (Settings → Storage and backups lists them, and "Back up now" makes one).

Copies use SQLite's own backup, so they are whole and consistent while FrameTxt is running.
Files are named `frametxt-<kind>-<when>[-<revision>].db`:
- `update`: made at start-up, before migrations, when the database is behind this version. The
  newest UPDATE_KEEP are kept. (v1.1.0 deleted every card while updating; this is what would have saved them.)
- `daily`: made once a day by a background thread; the newest DAILY_KEEP are kept.
- `manual`: "Back up now"; the newest MANUAL_KEEP are kept.
- `restore`: the database as it was just before going back to a backup (so that can be undone).
- `reset`: the database as it was just before "Start over" deleted it.

Going back to a backup (Settings → Storage and backups) can't happen while the database is open, so `ask()`
writes what to do in /config/pending.json and FrameTxt restarts itself (`restart_soon`: the same process
runs again, so it works without a Docker restart policy). At start-up, before anything opens the database,
`apply_pending()` backs the database up and copies the backup over it, or deletes it for "Start over".

By hand: stop the container, copy a backup over /config/frametxt.db, delete frametxt.db-wal and
frametxt.db-shm, start the container. It needs the same /config/secret.key (it's in /config too).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import get_settings

log = logging.getLogger("frametxt.backups")

KINDS = ("update", "daily", "manual", "restore", "reset")
UPDATE_KEEP = 5
DAILY_KEEP = 7
MANUAL_KEEP = 5
KEEP = {"update": UPDATE_KEEP, "daily": DAILY_KEEP, "manual": MANUAL_KEEP, "restore": 3, "reset": 3}
_NAME = re.compile(r"^frametxt-(update|daily|manual|restore|reset)-(\d{8}-\d{6})(?:-([0-9A-Za-z_]+))?\.db$")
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
        made = _now().replace(microsecond=0)
        taken = {b.made for b in listing() if b.kind == kind}
        while made in taken:  # two in the same second: never write over one (it may be the one being restored)
            made += timedelta(seconds=1)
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


def newest_daily() -> Backup | None:
    return next((b for b in listing() if b.kind == "daily"), None)


def next_daily_at() -> datetime:
    """When the daily backup is made next: at the time set in Settings → New episodes and schedules (naive UTC)."""
    from . import schedules
    from .db import session_scope

    newest = newest_daily()
    with session_scope() as db:
        return schedules.next_backup(db, newest.made if newest else None, _now())


def daily_due() -> bool:
    return next_daily_at() <= _now()


class BackupScheduler:
    """Checks every minute whether today's backup is due (it's made at the time set in Settings → New episodes and schedules)."""

    def __init__(self, check_every: float = 60) -> None:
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
        wait = 60.0  # first check a minute after start-up, then every minute
        while not self._stop.wait(wait):
            wait = self.check_every
            from . import notify  # here: db.py imports this module

            try:
                if get_settings().db_path.is_file() and daily_due():
                    make("daily")
                    notify.fixed("backup", "The daily backup works again", "Today's database backup was made.",
                                 page="/settings/storage#backups", link_label="Open Backups")
            except Exception as exc:  # noqa: BLE001
                log.exception("Daily database backup failed")
                notify.problem("backup", "The daily backup failed", f"{exc.__class__.__name__}: {exc}"[:300],
                               page="/settings/health/logs", link_label="Open Logs")


# -- going back to a backup, and starting over --------------------------------------------


class RestoreError(Exception):
    """A backup that can't be put back (the message says why, for the person)."""


def find(name: str) -> Backup:
    b = next((b for b in listing() if b.path.name == name), None)
    if b is None:
        raise RestoreError("That backup isn't there any more.")
    return b


def known_revision(rev: str | None) -> bool:
    """True if this version of FrameTxt knows the revision (a backup from a newer version can't go back)."""
    if not rev:
        return False
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from alembic.util import CommandError

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    try:
        return ScriptDirectory.from_config(cfg).get_revision(rev) is not None
    except CommandError:
        return False


def check_restorable(b: Backup) -> None:
    rev = revision(b.path)
    if rev is None:
        raise RestoreError("That file isn't a FrameTxt database.")
    if not known_revision(rev):
        raise RestoreError("That backup was made by a newer version of FrameTxt. Update FrameTxt first.")


def pending_path() -> Path:
    return get_settings().config_dir / "pending.json"


def ask(action: str, name: str | None = None) -> None:
    """Note what to do with the database at the next start: `restore` a backup (by file name) or `reset`."""
    assert action in ("restore", "reset")
    if action == "restore":
        check_restorable(find(name or ""))
    path = pending_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"action": action, "name": name}))
    tmp.replace(path)
    log.info("At the next start: %s%s", action, f" from {name}" if name else "")


def _remove_db_files(db_path: Path) -> None:
    for extra in (Path(f"{db_path}-wal"), Path(f"{db_path}-shm"), db_path):
        extra.unlink(missing_ok=True)


def apply_pending() -> dict | None:
    """At start-up, before the database is opened: do what `ask()` noted. Never raises; if it can't, the
    database stays as it was. Returns what was done ({action, name, saved}) or None."""
    path = pending_path()
    if not path.is_file():
        return None
    try:
        todo = json.loads(path.read_text())
    except (OSError, ValueError):
        todo = {}
    path.unlink(missing_ok=True)  # once only, even if it fails: never a restart loop
    action, name = todo.get("action"), todo.get("name")
    db_path = get_settings().db_path
    try:
        source = find(name).path if action == "restore" else None
        if action == "restore":
            check_restorable(find(name))
        elif action != "reset":
            log.warning("Ignored %s: nothing known to do", path)
            return None
        saved = make(action, db_path=db_path).path.name if db_path.is_file() else None
        if action == "restore":
            assert source is not None
            tmp = db_path.with_name(f".{db_path.name}.restore")
            src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
            try:
                dst = sqlite3.connect(tmp)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            # The old WAL must go before the new file arrives, or SQLite would play it onto the backup.
            _remove_db_files(db_path)
            tmp.replace(db_path)
            log.warning("Database put back from backup %s (the one before is %s)", name, saved)
        else:
            _remove_db_files(db_path)
            log.warning("Started over: database deleted (a copy is in %s)", saved)
        return {"action": action, "name": name, "saved": saved}
    except Exception:  # noqa: BLE001
        log.exception("Couldn't %s the database; it was left as it was", action)
        return None


def restart_soon(delay: float = 1.0) -> None:
    """Run FrameTxt again in this same process (after the reply has gone out). Exec keeps the process id,
    so Docker sees the same container still running and no restart policy is needed.
    FRAMETXT_RESTART=0 (tests) only logs it."""
    if os.environ.get("FRAMETXT_RESTART") == "0":
        log.info("Restart skipped (FRAMETXT_RESTART=0)")
        return

    def go() -> None:
        time.sleep(delay)
        log.warning("Restarting FrameTxt")
        logging.shutdown()
        try:
            os.execv(sys.executable, [sys.executable, *sys.argv])
        except OSError:
            os._exit(3)  # a restart policy, if there is one, brings it back

    threading.Thread(target=go, name="restart", daemon=True).start()
