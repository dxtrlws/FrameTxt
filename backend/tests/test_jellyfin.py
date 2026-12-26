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
    assert got.token in fake_jellyfin.signed_in and got.server_uid == SERVER_ID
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
    assert jellyfin.quick_connect_finish(fake_jellyfin.url, "c", started["secret"]).token in fake_jellyfin.signed_in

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


def _connect(client, fake, **extra):
    resp = client.post("/api/servers/jellyfin/password", json={"base_url": fake.url, "username": "admin", "password": "secret", **extra})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _setup(client, fake):
    _connect(client, fake)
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


# -- connecting (step 1b) ----------------------------------------------------------------------


def test_check_the_address(client, fake_jellyfin):
    got = client.post("/api/servers/jellyfin/check", json={"base_url": fake_jellyfin.url.removeprefix("http://")}).json()
    assert got == {"base_url": fake_jellyfin.url, "name": "Fake Jellyfin", "version": "10.10.7", "quick_connect": True, "replacing": None}


def test_connect_with_password(client, fake_jellyfin):
    from app import crypto
    from app.db import session_scope
    from app.models import MediaServer, Setting

    out = _connect(client, fake_jellyfin)
    assert out["server"]["kind"] == "jellyfin" and [lib["title"] for lib in out["libraries"]] == ["Shows"]
    status = client.get("/api/status").json()["server"]
    assert (status["kind"], status["label"], status["name"]) == ("jellyfin", "Jellyfin", "Fake Jellyfin")
    with session_scope() as db:  # only the token is kept, never the password
        assert crypto.decrypt(db.query(MediaServer).one().token) in fake_jellyfin.signed_in
        assert all((crypto.decrypt(r.value) if r.encrypted else r.value) != "secret" for r in db.query(Setting))


def test_the_fake_signs_out_a_repeated_device(fake_jellyfin):
    """As the real one does. Emby doesn't."""
    from app.servers import emby, jellyfin

    first, other, again = (jellyfin.sign_in_with_password(fake_jellyfin.url, d, "admin", "secret").token for d in ("a", "b", "a"))
    with pytest.raises(jellyfin.JellyfinError):
        _client(fake_jellyfin, first).identity()
    assert _client(fake_jellyfin, other).identity() and _client(fake_jellyfin, again).identity()
    with FakeJellyfin(emby=True) as fake:
        tokens = [emby.sign_in_with_password(fake.url, "a", "admin", "secret").token for _ in range(2)]
        assert all(emby.EmbyClient(fake.url, t, "a").identity() for t in tokens)


def test_test_copies_do_not_sign_each_other_out(client, fake_jellyfin, monkeypatch):
    """They share one ID on Plex. Jellyfin signs out the last FrameTxt with the same ID, so there each has its own."""
    from app import servers, settings_store
    from app.db import session_scope
    from app.models import MediaServer

    monkeypatch.setenv("FRAMETXT_PLEX_CLIENT_ID", "frametxt-test-1")
    _connect(client, fake_jellyfin)
    with session_scope() as db:
        first = servers.client_for(db, db.query(MediaServer).one())
        settings_store.delete(db, settings_store.CLIENT_ID_KEY)  # as in another copy's new database
    _connect(client, fake_jellyfin)
    assert first.identity().server_uid == SERVER_ID


@pytest.mark.parametrize("username,password", [("admin", "wrong"), ("kid", "secret")])
def test_refused_sign_ins_save_nothing(client, fake_jellyfin, username, password):
    resp = client.post("/api/servers/jellyfin/password", json={"base_url": fake_jellyfin.url, "username": username, "password": password})
    assert resp.status_code == 502 and resp.json()["kind"] == "unauthorized"
    assert client.get("/api/status").json()["server"] is None


