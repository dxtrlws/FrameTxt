"""Tofa as the media server (step 3 of docs/MediaServers-Plan.md): the client against the fake Tofa (modelled on a
real Tofa 0.14.0, Dec 3, 2026), then connect, sync, send, change check, Restore, switching and the webhook."""

import pytest
from fakeplex import jpeg
from faketofa import (
    LIBRARY_ID,
    READ_KEY,
    SERVER_ID,
    SHOW_A,
    SHOW_B,
    TOKEN,
    FakeTofa,
    uid,
)


@pytest.fixture
def fake_tofa():
    with FakeTofa() as fake:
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


def _client(fake, token=TOKEN):
    from app.servers.tofa import TofaClient

    return TofaClient(fake.url, token)


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _setup(client, fake):
    resp = client.post("/api/servers/tofa/api-key", json={"base_url": fake.url, "api_key": TOKEN})
    assert resp.status_code == 200, resp.text
    assert resp.json()["server"]["label"] == "Tofa"
    libs = client.get("/api/libraries").json()["libraries"]
    assert [lib["title"] for lib in libs] == ["TV Shows"]  # films left out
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


def _status(client, card_id):
    return client.get(f"/api/cards/{card_id}").json()["card"]["status"]


# -- the client ----------------------------------------------------------------------------------


def test_reads_libraries_shows_and_episodes(fake_tofa):
    c = _client(fake_tofa)
    assert c.identity().server_uid == SERVER_ID and c.identity().version == "0.14.0"
    assert [(lib.key, lib.title) for lib in c.tv_libraries()] == [(LIBRARY_ID, "TV Shows")]

    shows = {s.remote_id: s for s in c.shows(LIBRARY_ID)}
    harbor = shows[SHOW_A]
    assert (harbor.title, harbor.year, harbor.tmdb_id, harbor.tvdb_id, harbor.imdb_id) == ("Harbor Lights", 2021, 5001, 7001, "tt0000001")
    assert harbor.poster_path == "images/posters/a100.jpg" and shows[SHOW_B].sort_title == "Quiet Year"

    eps = list(c.episodes(LIBRARY_ID))
    first = eps[0]
    assert first.remote_id == f"{SHOW_A}/{uid(101)}" and first.show_remote_id == SHOW_A
    assert (first.season, first.number, first.title, str(first.air_date)) == (1, 1, "Low Tide", "2021-01-01")
    assert first.thumb_ref == "images/stills/agent101.jpg"
    assert first.file_path.endswith("S01E01.mkv") and first.duration_ms == 1_560_000
    assert "Missing" not in [e.title for e in eps], "an episode with no video file is left out"
    assert c.season_posters(SHOW_B) == {0: "images/posters/season0.jpg", 1: "images/posters/season1.jpg", 2: "images/posters/season2.jpg", 3: "images/posters/season3.jpg"}


def test_pages_through_big_libraries(fake_tofa, monkeypatch):
    from app.servers import tofa

    monkeypatch.setattr(tofa, "PER_PAGE", 1)
    c = _client(fake_tofa)
    assert {s.remote_id for s in c.shows(LIBRARY_ID)} == {SHOW_A, SHOW_B}
    assert len(list(c.episodes(LIBRARY_ID))) == sum(1 for e in fake_tofa.episodes if e["file"])


def test_pictures_upload_choose_and_remove(fake_tofa):
    """An upload is selected at once; removing it shows what Tofa would by itself (the file next to the video)."""
    c = _client(fake_tofa)
    ep = f"{SHOW_A}/{uid(101)}"
    ref = c.episode_thumb(ep)
    assert c.image_ref_ok(ref) and not c.image_ref_ok("/library/metadata/1/thumb") and not c.image_ref_ok("images/../secret")
    assert c.image(ref).content[:2] == b"\xff\xd8"

    fake_tofa.put_local_file(uid(101), jpeg(30))
    assert [ch["provider"] for ch in c.thumb_choices(ep)] == ["local", "tofa"]

    c.upload_thumb(ep, jpeg(9))
    sent = c.episode_thumb(ep)
    assert sent.startswith("images/stills/manual-") and c.image(sent).content == jpeg(9)
    choices = c.thumb_choices(ep)
    assert [(ch["uploaded"], ch["selected"]) for ch in choices] == [(True, True), (False, False), (False, False)]

    c.remove_upload(ep, sent)
    assert c.episode_thumb(ep).startswith("images/stills/local-")
    c.remove_upload(ep, sent)  # gone already: nothing to do
    c.remove_upload(ep, "images/stills/agent101.jpg")  # never deletes a picture FrameTxt didn't upload
    assert len(c.thumb_choices(ep)) == 2


def test_refused_keys_and_unclaimed_servers(client, fake_tofa):
    from app.servers.tofa import TofaError

    bad = client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": "not-the-key"})
    assert bad.status_code == 502 and bad.json()["kind"] == "unauthorized" and "Tofa" in bad.json()["detail"]
    assert client.post("/api/servers/tofa/password", json={"base_url": fake_tofa.url, "username": "a", "password": "b"}).status_code == 404
    with pytest.raises(TofaError, match="Metadata and artwork edits"):
        _client(fake_tofa, READ_KEY).upload_thumb(f"{SHOW_A}/{uid(101)}", jpeg(9))

    check = client.post("/api/servers/tofa/check", json={"base_url": fake_tofa.url}).json()
    assert (check["name"], check["quick_connect"], check["replacing"]) == ("Tofa", False, None)
    fake_tofa.claimed = False
    unclaimed = client.post("/api/servers/tofa/check", json={"base_url": fake_tofa.url})
    assert unclaimed.status_code != 200 and "claim it" in unclaimed.json()["detail"]


