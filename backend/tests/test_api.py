"""End-to-end API tests against the fake Plex server (run them in Docker)."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    # Run syncs inline so tests can check the result straight away.
    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def test_full_first_run(client, fake_plex):
    st = client.get("/api/status").json()
    assert st["server"] is None and not st["setup_complete"]

    bad = client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": "nope"})
    assert bad.status_code == 502 and bad.json()["kind"] == "unauthorized"

    ok = client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    assert ok.status_code == 200, ok.text
    libs = ok.json()["libraries"]
    assert [lib["title"] for lib in libs] == ["TV Shows"] and not libs[0]["enabled"]

    put = client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    assert put.json()["libraries"][0]["enabled"] is True

    job = client.post("/api/sync").json()["job"]
    assert job["status"] == "succeeded", job

    data = client.get("/api/shows").json()
    assert data["totals"] == {"shows": 2, "episodes": 9, "waiting_titles": 2}
    harbor, quiet = data["shows"]  # sorted by sort title: "Harbor Lights", "Quiet Year"
    assert harbor["title"] == "Harbor Lights" and harbor["episode_count"] == 3 and harbor["waiting_titles"] == 1
    assert quiet["season_count"] == 2 and quiet["specials"] == 2 and quiet["kometa_overlays"] == 1
    assert quiet["strip_season"] == 2 and len(quiet["strip"]) == 2

    detail = client.get(f"/api/shows/{quiet['id']}").json()
    assert [s["season"] for s in detail["seasons"]] == [1, 2, 0]  # specials last

    assert client.get("/api/status").json()["setup_complete"] is True
    actions = [e["action"] for e in client.get("/api/events").json()["events"]]
    assert "sync_finished" in actions and "server_connected" in actions


def test_image_proxy_only_allows_artwork(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    assert client.get("/api/plex/image", params={"path": "/library/sections"}).status_code == 400
    ok = client.get("/api/plex/image", params={"path": "/library/metadata/101/thumb/1700000100", "w": 320, "h": 180})
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/jpeg"


def test_sync_when_plex_is_down(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    fake_plex.server.shutdown()
    fake_plex.server.server_close()
    job = client.post("/api/sync").json()["job"]
    assert job["status"] == "failed" and job["message"] == "unreachable"


def test_failed_test_doesnt_mark_claude_image_blind():
    from app.api_settings import _reads_images

    no_answer = {"reply": None, "reads_images": False}
    answered_wrong = {"reply": "I can't see images", "reads_images": False}
    assert _reads_images("anthropic", no_answer) is True  # timeout / 429 / billing: not the model's fault
    assert _reads_images("google", no_answer) is True
    assert _reads_images("openai_compatible", no_answer) is False
    assert _reads_images("openai_compatible", no_answer, previous=True) is True
    assert _reads_images("anthropic", answered_wrong) is False
