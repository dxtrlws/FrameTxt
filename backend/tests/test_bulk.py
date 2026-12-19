"""Library: acting on several ticked shows at once."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _shows(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    return {s["title"]: s["id"] for s in client.get("/api/shows").json()["shows"]}


def _statuses(client, show_id):
    return [e["status"] for season in client.get(f"/api/shows/{show_id}").json()["seasons"] for e in season["episodes"] if e["card_id"]]


def test_act_on_several_shows(client, fake_plex):
    ids = _shows(client, fake_plex)
    both = [ids["Harbor Lights"], ids["The Quiet Year"]]
    assert client.post("/api/shows/bulk/count", json={"show_ids": [999999]}).status_code == 404
    assert client.post("/api/shows/bulk", json={"show_ids": [], "action": "layout"}).status_code == 422
    assert client.post("/api/shows/bulk", json={"show_ids": both, "action": "explode"}).status_code == 422

    count = client.post("/api/shows/bulk/count", json={"show_ids": both}).json()
    assert [s["title"] for s in count["shows"]] == ["Harbor Lights", "The Quiet Year"]
    assert count["layout"] == sum(s["layout"] for s in count["shows"]) > 0
    assert count["ai_layout"] == 0 and count["cards"] == 0 and count["approve"] == 0

    laid = client.post("/api/shows/bulk", json={"show_ids": both, "action": "layout"}).json()
    assert laid["queued"] == count["layout"]
    _drain()
    count = client.post("/api/shows/bulk/count", json={"show_ids": both}).json()
    assert count["layout"] == 0 and count["approve"] == count["cards"] > 0 and count["send"] == 0

    # Approve and send only the first show.
    one = [ids["Harbor Lights"]]
    approved = client.post("/api/shows/bulk", json={"show_ids": one, "action": "approve"}).json()["approved"]
    assert approved == len(_statuses(client, one[0])) and set(_statuses(client, one[0])) == {"approved"}
    assert set(_statuses(client, ids["The Quiet Year"])) == {"needs_review"}
    assert client.post("/api/shows/bulk/count", json={"show_ids": both}).json()["send"] == approved
    assert client.post("/api/shows/bulk", json={"show_ids": both, "action": "send"}).json()["queued"] == approved
    _drain()
    assert set(_statuses(client, one[0])) == {"applied"}
    assert client.post("/api/shows/bulk/count", json={"show_ids": both}).json()["restore"] == approved
    assert client.post("/api/shows/bulk", json={"show_ids": both, "action": "restore"}).json()["queued"] == approved
    _drain()

    # Lay out again redoes every episode; skipped shows are left out and their waiting layouts cancelled.
    redo = client.post("/api/shows/bulk", json={"show_ids": both, "action": "redo"}).json()
    assert redo["queued"] > 0
    skip = client.post("/api/shows/bulk", json={"show_ids": both, "action": "skip"}).json()
    assert skip["cancelled"] == redo["queued"]
    listed = {s["id"]: s for s in client.get("/api/shows").json()["shows"]}
    assert all(listed[i]["skipped"] for i in both)
    count = client.post("/api/shows/bulk/count", json={"show_ids": both}).json()
    assert count["skipped"] == 2 and count["redo"] == 0
    client.post("/api/shows/bulk", json={"show_ids": both, "action": "unskip"})
    assert not any(s["skipped"] for s in client.get("/api/shows").json()["shows"] if s["id"] in both)
    actions = [e["action"] for e in client.get("/api/events").json()["events"]]
    assert "show_skipped" in actions and "card_approved" in actions


def test_counts_say_how_many_ai_requests(client, fake_plex, monkeypatch):
    from app import placement

    ids = _shows(client, fake_plex)
    both = [ids["Harbor Lights"], ids["The Quiet Year"]]
    count = client.post("/api/shows/bulk/count", json={"show_ids": both}).json()
    assert count["ai_layout"] == 0
    monkeypatch.setattr(placement, "global_mode", lambda db: "ai")
    count = client.post("/api/shows/bulk/count", json={"show_ids": both}).json()
    assert count["ai_layout"] == count["layout"] > 0 and all(s["ai"] for s in count["shows"])
    assert count["ai_redo"] == count["redo"]
