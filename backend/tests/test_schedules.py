"""Settings → New episodes and schedules: when the sync and the daily backup run, in the time zone from Appearance."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import display, schedules
from app.db import session_scope

NY = ZoneInfo("America/New_York")


@pytest.fixture
def db():
    from app.db import init_engine, run_migrations

    run_migrations()
    init_engine()
    with session_scope() as s:
        yield s


@pytest.fixture
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def test_next_daily_is_the_next_time_on_the_local_clock():
    # 3:00 AM in New York is 08:00 UTC in winter (EST, UTC-5).
    assert schedules.next_daily("03:00", NY, datetime(2026, 12, 16, 7, 0)) == datetime(2026, 12, 16, 8, 0)
    # Already past today: tomorrow.
    assert schedules.next_daily("03:00", NY, datetime(2026, 12, 16, 8, 0)) == datetime(2026, 12, 17, 8, 0)
    # Summer (EDT, UTC-4).
    assert schedules.next_daily("03:00", NY, datetime(2026, 7, 1, 12, 0)) == datetime(2026, 7, 2, 7, 0)


def test_next_daily_across_clock_changes():
    # The clocks go forward on Mar 8, 2026: 2:30 AM doesn't exist that day, so it runs an hour later (EDT 3:30).
    got = schedules.next_daily("02:30", NY, datetime(2026, 3, 8, 5, 0))
    assert got.date() == datetime(2026, 3, 8).date() and got > datetime(2026, 3, 8, 5, 0)
    # The day after the change the backup is back at 3:00 AM local, now 07:00 UTC.
    assert schedules.next_daily("03:00", NY, datetime(2026, 3, 8, 12, 0)) == datetime(2026, 3, 9, 7, 0)
    # Clocks go back on Nov 1, 2026: 3:00 AM is EST again, 08:00 UTC.
    assert schedules.next_daily("03:00", NY, datetime(2026, 11, 1, 0, 0)) == datetime(2026, 11, 1, 8, 0)


def test_sync_follows_the_environment_until_set(monkeypatch, db):
    assert schedules.sync_plan(db)["mode"] == "off"  # FRAMETXT_SYNC_HOURS=0 in conftest
    monkeypatch.setenv("FRAMETXT_SYNC_HOURS", "8")
    plan = schedules.sync_plan(db)
    assert plan == {"mode": "hours", "choice": "8", "hours": 8.0, "at": "04:00", "from_env": True}
    schedules.save(db, sync="daily", sync_at="05:30")
    plan = schedules.sync_plan(db)
    assert plan["mode"] == "daily" and plan["at"] == "05:30" and not plan["from_env"]


def test_sync_due_every_few_hours_or_once_a_day(db):
    now = datetime(2026, 12, 16, 15, 0)  # 10:00 AM in New York
    display.save(db, timezone="America/New_York")
    schedules.save(db, sync="6")
    assert schedules.sync_due(db, None, now)  # never synced
    assert not schedules.sync_due(db, now - timedelta(hours=5), now)
    assert schedules.sync_due(db, now - timedelta(hours=6), now)
    assert schedules.next_sync(db, now - timedelta(hours=1), now) == now + timedelta(hours=5)

    schedules.save(db, sync="daily", sync_at="04:00")  # 09:00 UTC
    assert schedules.sync_due(db, datetime(2026, 12, 15, 9, 1), now)  # last at 4:01 AM yesterday
    assert not schedules.sync_due(db, datetime(2026, 12, 16, 9, 1), now)  # already ran today
    assert schedules.next_sync(db, datetime(2026, 12, 16, 9, 1), now) == datetime(2026, 12, 17, 9, 0)

    schedules.save(db, sync="off")
    assert schedules.next_sync(db, None, now) is None and not schedules.sync_due(db, None, now)


def test_backup_runs_at_the_set_time_or_when_it_was_missed(db):
    display.save(db, timezone="America/New_York")
    schedules.save(db, backup="03:00")  # 08:00 UTC
    made = datetime(2026, 12, 16, 8, 0, 30)
    assert not schedules.backup_due(db, made, datetime(2026, 12, 17, 7, 59))
    assert schedules.backup_due(db, made, datetime(2026, 12, 17, 8, 0))
    # FrameTxt was off at 3:00 AM: the backup is made as soon as it's up.
    assert schedules.backup_due(db, made, datetime(2026, 12, 18, 14, 0))
    # Moved to later the same day: runs tonight, not tomorrow.
    schedules.save(db, backup="23:00")
    assert schedules.next_backup(db, made, datetime(2026, 12, 16, 12, 0)) == datetime(2026, 12, 17, 4, 0)
    assert schedules.backup_due(db, None, made)


def test_save_checks_values(db):
    for bad in ({"sync": "2"}, {"sync_at": "24:00"}, {"backup": "3am"}, {"backup": "3:00"}):
        with pytest.raises(ValueError):
            schedules.save(db, **bad)


def test_schedules_api(client):
    got = client.get("/api/settings/schedules").json()
    assert got["sync"]["mode"] == "off" and got["sync"]["from_env"]
    assert got["backup"]["at"] == "03:00" and got["backup"]["keep"] == 7
    assert got["backup"]["next_at"]  # the first one is due straight away
    assert got["webhook_on"] is False and got["zone"]

    saved = client.put("/api/settings/schedules", json={"sync": "daily", "sync_at": "04:15", "backup_at": "02:00"})
    assert saved.status_code == 200
    s = saved.json()
    assert s["sync"]["mode"] == "daily" and s["sync"]["at"] == "04:15" and s["backup"]["at"] == "02:00"

    for bad in ({"sync": "every day"}, {"sync_at": "4:15"}, {"backup_at": "25:00"}):
        assert client.put("/api/settings/schedules", json=bad).status_code == 422, bad

    tasks = {t["key"]: t for t in client.get("/api/about").json()["tasks"]}
    assert tasks["sync"]["every"] == "daily:04:15" and tasks["sync"]["on"]
    assert tasks["backup"]["every"] == "daily:02:00"
    cfg = client.get("/api/about").json()["config"]
    assert cfg["sync"]["mode"] == "daily" and cfg["sync"]["at"] == "04:15"
