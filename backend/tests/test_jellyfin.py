"""Jellyfin as the media server (step 1 of docs/MediaServers-Plan.md): the client against the fake
Jellyfin, then sync, layout, send, change check and restore through the app. Cards aren't locked on
Jellyfin (decided Dec 2, 2026): the change check after each sync catches a replaced card."""

import pytest
from fakejellyfin import LIBRARY_ID, SERVER_ID, SHOW_A, TOKEN, FakeJellyfin, gid
from fakeplex import jpeg


@pytest.fixture
def fake_jellyfin():
    with FakeJellyfin() as jf:
        yield jf


def _client(fake, token=TOKEN):
    from app.servers.jellyfin import JellyfinClient

    return JellyfinClient(fake.url, token, "test-client")


# -- the client ----------------------------------------------------------------------------------


def test_reads_libraries_shows_and_episodes(fake_jellyfin):
    c = _client(fake_jellyfin)
    assert c.identity().server_uid == SERVER_ID and c.server_name() == "Fake Jellyfin"
    assert [(lib.key, lib.title) for lib in c.tv_libraries()] == [(LIBRARY_ID, "Shows")]  # films left out

    shows = list(c.shows(LIBRARY_ID))
    harbor = shows[0]
    assert (harbor.remote_id, harbor.title, harbor.year, harbor.tmdb_id, harbor.tvdb_id, harbor.imdb_id) == (
        SHOW_A, "Harbor Lights", 2021, 5001, 7001, "tt0000001"
    )
    assert harbor.poster_path == f"/Items/{SHOW_A}/Images/Primary?tag=p100"

    eps = list(c.episodes(LIBRARY_ID))
    first = eps[0]
    assert (first.show_remote_id, first.season, first.number, first.title, str(first.air_date)) == (SHOW_A, 1, 1, "Low Tide", "2021-01-01")
    assert first.thumb_ref == f"/Items/{gid(101)}/Images/Primary?tag=agent1"
    assert first.file_path.endswith("S01E01.mkv") and first.duration_ms == 2_600_000
    assert next(e for e in eps if e.title == "Bare").thumb_ref is None
    assert c.season_posters(SHOW_A) == {1: f"/Items/{gid(901)}/Images/Primary?tag=season1"}


def test_pages_through_big_libraries(fake_jellyfin, monkeypatch):
    from app.servers import jellyfin

    monkeypatch.setattr(jellyfin, "PAGE_SIZE", 2)
    assert len(list(_client(fake_jellyfin).episodes(LIBRARY_ID))) == len(fake_jellyfin.episodes)


def test_pictures_upload_and_clear(fake_jellyfin):
    c = _client(fake_jellyfin)
    ep = gid(101)
    ref = c.episode_thumb(ep)
    assert c.image_ref_ok(ref) and not c.image_ref_ok("/library/metadata/1/thumb") and not c.image_ref_ok("/System/Info")
    assert c.image(ref, 400, 225).content[:2] == b"\xff\xd8"

    card = jpeg(9)
    c.upload_thumb(ep, card)
    new = c.episode_thumb(ep)
    assert new != ref and c.image(new).content == card  # a new tag for the new picture
    c.clear_thumb(ep)
    assert c.episode_thumb(ep) is None
    assert not c.capabilities.can_lock


def test_wrong_token_is_a_sign_in_error(fake_jellyfin):
    from app.servers.base import ServerError

    with pytest.raises(ServerError) as err:
        _client(fake_jellyfin, token="nope").tv_libraries()
    assert err.value.kind == "unauthorized"


def test_sign_in_with_password_needs_an_administrator(fake_jellyfin):
    from app.servers import jellyfin
    from app.servers.base import ServerError

    assert jellyfin.public_info(fake_jellyfin.url, "c")["Id"] == SERVER_ID
    got = jellyfin.sign_in_with_password(fake_jellyfin.url, "c", "admin", "secret")
    assert (got.token, got.server_uid) == (TOKEN, SERVER_ID)
    with pytest.raises(ServerError, match="administrator"):
        jellyfin.sign_in_with_password(fake_jellyfin.url, "c", "kid", "secret")
    with pytest.raises(ServerError) as err:
        jellyfin.sign_in_with_password(fake_jellyfin.url, "c", "admin", "wrong")
    assert err.value.kind == "unauthorized"
    # The password is only ever sent to Jellyfin's sign-in, never kept in a header.
    assert all("secret" not in r for r in fake_jellyfin.requests)


def test_quick_connect(fake_jellyfin):
    from app.servers import jellyfin
    from app.servers.base import ServerError

    started = jellyfin.quick_connect_start(fake_jellyfin.url, "c")
    assert started["code"] == "123456"
    assert jellyfin.quick_connect_finish(fake_jellyfin.url, "c", started["secret"]) is None  # not approved yet
    fake_jellyfin.quick_connect["approved"] = True
    assert jellyfin.quick_connect_finish(fake_jellyfin.url, "c", started["secret"]).token == TOKEN

    fake_jellyfin.quick_connect["enabled"] = False
    with pytest.raises(ServerError, match="Quick Connect is off"):
        jellyfin.quick_connect_start(fake_jellyfin.url, "c")