def test_connect_with_api_key(client, fake_jellyfin):
    bad = client.post("/api/servers/jellyfin/api-key", json={"base_url": fake_jellyfin.url, "api_key": "not-the-key"})
    assert bad.status_code == 502 and bad.json()["kind"] == "unauthorized"
    good = client.post("/api/servers/jellyfin/api-key", json={"base_url": fake_jellyfin.url, "api_key": TOKEN})
    assert good.status_code == 200 and good.json()["server"]["name"] == "Fake Jellyfin"


def test_connect_with_quick_connect(client, fake_jellyfin):
    started = client.post("/api/servers/jellyfin/quick-connect", json={"base_url": fake_jellyfin.url}).json()
    assert started["code"] == "123456"
    finish = {"base_url": fake_jellyfin.url, "secret": started["secret"]}
    assert client.post("/api/servers/jellyfin/quick-connect/finish", json=finish).json() == {"authorized": False}
    assert client.get("/api/status").json()["server"] is None
    fake_jellyfin.quick_connect["approved"] = True
    done = client.post("/api/servers/jellyfin/quick-connect/finish", json=finish).json()
    assert done["authorized"] and done["server"]["kind"] == "jellyfin"


def test_switching_servers_asks_first(client, fake_jellyfin, fake_plex):
    """Connecting Jellyfin while Plex (with cards) is connected says what goes, and only replaces it when asked."""
    from fakeplex import TOKEN as PLEX_TOKEN

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()

    check = client.post("/api/servers/jellyfin/check", json={"base_url": fake_jellyfin.url}).json()
    assert check["replacing"]["kind"] == "plex" and check["replacing"]["cards"] > 0
    refused = client.post("/api/servers/jellyfin/password", json={"base_url": fake_jellyfin.url, "username": "admin", "password": "secret"})
    assert refused.status_code == 409 and refused.json()["detail"]["replacing"]["cards"] == check["replacing"]["cards"]
    assert client.get("/api/status").json()["server"]["kind"] == "plex"  # nothing changed

    _connect(client, fake_jellyfin, replace=True)
    assert client.get("/api/status").json()["server"]["kind"] == "jellyfin"
    # Harbor Lights (laid out) is on Jellyfin too, so it stays with its cards; the rest come with a sync.
    assert [s["title"] for s in client.get("/api/shows").json()["shows"]] == ["Harbor Lights"]

    # And back: Plex's routes don't silently replace Jellyfin either.
    back = client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    assert back.status_code == 409 and back.json()["detail"]["replacing"]["kind"] == "jellyfin"
    again = client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN, "replace": True})
    assert again.status_code == 200
    assert client.get("/api/status").json()["server"]["kind"] == "plex"


def test_webhook_plugin_lays_out_the_new_episode(client, fake_jellyfin):
    """Jellyfin's Webhook plugin (Generic destination, Send All Properties) starts a sync like Plex's webhook."""
    show, _ = _setup(client, fake_jellyfin)
    state = client.get("/api/settings/plex-webhook").json()
    assert (state["kind"], state["label"], state["path"]) == ("jellyfin", "Jellyfin", "/api/servers/webhook")
    code = state["code"]
    client.put("/api/settings/plex-webhook", json={"on": True})

    fake_jellyfin.episodes.append(
        {"Id": gid(104), "SeriesId": SHOW_A, "ParentIndexNumber": 1, "IndexNumber": 4, "Name": "Riptide", "ImageTags": {"Primary": "agent4"}, "Tags": []}
    )
    added = {
        "NotificationType": "ItemAdded", "ItemType": "Episode", "ItemId": gid(104), "Name": "Riptide", "SeriesName": "Harbor Lights",
        "SeasonNumber": 1, "SeasonNumber00": "01", "EpisodeNumber": 4, "EpisodeNumber00": "04", "ServerId": SERVER_ID,
    }
    assert client.post("/api/servers/webhook?code=wrong", json=added).status_code == 403
    assert client.post(f"/api/servers/webhook?code={code}", json=added).json()["action"] == "sync"
    _drain()
    eps = {(e["season"], e["number"]): e for s in client.get(f"/api/shows/{show['id']}").json()["seasons"] for e in s["episodes"]}
    assert eps[(1, 4)]["card_id"], "the new episode of a laid-out show gets a card"

    last = client.get("/api/settings/plex-webhook").json()["last"]
    assert (last["kind"], last["event"], last["about"], last["action"]) == ("jellyfin", "ItemAdded", "Harbor Lights S01 · E04 Riptide", "sync")

    # Other notifications are heard and ignored; a Plex still calling after the switch is noted, not acted on.
    played = {"NotificationType": "PlaybackStart", "ItemType": "Episode", "Name": "Riptide"}
    assert client.post(f"/api/servers/webhook?code={code}", json=played).json()["action"] == "ignored"
    plex_call = {"event": "library.new", "Metadata": {"type": "episode", "grandparentTitle": "Harbor Lights", "title": "Riptide"}}
    assert client.post(f"/api/plex/webhook?code={code}", json=plex_call).json()["action"] == "other_server"
    assert client.post(f"/api/servers/webhook?code={code}", content=b"[1]", headers={"content-type": "application/json"}).status_code == 400


