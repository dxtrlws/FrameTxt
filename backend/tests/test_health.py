"""Settings → Health (health.py): one row per thing FrameTxt needs, the worst one on top, and the sidebar dot.
Media servers are the fake Plex; TMDB answers are stand-ins (never the real TMDB)."""

from datetime import timedelta

import pytest

pytest.importorskip("fastapi")

from fakeplex import TOKEN  # noqa: E402


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app.main as main
    from app import health

    health._last = None
    with TestClient(main.app) as c:
        yield c
    health._last = None


@pytest.fixture
def tmdb(monkeypatch):
    """Stand-in TMDB: set `answer` to what it says."""
    from app import health

    box = {"answer": {"ok": True, "refused": False, "error": None}, "asked": []}

    def ping(key):
        box["asked"].append(key)
        return box["answer"]

    monkeypatch.setattr(health, "ping_tmdb", ping)
    return box


def _items(report):
    return {i["key"]: i for i in report["items"]}


def _connect(client, fake_plex):
    assert client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN}).status_code == 200


def _backup():
    from app import backups

    backups.make("manual")


def test_nothing_set_up_puts_the_media_server_on_top(client, tmdb):
    r = client.get("/api/health/report").json()
    items = _items(r)
    assert r["state"] == "problem" and r["top"]["key"] == "server"
    assert r["top"]["fix"] == {"label": "Open Media servers", "page": "server"}
    assert items["tmdb"]["state"] == "off" and tmdb["asked"] == []  # no key: TMDB isn't asked
    assert items["ai"]["state"] == "off" and items["ai"]["text"] == "Not set up. Optional."
    assert [i["group"] for i in r["items"]] == ["connections"] * 3 + ["server"] * 4


def test_all_working(client, fake_plex, tmdb, monkeypatch):
    from app import settings_store
    from app.db import session_scope

    _connect(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "tmdb-key", secret=True)
    _backup()
    r = client.post("/api/health/check").json()
    items = _items(r)
    assert items["server"]["state"] == "ok" and items["server"]["text"].startswith("Fake Plex answered in ")
    assert items["tmdb"] == {**items["tmdb"], "state": "ok", "text": "Your key works"} and tmdb["asked"] == ["tmdb-key"]
    assert items["database"]["state"] == "ok" and items["database"]["text"] == "Up to date, last backed up just now"
    assert items["tasks"]["state"] == "ok"
    assert r["state"] == "ok" and r["top"] is None and r["issues"] == 0
    dot = client.get("/api/status").json()["health"]
    assert dot["state"] == "ok" and dot["issues"] == 0 and dot["checked_at"] == r["checked_at"]


def test_a_server_that_doesnt_answer_and_a_refused_key(client, fake_plex, tmdb):
    from app import settings_store
    from app.db import session_scope
    from app.models import MediaServer

    _connect(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "bad", secret=True)
        db.query(MediaServer).one().base_url = "http://127.0.0.1:9"  # nothing listens there
    tmdb["answer"] = {"ok": False, "refused": True, "error": "Unauthorized"}
    _backup()
    r = client.post("/api/health/check").json()
    items = _items(r)
    assert items["server"]["state"] == "problem" and "didn't answer" in items["server"]["text"]
    assert items["tmdb"]["state"] == "problem" and items["tmdb"]["fix"]["page"] == "tmdb"
    assert r["issues"] == 2 and r["top"]["key"] == "server"  # the first problem in the list
    assert client.get("/api/status").json()["health"]["state"] == "problem"

    tmdb["answer"] = {"ok": False, "refused": False, "error": "Timed out"}
    assert _items(client.post("/api/health/check").json())["tmdb"]["state"] == "warning"


def test_read_only_media_folder_with_files_next_to_the_video_on(client, tmdb, monkeypatch):
    from app import local_thumbs, settings_store
    from app.db import session_scope

    with session_scope() as db:
        settings_store.put(db, settings_store.LOCAL_THUMBS_KEY, "1")
    monkeypatch.setattr(local_thumbs, "mounted", lambda root=None: True)
    monkeypatch.setattr(local_thumbs, "writable", lambda root=None: False)
    media = _items(client.post("/api/health/check").json())["media"]
    assert media["state"] == "warning"
    assert media["title"] == "FrameTxt can't write to your media folder"
    assert media["fix"] == {"label": "Open Files next to the video", "page": "media-servers"}

    monkeypatch.setattr(local_thumbs, "mounted", lambda root=None: False)
    with session_scope() as db:
        settings_store.put(db, settings_store.LOCAL_THUMBS_KEY, "0")
    assert _items(client.post("/api/health/check").json())["media"]["state"] == "off"


def test_disk_space(client, tmdb, monkeypatch):
    import shutil
    from collections import namedtuple

    from app import health

    usage = namedtuple("usage", "total used free")
    for free, state in ((50 * 1024**3, "ok"), (3 * 1024**3, "warning"), (300 * 1024**2, "problem")):
        monkeypatch.setattr(shutil, "disk_usage", lambda p, free=free: usage(100 * 1024**3, 0, free))
        disk = _items(health.check())["disk"]
        assert disk["state"] == state, (free, disk)
    assert disk["text"] == "0.3 GB free where FrameTxt keeps its pictures"


def test_database_backups(client, tmdb, monkeypatch):
    from app import backups, health
    from app.models import utcnow

    db_item = _items(health.check())["database"]
    assert db_item["state"] == "warning" and db_item["text"] == "Up to date, but never backed up"

    _backup()
    old = backups.listing()[0]
    monkeypatch.setattr(backups, "listing", lambda: [backups.Backup(old.path, "daily", utcnow() - timedelta(days=3), None, 1)])
    db_item = _items(health.check())["database"]
    assert db_item["state"] == "warning" and db_item["text"] == "Up to date, but last backed up 3 days ago"


def test_failed_jobs_and_tasks(client, tmdb):
    from app.db import session_scope
    from app.models import Job

    with session_scope() as db:
        db.add(Job(type="layout", status="failed"))
    tasks = _items(client.post("/api/health/check").json())["tasks"]
    assert tasks["state"] == "warning" and tasks["text"] == "1 card job failed in the queue"


def test_status_has_no_dot_before_the_first_check(client):
    assert client.get("/api/status").json()["health"] is None