def test_not_jellyfin(fake_jellyfin):
    from fakeplex import FakePlex

    from app.servers import jellyfin
    from app.servers.base import ServerError

    with FakePlex() as plex, pytest.raises(ServerError, match="isn't a Jellyfin server"):
        jellyfin.public_info(plex.url, "c")


# -- through the app -----------------------------------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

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


def _connect(fake):
    """Until step 1b adds Jellyfin to Setup: save the server the way the connect route will."""
    from app import servers
    from app.db import session_scope

    c = _client(fake)
    with session_scope() as db:
        server = servers.save_server(
            db, kind="jellyfin", name=c.server_name(), base_url=fake.url, token=TOKEN, server_uid=c.identity().server_uid, version="10.10.7"
        )
        servers.refresh_libraries(db, server, c)


def _setup(client, fake):
    _connect(fake)
    libs = client.get("/api/libraries").json()["libraries"]
    assert [lib["title"] for lib in libs] == ["Shows"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]]
    assert eps, "Jellyfin's own episode pictures should be usable stills"
    return show, eps


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def _actions(client):
    return [e["action"] for e in client.get("/api/events").json()["events"]]


def test_send_backs_up_uploads_and_does_not_lock(client, fake_jellyfin):
    show, eps = _setup(client, fake_jellyfin)
    ep, card_id = eps[0], eps[0]["card_id"]
    item = gid(100 + ep["number"])
    _send(client, card_id)

    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "applied"
    assert detail["episode"]["has_original"] and not detail["episode"]["thumb_locked"]
    assert fake_jellyfin.pictures[item] == client.get(f"/api/cards/{card_id}/render").content
    # Backed up before the upload; no lock request of any kind.
    sent = [r for r in fake_jellyfin.requests if r.startswith(("POST /Items", "DELETE"))]
    assert sent == [f"POST /Items/{item}/Images/Primary"]
    # The browser can show Jellyfin's pictures (show posters) through FrameTxt.
    poster = client.get("/api/plex/image", params={"path": f"/Items/{SHOW_A}/Images/Primary?tag=p100", "w": 200})
    assert poster.status_code == 200 and poster.content[:2] == b"\xff\xd8"
    assert client.get("/api/plex/image", params={"path": "/System/Info"}).status_code == 400


def test_card_survives_a_normal_sync_and_a_replaced_one_goes_back_to_review(client, fake_jellyfin):
    show, eps = _setup(client, fake_jellyfin)
    kept, replaced = eps[0], eps[1]
    _send(client, kept["card_id"])
    _send(client, replaced["card_id"])

    client.post("/api/sync")  # nothing changed on Jellyfin
    assert client.get(f"/api/cards/{kept['card_id']}").json()["card"]["status"] == "applied"

    fake_jellyfin.change_picture(gid(100 + replaced["number"]), jpeg(77))
    client.post("/api/sync")
    assert client.get(f"/api/cards/{kept['card_id']}").json()["card"]["status"] == "applied"
    assert client.get(f"/api/cards/{replaced['card_id']}").json()["card"]["status"] == "stale"
    assert "plex_changed" in _actions(client)

    # "Replace existing images" puts every picture back to the agent's: the next sync notices.
    _send(client, replaced["card_id"])
    fake_jellyfin.refresh_replacing_images()
    client.post("/api/sync")
    assert client.get(f"/api/cards/{kept['card_id']}").json()["card"]["status"] == "stale"


def test_restore_puts_the_original_back(client, fake_jellyfin):
    show, eps = _setup(client, fake_jellyfin)
    ep, card_id = eps[0], eps[0]["card_id"]
    item = gid(100 + ep["number"])
    _send(client, card_id)
    original = client.get(f"/api/episodes/{ep['id']}/original").content

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"
    assert fake_jellyfin.pictures[item] == original


def test_restore_with_nothing_before_removes_the_card(client, fake_jellyfin):
    """An episode Jellyfin had no picture for: Restore takes FrameTxt's card off again."""
    from app.db import session_scope
    from app.models import Card

    show, eps = _setup(client, fake_jellyfin)
    ep, card_id = eps[0], eps[0]["card_id"]
    item = gid(100 + ep["number"])
    _send(client, card_id)
    with session_scope() as db:
        db.get(Card, card_id).episode.original_thumb_asset_id = None  # as if there had been no picture to back up

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"
    assert fake_jellyfin.item(item)["ImageTags"] == {} and item not in fake_jellyfin.pictures
    assert f"DELETE /Items/{item}/Images/Primary" in fake_jellyfin.requests


def test_plex_still_locks(client, fake_plex):
    """The Plex path is unchanged: still locked after sending."""
    from fakeplex import TOKEN as PLEX_TOKEN

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    ep = next(e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"])
    _send(client, ep["card_id"])
    assert client.get(f"/api/cards/{ep['card_id']}").json()["episode"]["thumb_locked"]
    assert f"10{ep['number']}" in fake_plex.locked
