"""SQLite engine and session handling.

SQLite runs in WAL mode so the web requests and the background sync can read
and write at the same time without locking each other out.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import Depends
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _pragmas(foreign_keys: bool):
    def on_connect(dbapi_conn, _record) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

    return on_connect


def make_engine(url: str, *, foreign_keys: bool = True, **kwargs) -> Engine:
    """`foreign_keys=False` is only for migrations. SQLite changes a table by copying it and dropping
    the old one; with foreign keys on, that drop also deletes every row pointing at it (ON DELETE
    CASCADE), e.g. every card and card version when the episode table gets a new column."""
    # hide_parameters: an error's text ends up in the log, and what was being saved can be private
    engine = create_engine(url, connect_args={"check_same_thread": False}, hide_parameters=True, **kwargs)
    event.listen(engine, "connect", _pragmas(foreign_keys))
    return engine


def init_engine(url: str | None = None) -> Engine:
    """Create the global engine (call once at startup, or in tests with a temp URL)."""
    global _engine, _SessionLocal
    _engine = make_engine(url or get_settings().database_url)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    """A session that commits on success and rolls back on error."""
    get_engine()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def write_alone(db: Session) -> None:
    """Call first in a session: nobody else writes until it commits, so what it reads still holds when it writes."""
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")


def write_alone_afresh(db: Session) -> None:
    """`write_alone` in a session that's been used, say before asking another server something: what it read may have
    changed meanwhile, so everything is read again. Compare it with what the answer was about before writing."""
    db.rollback()
    write_alone(db)
    db.expire_all()


def get_db() -> Iterator[Session]:
    """A route's session: `db: Session = DB`."""
    with session_scope() as session:
        yield session


# "function": what the route changed is saved before its answer goes out. FastAPI's own default saves it after, so a page
# that asks again straight away could still see the old state, and a save that fails would have answered "done".
DB = Depends(get_db, scope="function")


def run_migrations(url: str | None = None) -> None:
    """Bring the database up to the latest schema (runs on every start)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url or get_settings().database_url)
    command.upgrade(cfg, "head")
