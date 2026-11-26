"""Database backups: a copy before an update changes the database, one a day, "Back up now",
and only the newest few of each kind kept. Temp folders only."""

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("alembic")


def _db_at(revision: str):
    from alembic import command
    from alembic.config import Config

    from app import backups
    from app.config import get_settings

    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(backups.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, revision)
    con = sqlite3.connect(path)
    con.execute("insert into plex_server (name, base_url, token, created_at) values ('s', 'u', 't', '2026-11-21')")
    con.commit()
    con.close()
    return path


def test_new_install_makes_no_backup():
    from app import backups

    assert backups.before_migrations() is None
    assert backups.listing() == []


def test_backup_before_an_update_then_none_once_current():
    from app import backups, db

    path = _db_at("0006")
    made = backups.before_migrations()
    assert made is not None and made.kind == "update" and made.revision == "0006"
    assert made.path.parent == backups.folder()
    copy = sqlite3.connect(made.path)
    assert copy.execute("select count(*) from plex_server").fetchone()[0] == 1
    assert copy.execute("select version_num from alembic_version").fetchone()[0] == "0006"
    copy.close()

    db.run_migrations(f"sqlite:///{path}")
    assert backups.before_migrations() is None  # already up to date: nothing to back up
    assert len(backups.listing()) == 1


def test_only_the_newest_of_each_kind_are_kept(monkeypatch):
    from app import backups

    _db_at("0006")
    clock = [backups._now()]
    monkeypatch.setattr(backups, "_now", lambda: clock[0])
    for _ in range(backups.DAILY_KEEP + 3):
        clock[0] += timedelta(days=1)
        backups.make("daily")
    for _ in range(backups.MANUAL_KEEP + 2):
        clock[0] += timedelta(minutes=1)
        backups.make("manual")
    kinds = [b.kind for b in backups.listing()]
    assert kinds.count("daily") == backups.DAILY_KEEP
    assert kinds.count("manual") == backups.MANUAL_KEEP
    assert not list(backups.folder().glob(".*tmp"))


def test_daily_is_due_after_a_day(monkeypatch):
    from app import backups

    _db_at("0006")
    assert backups.daily_due()
    backups.make("daily")
    assert not backups.daily_due()
    later = backups._now() + timedelta(hours=25)
    monkeypatch.setattr(backups, "_now", lambda: later)
    assert backups.daily_due()


def test_back_up_now_and_the_storage_page():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as client:
        assert client.get("/api/storage/backups").json()["backups"] == []
        res = client.post("/api/storage/backups")
        assert res.status_code == 200 and res.json()["made"]["kind"] == "manual"
        listed = client.get("/api/storage/backups").json()["backups"]
        assert [b["kind"] for b in listed] == ["manual"]
        row = next(r for r in client.get("/api/storage").json()["rows"] if r["key"] == "backups")
        assert row["files"] == 1 and row["bytes"] > 0 and row["detail"]["newest"]["name"] == listed[0]["name"]
        acts = [e["action"] for e in client.get("/api/events").json()["events"]]
        assert "database_backed_up" in acts
