"""Emby as the media server (step 2 of docs/MediaServers-Plan.md): the Jellyfin client with Emby's name and
picture tags, against the fake Jellyfin in Emby mode (checked against a real Emby 4.10, Dec 3, 2026)."""

import json

import pytest
from fakejellyfin import SERVER_ID, SHOW_A, TOKEN, FakeJellyfin, gid
from fakeplex import jpeg


@pytest.fixture
def fake_emby():
    with FakeJellyfin(emby=True) as fake:
        yield fake


@pytest.fixture
def fake_jellyfin():
    with FakeJellyfin() as fake:
        yield fake


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import api_webhook, sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    monkeypatch.setattr(api_webhook, "SYNC_DELAY_SECONDS", 0)
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _setup(client, fake):
    resp = client.post("/api/servers/emby/password", json={"base_url": fake.url, "username": "admin", "password": "secret"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["server"]["label"] == "Emby"
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]]
    assert eps
    return show, eps


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def test_emby_and_jellyfin_are_told_apart(client, fake_emby, fake_jellyfin):
    """Each check says when the address is the other server, so the user picks the right one."""
    emby = client.post("/api/servers/emby/check", json={"base_url": fake_emby.url}).json()
    assert (emby["name"], emby["quick_connect"], emby["replacing"]) == ("Fake Emby", False, None)
    wrong = client.post("/api/servers/jellyfin/check", json={"base_url": fake_emby.url})
    assert wrong.status_code == 404 and "choose Emby" in wrong.json()["detail"]
    wrong = client.post("/api/servers/emby/check", json={"base_url": fake_jellyfin.url})
    assert wrong.status_code == 404 and "choose Jellyfin" in wrong.json()["detail"]
    assert client.post("/api/servers/tofa/check", json={"base_url": fake_emby.url}).status_code == 404


def test_connect_with_api_key_and_refused_sign_ins(client, fake_emby):
    bad = client.post("/api/servers/emby/api-key", json={"base_url": fake_emby.url, "api_key": "not-the-key"})
    assert bad.status_code == 502 and bad.json()["kind"] == "unauthorized" and "Emby" in bad.json()["detail"]
    kid = client.post("/api/servers/emby/password", json={"base_url": fake_emby.url, "username": "kid", "password": "secret"})
    assert kid.status_code == 502 and "Emby user isn't an administrator" in kid.json()["detail"]
    good = client.post("/api/servers/emby/api-key", json={"base_url": fake_emby.url, "api_key": TOKEN})
    assert good.status_code == 200
    server = client.get("/api/status").json()["server"]
    assert (server["kind"], server["label"], server["can_lock"]) == ("emby", "Emby", False)


def test_send_check_and_restore(client, fake_emby):
    """Send uploads without locking; Emby's tags (with an underscore) work for the change check; Restore puts the original back."""
    show, eps = _setup(client, fake_emby)
    kept, replaced = eps[0], eps[1]
    _send(client, kept["card_id"])
    _send(client, replaced["card_id"])
    detail = client.get(f"/api/cards/{kept['card_id']}").json()
    assert detail["card"]["status"] == "applied" and not detail["episode"]["thumb_locked"]
    assert fake_emby.pictures[gid(100 + kept["number"])] == client.get(f"/api/cards/{kept['card_id']}/render").content

    client.post("/api/sync")
    assert client.get(f"/api/cards/{kept['card_id']}").json()["card"]["status"] == "applied"
    fake_emby.change_picture(gid(100 + replaced["number"]), jpeg(77))
    client.post("/api/sync")
    assert client.get(f"/api/cards/{replaced['card_id']}").json()["card"]["status"] == "stale"

    assert client.post(f"/api/cards/{kept['card_id']}/restore").status_code == 200
    _drain()
    assert client.get(f"/api/cards/{kept['card_id']}").json()["card"]["status"] == "approved"


def test_read_only_media_folder_says_why(client, fake_emby):
    """Emby answers 500 when it can't replace a picture file next to the video: the card says what to change."""
    show, eps = _setup(client, fake_emby)
    fake_emby.read_only_media = True
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    events = client.get("/api/events").json()["events"]
    failed = next(e for e in events if e["action"] == "card_apply_failed")
    assert "write access to the media folder" in failed["details"]["error"]


def test_webhook(client, fake_emby):
    """Emby's built-in webhooks (JSON, or a form with a `data` part) start a sync for library.new."""
    show, _ = _setup(client, fake_emby)
    state = client.get("/api/settings/plex-webhook").json()
    assert (state["kind"], state["label"], state["path"]) == ("emby", "Emby", "/api/servers/webhook")
    code = state["code"]
    client.put("/api/settings/plex-webhook", json={"on": True})

    fake_emby.episodes.append(
        {"Id": gid(104), "SeriesId": SHOW_A, "ParentIndexNumber": 1, "IndexNumber": 4, "Name": "Riptide", "ImageTags": {"Primary": "agent4"}, "Tags": []}
    )
    added = {
        "Title": "New Harbor Lights - S01E04 on Fake Emby", "Event": "library.new",
        "Item": {"Name": "Riptide", "Id": gid(104), "Type": "Episode", "SeriesName": "Harbor Lights", "SeriesId": SHOW_A},
        "Server": {"Name": "Fake Emby", "Id": SERVER_ID, "Version": "4.10.2.0"},
    }
    assert client.post(f"/api/servers/webhook?code={code}", json=added).json()["action"] == "sync"
    _drain()
    eps = {(e["season"], e["number"]): e for s in client.get(f"/api/shows/{show['id']}").json()["seasons"] for e in s["episodes"]}
    assert eps[(1, 4)]["card_id"], "the new episode of a laid-out show gets a card"
    last = client.get("/api/settings/plex-webhook").json()["last"]
    assert (last["kind"], last["event"], last["about"], last["action"]) == ("emby", "library.new", "Harbor Lights Riptide", "sync")

    played = {"Event": "playback.start", "Item": {"Type": "Episode", "Name": "Riptide"}}
    form = client.post(f"/api/servers/webhook?code={code}", files={"data": (None, json.dumps(played), "application/json")})
    assert form.json()["action"] == "ignored"
    several = {"Title": "3 new items added to Fake Emby", "Event": "library.new"}
    assert client.post(f"/api/servers/webhook?code={code}", json=several).json()["action"] == "sync"