def test_send_check_and_restore(client, fake_tofa):
    """Send uploads (no lock); sending again replaces the earlier upload; the change check catches another
    app's picture; Restore deletes the card's upload so Tofa shows its own picture again (nothing uploaded back)."""
    show, eps = _setup(client, fake_tofa)
    kept, replaced = eps[0], eps[1]
    _send(client, kept["card_id"])
    _send(client, replaced["card_id"])
    detail = client.get(f"/api/cards/{kept['card_id']}").json()
    assert detail["card"]["status"] == "applied" and not detail["episode"]["thumb_locked"]
    tofa_ep = fake_tofa.episode(uid(100 + kept["number"]))
    assert fake_tofa.picture(tofa_ep["id"]) == client.get(f"/api/cards/{kept['card_id']}/render").content

    client.post("/api/sync")
    assert _status(client, kept["card_id"]) == "applied"
    other = fake_tofa.episode(uid(100 + replaced["number"]))
    fake_tofa.change_picture(other["id"], jpeg(77))
    client.post("/api/sync")
    assert _status(client, replaced["card_id"]) == "stale"

    # Sending it again replaces the card's earlier upload (the other app's stays) instead of piling them up.
    first_upload = other["uploads"][0]
    _send(client, replaced["card_id"])
    assert _status(client, replaced["card_id"]) == "applied"
    assert first_upload not in other["uploads"] and len(other["uploads"]) == 2
    assert fake_tofa.picture(other["id"]) == client.get(f"/api/cards/{replaced['card_id']}/render").content

    assert client.post(f"/api/cards/{kept['card_id']}/restore").status_code == 200
    _drain()
    assert _status(client, kept["card_id"]) == "approved"
    assert tofa_ep["uploads"] == [] and tofa_ep["selected"] == tofa_ep["provider"]


def test_switching_from_plex_keeps_cards(client, fake_tofa, fake_plex):
    """Plex → Tofa: Harbor Lights is found on Tofa by its TMDB id, so its cards stay and need sending again."""
    from test_jellyfin import _plex_with_cards

    show, eps = _plex_with_cards(client, fake_plex)
    body = {"base_url": fake_tofa.url, "api_key": TOKEN}
    asked = client.post("/api/servers/tofa/api-key", json=body)
    assert asked.status_code == 409 and asked.json()["detail"]["replacing"]["keep"]["cards"] == len(eps)
    done = client.post("/api/servers/tofa/api-key", json={**body, "replace": True})
    assert done.status_code == 200 and done.json()["switched"]["to_send"] == 1
    assert _status(client, eps[0]["card_id"]) == "approved"
    _send(client, eps[0]["card_id"])
    assert fake_tofa.picture(uid(100 + eps[0]["number"])) == client.get(f"/api/cards/{eps[0]['card_id']}/render").content


def test_webhook(client, fake_tofa):
    """Tofa's "Any URL" notification for episode.imported starts a sync; its test message doesn't."""
    show, _ = _setup(client, fake_tofa)
    state = client.get("/api/settings/plex-webhook").json()
    assert (state["kind"], state["label"], state["path"]) == ("tofa", "Tofa", "/api/servers/webhook")
    code = state["code"]
    client.put("/api/settings/plex-webhook", json={"on": True})
    head = {"x-tofa-event": "episode.imported"}

    sample = {"data": {"sample": True}, "event": "episode.imported", "server": {"id": SERVER_ID, "name": "tofa"}, "version": 2}
    assert client.post(f"/api/servers/webhook?code={code}", json=sample, headers=head).json()["action"] == "ignored"
    assert client.get("/api/settings/plex-webhook").json()["last"]["about"] == "Test message"

    fake_tofa.episodes.append({
        "id": uid(104), "show": SHOW_A, "season": 1, "number": 4, "title": "Riptide", "air_date": None,
        "file": "/media/tv/Harbor Lights/Season 01/Harbor Lights - S01E04.mkv", "provider": "images/stills/agent104.jpg",
        "local": None, "uploads": [], "selected": "images/stills/agent104.jpg",
    })
    added = {
        "data": {"episodes": [{"episode": 4, "episode_end": None, "season": 1, "title": "Riptide"}], "library_id": LIBRARY_ID,
                 "library_name": "TV Shows", "media_id": SHOW_A, "title": "Harbor Lights", "tmdb_id": 5001, "type": "show"},
        "event": "episode.imported", "server": {"id": SERVER_ID, "name": "tofa"}, "version": 2,
    }
    assert client.post(f"/api/servers/webhook?code={code}", json=added, headers=head).json()["action"] == "sync"
    _drain()
    eps = {(e["season"], e["number"]): e for s in client.get(f"/api/shows/{show['id']}").json()["seasons"] for e in s["episodes"]}
    assert eps[(1, 4)]["card_id"], "the new episode of a laid-out show gets a card"
    last = client.get("/api/settings/plex-webhook").json()["last"]
    assert (last["kind"], last["event"], last["about"], last["action"]) == ("tofa", "episode.imported", "Harbor Lights S01 · E04 Riptide", "sync")

    bulk = {"data": {"bulk": True, "episodes": 1284, "titles": 63, "type": "show"}, "event": "episode.imported",
            "server": {"id": SERVER_ID, "name": "tofa"}, "version": 2}
    assert client.post(f"/api/servers/webhook?code={code}", json=bulk).json()["action"] == "sync"  # no header: told by its shape