def _plex_with_cards(client, fake_plex):
    """Plex connected, Harbor Lights laid out, its first card sent (and locked) to Plex."""
    from fakeplex import TOKEN as PLEX_TOKEN

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]]
    _send(client, eps[0]["card_id"])
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["card"]["status"] == "applied"
    return show, eps


def test_switching_servers_keeps_cards_for_shows_it_finds(client, fake_jellyfin, fake_plex):
    """Plex → Jellyfin: Harbor Lights is found on Jellyfin (same TMDB id), so its cards, versions and title style stay;
    the sent card needs sending again. The switch says beforehand how many cards are kept."""
    from app.db import session_scope
    from app.models import Card, Theme

    show, eps = _plex_with_cards(client, fake_plex)
    with session_scope() as db:
        versions = {c.id: c.current_version_id for c in db.query(Card).all()}
        db.query(Card).update({"send_again": True, "redo_after": True})  # as when a new default style is on its way
        assert db.query(Theme).filter(Theme.show_id == show["id"]).count() == 1

    body = {"base_url": fake_jellyfin.url, "api_key": TOKEN}
    asked = client.post("/api/servers/jellyfin/api-key", json=body)
    assert asked.status_code == 409
    keep = asked.json()["detail"]["replacing"]["keep"]
    assert keep == {"cards": len(eps), "shows": 1, "lost_cards": 0, "lost_shows": [], "lost_show_count": 0}
    assert "kept" in asked.json()["detail"]["message"]

    done = client.post("/api/servers/jellyfin/api-key", json={**body, "replace": True})
    assert done.status_code == 200, done.text
    assert done.json()["switched"]["cards"] == len(eps) and done.json()["switched"]["to_send"] == 1
    with session_scope() as db:  # nothing goes to the new server without being asked for
        assert not db.query(Card).filter(Card.send_again | Card.redo_after).count()
    libs = client.get("/api/libraries").json()["libraries"]
    assert [(lib["title"], lib["enabled"]) for lib in libs] == [("Shows", True)]  # turned on for the show it holds

    shows = client.get("/api/shows").json()["shows"]
    assert [(s["id"], s["title"]) for s in shows] == [(show["id"], "Harbor Lights")]  # the same show, moved
    sent = client.get(f"/api/cards/{eps[0]['card_id']}").json()
    assert sent["card"]["status"] == "approved"  # on Plex, not on Jellyfin yet
    with session_scope() as db:
        assert {c.id: c.current_version_id for c in db.query(Card).all()} == versions
        assert db.query(Theme).filter(Theme.show_id == show["id"]).count() == 1
        assert all(c.applied_version_id is None for c in db.query(Card).all())

    # A sync fills in the rest without a second Harbor Lights, and the card goes to Jellyfin.
    client.post("/api/sync")
    shows = client.get("/api/shows").json()["shows"]
    assert sorted(s["title"] for s in shows) == ["Harbor Lights", "The Quiet Year"]
    detail = client.get(f"/api/shows/{show['id']}").json()
    assert [e["card_id"] for e in detail["seasons"][0]["episodes"] if e["card_id"]] == [e["card_id"] for e in eps]
    assert client.post(f"/api/cards/{eps[0]['card_id']}/apply").status_code == 200
    _drain()
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["card"]["status"] == "applied"
    assert "server_replaced" in _actions(client)


def test_switching_servers_drops_shows_it_cannot_find(client, fake_jellyfin, fake_plex):
    """A show the new server doesn't have (no shared id, another title) goes with its cards, and the warning names it."""
    show, eps = _plex_with_cards(client, fake_plex)
    a = fake_jellyfin.shows[0]
    a["Name"], a["SortName"], a["ProviderIds"] = "Lighthouse Keepers", "Lighthouse Keepers", {}

    body = {"base_url": fake_jellyfin.url, "api_key": TOKEN}
    keep = client.post("/api/servers/jellyfin/api-key", json=body).json()["detail"]["replacing"]["keep"]
    assert keep["cards"] == 0 and keep["lost_cards"] == len(eps) and keep["lost_shows"] == ["Harbor Lights"]
    done = client.post("/api/servers/jellyfin/api-key", json={**body, "replace": True}).json()
    assert done["switched"]["lost_cards"] == len(eps)
    assert client.get("/api/shows").json()["shows"] == []
    assert client.get(f"/api/cards/{eps[0]['card_id']}").status_code == 404


def test_matching_episodes_by_number_then_file_name():
    """Episodes are found by season and number; one renumbered on the new server is found by its file name."""
    from types import SimpleNamespace

    from app.servers import switch
    from app.servers.base import EpisodeInfo, LibraryInfo, ShowInfo

    def ep(rid, season, number, path=None):
        return EpisodeInfo(rid, "s1", season, number, "t", None, None, file_path=path)

    catalog = switch.Catalog(
        [LibraryInfo("1", "TV")],
        {"1": [ShowInfo("s1", "Harbor Lights", None, 2021, tmdb_id=5001)]},
        {"1": [ep("n1", 1, 1), ep("n2", 2, 7, "/tv/Harbor Lights - S01E02.mkv")]},
    )
    card = object()
    old_eps = [
        SimpleNamespace(id=1, season=1, number=1, file_path=None, card=card),
        SimpleNamespace(id=2, season=1, number=2, file_path=r"D:\TV\Harbor Lights - S01E02.mkv", card=card),
        SimpleNamespace(id=3, season=1, number=3, file_path=None, card=card),
    ]
    old_show = SimpleNamespace(id=9, title="Harbor Lights", year=2021, tmdb_id=5001, tvdb_id=None, imdb_id=None, episodes=old_eps)

    class FakeDb:
        def scalars(self, _stmt):
            return [old_show]

    p = switch.plan(FakeDb(), SimpleNamespace(id=1), catalog)
    assert {k: v.remote_id for k, v in p.episodes.items()} == {1: "n1", 2: "n2"}
    assert (p.kept_cards, p.lost_cards, p.lost_shows) == (2, 1, [])


def test_episode_added_date():
    """DateCreated (7 decimal places, UTC) becomes a naive UTC datetime for Library: New this week."""
    from datetime import datetime

    from app.servers.jellyfin import parse_episode

    ep = parse_episode({"Id": "e1", "SeriesId": "s1", "Name": "Pilot", "DateCreated": "2026-12-14T21:02:11.1234567Z"})
    assert ep is not None and ep.added_at == datetime(2026, 12, 14, 21, 2, 11, 123456)
    assert parse_episode({"Id": "e1", "SeriesId": "s1", "DateCreated": "soon"}).added_at is None
